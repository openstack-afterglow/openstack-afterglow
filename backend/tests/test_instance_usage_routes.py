"""HTTP usage contracts execute real metadata validation and revision updates."""

from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.common import activity_recorder
from app.api.compute import instances, usage_schedules
from app.api.identity import admin_instances
from app.models.compute import FlavorInfo
from app.models.instance_usage_governance import InstanceUsageExtensionRequest, InstanceUsagePolicy
from app.services import instance_usage as usage
from app.services import instance_usage_governance as governance
from tests.conftest import make_token_info
from tests.flavor_stubs import project_flavor

PROJECT = "test-project-123"
INSTANCE = "usage-instance"
NOW = datetime.now(UTC)
ROUTES = ["/api/v1/instances", "/api/v1/instances/async", "/api/v1/admin/instances/async"]


@pytest.fixture
async def governance_store(monkeypatch):
    """Real SQL intent transactions; native authority/graph transport is isolated."""
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda sync: InstanceUsagePolicy.metadata.create_all(
                sync, tables=[InstanceUsagePolicy.__table__, InstanceUsageExtensionRequest.__table__]
            )
        )
    factory = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def sessions():
        async with factory() as session:
            yield session

    @asynccontextmanager
    async def graph():
        yield SimpleNamespace(assert_owned=AsyncMock())

    monkeypatch.setattr(governance, "session_scope", sessions)
    monkeypatch.setattr(governance, "governance_lock", graph)
    monkeypatch.setattr(governance, "cloud_id", AsyncMock(return_value="c" * 64))
    monkeypatch.setattr(governance, "project_domain", AsyncMock(return_value="default"))
    monkeypatch.setattr(
        governance,
        "live_access",
        AsyncMock(
            return_value={
                "manager": False,
                "write": True,
                "review": False,
                "read": True,
            }
        ),
    )
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def usage_cloud(monkeypatch, mock_conn, governance_store):
    native = SimpleNamespace(
        id=INSTANCE,
        project_id=PROJECT,
        tenant_id=PROJECT,
        name="usage-vm",
        status="ACTIVE",
        metadata={"preserve": "unrelated"},
    )
    native.metadata.update(usage.adoption_metadata(now=NOW))

    def get_server(server_id):
        from openstack.exceptions import ResourceNotFound

        if server_id != INSTANCE:
            raise ResourceNotFound()
        return deepcopy(native)

    def set_metadata(server_id, **fields):
        assert server_id == INSTANCE
        native.metadata.update(fields)
        return deepcopy(native)

    compute = SimpleNamespace(
        get_server=get_server,
        set_server_metadata=MagicMock(side_effect=set_metadata),
        servers=lambda **_kwargs: [deepcopy(native)],
    )
    mock_conn.compute = compute
    mock_conn._afterglow_authenticated_project_id = PROJECT
    mock_conn.endpoint_for.return_value = "http://127.0.0.1/v3"
    monkeypatch.setattr(usage, "safe_compute_proxy", lambda conn: conn.compute)
    monkeypatch.setattr(usage_schedules, "rec", AsyncMock())
    monkeypatch.setattr(usage_schedules, "invalidate", AsyncMock())
    monkeypatch.setattr(admin_instances, "_make_admin_conn", lambda *_args: mock_conn)

    def fixed_operator():
        access = SimpleNamespace(
            project_scoped=True,
            system_scoped=False,
            project_id="native-admin-project",
            user_id="native-service-user",
            auth_token="native-service-token",
            is_admin_project=True,
            role_names=["admin"],
            _data={"token": {"is_admin_project": True}},
        )
        return SimpleNamespace(
            compute=compute,
            endpoint_for=mock_conn.endpoint_for,
            close=lambda: None,
            session=SimpleNamespace(auth=SimpleNamespace(get_access=lambda _session: access)),
        )

    monkeypatch.setattr(governance.keystone, "get_admin_project_connection", fixed_operator)
    from app.main import app

    app.dependency_overrides[usage_schedules.get_governance_conn] = lambda: mock_conn
    try:
        yield native
    finally:
        app.dependency_overrides.pop(usage_schedules.get_governance_conn, None)


