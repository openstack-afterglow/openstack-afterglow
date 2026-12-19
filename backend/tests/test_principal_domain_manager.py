"""The per-request principal does not carry ``is_domain_manager``; the routes that need it prove it themselves.

The manager proof is most of an authentication's Keystone reads and almost no route needs it. It is therefore
absent from the principal (never ``False``), and ``principal_is_domain_manager`` makes the same proof when a
consumer asks. These tests hold the security properties of that split: nothing authenticates a manager from the
principal, a failed proof denies instead of defaulting to a plain member, and a revoked manager is seen at the
consumer.
"""

import ast
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.api import deps
from app.api.identity import auth
from app.services import domain_projects, domain_scope, gpu_resident
from app.services.native_operation import NativeOperation
from tests.test_auth_domain_boundaries import boundary_request, login
from tests.test_auth_domain_boundaries import domain_client as domain_client
from tests.test_domain_projects import domain_native as domain_native
from tests.test_domain_projects import grant
from tests.test_gpu_resident import TOKEN as GPU_TOKEN
from tests.test_gpu_resident import _seed_resident
from tests.test_gpu_resident import store as store

MANAGER = {"user_id": "creator", "domain_id": "tenant-a"}
MEMBER = {"user_id": "ordinary", "domain_id": "tenant-a"}


@pytest.fixture
def native(domain_native):
    domain_native.raw = [*domain_native.raw, grant("project_reader", user="ordinary", project="default-a")]
    return domain_native


# --- the proof itself ---------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_proof_separates_a_manager_from_a_member(native):
    assert await domain_scope.principal_is_domain_manager(MANAGER) is True
    assert await domain_scope.principal_is_domain_manager(MEMBER) is False


@pytest.mark.asyncio
async def test_a_manager_revoked_after_authentication_is_a_member_at_the_consumer(native):
    # The principal was resolved while the user was a manager; the consumer proves it now.
    native.raw = [*native.raw, grant("project_reader", user="creator", project="default-a")]
    assert await domain_scope.principal_is_domain_manager(MANAGER) is True
    native.raw = [item for item in native.raw if item.role["id"] != "manager"]
    assert await domain_scope.principal_is_domain_manager(MANAGER) is False


@pytest.mark.asyncio
async def test_a_failed_proof_is_an_error_never_a_plain_member(native, monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise HTTPException(503, "domain_manager_proof_unavailable")

    monkeypatch.setattr(domain_projects, "has_manager", unavailable)
    with pytest.raises(HTTPException) as denied:
        await domain_scope.principal_is_domain_manager(MANAGER)
    assert denied.value.status_code == 503


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "principal", [{}, {"user_id": "creator"}, {"domain_id": "tenant-a"}, {"user_id": "", "domain_id": ""}]
)
async def test_a_principal_without_user_and_domain_is_refused_before_any_read(native, principal):
    native.read_calls.clear()
    with pytest.raises(HTTPException) as denied:
        await domain_scope.principal_is_domain_manager(principal)
    assert denied.value.status_code == 403
    assert native.read_calls == []


@pytest.mark.asyncio
async def test_a_disabled_domain_or_user_is_not_a_manager(native):
    native.domain_rows["tenant-a"].enabled = False
    with pytest.raises(HTTPException):
        await domain_scope.principal_is_domain_manager(MANAGER)  # the domain context itself refuses it
    native.domain_rows["tenant-a"].enabled = True
    native.user_rows["creator"].enabled = False
    with pytest.raises(HTTPException):
        await domain_scope.principal_is_domain_manager(MANAGER)


