"""Two quota levels: the administrator limits a domain, its manager distributes.

Real orchestration, routes and SQL journal; only the OpenStack transport, the
lease and the identity directory are fakes (see ``budget``).
"""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from sqlalchemy import select

from app.api.deps import get_admin_os_conn, require_admin, require_domain_manager
from app.api.identity import admin_identity
from app.api.identity import domain_quotas as api
from app.models.domain_quotas import DomainQuotaOperation, DomainQuotaPolicy
from app.services import domain_quotas as service
from tests.test_domain_quotas import DOMAIN
from tests.test_domain_quotas import budget as budget

ADMIN = {"user_id": "root", "username": "root", "project_id": "ops", "domain_id": "default"}
MANAGER = {"user_id": "manager", "username": "manager", "project_id": "a", "domain_id": DOMAIN}


class Refused(Exception):
    def __init__(self, status):
        super().__init__("provider detail")
        self.http_status = status


async def limit(budget, **ceilings):
    defaults = ceilings.pop("defaults", {})
    async with budget.factory() as session:
        session.add(DomainQuotaPolicy(domain_id=DOMAIN, revision=1, ceilings=ceilings, defaults=defaults))
        await session.commit()


async def operations(budget):
    async with budget.factory() as session:
        return list((await session.execute(select(DomainQuotaOperation))).scalars())


async def age(budget, operation_id, seconds):
    async with budget.factory() as session:
        row = await session.get(DomainQuotaOperation, operation_id)
        row.updated_at = row.updated_at - timedelta(seconds=seconds)
        await session.commit()


@pytest_asyncio.fixture
async def http(budget, monkeypatch):
    app = FastAPI()
    app.include_router(api.router, prefix="/api/v1")
    app.include_router(admin_identity.router, prefix="/api/v1/admin")
    app.dependency_overrides[require_admin] = lambda: ADMIN
    app.dependency_overrides[require_domain_manager] = lambda: MANAGER
    app.dependency_overrides[admin_identity._selected_objects] = lambda: None
    app.dependency_overrides[get_admin_os_conn] = lambda: budget.conn
    monkeypatch.setattr(service.keystone, "get_admin_project_connection", lambda: budget.conn)
    budget.conn.close = MagicMock()
    record = AsyncMock()
    monkeypatch.setattr(api.activity, "record", record)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        client.record = record
        yield client


# --- growth, reductions and unlimited values -------------------------------------------------


@pytest.mark.asyncio
async def test_domain_without_limit_behaves_as_before(budget):
    result = await service.update_project(budget.conn, "a", {"instances": -1, "volumes": 500})
    assert result["status"] == "updated"
    snapshot = await service.snapshot(budget.conn, DOMAIN)
    assert snapshot["over_allocated"] == {} and snapshot["drift"] is False
    assert snapshot["ceilings"] == {}


@pytest.mark.asyncio
async def test_over_allocated_domain_blocks_growth_and_allows_every_reduction(budget):
    await limit(budget, instances=3)
    with pytest.raises(HTTPException) as grow:
        await service.update_project(budget.conn, "a", {"instances": 5})
    assert grow.value.detail == "quota_budget_exceeded:instances"
    # Unchanged value of the exceeded resource next to an unrelated change.
    assert (await service.update_project(budget.conn, "a", {"instances": 4, "cores": 1}))["status"] == "updated"
    assert (await service.update_project(budget.conn, "a", {"instances": 3}))["status"] == "updated"
    snapshot = await service.snapshot(budget.conn, DOMAIN)
    assert snapshot["over_allocated"] == {"instances": 2}


@pytest.mark.asyncio
@pytest.mark.parametrize("sibling", [-1, None], ids=["unlimited", "unreadable"])
async def test_unprovable_sibling_blocks_growth_but_not_reduction(budget, sibling):
    await limit(budget, instances=10)
    budget.limits["b"]["instances"] = sibling
    if sibling is None:
        del budget.limits["b"]["instances"]
    with pytest.raises(HTTPException) as grow:
        await service.update_project(budget.conn, "a", {"instances": 5})
    assert grow.value.detail == "quota_budget_unverifiable:instances"
    assert (await service.update_project(budget.conn, "a", {"instances": 1}))["status"] == "updated"