@pytest.mark.asyncio
async def test_schedule_roundtrip_and_reasoned_extension(client, mock_conn, usage_cloud):
    first = await client.get(f"/api/v1/instances/{INSTANCE}/usage-schedule")
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    current = first.json()
    new_expiry = datetime.fromisoformat(current["expires_at"]) + timedelta(days=10)
    extended = await client.post(
        f"/api/v1/instances/{INSTANCE}/usage-schedule/extend",
        json={
            "expires_at": new_expiry.isoformat(),
            "reason": "모델 평가가 진행 중입니다",
            "revision": current["revision"],
        },
    )
    assert extended.status_code == 200
    assert datetime.fromisoformat(extended.json()["expires_at"]) == new_expiry
    assert extended.json()["extended_by"] == "test-user-123"
    assert usage_cloud.metadata["preserve"] == "unrelated"
    # A new API read derives the date from Nova, not a request echo or SQL shadow.
    again = await client.get(f"/api/v1/instances/{INSTANCE}/usage-schedule")
    assert again.json()["expires_at"] == extended.json()["expires_at"]
    stale = await client.post(
        f"/api/v1/instances/{INSTANCE}/usage-schedule/extend",
        json={
            "expires_at": (new_expiry + timedelta(days=1)).isoformat(),
            "reason": "stale",
            "revision": current["revision"],
        },
    )
    assert stale.status_code == 409
    assert usage.parse_schedule(usage_cloud).expires_at == extended.json()["expires_at"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["", "   ", "\n"])
async def test_extension_without_reason_leaves_native_schedule_unchanged(client, mock_conn, usage_cloud, reason):
    before = deepcopy(usage_cloud.metadata)
    current = usage.parse_schedule(usage_cloud)
    response = await client.post(
        f"/api/v1/instances/{INSTANCE}/usage-schedule/extend",
        json={"expires_at": (NOW + timedelta(days=90)).isoformat(), "reason": reason, "revision": current.revision},
    )
    assert response.status_code == 422
    assert usage_cloud.metadata == before
    mock_conn.compute.set_server_metadata.assert_not_called()


@pytest.mark.asyncio
async def test_destructive_setting_requires_delete_action_and_defaults_to_keep(client, usage_cloud):
    schedule = usage.parse_schedule(usage_cloud)
    rejected = await client.put(
        f"/api/v1/instances/{INSTANCE}/usage-schedule",
        json={"revision": schedule.revision, "expiry_action": "shelve", "delete_volumes": True},
    )
    assert rejected.status_code == 422
    accepted = await client.put(
        f"/api/v1/instances/{INSTANCE}/usage-schedule",
        json={"revision": schedule.revision, "expiry_action": "delete"},
    )
    assert accepted.status_code == 200
    saved = usage.parse_schedule(usage_cloud)
    assert saved.expiry_action == "delete" and saved.delete_volumes is False


@pytest.mark.asyncio
async def test_project_scope_cannot_read_or_update_foreign_schedule(client, usage_cloud):
    usage_cloud.project_id = usage_cloud.tenant_id = "other-project"
    for method in ("get", "put"):
        kwargs = {} if method == "get" else {"json": {"revision": usage.parse_schedule(usage_cloud).revision}}
        response = await getattr(client, method)(f"/api/v1/instances/{INSTANCE}/usage-schedule", **kwargs)
        assert response.status_code == 404


@pytest.mark.asyncio
async def test_list_keeps_malformed_metadata_as_explicit_error(client, usage_cloud):
    usage_cloud.metadata.pop("afterglow_usage_expires_at")
    response = await client.get("/api/v1/instances/usage-schedules")
    assert response.status_code == 200
    assert response.json()["schedules"] == []
    assert response.json()["errors"][0]["instance_id"] == INSTANCE
    detail = await client.get(f"/api/v1/instances/{INSTANCE}/usage-schedule")
    assert detail.status_code == 409


