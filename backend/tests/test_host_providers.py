"""Who provided a compute host: default platform, administrator-only changes, and a history that cannot be lost."""

import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.identity import admin_host_providers as api
from app.models.db import GpuResidentInstance
from app.models.gpu_external_server import GpuExternalServer
from app.models.host_provider import HostProvider, HostProviderChange
from app.services import host_providers as service

BASE = "/api/v1/admin"
HOST = "11111111-2222-3333-4444-555555555555"
TABLES = [model.__table__ for model in (HostProvider, HostProviderChange, GpuResidentInstance, GpuExternalServer)]


@pytest_asyncio.fixture
async def store(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: HostProvider.metadata.create_all(sync, tables=TABLES))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(service, "get_session_factory", lambda: factory)
    yield factory
    await engine.dispose()


@pytest.fixture
def cloud(monkeypatch):
    state = SimpleNamespace(record=AsyncMock(), target=AsyncMock())
    state.host = MagicMock(return_value={"id": HOST, "hypervisor_hostname": "compute-1.example"})
    state.domains = {
        "items": [
            {"id": "dom-a", "name": "Lab A", "enabled": True, "kind": "organization"},
            {"id": "dom-off", "name": "Closed", "enabled": False, "kind": "organization"},
            {"id": "dom-p", "name": "Personal", "enabled": True, "kind": "personal"},
        ],
        "complete": True,
    }
    monkeypatch.setattr(api.nova_hosts, "get_hypervisor", state.host)
    monkeypatch.setattr(api.identity_directory, "read_domains", lambda conn: state.domains)
    monkeypatch.setattr(api.space_policy, "require_domain_target", state.target)
    monkeypatch.setattr(api.activity, "record", state.record)
    return state


async def history(factory):
    async with factory() as db:
        return (await db.scalars(select(HostProviderChange).order_by(HostProviderChange.id))).all()


def put(client, body, host=HOST):
    return client.put(f"{BASE}/hypervisors/{host}/provider", json=body)


async def test_every_host_is_platform_owned_until_an_administrator_says_otherwise(admin_client, store, cloud):
    response = await admin_client.get(f"{BASE}/host-providers")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["hosts"] == [] and body["external_servers"] == [] and body["domains_complete"] is True
    assert {item["id"]: item["selectable"] for item in body["domains"]} == {
        "dom-a": True,
        "dom-off": False,
        "dom-p": False,
    }


async def test_a_change_is_stored_with_its_history_and_the_activity_record(admin_client, store, cloud):
    first = await put(admin_client, {"provider_domain_id": "dom-a", "reason": " agreement 12 "})
    assert first.status_code == 200, first.text
    assert first.json()["changed"] is True and first.json()["provider_domain_id"] == "dom-a"
    cloud.target.assert_awaited_once_with("dom-a")
    assert (await put(admin_client, {"provider_domain_id": "dom-a"})).json()["changed"] is False
    listed = (await admin_client.get(f"{BASE}/host-providers")).json()["hosts"]
    assert [(row["host_id"], row["host_name"], row["provider_domain_id"]) for row in listed] == [
        (HOST, "compute-1.example", "dom-a")
    ]
    assert (await put(admin_client, {"provider_domain_id": None})).json()["provider_domain_id"] is None

    rows = await history(store)
    assert [(row.previous_domain_id, row.provider_domain_id, row.reason) for row in rows] == [
        (None, "dom-a", "agreement 12"),
        ("dom-a", None, None),
    ]
    assert all(row.actor_user_id for row in rows)
    assert cloud.record.await_count == 2
    recorded = cloud.record.await_args_list[0].kwargs
    assert (recorded["action"], recorded["resource_id"]) == ("host_provider.update", HOST)
    assert recorded["extra"]["provider_domain_id"] == "dom-a"