@pytest.mark.asyncio
async def test_unlimited_project_value_is_refused_under_a_finite_limit_and_can_be_repaired(budget):
    await limit(budget, instances=10)
    with pytest.raises(HTTPException) as refused:
        await service.update_project(budget.conn, "a", {"instances": -1})
    assert refused.value.detail == "quota_unlimited_not_allowed:instances"
    budget.limits["a"]["instances"] = -1
    assert (await service.snapshot(budget.conn, DOMAIN))["over_allocated"] == {"instances": None}
    assert (await service.update_project(budget.conn, "a", {"instances": 8}))["status"] == "updated"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "native,detail", [(-1, "quota_unlimited_not_allowed:instances"), (7, "quota_budget_exceeded:instances")]
)
async def test_new_project_cannot_bring_a_native_default_past_the_limit(budget, native, detail):
    """Without a manager default the native default counts; it is never rewritten silently."""
    await limit(budget, instances=10)
    budget.limits["b"]["instances"] = native
    with pytest.raises(HTTPException) as refused:
        await service.apply_project_defaults(budget.conn, DOMAIN, "b", lease=budget.lease)
    assert refused.value.detail == detail
    assert not budget.writes


# --- domain limit ----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_limit_below_allocation_needs_confirmation_and_never_touches_native(budget, http):
    path = f"/api/v1/admin/domains/{DOMAIN}/quotas"
    before = {pid: dict(values) for pid, values in budget.limits.items()}
    # An older client has no confirmation field and keeps the old conflict.
    old = await http.put(path, json={"revision": 0, "ceilings": {"instances": 5}})
    assert (old.status_code, old.json()["detail"]) == (409, "quota_budget_exceeded:instances")
    new = await http.put(path, json={"revision": 0, "ceilings": {"instances": 5}, "confirm_over_allocation": True})
    assert new.status_code == 200
    assert new.json()["over_allocated"] == {"instances": 1}
    assert budget.writes == [] and budget.limits == before
    # A later unrelated limit does not ask again about the known excess.
    other = await http.put(path, json={"revision": 1, "ceilings": {"instances": 5, "volumes": 9}})
    assert other.status_code == 200
    audit = [call.kwargs for call in http.record.await_args_list]
    assert [row["action"] for row in audit] == ["domain.quota_limit"] * 2
    assert audit[0]["extra"]["confirmed_over_allocation"] is True and audit[0]["user_id"] == "root"


@pytest.mark.asyncio
async def test_unlimited_or_unreadable_projects_under_a_new_limit(budget):
    budget.limits["b"]["instances"] = -1
    with pytest.raises(HTTPException) as unlimited:
        await service.update_policy(budget.conn, DOMAIN, 0, {"instances": 50})
    assert unlimited.value.detail == "quota_budget_unlimited:instances"
    done = await service.update_policy(budget.conn, DOMAIN, 0, {"instances": 50}, confirm_over_allocation=True)
    assert done["over_allocated"] == {"instances": None}
    with pytest.raises(HTTPException) as unknown:
        await service.update_policy(
            budget.conn, DOMAIN, 1, {"instances": 50, "shares": 5}, confirm_over_allocation=True
        )
    assert unknown.value.detail == "quota_budget_unverifiable:shares"


@pytest.mark.asyncio
async def test_client_that_predates_backups_cannot_delete_its_limit(budget, http):
    for values in budget.limits.values():
        values["backups"] = 5
    path = f"/api/v1/admin/domains/{DOMAIN}/quotas"
    assert (await http.put(path, json={"revision": 0, "ceilings": {"backups": 20}})).status_code == 200
    kept = await http.put(path, json={"revision": 1, "ceilings": {"instances": 9}})
    assert kept.json()["ceilings"] == {"backups": 20, "instances": 9}
    cleared = await http.put(path, json={"revision": 2, "ceilings": {"instances": 9}, "cleared": ["backups"]})
    assert cleared.json()["ceilings"] == {"instances": 9}


# --- backups and per-volume size --------------------------------------------------------------


@pytest.mark.asyncio
async def test_manager_edits_backup_count_inside_the_domain_limit_with_usage(budget, http):
    for values in budget.limits.values():
        values["backups"] = 10
    await limit(budget, backups=30, gigabytes=100)
    assert (await http.put("/api/v1/iam/projects/a/quotas", json={"backups": 21})).status_code == 409
    done = await http.put("/api/v1/iam/projects/a/quotas", json={"backups": 20})
    assert done.json()["status"] == "updated" and done.json()["previous"] == {"backups": 10}
    assert budget.writes == [("a", "volume", {"backups": 20})]
    snapshot = (await http.get("/api/v1/iam/quotas")).json()
    assert snapshot["allocations"]["backups"]["limit"] == 30
    assert snapshot["usage"]["backups"] == {"in_use": 0, "reserved": 0, "status": "ready"}
    assert snapshot["project_allocations"]["a"]["backups"]["limit"] == 20
    assert snapshot["derived"]["backup_gigabytes"] == {
        "ceiling": 300,
        "limit": 60,
        "status": "ready",
        "in_use": 0,
        "reserved": 0,
    }