@pytest.mark.asyncio
async def test_committed_dispatch_cannot_be_extended(client, usage_cloud):
    usage_cloud.metadata["afterglow_usage_state"] = "shelve_requested"
    schedule = usage.parse_schedule(usage_cloud)
    response = await client.post(
        f"/api/v1/instances/{INSTANCE}/usage-schedule/extend",
        json={"expires_at": (NOW + timedelta(days=90)).isoformat(), "reason": "late", "revision": schedule.revision},
    )
    assert response.status_code == 409
    assert usage.parse_schedule(usage_cloud).state == "shelve_requested"


@pytest.mark.asyncio
async def test_reader_can_see_schedule_but_cannot_change_it(client, usage_cloud):
    from app.api.deps import get_token_info
    from app.main import app

    app.dependency_overrides[get_token_info] = lambda: make_token_info(roles=["reader"])
    assert (await client.get(f"/api/v1/instances/{INSTANCE}/usage-schedule")).status_code == 200
    response = await client.put(
        f"/api/v1/instances/{INSTANCE}/usage-schedule",
        json={"revision": usage.parse_schedule(usage_cloud).revision, "expiry_action": "delete"},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_admin_schedule_is_derived_from_observed_owner(admin_client, usage_cloud):
    first = await admin_client.get(f"/api/v1/admin/instances/{INSTANCE}/usage-schedule")
    assert first.status_code == 200
    response = await admin_client.put(
        f"/api/v1/admin/instances/{INSTANCE}/usage-schedule",
        json={"revision": first.json()["revision"], "expiry_action": "delete", "delete_volumes": True},
    )
    assert response.status_code == 200
    assert usage.parse_schedule(usage_cloud).delete_volumes is True


@pytest.mark.asyncio
async def test_member_cannot_access_global_schedule_surface(client, usage_cloud):
    response = await client.get(f"/api/v1/admin/instances/{INSTANCE}/usage-schedule")
    assert response.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    "flavor",
    [
        FlavorInfo(id="scheduled", name="cpu.large", vcpus=12, ram=4096, disk=0),
        FlavorInfo(id="scheduled", name="memory.large", vcpus=2, ram=65536, disk=0),
        FlavorInfo(id="scheduled", name="gpu.small", vcpus=2, ram=4096, disk=0),
    ],
)
async def test_required_schedule_rejected_before_allocation(admin_client, monkeypatch, mock_conn, route, flavor):
    monkeypatch.setattr(instances.nova, "find_project_flavor", project_flavor([flavor]))
    monkeypatch.setattr(admin_instances, "_make_admin_conn", lambda *_args: mock_conn)
    monkeypatch.setattr(instances, "preflight_password", lambda *_args: SimpleNamespace(windows=False))
    monkeypatch.setattr(admin_instances, "preflight_password", lambda *_args: SimpleNamespace(windows=False))
    monkeypatch.setattr("app.services.instance_names.ensure_unique_instance_name", lambda *_args: "scheduled-vm")
    placement = AsyncMock()
    monkeypatch.setattr(instances, "_resolve_create_placement", placement)
    allocation = MagicMock()
    monkeypatch.setattr(instances.cinder, "create_volume_from_image", allocation)
    body = {"name": "scheduled-vm", "flavor_id": flavor.id, "image_id": "image", "network_id": "network"}
    if "/admin/" in route:
        body["project_id"] = PROJECT
    response = await admin_client.post(route, json=body)
    assert response.status_code == 422
    placement.assert_not_awaited()
    allocation.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES[:2])
