"""The administrator overview: one bounded answer, unknown is never zero or unlimited."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException

from app.api.deps import get_admin_os_conn, get_token_info, require_admin
from app.api.identity import domain_quotas as api
from app.models.domain_quotas import DomainQuotaOperation, DomainQuotaPolicy
from app.services import cache, domain_quota_summary
from app.services import domain_quotas as service
from tests.test_domain_quotas import DOMAIN
from tests.test_domain_quotas import budget as budget

ROOT = "/api/v1/admin/domain-quotas"


class MemoryCache:
    def __init__(self):
        self.values = {}

    async def get(self, key):
        return self.values.get(key)

    async def set(self, key, value, ttl):
        self.values[key] = value

    async def delete(self, key):
        self.values.pop(key, None)


def domain(did, name, kind="organization"):
    return {"id": did, "name": name, "enabled": True, "kind": kind}


def project(pid, did, *, enabled=True):
    return {"id": pid, "name": pid.upper(), "description": "", "enabled": enabled, "domain_id": did, "created_at": None}


@pytest_asyncio.fixture
async def world(budget, monkeypatch):
    memory = MemoryCache()
    previous = cache._backend
    cache.set_backend(memory)
    state = SimpleNamespace(
        budget=budget,
        memory=memory,
        directory={
            "items": [project("a", DOMAIN), project("b", DOMAIN, enabled=False), project("me", "personal")],
            "complete": True,
            "domains": [
                domain("accounts", "Accounts", "account"),
                domain(DOMAIN, "Research"),
                domain("empty", "Empty"),
                domain("personal", "Personal", "personal"),
            ],
            "domains_complete": True,
        },
    )
    budget.limits["me"] = {"instances": 3, "cores": 4, "ram": 8192, "volumes": 2, "gigabytes": 50}
    monkeypatch.setattr(
        domain_quota_summary.identity_directory,
        "project_directory",
        AsyncMock(side_effect=lambda *_, **__: state.directory),
    )
    state.connection = MagicMock()
    state.connect = MagicMock(return_value=state.connection)
    monkeypatch.setattr(domain_quota_summary.keystone, "get_admin_project_connection", state.connect)
    app = FastAPI()
    app.include_router(api.router, prefix="/api/v1")
    app.dependency_overrides[require_admin] = lambda: {"user_id": "root"}
    app.dependency_overrides[get_admin_os_conn] = lambda: budget.conn
    state.app = app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        state.client = client
        yield state
    cache.set_backend(previous)


async def overview(world, query=""):
    response = await world.client.get(ROOT + query)
    assert response.status_code == 200, response.text
    return response.json(), {row["id"]: row for row in response.json()["items"]}


async def store(world, **ceilings):
    async with world.budget.factory() as session:
        session.add(DomainQuotaPolicy(domain_id=DOMAIN, revision=3, ceilings=ceilings, defaults={}))
        await session.commit()


@pytest.mark.asyncio
async def test_lists_every_domain_with_limit_allocation_and_use(world):
    await store(world, cores=10, ram=-1)
    body, rows = await overview(world)
    assert body["fields"] == ["cores", "ram", "gigabytes", "instances"]
    assert body["complete"] is True and body["limits_available"] is True and body["pending"] == 0
    research = rows[DOMAIN]
    assert research["state"] == "ready" and research["managed"] is True and research["project_count"] == 2
    assert research["limits"] == {"cores": 10, "ram": -1}  # a missing key is "no limit set", not zero
    assert research["allocated"] == {"cores": 4, "ram": 8192, "gigabytes": 20, "instances": 6}  # disabled counts
    assert research["in_use"]["cores"] == 0 and research["unread_projects"] == 0
    assert rows["empty"]["state"] == "ready" and rows["empty"]["allocated"]["cores"] == 0
    for reserved in ("accounts", "personal"):
        assert rows[reserved]["state"] == "unmanaged" and rows[reserved]["managed"] is False
        assert rows[reserved]["allocated"] is None
    world.connection.close.assert_called()


@pytest.mark.asyncio
async def test_unreadable_and_unlimited_projects_stay_distinct(world):
    world.budget.limits["a"]["cores"] = -1
    del world.budget.limits["b"]["ram"]
    _, rows = await overview(world)
    assert rows[DOMAIN]["allocated"]["cores"] == -1
    assert rows[DOMAIN]["allocated"]["ram"] is None and rows[DOMAIN]["in_use"]["ram"] is None
    assert rows[DOMAIN]["unread_projects"] == 1
    assert rows[DOMAIN]["allocated"]["gigabytes"] == 20


@pytest.mark.asyncio
async def test_missing_policy_storage_is_unknown_not_unlimited(world, monkeypatch):
    monkeypatch.setattr(service, "get_session_factory", lambda: None)
    body, rows = await overview(world)
    assert body["limits_available"] is False
    assert rows[DOMAIN]["limits"] is None and rows[DOMAIN]["unsettled"] is None
    assert rows[DOMAIN]["allocated"]["cores"] == 4


@pytest.mark.asyncio
async def test_cut_project_list_never_produces_a_total(world):
    world.directory["complete"] = False
    body, rows = await overview(world)
    assert body["complete"] is False
    assert rows[DOMAIN]["state"] == "unavailable" and rows[DOMAIN]["project_count"] is None
    assert rows[DOMAIN]["allocated"] is None


@pytest.mark.asyncio
async def test_unsettled_operation_marks_only_its_domain(world):
    async with world.budget.factory() as session:
        session.add(
            DomainQuotaOperation(
                id="op", domain_id=DOMAIN, project_id="a", status="unknown", requested={"cores": 1}, sections={}
            )
        )
        await session.commit()
    _, rows = await overview(world)
    assert rows[DOMAIN]["unsettled"] is True and rows["empty"]["unsettled"] is False


@pytest.mark.asyncio
async def test_slow_domain_is_pending_and_the_next_question_joins_the_same_read(world, monkeypatch):
    monkeypatch.setattr(domain_quota_summary, "WAIT_SECONDS", 0.05)
    release, calls = asyncio.Event(), []
    original = domain_quota_summary._totals

    async def slow(projects):
        calls.append(len(projects))
        if projects:
            await release.wait()
        return await original(projects)

    monkeypatch.setattr(domain_quota_summary, "_totals", slow)
    body = await domain_quota_summary.summary(world.budget.conn, wait=0.05)
    rows = {row["id"]: row for row in body["items"]}
    assert body["pending"] == 1 and rows[DOMAIN]["state"] == "pending" and rows[DOMAIN]["allocated"] is None
    assert rows["empty"]["state"] == "ready"
    release.set()
    again, only = await overview(world, f"?domain_id={DOMAIN}")
    assert list(only) == [DOMAIN] and only[DOMAIN]["state"] == "ready" and again["pending"] == 0
    assert sorted(calls) == [0, 2]


@pytest.mark.asyncio
async def test_300_projects_need_one_read_per_service_and_never_more_than_the_bound(world, monkeypatch):
    ids = [f"d{index}" for index in range(30)]
    world.directory.update(
        domains=[domain(did, did) for did in ids],
        items=[project(f"{did}-p{index}", did) for did in ids for index in range(10)],
    )
    active, peak, reads = 0, 0, []

    async def call(fn, *args, **kwargs):
        nonlocal active, peak
        if fn is not service.quota_native.get_section:
            return fn(*args, **kwargs)
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.001)
        active -= 1
        reads.append(args[1:])
        return {key: {"limit": 1, "in_use": 1} for key in ("cores", "ram", "instances", "gigabytes")}

    monkeypatch.setattr(service, "_call", call)
    body, rows = await overview(world)
    if body["pending"]:
        body, rows = await overview(world)
    assert all(row["allocated"]["cores"] == 10 for row in rows.values())
    assert len(reads) == len(set(reads)) == 600
    assert peak <= 8
    await overview(world)
    assert len(reads) == 600  # cached
    await overview(world, "?domain_id=d0&refresh=true")
    assert len(reads) == 620


@pytest.mark.asyncio
async def test_a_project_edit_drops_the_cached_totals_of_its_domain(world, monkeypatch):
    dropped = AsyncMock()
    monkeypatch.setattr(service, "invalidate", dropped)
    await service.update_project(world.budget.conn, "a", {"cores": 3})
    assert service.summary_key(DOMAIN) in [call.args[0] for call in dropped.await_args_list]


@pytest.mark.asyncio
async def test_project_page_serves_the_personal_domain_and_is_bounded(world):
    response = await world.client.get(f"{ROOT}/personal/projects")
    assert response.json()["items"] == [
        {
            "id": "me",
            "name": "ME",
            "enabled": True,
            "quotas": {
                "cores": {"limit": 4, "in_use": 0, "reserved": 0},
                "ram": {"limit": 8192, "in_use": 0, "reserved": 0},
                "gigabytes": {"limit": 50, "in_use": 0, "reserved": 0},
                "instances": {"limit": 3, "in_use": 0, "reserved": 0},
            },
        }
    ]
    second = (await world.client.get(f"{ROOT}/{DOMAIN}/projects?offset=1&limit=1")).json()
    assert second["total"] == 2 and [row["id"] for row in second["items"]] == ["b"]
    del world.budget.limits["me"]["ram"]
    unread = (await world.client.get(f"{ROOT}/personal/projects")).json()
    assert unread["items"][0]["quotas"]["ram"] is None
    assert (await world.client.get(f"{ROOT}/personal/projects?limit=51")).status_code == 422
    assert (await world.client.get(f"{ROOT}/accounts/projects")).status_code == 403
    assert (await world.client.get(f"{ROOT}/other/projects")).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [ROOT, f"{ROOT}/{DOMAIN}/projects"])
async def test_only_a_system_administrator_reads_the_overview(world, path):
    def refuse():
        raise HTTPException(403, "System administrator authority is required")

    # A domain manager is authenticated but is not a system administrator.
    world.app.dependency_overrides[get_token_info] = lambda: {"user_id": "manager", "is_domain_manager": True}
    world.app.dependency_overrides[require_admin] = refuse
    assert (await world.client.get(path)).status_code == 403
    world.connect.assert_not_called()