@pytest.mark.asyncio
async def test_per_volume_size_is_a_project_field_and_never_a_domain_budget(budget, http):
    budget.limits["a"]["per_volume_gigabytes"] = -1
    assert (await http.put("/api/v1/admin/quotas/a", json={"per_volume_gigabytes": 2048})).status_code == 200
    assert budget.writes == [("a", "volume", {"per_volume_gigabytes": 2048})]
    denied = await http.put(
        f"/api/v1/admin/domains/{DOMAIN}/quotas", json={"revision": 0, "ceilings": {"per_volume_gigabytes": 1}}
    )
    assert denied.status_code == 422


# --- permissions and audit ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_manager_reaches_only_the_own_domain_and_cannot_raise_its_limit(budget, http, monkeypatch):
    await limit(budget, instances=6)
    budget.projects["foreign"] = SimpleNamespace(id="foreign", domain_id="domain-b", is_enabled=True)
    assert (await http.put("/api/v1/iam/projects/foreign/quotas", json={"instances": 0})).status_code == 403
    assert (await http.get("/api/v1/iam/projects/foreign/quotas")).status_code == 403
    del budget.projects["foreign"]
    raised = await http.put("/api/v1/iam/quotas/defaults", json={"revision": 1, "defaults": {}, "ceilings": {}})
    assert raised.status_code == 422
    # The session domain changed between admission and the lock.
    monkeypatch.setattr(
        service.domain_iam, "context", AsyncMock(side_effect=[{"domain_id": DOMAIN}, {"domain_id": "domain-b"}])
    )
    assert (await http.put("/api/v1/iam/projects/a/quotas", json={"instances": 1})).status_code == 403
    assert budget.writes == []


@pytest.mark.asyncio
async def test_retry_of_another_domains_operation_is_not_found(budget, http):
    async with budget.factory() as session:
        session.add(
            DomainQuotaOperation(
                id="other", domain_id="domain-b", project_id="x", status="partial", requested={}, sections={}
            )
        )
        await session.commit()
    assert (await http.post("/api/v1/iam/quotas/operations/other/retry")).status_code == 404


@pytest.mark.asyncio
async def test_administrator_exception_is_bounded_and_recorded(budget, http):
    await limit(budget, instances=7)
    assert (await http.put("/api/v1/admin/quotas/a", json={"instances": 6})).status_code == 409
    assert (await http.put("/api/v1/admin/quotas/a", json={"instances": 5})).status_code == 200
    (call,) = http.record.await_args_list
    assert call.kwargs["action"] == "project.quota_exception"
    assert call.kwargs["resource_id"] == "a" and call.kwargs["user_id"] == "root"
    assert call.kwargs["extra"]["administrator_exception"] is True
    assert call.kwargs["extra"]["previous_limits"] == {"instances": 4}
    assert call.kwargs["extra"]["requested_limits"] == {"instances": 5}