@pytest.mark.parametrize("submission_fails", [False, True])
async def test_user_create_long_schedule_defaults_and_submits_without_rollback(
    client, mock_conn, usage_cloud, governance_store, monkeypatch, route, submission_fails
):
    from app.services import flavor_eligibility
    from tests.test_instances import make_instance

    expiry = usage.calendar_month_after(NOW) + timedelta(days=2)
    reason = "Experiments need two extra days"
    flavor = FlavorInfo(id="small", name="small", vcpus=2, ram=4096, disk=0)

    def create(_conn, **kwargs):
        usage_cloud.name = kwargs["name"]
        usage_cloud.metadata = kwargs["metadata"]
        return make_instance(INSTANCE)

    observed_activity = AsyncMock()
    rollback = MagicMock()
    monkeypatch.setattr(
        flavor_eligibility, "admit_flavor", AsyncMock(return_value=SimpleNamespace(gpu_requested=False))
    )
    monkeypatch.setattr(flavor_eligibility, "release_admission", AsyncMock())
    monkeypatch.setattr(instances.nova, "find_project_flavor", project_flavor([flavor]))
    monkeypatch.setattr(instances.nova, "create_server", create)
    monkeypatch.setattr(instances.nova, "delete_server", rollback)
    monkeypatch.setattr(
        instances.cinder, "create_volume_from_image", lambda *_args, **_kwargs: SimpleNamespace(id="boot")
    )
    monkeypatch.setattr(instances.cinder, "rename_volume", MagicMock())
    monkeypatch.setattr(instances.neutron, "list_networks", lambda _conn: [])
    monkeypatch.setattr(instances.instance_orch, "compute_effective_security_groups", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        instances, "_resolve_create_placement", AsyncMock(side_effect=lambda req, *_: (req, None, None))
    )
    monkeypatch.setattr(activity_recorder, "rec", observed_activity)
    if submission_fails:
        monkeypatch.setattr(
            governance, "_commit_request", AsyncMock(side_effect=HTTPException(503, "storage unavailable"))
        )
    response = await client.post(
        route,
        json={
            "name": "new-usage-vm",
            "flavor_id": flavor.id,
            "image_id": "image",
            "network_id": "network",
            "usage_schedule": {"expires_at": expiry.isoformat(), "reason": reason},
        },
    )
    outcome = "failed" if submission_fails else "submitted"
    if route.endswith("/async"):
        assert response.status_code == 200 and '"step":"completed"' in response.text, response.text
        assert f'"usage_request":"{outcome}"' in response.text
    else:
        assert response.status_code == 201 and response.json()["id"] == INSTANCE, response.text
        assert response.headers[instances.USAGE_REQUEST_HEADER] == outcome
    schedule = usage.parse_schedule(usage_cloud)
    assert datetime.fromisoformat(schedule.expires_at) == usage.calendar_month_after(
        datetime.fromisoformat(schedule.starts_at)
    )
    assert schedule.reason == reason
    async with governance_store() as session:
        row = (await session.execute(select(InstanceUsageExtensionRequest))).scalar_one_or_none()
        if submission_fails:
            assert row is None
        else:
            assert row.approval == "system" and row.status == "pending"
            assert row.schedule_revision == schedule.revision and row.reason == reason
            assert row.expires_at.replace(tzinfo=UTC) == expiry
    observed_activity.assert_awaited_once()
    assert observed_activity.await_args.kwargs["action"] == "instance.usage.extension.request"
    assert observed_activity.await_args.kwargs["status"] == ("failed" if submission_fails else "success")
    rollback.assert_not_called()
    mock_conn.compute.set_server_metadata.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["post", "delete", "patch"])
async def test_manual_volume_change_cannot_pass_scheduler_lease_or_pending_marker(
    client, mock_conn, usage_cloud, monkeypatch, method
):
    attach, detach, flag = MagicMock(), MagicMock(), MagicMock()
    monkeypatch.setattr(instances.nova, "attach_volume", attach)
    monkeypatch.setattr(instances.nova, "detach_volume", detach)
    monkeypatch.setattr(instances.nova, "update_volume_attachment_delete_flag", flag)
    path = f"/api/v1/instances/{INSTANCE}/volumes"
    if method == "post":
        fields = {"json": {"volume_id": "volume-one"}}
    else:
        path += "/volume-one"
        fields = {"json": {"delete_on_termination": True}} if method == "patch" else {}
    async with usage.usage_lease(mock_conn, PROJECT, INSTANCE) as lease:
        assert await lease.current()
        response = await getattr(client, method)(path, **fields)
        assert response.status_code == 409
    usage_cloud.metadata["afterglow_usage_action"] = "delete"
    usage_cloud.metadata["afterglow_usage_state"] = "delete_requested"
    response = await getattr(client, method)(path, **fields)
    assert response.status_code == 409
    attach.assert_not_called()
    detach.assert_not_called()
    flag.assert_not_called()