def test_the_context_has_no_manager_key_when_the_proof_is_skipped(native, monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("the manager proof ran")

    monkeypatch.setattr(domain_projects, "has_manager", boom)
    with NativeOperation() as operation:
        context = domain_scope.domain_context("creator", "tenant-a", operation=operation, prove_manager=False)
    assert "is_domain_manager" not in context
    with pytest.raises(KeyError):
        context["is_domain_manager"]
    assert context["domain_id"] == "tenant-a"  # everything else the authentication needs is still there


def test_skipping_the_proof_still_runs_the_membership_check(native):
    with NativeOperation() as operation, pytest.raises(HTTPException) as denied:
        domain_scope.domain_context("other", "tenant-a", operation=operation, prove_manager=False)
    assert denied.value.status_code == 403


def test_the_default_context_still_carries_the_proof(native):
    with NativeOperation() as operation:
        assert domain_scope.domain_context("creator", "tenant-a", operation=operation)["is_domain_manager"] is True
    with NativeOperation() as operation:
        assert domain_scope.domain_context("ordinary", "tenant-a", operation=operation)["is_domain_manager"] is False


def test_direct_manager_proof_reuses_all_native_reads_from_the_context(native):
    native.raw = [
        grant("manager", user="creator", domain="tenant-a"),
        grant("project_reader", user="creator", project="default-a"),
    ]
    with NativeOperation() as operation:
        skipped = domain_scope.domain_context("creator", "tenant-a", operation=operation, prove_manager=False)
    skipped_reads = native.read_calls.copy()
    native.read_calls.clear()
    with NativeOperation() as operation:
        proved = domain_scope.domain_context("creator", "tenant-a", operation=operation)
    assert proved == {**skipped, "is_domain_manager": True}
    assert len(skipped_reads) == 6
    assert native.read_calls == skipped_reads


# --- the per-request authentication -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_authenticating_a_request_never_proves_the_manager(domain_client, monkeypatch):
    client, _ = domain_client
    tokens = await login(client, select_organization=False)

    def boom(*_args, **_kwargs):
        raise AssertionError("the manager proof ran during authentication")

    monkeypatch.setattr(domain_projects, "has_manager", boom)
    principal = await deps._resolve_jwt_token_info(boundary_request("/api/v1/auth/me"), tokens["token"], None)
    assert "is_domain_manager" not in principal
    assert principal["domain_id"] and principal["user_id"]


# --- every consumer of the principal ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_me_reports_the_proof_not_a_value_carried_by_the_principal(monkeypatch):
    principal = _principal(is_domain_manager=True)  # forged or stale: it must not be believed
    monkeypatch.setattr(auth, "principal_is_domain_manager", AsyncMock(return_value=False))
    monkeypatch.setattr(
        auth, "_domain_metadata", AsyncMock(return_value={"available_domains": [], "can_create_domain": False})
    )
    assert (await auth.me(boundary_request("/api/v1/auth/me"), principal)).is_domain_manager is False
    monkeypatch.setattr(auth, "principal_is_domain_manager", AsyncMock(return_value=True))
    principal = _principal()  # and an absent value is not "not a manager"
    assert (await auth.me(boundary_request("/api/v1/auth/me"), principal)).is_domain_manager is True


@pytest.mark.asyncio
async def test_me_fails_when_the_proof_fails(monkeypatch):
    monkeypatch.setattr(auth, "principal_is_domain_manager", AsyncMock(side_effect=HTTPException(503, "unavailable")))
    monkeypatch.setattr(
        auth, "_domain_metadata", AsyncMock(return_value={"available_domains": [], "can_create_domain": False})
    )
    with pytest.raises(HTTPException) as denied:
        await auth.me(boundary_request("/api/v1/auth/me"), _principal(is_domain_manager=True))
    assert denied.value.status_code == 503


@pytest.mark.asyncio
async def test_gpu_resident_settings_follow_the_proof_not_the_principal(store, monkeypatch):
    resident = await _seed_resident(store, name="current")
    spec = {"image_id": "image-1", "network_id": "network-1", "boot_volume_size_gb": 256}
    async with store() as session:
        row = await session.get(type(resident), resident.resident_id)
        row.instance_request = {**row.instance_request, **spec}
        await session.commit()
    monkeypatch.setattr(domain_scope, "principal_is_domain_manager", AsyncMock(return_value=False))
    settings = await gpu_resident.get_settings({**GPU_TOKEN, "is_domain_manager": True})  # a forged claim
    assert all(spec.keys().isdisjoint(item) for item in settings["resident_instances"])
    monkeypatch.setattr(domain_scope, "principal_is_domain_manager", AsyncMock(return_value=True))
    settings = await gpu_resident.get_settings(
        {key: value for key, value in GPU_TOKEN.items() if key != "is_domain_manager"}
    )
    assert {key: settings["resident_instances"][0][key] for key in spec} == spec


@pytest.mark.asyncio
async def test_gpu_resident_settings_fail_when_the_proof_fails(store, monkeypatch):
    monkeypatch.setattr(
        domain_scope, "principal_is_domain_manager", AsyncMock(side_effect=HTTPException(503, "unavailable"))
    )
    with pytest.raises(HTTPException) as denied:
        await gpu_resident.get_settings({**GPU_TOKEN, "is_domain_manager": True})
    assert denied.value.status_code == 503


def _principal(**extra):
    return {
        "user_id": "u",
        "username": "u",
        "project_id": "p",
        "project_name": "P",
        "roles": ["member"],
        "is_system_admin": False,
        "auth_method": "password",
        "domain_id": "d",
        "domain_name": "D",
        "identity_domain_id": "d",
        "identity_domain_name": "D",
        **extra,
    }


# --- nothing may read the value from a principal ------------------------------------------------------

# Receivers that are built by an eager ``domain_context`` (login, refresh, project management) or are
# response models and results of that proof. A principal (``token_info``) is never one of them.
_EAGER_RECEIVERS = {"context", "data", "kc_info", "fresh", "final_context", "result", "replay_response", "info"}
_PRINCIPAL_RECEIVERS = {"token_info", "principal", "token", "current"}


def _reads_of_the_manager_key():
    root = Path(__file__).resolve().parents[1] / "app"
    for path in sorted(root.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            key = receiver = None
            if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
                key, receiver = node.slice.value, node.value
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                key, receiver = node.args[0].value, node.func.value
            if key == "is_domain_manager":
                name = receiver.id if isinstance(receiver, ast.Name) else ast.unparse(receiver)
                yield f"{path.relative_to(root)}:{node.lineno}", name


def test_no_code_reads_the_manager_flag_from_a_principal():
    reads = list(_reads_of_the_manager_key())
    assert reads, "the scan found no consumer at all; it is looking in the wrong place"
    offenders = [(where, name) for where, name in reads if name in _PRINCIPAL_RECEIVERS]
    assert not offenders, f"read the manager flag from a principal instead of proving it: {offenders}"
    unknown = [(where, name) for where, name in reads if name not in _EAGER_RECEIVERS | _PRINCIPAL_RECEIVERS]
    assert not unknown, f"review these readers: each must hold an eager domain_context result: {unknown}"