async def test_returning_an_unrecorded_host_to_the_platform_writes_nothing(admin_client, store, cloud):
    response = await put(admin_client, {"provider_domain_id": None})
    assert response.json()["changed"] is False and response.json()["updated_at"] is None
    assert await history(store) == []
    cloud.record.assert_not_awaited()


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"provider_domain_id": ""},
        {"provider_domain_id": "a b"},
        {"provider_domain_id": "x" * 65},
        {"provider_domain_id": "dom-a", "reason": "x\ny"},
        {"provider_domain_id": "dom-a", "quota": 4},
    ],
)
async def test_malformed_requests_are_refused(admin_client, store, cloud, body):
    assert (await put(admin_client, body)).status_code == 422
    assert await history(store) == []


async def test_unknown_hosts_and_unusable_domains_store_nothing(admin_client, store, cloud):
    missing = RuntimeError("404")
    missing.response = SimpleNamespace(status_code=404)
    cloud.host.side_effect = missing
    assert (await put(admin_client, {"provider_domain_id": "dom-a"})).status_code == 404
    cloud.host.side_effect = None
    for status, code in ((404, "domain_not_found"), (403, "space_feature_unavailable")):
        cloud.target.side_effect = HTTPException(status, code)
        assert (await put(admin_client, {"provider_domain_id": "dom-p"})).status_code == status
    assert await history(store) == []


async def test_only_system_administrators_reach_either_route(non_admin_client, store, cloud):
    assert (await non_admin_client.get(f"{BASE}/host-providers")).status_code == 403
    assert (await put(non_admin_client, {"provider_domain_id": "dom-a"})).status_code == 403
    cloud.host.assert_not_called()
    assert await history(store) == []


async def test_a_store_that_cannot_be_read_is_an_error_not_platform(admin_client, cloud, monkeypatch):
    monkeypatch.setattr(service, "get_session_factory", lambda: None)
    for response in (
        await admin_client.get(f"{BASE}/host-providers"),
        await put(admin_client, {"provider_domain_id": None}),
    ):
        assert response.status_code == 503
        assert service.UNAVAILABLE in response.text


async def test_a_failed_history_write_also_undoes_the_change(store, monkeypatch):
    real = service.HostProviderChange
    monkeypatch.setattr(service, "HostProviderChange", lambda **values: real(**{**values, "actor_user_id": None}))
    with pytest.raises(HTTPException):
        await service.assign(HOST, "compute-1", "dom-a", actor_id="admin", reason=None)
    async with store() as db:
        assert (await db.scalars(select(HostProvider))).all() == []


async def test_external_servers_count_for_the_domain_that_registered_them(store):
    async with store() as db, db.begin():
        for index, (domain, gpus, status) in enumerate(
            [("dom-a", 1, "ready"), ("dom-a", 2, "error"), ("dom-a", 8, "removing"), ("dom-b", 4, "ready")]
        ):
            resident_id = f"resident-{index}"
            db.add(
                GpuResidentInstance(
                    resident_id=resident_id,
                    domain_id=domain,
                    project_id="p",
                    created_by="u",
                    name=resident_id,
                    gpu_profile="g",
                    resource_class="EXTERNAL",
                    gpu_count=gpus,
                    profile_fingerprint="f",
                    instance_request={},
                    status=status,
                )
            )
            await db.flush()
            db.add(
                GpuExternalServer(
                    resident_id=resident_id,
                    domain_id=domain,
                    address=f"192.0.2.{index + 1}",
                    ssh_port=22,
                    host_key_fingerprint=f"SHA256:{index}",
                    created_at=service._now(),
                )
            )
    assert (await service.snapshot())["external_servers"] == [
        {"domain_id": "dom-a", "servers": 2, "gpus": 3},
        {"domain_id": "dom-b", "servers": 1, "gpus": 4},
    ]


def test_phase_one_touches_no_quota_scheduler_or_credit():
    source = inspect.getsource(service) + inspect.getsource(api)
    for name in ("gpu_quota", "compute_pools", "credit", "aggregates"):
        assert name not in source