def _offload(native, *, marker="shelve_requested"):
    native.status = "SHELVED_OFFLOADED"
    native.task_state = None
    native.metadata["afterglow_usage_state"] = marker
    native.metadata["afterglow_usage_starts_at"] = (NOW - timedelta(days=30)).isoformat()
    native.metadata["afterglow_usage_expires_at"] = (NOW - timedelta(hours=1)).isoformat()


def _restorable(mock_conn, native, monkeypatch, *, outcome="ACTIVE"):
    monkeypatch.setattr(instances.nova, "get_server", lambda _conn, _id: deepcopy(native))

    def unshelve(server_id):
        assert server_id == INSTANCE
        native.status = outcome

    mock_conn.compute.unshelve_server = MagicMock(side_effect=unshelve)
    return mock_conn.compute.unshelve_server


@pytest.mark.asyncio
async def test_offloaded_server_reports_complete_and_archived_despite_shelve_marker(client, usage_cloud):
    _offload(usage_cloud)
    body = (await client.get(f"/api/v1/instances/{INSTANCE}/usage-schedule")).json()
    assert body["state"] == "complete" and body["archived"] is True
    # Only the offloaded outcome reconciles the marker: an ACTIVE server keeps it locked.
    usage_cloud.status = "ACTIVE"
    body = (await client.get(f"/api/v1/instances/{INSTANCE}/usage-schedule")).json()
    assert body["state"] == "shelve_requested" and body["archived"] is False


@pytest.mark.asyncio
async def test_extending_offloaded_server_is_deferred_without_a_nova_write(
    client, mock_conn, usage_cloud, governance_store
):
    _offload(usage_cloud)
    before = deepcopy(usage_cloud.metadata)
    current = (await client.get(f"/api/v1/instances/{INSTANCE}/usage-schedule")).json()
    response = await client.post(
        f"/api/v1/instances/{INSTANCE}/usage-schedule/extend",
        json={
            "expires_at": (NOW + timedelta(days=10)).isoformat(),
            "reason": "need it",
            "revision": current["revision"],
        },
    )
    assert response.status_code == 202 and response.json()["status"] == "deferred"
    mock_conn.compute.set_server_metadata.assert_not_called()
    assert usage_cloud.metadata == before
    async with governance_store() as session:
        row = (await session.execute(select(InstanceUsageExtensionRequest))).scalar_one()
        assert row.status == "deferred" and row.approval == "none" and row.reason == "need it"
    # Non-extension edits cannot be saved while Nova refuses metadata writes.
    refused = await client.put(
        f"/api/v1/instances/{INSTANCE}/usage-schedule",
        json={"revision": current["revision"], "expiry_action": "delete"},
    )
    assert refused.status_code == 409
    mock_conn.compute.set_server_metadata.assert_not_called()


