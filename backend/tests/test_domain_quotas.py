"""Allocation budgets and durable native boundaries.

SQLite exercises persistence with synthetic native/lease boundaries, not
production FOR UPDATE or Redis behavior.
"""

import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.deps import get_admin_os_conn, get_os_conn, require_admin, require_domain_manager
from app.api.identity import domain_quotas as api
from app.models.compute import FlavorInfo
from app.models.domain_quotas import DomainQuotaOperation, DomainQuotaPolicy, ProjectQuotaUpdate
from app.services import compute_pools, flavor_eligibility
from app.services import domain_quotas as service

DOMAIN = "domain-a"


@pytest_asyncio.fixture
async def budget(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'quota.sqlite'}")
    async with engine.begin() as connection:
        await connection.run_sync(DomainQuotaPolicy.__table__.create)
        await connection.run_sync(DomainQuotaOperation.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(service, "get_session_factory", lambda: factory)
    projects = {
        pid: SimpleNamespace(id=pid, name=pid, domain_id=DOMAIN, is_enabled=enabled)
        for pid, enabled in (("a", True), ("b", False))
    }
    conn = SimpleNamespace(
        identity=SimpleNamespace(
            get_domain=lambda did: SimpleNamespace(id=did),
            projects=lambda **_: iter(projects.values()),
            get_project=lambda pid: projects.get(pid),
        )
    )
    limits = {
        "a": {"instances": 4, "cores": 2, "ram": 4096, "volumes": 1, "gigabytes": 10, "backup_gigabytes": 30},
        "b": {"instances": 2, "cores": 2, "ram": 4096, "volumes": 1, "gigabytes": 10, "backup_gigabytes": 30},
    }
    writes, commits = [], []
    lease = SimpleNamespace(assert_owned=AsyncMock())
    gate = asyncio.Lock()
    lock_requests = []

    @asynccontextmanager
    async def lock(_, *, wait=False):
        # Mirrors identity_roles._graph_lock: fail fast unless the caller registers as a waiter.
        lock_requests.append(wait)
        if gate.locked() and not wait:
            raise HTTPException(409, "busy")
        async with gate:
            yield lease

    def read(_, pid, section):
        if section not in {"compute", "volume"}:
            raise RuntimeError("service unavailable")
        return {key: {"limit": value, "in_use": 0, "reserved": 0} for key, value in limits[pid].items()}

    def write(_, pid, section, kwargs):
        if set(kwargs) != {"backup_gigabytes"}:
            assert commits and commits[-1]["sections"][section]["status"] == "writing"
        writes.append((pid, section, dict(kwargs)))
        limits[pid].update(kwargs)

    original_commit = service._commit

    async def commit(session, lease):
        await original_commit(session, lease)
        operations = list((await session.execute(select(DomainQuotaOperation))).scalars())
        if operations:
            commits.append({"status": operations[-1].status, "sections": dict(operations[-1].sections)})

    monkeypatch.setattr(service.identity_roles, "_graph_lock", lock)
    monkeypatch.setattr(service.quota_native, "get_section", read)
    monkeypatch.setattr(service.quota_native, "update_section", write)
    monkeypatch.setattr(service, "_commit", commit)
    monkeypatch.setattr(service, "invalidate", AsyncMock())
    monkeypatch.setattr(
        service.domain_iam, "context", AsyncMock(return_value={"domain_id": DOMAIN, "is_domain_manager": True})
    )
    state = SimpleNamespace(
        factory=factory,
        conn=conn,
        projects=projects,
        limits=limits,
        writes=writes,
        lease=lease,
        commits=commits,
        gate=gate,
        lock_requests=lock_requests,
    )
    yield state
    await engine.dispose()


async def policy(budget, *, ceiling=10, defaults=None):
    async with budget.factory() as session:
        session.add(
            DomainQuotaPolicy(domain_id=DOMAIN, revision=1, ceilings={"instances": ceiling}, defaults=defaults or {})
        )
        await session.commit()


@pytest.mark.asyncio
async def test_budget_counts_disabled_projects_not_actual_usage(budget):
    await policy(budget, ceiling=6)
    with pytest.raises(HTTPException) as error:
        await service.update_project(budget.conn, "a", {"instances": 5})
    assert error.value.status_code == 409
    assert budget.writes == []
    assert budget.limits["b"]["instances"] == 2  # disabled is still allocation


@pytest.mark.asyncio
async def test_exact_budget_zero_and_unlimited_are_distinct(budget):
    await policy(budget, ceiling=6)
    success = await service.update_project(budget.conn, "a", {"instances": 4})
    assert success["status"] == "updated"
    with pytest.raises(HTTPException):
        await service.update_project(budget.conn, "a", {"instances": -1})
    await service.update_project(budget.conn, "a", {"instances": 0})
    snapshot = await service.snapshot(budget.conn, DOMAIN)
    assert snapshot["allocations"]["instances"] == {"limit": 2, "status": "ready", "within_budget": True}
    assert budget.limits["a"]["instances"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("other", [-1, None])
async def test_unknown_or_unlimited_peer_allocation_fails_closed(budget, other):
    await policy(budget)
    budget.limits["b"]["instances"] = other
    with pytest.raises(HTTPException) as error:
        await service.update_project(budget.conn, "a", {"instances": 5})
    assert error.value.status_code == 409
    assert not budget.writes


@pytest.mark.asyncio
async def test_explicit_unlimited_policy_preserves_native_unlimited(budget):
    await policy(budget, ceiling=-1)
    result = await service.update_project(budget.conn, "a", {"instances": -1})
    assert result["status"] == "updated"
    snapshot = await service.snapshot(budget.conn, DOMAIN)
    assert snapshot["allocations"]["instances"] == {"limit": -1, "status": "unlimited", "within_budget": True}


@pytest.mark.asyncio
async def test_quota_update_waits_for_a_held_graph_lease_instead_of_failing_fast(budget):
    """A background reconciler holding the lease used to turn every admin quota save into a 409."""
    await policy(budget, ceiling=-1)
    await budget.gate.acquire()
    save = asyncio.create_task(service.update_project(budget.conn, "a", {"instances": 5}))
    try:
        await asyncio.sleep(0.05)
        assert not save.done() and budget.writes == []
    finally:
        budget.gate.release()
    result = await asyncio.wait_for(save, 5)
    assert result["status"] == "updated" and budget.limits["a"]["instances"] == 5
    assert budget.lock_requests == [True]


@pytest.mark.asyncio
async def test_concurrent_first_party_allocations_cannot_both_consume_budget(budget, monkeypatch):
    await policy(budget, ceiling=8)
    entered, release = asyncio.Event(), asyncio.Event()
    original = service._proposal

    async def gated(*args, **kwargs):
        entered.set()
        await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(service, "_proposal", gated)
    first = asyncio.create_task(service.update_project(budget.conn, "a", {"instances": 6}))
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        second = asyncio.create_task(service.update_project(budget.conn, "b", {"instances": 4}))
        await asyncio.sleep(0)
    finally:
        release.set()
    results = await asyncio.gather(first, second, return_exceptions=True)
    assert sum(isinstance(result, dict) for result in results) == 1
    assert sum(budget.limits[pid]["instances"] for pid in budget.limits) == 8
    with pytest.raises(HTTPException):
        await service.update_project(budget.conn, "b", {"instances": 4})


@pytest.mark.asyncio
async def test_native_timeout_matching_readback_still_requires_explicit_settlement(budget, monkeypatch):
    await policy(budget)

    def timeout(_, pid, section, kwargs):
        budget.limits[pid].update(kwargs)
        raise TimeoutError("secret internal endpoint")

    monkeypatch.setattr(service.quota_native, "update_section", timeout)
    result = await service.update_project(budget.conn, "a", {"instances": 5})
    assert result["status"] == "unknown" and result["updated"] == []
    assert result["errors"] == {"compute": "native_outcome_unknown"}
    async with budget.factory() as session:
        operation = (await session.execute(select(DomainQuotaOperation))).scalar_one()
        assert operation.status == "unknown"
        assert operation.sections["compute"]["observed"] == {"instances": 5}


@pytest.mark.asyncio
async def test_readback_unknown_is_durable_blocks_writers_and_never_replays(budget, monkeypatch):
    await policy(budget)
    original_read = service.quota_native.get_section
    written = False

    def write(*_):
        nonlocal written
        written = True
        raise TimeoutError("provider credential")

    def read(*args):
        if written:
            raise RuntimeError("unavailable credential")
        return original_read(*args)

    monkeypatch.setattr(service.quota_native, "update_section", write)
    monkeypatch.setattr(service.quota_native, "get_section", read)
    result = await service.update_project(budget.conn, "a", {"instances": 5, "volumes": 3})
    assert result["status"] == "unknown"
    assert result["errors"]["volume"] == "not_attempted"
    assert "credential" not in str(result)
    with pytest.raises(HTTPException) as blocked:
        await service.update_project(budget.conn, "a", {"instances": 1})
    assert blocked.value.detail == "quota_native_operation_unresolved"
    async with budget.factory() as session:
        operation = (await session.execute(select(DomainQuotaOperation))).scalar_one()
        assert operation.status == "unknown"
        assert operation.sections["volume"]["status"] == "pending"


@pytest.mark.asyncio
async def test_partial_mismatch_does_not_claim_all_service_transaction(budget, monkeypatch):
    await policy(budget)
    monkeypatch.setattr(service.quota_native, "update_section", lambda *_: None)
    result = await service.update_project(budget.conn, "a", {"instances": 5})
    assert result["status"] == "partial"
    assert result["updated"] == []
    assert result["errors"] == {"compute": "native_readback_mismatch"}
    assert budget.limits["a"]["instances"] == 4


@pytest.mark.asyncio
async def test_defaults_are_future_only_revision_fenced_and_before_enable(budget):
    await policy(budget)
    await service.update_policy(budget.conn, DOMAIN, 1, {"instances": 3}, defaults=True)
    assert budget.limits["a"]["instances"] == 4
    assert budget.writes == []
    with pytest.raises(HTTPException) as conflict:
        await service.update_policy(budget.conn, DOMAIN, 1, {}, defaults=True)
    assert conflict.value.status_code == 409
    with pytest.raises(HTTPException):
        await service.apply_project_defaults(budget.conn, DOMAIN, "a", lease=budget.lease)
    result = await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert result["status"] == "updated"
    assert budget.limits["b"]["instances"] == 3
    assert budget.projects["b"].is_enabled is False


@pytest.mark.asyncio
async def test_creation_without_policy_changes_only_derived_backup_capacity(budget):
    original = dict(budget.limits["b"])
    budget.limits["b"]["backup_gigabytes"] = 999
    result = await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert result["updated"] == ["volume"]
    assert budget.writes == [("b", "volume", {"backup_gigabytes": 30})]
    assert budget.limits["b"] == original
    assert budget.projects["b"].is_enabled is False


@pytest.mark.asyncio
async def test_no_storage_cannot_assume_no_budget(budget, monkeypatch):
    monkeypatch.setattr(service, "get_session_factory", lambda: None)
    with pytest.raises(HTTPException) as unavailable:
        await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert unavailable.value.status_code == 503
    assert not budget.writes


@pytest.mark.asyncio
async def test_lost_caller_lease_fails_before_native_defaults(budget):
    await policy(budget, defaults={"instances": 3})
    budget.lease.assert_owned.side_effect = HTTPException(409, "expired")
    with pytest.raises(HTTPException):
        await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert not budget.writes


@pytest.mark.parametrize(
    "payload", [{"instances": True}, {"instances": "4"}, {"instances": None}, {"instances": -2}, {"instances": 1.5}]
)
def test_model_rejects_coercion_and_invalid_limits(payload):
    with pytest.raises(ValidationError):
        ProjectQuotaUpdate.model_validate(payload)


@pytest.mark.parametrize("payload", [{}, {"admin": 5}])
def test_model_rejects_empty_or_unknown_keys(payload):
    with pytest.raises(ValidationError):
        ProjectQuotaUpdate.model_validate(payload)


@pytest.mark.asyncio
async def test_routes_exact_domain_manager_boundary_and_no_store(budget, monkeypatch):
    app = FastAPI()
    app.include_router(api.router, prefix="/api/v1")
    token = {"user_id": "manager", "domain_id": DOMAIN}
    app.dependency_overrides[require_domain_manager] = lambda: token
    app.dependency_overrides[get_os_conn] = lambda: budget.conn
    monkeypatch.setattr(service.keystone, "get_admin_project_connection", lambda: budget.conn)
    budget.conn.close = MagicMock()
    budget.projects["foreign"] = SimpleNamespace(id="foreign", domain_id="domain-b", is_enabled=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        denied = await client.put("/api/v1/iam/projects/foreign/quotas", json={"instances": 0})
        bad = await client.put("/api/v1/iam/projects/a/quotas", json={"instances": True})
    assert denied.status_code == 403
    assert bad.status_code == 422
    assert denied.headers["cache-control"] == "no-store, private"
    assert not budget.writes


@pytest.mark.asyncio
async def test_recovery_requires_explicit_admin_confirmation_and_readback(budget, monkeypatch):
    await policy(budget)
    async with budget.factory() as session:
        session.add(
            DomainQuotaOperation(
                id="interrupted",
                domain_id=DOMAIN,
                project_id="a",
                status="applying",
                requested={"instances": 5},
                sections={"compute": {"status": "writing"}},
            )
        )
        await session.commit()
    app = FastAPI()
    app.include_router(api.router, prefix="/api/v1")
    app.dependency_overrides[get_os_conn] = lambda: budget.conn
    app.dependency_overrides[get_admin_os_conn] = lambda: budget.conn

    async def verified_admin():
        return {"user_id": "system-admin"}

    app.dependency_overrides[require_admin] = verified_admin
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        path = f"/api/v1/admin/domains/{DOMAIN}/quotas/operations/interrupted/reconcile"
        refused = await client.post(path, json={"native_calls_settled": False})
        accepted = await client.post(path, json={"native_calls_settled": True})
    assert refused.status_code == 422
    assert accepted.status_code == 200
    assert not budget.writes
    async with budget.factory() as session:
        operation = await session.get(DomainQuotaOperation, "interrupted")
        assert operation.status == "reconciled"
        assert operation.sections["compute"]["observed"] == {"instances": 4}


@pytest.mark.asyncio
async def test_missing_requested_service_fails_before_any_native_write(budget):
    await policy(budget)
    with pytest.raises(HTTPException) as unavailable:
        await service.update_project(budget.conn, "a", {"instances": 5, "shares": 3})
    assert unavailable.value.status_code == 503
    assert unavailable.value.detail == "quota_native_preflight_unavailable"
    assert not budget.writes
    async with budget.factory() as session:
        assert not list((await session.execute(select(DomainQuotaOperation))).scalars())


@pytest.mark.asyncio
async def test_creation_defaults_over_budget_fail_while_project_stays_disabled(budget):
    await policy(budget, ceiling=6, defaults={"instances": 3})
    with pytest.raises(HTTPException) as conflict:
        await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert conflict.value.status_code == 409
    assert budget.projects["b"].is_enabled is False
    assert not budget.writes


@pytest.mark.asyncio
async def test_creation_cannot_use_decreasing_drift_repair_to_exceed_domain_budget(budget):
    budget.limits["a"]["instances"] = 90
    budget.limits["b"]["instances"] = 20
    await policy(budget, ceiling=100, defaults={"instances": 15})
    with pytest.raises(HTTPException) as conflict:
        await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert conflict.value.status_code == 409
    assert budget.projects["b"].is_enabled is False
    assert budget.limits["b"]["instances"] == 20
    assert not budget.writes


@pytest.mark.asyncio
async def test_external_native_drift_is_visible_and_only_decreasing_repair_allowed(budget):
    await policy(budget, ceiling=5)
    snapshot = await service.snapshot(budget.conn, DOMAIN)
    assert snapshot["drift"] is True
    with pytest.raises(HTTPException):
        await service.update_project(budget.conn, "a", {"instances": 5})
    result = await service.update_project(budget.conn, "a", {"instances": 3})
    assert result["status"] == "updated"
    assert (await service.snapshot(budget.conn, DOMAIN))["drift"] is False


@pytest.mark.parametrize(
    "values", [{"unknown": 4}, {"instances": True}, {"instances": "5"}, {"instances": None}, {"instances": -2}]
)
def test_ceiling_and_defaults_models_reject_invalid_map_entries(values):
    from app.models.domain_quotas import DefaultsUpdate, PolicyUpdate

    with pytest.raises(ValidationError):
        PolicyUpdate.model_validate({"revision": 0, "ceilings": values})
    with pytest.raises(ValidationError):
        DefaultsUpdate.model_validate({"revision": 0, "defaults": values})


@pytest.mark.asyncio
async def test_system_admin_guard_covers_explicit_domain_policy_and_recovery(budget):
    app = FastAPI()
    app.include_router(api.router, prefix="/api/v1")

    async def forbidden():
        raise HTTPException(403, "verified_system_admin_required")

    app.dependency_overrides[require_admin] = forbidden
    app.dependency_overrides[get_os_conn] = lambda: budget.conn
    app.dependency_overrides[get_admin_os_conn] = lambda: budget.conn
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for method, path, body in [
            ("GET", f"/api/v1/admin/domains/{DOMAIN}/quotas", None),
            ("PUT", f"/api/v1/admin/domains/{DOMAIN}/quotas", {"revision": 0, "ceilings": {}}),
            ("POST", f"/api/v1/admin/domains/{DOMAIN}/quotas/operations/op/reconcile", {"native_calls_settled": True}),
        ]:
            response = await client.request(method, path, json=body)
            assert response.status_code == 403
    assert not budget.writes


@pytest.mark.asyncio
async def test_old_unresolved_operation_is_never_hidden_by_history_limit(budget):
    from datetime import datetime

    await policy(budget)
    async with budget.factory() as session:
        session.add(
            DomainQuotaOperation(
                id="old-blocker",
                domain_id=DOMAIN,
                project_id="a",
                status="unknown",
                requested={"instances": 5},
                sections={"compute": {"status": "unknown"}},
                created_at=datetime(2000, 1, 1),
            )
        )
        for index in range(60):
            session.add(
                DomainQuotaOperation(
                    id=f"finished-{index}",
                    domain_id=DOMAIN,
                    project_id="a",
                    status="updated",
                    requested={"instances": 4},
                    sections={"compute": {"status": "verified"}},
                )
            )
        await session.commit()
    snapshot = await service.snapshot(budget.conn, DOMAIN)
    assert len(snapshot["operations"]) == 50
    assert snapshot["operations"][0]["id"] == "old-blocker"
    assert snapshot["allocation_blocked"] is True
    assert snapshot["blocking_operation_id"] == "old-blocker"
    with pytest.raises(HTTPException) as blocked:
        await service.update_project(budget.conn, "a", {"instances": 1})
    assert blocked.value.detail == "quota_native_operation_unresolved"
    assert not budget.writes


@pytest.mark.asyncio
async def test_recovery_of_compensated_deleted_project_never_replays_quota(budget):
    await policy(budget)
    async with budget.factory() as session:
        session.add(
            DomainQuotaOperation(
                id="compensated",
                domain_id=DOMAIN,
                project_id="b",
                status="unknown",
                requested={"instances": 3},
                sections={"compute": {"status": "unknown"}},
            )
        )
        await session.commit()
    del budget.projects["b"]
    snapshot = await service.reconcile_operation(budget.conn, DOMAIN, "compensated")
    assert snapshot["allocation_blocked"] is False
    assert not budget.writes
    async with budget.factory() as session:
        operation = await session.get(DomainQuotaOperation, "compensated")
        assert operation.status == "reconciled"
        assert operation.sections == {"compute": {"status": "project_deleted"}}


@pytest.mark.asyncio
async def test_recovery_never_accepts_foreign_operation_scope(budget):
    async with budget.factory() as session:
        session.add(
            DomainQuotaOperation(
                id="foreign-op",
                domain_id="foreign",
                project_id="a",
                status="unknown",
                requested={"instances": 3},
                sections={"compute": {"status": "unknown"}},
            )
        )
        await session.commit()
    with pytest.raises(HTTPException) as denied:
        await service.reconcile_operation(budget.conn, DOMAIN, "foreign-op")
    assert denied.value.status_code == 404
    assert not budget.writes


@pytest.mark.asyncio
async def test_enable_assertion_checks_current_allocation_without_future_defaults(budget):
    await policy(budget, defaults={"instances": 3})
    result = await service.assert_project_allocation(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert result == {"domain_id": DOMAIN, "project_id": "b", "status": "verified"}
    assert budget.limits["b"]["instances"] == 2
    assert not budget.writes
    assert budget.projects["b"].is_enabled is False
    async with budget.factory() as session:
        assert not list((await session.execute(select(DomainQuotaOperation))).scalars())


@pytest.mark.asyncio
async def test_enable_assertion_refuses_overbudget_unknown_and_unresolved_state(budget):
    await policy(budget, ceiling=5)
    with pytest.raises(HTTPException) as over:
        await service.assert_project_allocation(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert over.value.status_code == 409
    budget.limits["a"]["instances"] = None
    with pytest.raises(HTTPException) as unknown:
        await service.assert_project_allocation(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert unknown.value.status_code == 409
    budget.limits["a"]["instances"] = 0
    async with budget.factory() as session:
        session.add(
            DomainQuotaOperation(
                id="enable-blocker",
                domain_id=DOMAIN,
                project_id="b",
                status="unknown",
                requested={"instances": 3},
                sections={"compute": {"status": "unknown"}},
            )
        )
        await session.commit()
    with pytest.raises(HTTPException) as unresolved:
        await service.assert_project_allocation(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert unresolved.value.detail == "quota_native_operation_unresolved"
    assert not budget.writes


@pytest.mark.asyncio
async def test_personal_quota_update_never_consumes_another_users_budget(budget, monkeypatch):
    for project in budget.projects.values():
        project.domain_id = "personal"
    monkeypatch.setattr(
        budget.conn.identity,
        "get_domain",
        lambda did: SimpleNamespace(id=did, name="personal", afterglow_domain_kind="personal"),
    )
    # A historical shared-domain policy must not cap or mutate personal peers.
    async with budget.factory() as session:
        session.add(
            DomainQuotaPolicy(domain_id="personal", revision=1, ceilings={"instances": 0}, defaults={"instances": 0})
        )
        await session.commit()
    budget.limits["b"]["instances"] = -1
    result = await service.update_project(budget.conn, "a", {"instances": 5})
    assert result["status"] == "updated"
    assert budget.limits["a"]["instances"] == 5
    assert budget.limits["b"]["instances"] == -1
    assert budget.writes == [("a", "compute", {"instances": 5})]
    with pytest.raises(HTTPException) as denied:
        await service.snapshot(budget.conn, "personal")
    assert denied.value.detail == "organization_domain_required"


@pytest.mark.asyncio
async def test_personal_quota_uncertainty_fences_only_the_affected_project(budget, monkeypatch):
    for project in budget.projects.values():
        project.domain_id = "personal"
    monkeypatch.setattr(
        budget.conn.identity,
        "get_domain",
        lambda did: SimpleNamespace(id=did, name="personal", afterglow_domain_kind="personal"),
    )
    async with budget.factory() as session:
        session.add(
            DomainQuotaOperation(
                id="a-uncertain",
                domain_id="personal",
                project_id="a",
                status="unknown",
                requested={"instances": 7},
                sections={"compute": {"status": "unknown"}},
            )
        )
        await session.commit()
    result = await service.update_project(budget.conn, "b", {"instances": 3})
    assert result["status"] == "updated"
    with pytest.raises(HTTPException) as denied:
        await service.update_project(budget.conn, "a", {"instances": 7})
    assert denied.value.detail == "quota_native_operation_unresolved"
    assert budget.writes == [("b", "compute", {"instances": 3})]


@pytest.mark.asyncio
@pytest.mark.parametrize("active", [True, False], ids=["active", "paused"])
async def test_pool_native_quota_correction_and_policy_remain_independent(
    budget, _unmanaged_compute_pool_native, active
):
    document = {
        "schema": 1,
        "revision": 1,
        "enabled": active,
        "limits": {"CUSTOM_PCI_10DE_2204": 1},
        "project_limits": {},
    }
    _unmanaged_compute_pool_native[DOMAIN] = document
    original = deepcopy(document)
    snapshot = await service.update_policy(budget.conn, DOMAIN, 0, {"cores": 8, "ram": 16384})
    assert snapshot["allocations"]["cores"] == {"limit": 4, "status": "ready", "within_budget": True}
    assert snapshot["allocations"]["ram"] == {"limit": 8192, "status": "ready", "within_budget": True}
    assert "compute_pool_enabled" not in snapshot
    snapshot = await service.update_policy(budget.conn, DOMAIN, 1, {"cores": 4, "ram": 8192}, defaults=True)
    assert snapshot["defaults"] == {"cores": 4, "ram": 8192}
    assert budget.writes == []  # Saving defaults never enlarges existing projects.
    result = await service.update_project(budget.conn, "a", {"cores": 4, "ram": 8192})
    assert result["status"] == "updated"
    assert budget.writes == [("a", "compute", {"cores": 4, "ram": 8192})]
    snapshot = await service.snapshot(budget.conn, DOMAIN)
    assert snapshot["ceilings"] == {"cores": 8, "ram": 16384}
    assert snapshot["defaults"] == {"cores": 4, "ram": 8192}
    assert snapshot["allocations"]["cores"]["limit"] == 6
    assert snapshot["allocations"]["ram"]["limit"] == 12288
    assert _unmanaged_compute_pool_native[DOMAIN] == original


@pytest.mark.asyncio
async def test_pool_lookup_failure_cannot_block_native_quota_authority(budget, monkeypatch):
    unavailable = AsyncMock(side_effect=compute_pools.ComputePoolUnavailable("pool unavailable"))
    monkeypatch.setattr(compute_pools, "_operator", unavailable)
    await service.update_policy(budget.conn, DOMAIN, 0, {"cores": 8, "ram": 16384})
    await service.update_policy(budget.conn, DOMAIN, 1, {"cores": 4, "ram": 8192}, defaults=True)
    result = await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert result["status"] == "updated"
    await service.assert_project_allocation(budget.conn, DOMAIN, "b", lease=budget.lease)
    snapshot = await service.snapshot(budget.conn, DOMAIN)
    assert snapshot["allocations"]["cores"]["within_budget"] is True
    assert snapshot["defaults"] == {"cores": 4, "ram": 8192}
    unavailable.assert_not_called()


@pytest.mark.asyncio
async def test_pool_project_creation_applies_native_defaults_before_enable(budget, _unmanaged_compute_pool_native):
    document = {
        "schema": 1,
        "revision": 1,
        "enabled": True,
        "limits": {"CUSTOM_PCI_10DE_2204": 1},
        "project_limits": {},
    }
    _unmanaged_compute_pool_native[DOMAIN] = document
    original = deepcopy(document)
    await service.update_policy(budget.conn, DOMAIN, 0, {"cores": 8, "ram": 16384})
    await service.update_policy(budget.conn, DOMAIN, 1, {"instances": 3, "cores": 4, "ram": 8192}, defaults=True)
    result = await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert result["status"] == "updated"
    assert budget.writes == [("b", "compute", {"instances": 3, "cores": 4, "ram": 8192})]
    assert budget.limits["b"]["cores"] == 4 and budget.limits["b"]["ram"] == 8192
    assert budget.projects["b"].is_enabled is False
    async with budget.factory() as session:
        operation = await session.get(DomainQuotaOperation, result["operation_id"])
        assert operation.status == "updated"
        assert operation.sections["compute"] == {
            "status": "verified",
            "observed": {"instances": 3, "cores": 4, "ram": 8192},
        }
    await service.assert_project_allocation(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert budget.limits["a"]["cores"] == 2  # Future-only; enabled peer is untouched.
    assert _unmanaged_compute_pool_native[DOMAIN] == original


@pytest.mark.asyncio
@pytest.mark.parametrize("resource,ceiling,requested", [("cores", 4, 3), ("ram", 8192, 6144)])
@pytest.mark.parametrize("active", [True, False], ids=["active", "paused"])
async def test_pool_cannot_bypass_finite_native_allocation_budget(
    budget, _unmanaged_compute_pool_native, resource, ceiling, requested, active
):
    _unmanaged_compute_pool_native[DOMAIN] = {
        "schema": 1,
        "revision": 1,
        "enabled": active,
        "limits": {"CUSTOM_PCI_10DE_2204": 1},
        "project_limits": {},
    }
    await service.update_policy(budget.conn, DOMAIN, 0, {resource: ceiling})
    await service.update_policy(budget.conn, DOMAIN, 1, {resource: requested}, defaults=True)
    with pytest.raises(HTTPException) as policy_denied:
        await service.update_policy(budget.conn, DOMAIN, 2, {resource: ceiling - 1})
    assert policy_denied.value.detail == f"quota_budget_exceeded:{resource}"
    with pytest.raises(HTTPException) as denied:
        await service.update_project(budget.conn, "a", {resource: requested})
    assert denied.value.detail == f"quota_budget_exceeded:{resource}"
    with pytest.raises(HTTPException) as defaults_denied:
        await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert defaults_denied.value.detail == f"quota_budget_exceeded:{resource}"
    assert budget.projects["b"].is_enabled is False
    assert budget.writes == []
    budget.limits["a"][resource] = requested  # External drift is still checked before enable.
    with pytest.raises(HTTPException) as enable_denied:
        await service.assert_project_allocation(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert enable_denied.value.detail == f"quota_budget_exceeded:{resource}"
    snapshot = await service.snapshot(budget.conn, DOMAIN)
    assert snapshot["allocations"][resource]["within_budget"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "resource,ceiling,default,lower_ceiling",
    [("cores", 8, 6, 5), ("ram", 16384, 12288, 10000)],
)
async def test_pool_native_defaults_and_ceiling_cannot_contradict_each_other(
    budget, _unmanaged_compute_pool_native, resource, ceiling, default, lower_ceiling
):
    _unmanaged_compute_pool_native[DOMAIN] = {
        "schema": 1,
        "revision": 1,
        "enabled": True,
        "limits": {"CUSTOM_PCI_10DE_2204": 1},
        "project_limits": {},
    }
    await service.update_policy(budget.conn, DOMAIN, 0, {resource: ceiling})
    with pytest.raises(HTTPException) as invalid_default:
        await service.update_policy(budget.conn, DOMAIN, 1, {resource: -1}, defaults=True)
    assert invalid_default.value.detail == f"quota_default_exceeds_ceiling:{resource}"
    await service.update_policy(budget.conn, DOMAIN, 1, {resource: default}, defaults=True)
    with pytest.raises(HTTPException) as invalid_ceiling:
        await service.update_policy(budget.conn, DOMAIN, 2, {resource: lower_ceiling})
    assert invalid_ceiling.value.detail == f"quota_default_exceeds_ceiling:{resource}"
    snapshot = await service.snapshot(budget.conn, DOMAIN)
    assert snapshot["revision"] == 2
    assert snapshot["ceilings"] == {resource: ceiling}
    assert snapshot["defaults"] == {resource: default}
    assert not budget.writes


@pytest.mark.asyncio
async def test_pool_native_cpu_timeout_is_journaled_and_never_replayed(
    budget, _unmanaged_compute_pool_native, monkeypatch
):
    _unmanaged_compute_pool_native[DOMAIN] = {
        "schema": 1,
        "revision": 1,
        "enabled": True,
        "limits": {"CUSTOM_PCI_10DE_2204": 1},
        "project_limits": {},
    }
    await service.update_policy(budget.conn, DOMAIN, 0, {"cores": 8, "ram": 16384})
    original_write = service.quota_native.update_section

    def timeout(*args):
        original_write(*args)
        raise TimeoutError("native outcome uncertain")

    monkeypatch.setattr(service.quota_native, "update_section", timeout)
    result = await service.update_project(budget.conn, "a", {"cores": 4, "ram": 8192})
    assert result["status"] == "unknown"
    assert result["errors"] == {"compute": "native_outcome_unknown"}
    async with budget.factory() as session:
        operation = await session.get(DomainQuotaOperation, result["operation_id"])
        assert operation.requested == {"cores": 4, "ram": 8192}
        assert operation.sections["compute"]["observed"] == {"cores": 4, "ram": 8192}
    with pytest.raises(HTTPException) as denied:
        await service.update_project(budget.conn, "a", {"cores": 2, "ram": 4096})
    assert denied.value.detail == "quota_native_operation_unresolved"
    assert budget.writes == [("a", "compute", {"cores": 4, "ram": 8192})]


@pytest.mark.asyncio
async def test_gpu_only_pool_native_adjustment_changes_eligibility_without_policy_or_acl_changes(
    budget, _unmanaged_compute_pool_native, monkeypatch
):
    gpu = "CUSTOM_PCI_10DE_2204"
    document = {"schema": 1, "revision": 1, "enabled": True, "limits": {gpu: 1}, "project_limits": {}}
    _unmanaged_compute_pool_native[DOMAIN] = document
    snapshot = {
        "domain_id": DOMAIN,
        "project_id": "a",
        "enabled": True,
        "state": "active",
        "limits": {gpu: 1},
        "usage": {"CPU": 0, "MEMORY_MB": 0, gpu: 0},
        "available": {"CPU": -1, "MEMORY_MB": -1, gpu: 1},
        "project_limits": {},
        "project_usage": {"CPU": 0, "MEMORY_MB": 0, gpu: 0},
        "project_available": {"CPU": -1, "MEMORY_MB": -1, gpu: 1},
        "policy_ready": True,
        "control_scope": "afterglow",
        "_aliases": [{"name": "RTX3090", "resource_class": gpu}],
        "_pci_aliases": [{"name": "RTX3090", "resource_class": gpu, "is_gpu": True, "classification_verified": True}],
        "_resource_kinds": {gpu: "gpu"},
    }
    candidate = FlavorInfo(
        id="approved-gpu",
        name="gpu.approved",
        vcpus=4,
        ram=8192,
        disk=0,
        extra_specs={"pci_passthrough:alias": "RTX3090:1"},
    )
    original_document, original_snapshot = deepcopy(document), deepcopy(snapshot)
    original_flavor = candidate.model_dump()
    acl_write = MagicMock(side_effect=AssertionError("quota adjustment must not change GPU access"))
    budget.conn.compute = SimpleNamespace(flavor_add_tenant_access=acl_write, flavor_remove_tenant_access=acl_write)
    monkeypatch.setattr(compute_pools, "project_pool_snapshot", AsyncMock(return_value=snapshot))
    native_read = service.quota_native.get_section

    def measured_quota(conn, pid, **_):
        entries = native_read(conn, pid, "compute")
        entries["cores"].update(in_use=1, reserved=1)
        entries["ram"].update(in_use=2048, reserved=2048)
        return entries

    monkeypatch.setattr(flavor_eligibility.nova, "get_project_quota", measured_quota)
    before = (await flavor_eligibility.evaluate_project_flavors(budget.conn, "a", [candidate]))[0].eligibility
    assert not before.selectable
    assert {blocker.code for blocker in before.blockers} == {"cores_insufficient", "ram_insufficient"}
    await service.update_policy(budget.conn, DOMAIN, 0, {"cores": 8, "ram": 16384})
    app = FastAPI()
    app.include_router(api.router, prefix="/api/v1")
    token = {"user_id": "manager", "domain_id": DOMAIN}
    app.dependency_overrides[require_domain_manager] = lambda: token
    monkeypatch.setattr(service.keystone, "get_admin_project_connection", lambda: budget.conn)
    budget.conn.close = MagicMock()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put("/api/v1/iam/projects/a/quotas", json={"cores": 6, "ram": 12288})
    assert response.status_code == 200 and response.json()["status"] == "updated"
    assert budget.writes == [("a", "compute", {"cores": 6, "ram": 12288})]
    after = (await flavor_eligibility.evaluate_project_flavors(budget.conn, "a", [candidate]))[0].eligibility
    assert after.selectable and after.blockers == []
    assert after.quota_scope == "domain" and after.remaining.gpus == {gpu: 1}
    acl_write.assert_not_called()
    assert candidate.model_dump() == original_flavor
    assert snapshot == original_snapshot
    assert _unmanaged_compute_pool_native[DOMAIN] == original_document


@pytest.mark.asyncio
@pytest.mark.parametrize("limit,expected", [(0, 0), (120, 360), (-1, -1)])
async def test_project_volume_quota_derives_and_verifies_backup_capacity(budget, limit, expected):
    budget.limits["a"].update({"gigabytes": 10, "backup_gigabytes": 999, "backups": 4, "gigabytes_fast": 7})
    result = await service.update_project(budget.conn, "a", {"gigabytes": limit})
    assert result["status"] == "updated"
    assert budget.writes == [("a", "volume", {"gigabytes": limit, "backup_gigabytes": expected})]
    assert budget.limits["a"]["backups"] == 4
    assert budget.limits["a"]["gigabytes_fast"] == 7
    async with budget.factory() as session:
        operation = await session.get(DomainQuotaOperation, result["operation_id"])
        assert operation.sections["volume"] == {
            "status": "verified",
            "observed": {"gigabytes": limit, "backup_gigabytes": expected},
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("limit,expected", [(0, 0), (120, 360), (-1, -1)])
async def test_project_defaults_derive_backup_capacity_before_enable(budget, limit, expected):
    budget.limits["b"].update({"gigabytes": 10, "backup_gigabytes": 999})
    await policy(budget, defaults={"gigabytes": limit})
    result = await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert result["status"] == "updated"
    assert budget.writes == [("b", "volume", {"gigabytes": limit, "backup_gigabytes": expected})]
    assert budget.projects["b"].is_enabled is False


@pytest.mark.asyncio
async def test_backup_capacity_readback_mismatch_cannot_verify_volume_update(budget, monkeypatch):
    budget.limits["a"].update({"gigabytes": 10, "backup_gigabytes": 999})
    original = service.quota_native.update_section

    def write(conn, pid, section, values):
        original(conn, pid, section, values)
        budget.limits[pid]["backup_gigabytes"] = 999

    monkeypatch.setattr(service.quota_native, "update_section", write)
    result = await service.update_project(budget.conn, "a", {"gigabytes": 120})
    assert result["status"] == "partial"
    assert result["errors"] == {"volume": "native_readback_mismatch"}
    assert len(budget.writes) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("limit,expected", [(0, 0), (120, 360), (-1, -1)])
async def test_admin_volume_quota_endpoint_uses_derived_journaled_writer(budget, limit, expected):
    from app.api.identity import admin_identity

    budget.limits["a"].update({"gigabytes": 10, "backup_gigabytes": 999})
    app = FastAPI()
    app.include_router(admin_identity.router, prefix="/admin")
    # Authentication and directory admission are synthetic; quota orchestration
    # and its isolated SQL journal run through the actual endpoint.
    app.dependency_overrides[require_admin] = lambda: {}
    app.dependency_overrides[admin_identity._selected_objects] = lambda: None
    app.dependency_overrides[get_admin_os_conn] = lambda: budget.conn
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put("/admin/quotas/a", json={"gigabytes": limit})
    assert response.status_code == 200
    assert response.json()["status"] == "updated"
    assert budget.writes == [("a", "volume", {"gigabytes": limit, "backup_gigabytes": expected})]


@pytest.mark.parametrize(
    "values",
    [
        {"backup_gigabytes": 123},
        {"gigabytes": 20, "backup_gigabytes": 123},
        {"gigabytes_fast": 7},
        {"gigabytes": 20, "gigabytes_fast": 7},
    ],
)
def test_quota_models_do_not_allow_independent_backup_capacity_or_typed_overrides(values):
    from app.api.identity.admin_identity import QuotaUpdateRequest
    from app.models.domain_quotas import DefaultsUpdate
    from app.models.enrollment_policy import EnrollmentPolicyUpdate

    with pytest.raises(ValidationError):
        QuotaUpdateRequest.model_validate(values)
    with pytest.raises(ValidationError):
        ProjectQuotaUpdate.model_validate(values)
    with pytest.raises(ValidationError):
        DefaultsUpdate.model_validate({"revision": 0, "defaults": values})
    with pytest.raises(ValidationError):
        EnrollmentPolicyUpdate.model_validate(
            {
                "revision": 0,
                "public_signup_enabled": True,
                "public_signup_button_visible": True,
                "approval_mode": "auto",
                "personal_quotas": values,
            }
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("limit,expected", [(0, 0), (120, 360), (-1, -1)])
async def test_custom_project_defaults_without_volume_capacity_derive_fresh_native_backup(budget, limit, expected):
    budget.limits["b"].update({"gigabytes": limit, "backup_gigabytes": 999, "backups": 4, "gigabytes_fast": 7})
    await policy(budget, defaults={"instances": 3})
    result = await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert result["updated"] == ["compute", "volume"]
    assert budget.writes == [
        ("b", "compute", {"instances": 3}),
        ("b", "volume", {"backup_gigabytes": expected}),
    ]
    assert budget.limits["b"]["gigabytes"] == limit
    assert budget.limits["b"]["backups"] == 4
    assert budget.limits["b"]["gigabytes_fast"] == 7
    assert budget.projects["b"].is_enabled is False


@pytest.mark.asyncio
async def test_absent_project_defaults_cannot_ignore_unverified_backup_capacity(budget, monkeypatch):
    budget.limits["b"]["backup_gigabytes"] = 999
    writes = []

    def write(conn, pid, section, values):
        writes.append(dict(values))

    monkeypatch.setattr(service.quota_native, "update_section", write)
    with pytest.raises(HTTPException) as error:
        await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert error.value.status_code == 503
    assert writes == [{"backup_gigabytes": 30}]
    assert budget.projects["b"].is_enabled is False


@pytest.mark.asyncio
async def test_volume_count_defaults_and_backup_repair_report_volume_once(budget):
    budget.limits["b"]["backup_gigabytes"] = 999
    await policy(budget, defaults={"volumes": 5})
    result = await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert result["updated"] == ["volume"]
    assert budget.writes == [
        ("b", "volume", {"volumes": 5}),
        ("b", "volume", {"backup_gigabytes": 30}),
    ]


class _Domains:
    """The raw Keystone collections that the quota directory reads."""

    def __init__(self, domains, projects):
        self.rows = {"/domains": ("domains", domains), "/projects": ("projects", projects)}
        self.fail, self.calls = set(), []

    def get(self, path, params=None):
        self.calls.append(path)
        key, rows = self.rows[path]
        failed = path in self.fail

        def check():
            if failed:
                raise RuntimeError("native-secret-detail")

        return SimpleNamespace(raise_for_status=check, json=lambda: {key: rows, "links": {"next": None}})


@pytest.fixture
def quota_directory(budget, monkeypatch):

    async def uncached(key, ttl, call, **_):
        return call()

    monkeypatch.setattr("app.services.identity_directory.cached_call", uncached)
    policy = {"schema": 1, "revision": 2, "enabled": True, "limits": {"CPU": 64}, "project_limits": {}}
    native = _Domains(
        [
            {"id": DOMAIN, "name": "Alpha", "enabled": True, "afterglow_compute_pool": policy},
            {"id": "domain-b", "name": "Beta", "enabled": False, "afterglow_compute_pool": {"schema": 9}},
            {"id": "accounts-id", "name": "accounts", "enabled": True},
        ],
        [
            {"id": pid, "name": pid, "domain_id": domain}
            for pid, domain in (("a", DOMAIN), ("b", DOMAIN), ("c", "accounts-id"))
        ],
    )
    app = FastAPI()
    app.include_router(api.router, prefix="/api/v1")
    app.dependency_overrides[get_admin_os_conn] = lambda: SimpleNamespace(identity=native)
    app.dependency_overrides[require_admin] = lambda: {"user_id": "root"}

    async def read():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.get("/api/v1/admin/domains/quotas")

    return SimpleNamespace(native=native, read=read, app=app)


@pytest.mark.asyncio
async def test_quota_directory_lists_every_domain_without_reading_project_use(budget, quota_directory, monkeypatch):
    await policy(budget, ceiling=6)
    async with budget.factory() as session:
        session.add(DomainQuotaOperation(id="op", domain_id=DOMAIN, project_id="a", status="unknown", requested={}))
        await session.commit()
    reads = MagicMock(side_effect=AssertionError("no native quota call"))
    monkeypatch.setattr(service.quota_native, "get_section", reads)
    response = await quota_directory.read()
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store, private"
    body = response.json()
    rows = {row["id"]: row for row in body["items"]}
    assert body["complete"] and body["projects_complete"] and body["limits_complete"]
    assert rows[DOMAIN]["ceilings"] == {"instances": 6} and rows[DOMAIN]["projects"] == 2
    assert rows[DOMAIN]["pool"] == {"state": "active", "limits": {"CPU": 64}} and rows[DOMAIN]["unsettled"] is True
    # A broken policy is named, and does not hide the other domains.
    assert rows["domain-b"]["pool"]["state"] == "unavailable" and rows["domain-b"]["projects"] == 0
    assert rows["accounts-id"]["managed"] is False and rows["accounts-id"]["pool"] is None
    assert quota_directory.native.calls.count("/projects") == 1
    assert len(quota_directory.native.calls) <= 3


@pytest.mark.asyncio
async def test_quota_directory_names_what_could_not_be_read(budget, quota_directory, monkeypatch):
    quota_directory.native.fail.add("/projects")
    monkeypatch.setattr(service, "get_session_factory", lambda: None)
    body = (await quota_directory.read()).json()
    assert body["projects_complete"] is False and body["limits_complete"] is False
    assert all(row["projects"] is None and row["unsettled"] is None for row in body["items"])
    assert next(row for row in body["items"] if row["id"] == DOMAIN)["ceilings"] is None
    quota_directory.native.fail.add("/domains")
    failed = await quota_directory.read()
    assert failed.status_code == 503 and "native-secret-detail" not in failed.text