# --- partial failure and repetition ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_refused_service_is_reported_does_not_fence_and_is_repeatable(budget, http, monkeypatch):
    await limit(budget, instances=20, volumes=20)
    write = service.quota_native.update_section

    def refuse_compute(conn, pid, section, values):
        if section == "compute":
            raise Refused(400)
        write(conn, pid, section, values)

    monkeypatch.setattr(service.quota_native, "update_section", refuse_compute)
    first = (await http.put("/api/v1/iam/projects/a/quotas", json={"instances": 5, "volumes": 3})).json()
    assert first["status"] == "partial"
    assert first["updated"] == ["volume"] and first["errors"] == {"compute": "native_request_refused"}
    assert http.record.await_args.kwargs["status"] == "failed"
    snapshot = (await http.get("/api/v1/iam/quotas")).json()
    assert snapshot["allocation_blocked"] is False
    (row,) = snapshot["operations"]
    assert row["retryable"] is True and row["retry_after_seconds"] == 0
    assert row["sections"]["compute"]["status"] == "failed" and row["sections"]["volume"]["status"] == "verified"

    monkeypatch.setattr(service.quota_native, "update_section", write)
    second = await http.post(f"/api/v1/iam/quotas/operations/{first['operation_id']}/retry")
    assert second.json()["status"] == "updated" and second.json()["updated"] == ["compute"]
    # Only the refused service was written again.
    assert budget.writes == [("a", "volume", {"volumes": 3}), ("a", "compute", {"instances": 5})]
    assert {row.status for row in await operations(budget)} == {"superseded", "updated"}
    again = await http.post(f"/api/v1/iam/quotas/operations/{first['operation_id']}/retry")
    assert again.json()["detail"] == "quota_operation_not_retryable"


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [TimeoutError("lost"), Refused(504)], ids=["transport", "gateway"])
async def test_unknown_outcome_fences_until_the_settle_interval_then_repeats_all_open_services(
    budget, http, monkeypatch, error
):
    await limit(budget, instances=20, volumes=20)
    write = service.quota_native.update_section
    monkeypatch.setattr(service.quota_native, "update_section", MagicMock(side_effect=error))
    first = (await http.put("/api/v1/iam/projects/a/quotas", json={"instances": 5, "volumes": 3})).json()
    assert first["status"] == "unknown"
    assert first["errors"] == {"compute": "native_outcome_unknown", "volume": "not_attempted"}
    monkeypatch.setattr(service.quota_native, "update_section", write)
    path = f"/api/v1/iam/quotas/operations/{first['operation_id']}/retry"
    assert (await http.post(path)).json()["detail"] == "quota_operation_retry_too_early"
    assert (await http.get("/api/v1/iam/quotas")).json()["operations"][0]["retry_after_seconds"] > 0
    assert (await http.put("/api/v1/iam/projects/b/quotas", json={"instances": 1})).status_code == 409
    await age(budget, first["operation_id"], service.RETRY_SETTLE_SECONDS + 1)
    done = await http.post(path)
    assert done.json()["status"] == "updated" and done.json()["updated"] == ["compute", "volume"]
    assert (await http.put("/api/v1/iam/projects/b/quotas", json={"instances": 1})).status_code == 200


@pytest.mark.asyncio
async def test_repeat_rechecks_the_budget_and_never_undoes_a_later_edit(budget, monkeypatch):
    await limit(budget, instances=20)
    write = service.quota_native.update_section
    monkeypatch.setattr(service.quota_native, "update_section", MagicMock(side_effect=Refused(403)))
    first = await service.update_project(budget.conn, "a", {"instances": 15})
    monkeypatch.setattr(service.quota_native, "update_section", write)
    await service.update_project(budget.conn, "b", {"instances": 10})
    with pytest.raises(HTTPException) as over:
        await service.retry_operation(budget.conn, DOMAIN, first["operation_id"])
    assert over.value.detail == "quota_budget_exceeded:instances"
    assert next(row for row in await operations(budget) if row.id == first["operation_id"]).status == "partial"
    await service.update_project(budget.conn, "a", {"instances": 6})
    with pytest.raises(HTTPException) as stale:
        await service.retry_operation(budget.conn, DOMAIN, first["operation_id"])
    assert stale.value.detail == "quota_operation_not_latest"


@pytest.mark.asyncio
async def test_interrupted_final_commit_can_be_proved_again(budget):
    async with budget.factory() as session:
        session.add(
            DomainQuotaOperation(
                id="crashed",
                domain_id=DOMAIN,
                project_id="a",
                status="applying",
                requested={"instances": 5},
                sections={"compute": {"status": "verified"}},
                updated_at=datetime.now(UTC) - timedelta(hours=1),
            )
        )
        await session.commit()
    result = await service.retry_operation(budget.conn, DOMAIN, "crashed")
    assert result["status"] == "updated" and budget.limits["a"]["instances"] == 5


# --- concurrency -----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_growth_limit_change_and_creation_never_exceed_the_limit(budget):
    await limit(budget, instances=10, defaults={"instances": 4})
    results = await asyncio.gather(
        service.update_project(budget.conn, "a", {"instances": 7}),
        service.update_project(budget.conn, "b", {"instances": 6}),
        service.update_policy(budget.conn, DOMAIN, 1, {"instances": 8}),
        return_exceptions=True,
    )
    assert all(isinstance(result, (dict, HTTPException)) for result in results)
    snapshot = await service.snapshot(budget.conn, DOMAIN)
    assert snapshot["allocations"]["instances"]["limit"] <= snapshot["ceilings"]["instances"]
    assert any(isinstance(result, HTTPException) for result in results)