@pytest.mark.asyncio
async def test_unshelve_restores_then_applies_the_deferred_extension(
    client, mock_conn, usage_cloud, governance_store, monkeypatch
):
    monkeypatch.setattr(usage, "RESTORE_POLL_SECONDS", 0)
    _offload(usage_cloud)
    current = (await client.get(f"/api/v1/instances/{INSTANCE}/usage-schedule")).json()
    expiry = (NOW + timedelta(days=10)).replace(microsecond=0)
    deferred = await client.post(
        f"/api/v1/instances/{INSTANCE}/usage-schedule/extend",
        json={"expires_at": expiry.isoformat(), "reason": "need it", "revision": current["revision"]},
    )
    assert deferred.status_code == 202
    unshelve = _restorable(mock_conn, usage_cloud, monkeypatch)
    response = await client.post(f"/api/v1/instances/{INSTANCE}/unshelve")
    assert response.status_code == 204, response.text
    unshelve.assert_called_once_with(INSTANCE)
    schedule = usage.parse_schedule(usage_cloud)
    assert schedule.state == "active" and datetime.fromisoformat(schedule.expires_at) == expiry
    assert usage_cloud.metadata["preserve"] == "unrelated"
    async with governance_store() as session:
        row = (await session.execute(select(InstanceUsageExtensionRequest))).scalar_one()
        assert row.status == "approved" and row.applied_schedule["expires_at"] == schedule.expires_at


@pytest.mark.asyncio
async def test_failed_restore_keeps_the_extension_deferred_and_writes_nothing(
    client, mock_conn, usage_cloud, governance_store, monkeypatch
):
    monkeypatch.setattr(usage, "RESTORE_POLL_SECONDS", 0)
    _offload(usage_cloud)
    current = (await client.get(f"/api/v1/instances/{INSTANCE}/usage-schedule")).json()
    await client.post(
        f"/api/v1/instances/{INSTANCE}/usage-schedule/extend",
        json={
            "expires_at": (NOW + timedelta(days=10)).isoformat(),
            "reason": "need it",
            "revision": current["revision"],
        },
    )
    _restorable(mock_conn, usage_cloud, monkeypatch, outcome="SHELVED_OFFLOADED")  # Nova fell back: no capacity
    before = deepcopy(usage_cloud.metadata)
    response = await client.post(f"/api/v1/instances/{INSTANCE}/unshelve")
    assert response.status_code == 409
    mock_conn.compute.set_server_metadata.assert_not_called()
    assert usage_cloud.metadata == before
    async with governance_store() as session:
        row = (await session.execute(select(InstanceUsageExtensionRequest))).scalar_one()
        assert row.status == "deferred"


@pytest.mark.asyncio
async def test_unshelve_without_a_deferred_extension_still_requires_a_prior_extension(
    client, mock_conn, usage_cloud, monkeypatch
):
    _offload(usage_cloud)
    unshelve = _restorable(mock_conn, usage_cloud, monkeypatch)
    response = await client.post(f"/api/v1/instances/{INSTANCE}/unshelve")
    assert response.status_code == 409
    unshelve.assert_not_called()


@pytest.mark.asyncio
async def test_restore_wait_does_not_hold_the_cloud_wide_identity_lock(
    client, mock_conn, usage_cloud, governance_store, monkeypatch
):
    held = {"now": False, "during_unshelve": None}

    @asynccontextmanager
    async def tracked_lock():
        held["now"] = True
        try:
            yield SimpleNamespace(assert_owned=AsyncMock())
        finally:
            held["now"] = False

    monkeypatch.setattr(governance, "governance_lock", tracked_lock)
    monkeypatch.setattr(usage, "RESTORE_POLL_SECONDS", 0)
    _offload(usage_cloud)
    current = (await client.get(f"/api/v1/instances/{INSTANCE}/usage-schedule")).json()
    await client.post(
        f"/api/v1/instances/{INSTANCE}/usage-schedule/extend",
        json={
            "expires_at": (NOW + timedelta(days=10)).isoformat(),
            "reason": "need it",
            "revision": current["revision"],
        },
    )
    unshelve = _restorable(mock_conn, usage_cloud, monkeypatch)
    inner = unshelve.side_effect

    def observe(server_id):
        held["during_unshelve"] = held["now"]
        return inner(server_id)

    unshelve.side_effect = observe
    assert (await client.post(f"/api/v1/instances/{INSTANCE}/unshelve")).status_code == 204
    assert held["during_unshelve"] is False
    assert usage.parse_schedule(usage_cloud).state == "active"
