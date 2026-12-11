"""Host and GPU snapshots are renewed behind the poll that finds them stale, on their own connection."""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.api import deps
from app.api.identity import admin, admin_gpu
from app.services import cache as cache_mod
from app.services import keystone

ENDPOINTS = {
    "gpu-hosts": ("/api/v1/admin/gpu-hosts", admin_gpu, "_collect_gpu_hosts", "afterglow:admin:gpu_hosts"),
    "hypervisors": ("/api/v1/admin/hypervisors", admin, "_collect_hypervisors", "afterglow:admin:hypervisors"),
}


class Collector:
    """Stands in for the Nova/Placement collection; every call records the connection it was given."""

    def __init__(self):
        self.connections = []
        self.generation = 1
        self.gate = threading.Event()
        self.gate.set()

    def __call__(self, conn):
        self.connections.append(conn)
        assert self.gate.wait(timeout=5), "the collection was never released"
        return [{"generation": self.generation}]


@pytest.fixture(params=sorted(ENDPOINTS))
def endpoint(request, monkeypatch, mock_conn):
    path, module, collector_name, key = ENDPOINTS[request.param]
    collector = Collector()
    monkeypatch.setattr(module, collector_name, collector)
    background_connections = []

    async def background_runner(collect):
        # The request's own connection is closed once it has answered: renewal gets another one.
        conn = MagicMock(name="background-connection")
        background_connections.append(conn)
        try:
            return await asyncio.to_thread(collect, conn)
        finally:
            conn.close()

    monkeypatch.setattr(module, "run_with_admin_connection", background_runner)
    return SimpleNamespace(
        url=path + "?cache=true",
        refresh_url=path + "?refresh=true",
        key=key,
        collector=collector,
        background=background_connections,
        request_conn=mock_conn,
    )


async def expire_freshness(key):
    await cache_mod.get_backend().delete(f"{key}:fresh")


async def renewed(endpoint, generation):
    for _ in range(100):
        if cache_mod.get_backend() is not None and not cache_mod._inflight:
            body = await cache_mod.get_backend().get(endpoint.key)
            if body and f'"generation":{generation}' in body:
                return
        await asyncio.sleep(0.02)
    raise AssertionError("the snapshot was not renewed")


async def test_a_stale_snapshot_is_answered_while_a_background_connection_renews_it(admin_client, endpoint):
    first = await admin_client.get(endpoint.url)
    assert first.json() == [{"generation": 1}]
    assert endpoint.collector.connections == [endpoint.request_conn]

    await expire_freshness(endpoint.key)
    endpoint.collector.generation = 2
    endpoint.collector.gate.clear()
    stale = await asyncio.wait_for(admin_client.get(endpoint.url), timeout=2)
    assert stale.status_code == 200
    assert stale.json() == [{"generation": 1}]

    endpoint.collector.gate.set()
    await renewed(endpoint, 2)
    assert len(endpoint.background) == 1
    assert endpoint.collector.connections[-1] is endpoint.background[0]
    assert endpoint.collector.connections[-1] is not endpoint.request_conn
    endpoint.background[0].close.assert_called_once_with()
    assert (await admin_client.get(endpoint.url)).json() == [{"generation": 2}]
    assert len(endpoint.collector.connections) == 2


async def test_polls_that_find_the_snapshot_stale_do_not_wait_for_the_collection(admin_client, endpoint):
    await admin_client.get(endpoint.url)
    for round_number in (2, 3, 4):
        await expire_freshness(endpoint.key)
        endpoint.collector.generation = round_number
        endpoint.collector.gate.clear()
        answered = await asyncio.wait_for(admin_client.get(endpoint.url), timeout=2)
        assert answered.status_code == 200
        endpoint.collector.gate.set()
        await renewed(endpoint, round_number)


async def test_a_host_change_never_serves_the_snapshot_that_preceded_it(admin_client, endpoint):
    await admin_client.get(endpoint.url)
    await expire_freshness(endpoint.key)
    await admin._invalidate_host_caches()
    await cache_mod.invalidate(endpoint.key)
    endpoint.collector.generation = 2

    after = await admin_client.get(endpoint.url)
    assert after.json() == [{"generation": 2}]
    assert endpoint.collector.connections[-1] is endpoint.request_conn


async def test_an_explicit_refresh_still_collects_before_answering(admin_client, endpoint):
    await admin_client.get(endpoint.url)
    endpoint.collector.generation = 2
    refreshed = await admin_client.get(endpoint.refresh_url)
    assert refreshed.json() == [{"generation": 2}]
    assert endpoint.collector.connections[-1] is endpoint.request_conn
    assert endpoint.background == []


async def test_a_failing_renewal_leaves_the_last_snapshot_and_the_request_succeeds(admin_client, endpoint, monkeypatch):
    await admin_client.get(endpoint.url)
    await expire_freshness(endpoint.key)

    def unavailable(_conn):
        raise RuntimeError("placement unavailable")

    monkeypatch.setattr(ENDPOINTS_MODULES[endpoint.key], ENDPOINT_COLLECTORS[endpoint.key], unavailable)
    answered = await admin_client.get(endpoint.url)
    assert answered.status_code == 200
    assert answered.json() == [{"generation": 1}]


ENDPOINTS_MODULES = {key: module for _, module, _, key in ENDPOINTS.values()}
ENDPOINT_COLLECTORS = {key: collector for _, _, collector, key in ENDPOINTS.values()}


# --- the connection a renewal runs on -----------------------------------------------------------


def native_connection(**overrides):
    access = SimpleNamespace(
        project_id="admin-project",
        auth_token="service-token",
        project_scoped=True,
        system_scoped=False,
        is_admin_project=True,
        role_names=["admin"],
        _data={"token": {"is_admin_project": True}},
    )
    for name, value in overrides.items():
        setattr(access, name, value)
    conn = MagicMock(name="admin-connection")
    conn.session.auth.get_access.return_value = access
    return conn


async def test_a_renewal_runs_on_a_verified_admin_project_connection_and_closes_it(monkeypatch):
    conn = native_connection()
    factory = MagicMock(return_value=conn)
    monkeypatch.setattr(keystone, "get_admin_project_connection", factory)
    seen = []

    result = await deps.run_with_admin_connection(lambda c: seen.append(c) or "snapshot")

    assert result == "snapshot"
    assert seen == [conn]
    factory.assert_called_once_with(shared_token=True)
    conn.close.assert_called_once_with()
    # No caller identity is attached: renewals may only use provider APIs.
    assert not [name for name in vars(conn) if name.startswith("_afterglow_")]


@pytest.mark.parametrize(
    "scope",
    [
        {"is_admin_project": False},
        {"project_scoped": False},
        {"system_scoped": True},
        {"role_names": ["member"]},
        {"auth_token": " "},
    ],
    ids=["not-admin-project", "unscoped", "system-scoped", "not-admin-role", "blank-token"],
)
async def test_a_renewal_refuses_a_connection_outside_the_admin_project(monkeypatch, scope):
    conn = native_connection(**scope)
    monkeypatch.setattr(keystone, "get_admin_project_connection", MagicMock(return_value=conn))
    collect = MagicMock()

    with pytest.raises(HTTPException) as refused:
        await deps.run_with_admin_connection(collect)

    assert refused.value.status_code == 503
    collect.assert_not_called()
    conn.close.assert_called_once_with()


async def test_a_renewal_reports_an_unavailable_provider_as_503(monkeypatch):
    monkeypatch.setattr(keystone, "get_admin_project_connection", MagicMock(side_effect=OSError("no route")))
    with pytest.raises(HTTPException) as refused:
        await deps.run_with_admin_connection(MagicMock())
    assert (refused.value.status_code, refused.value.detail) == (
        503,
        "Administrator provider connection is unavailable",
    )


async def test_a_collection_failure_still_closes_the_renewal_connection(monkeypatch):
    conn = native_connection()
    monkeypatch.setattr(keystone, "get_admin_project_connection", MagicMock(return_value=conn))

    def failing(_conn):
        raise RuntimeError("nova unavailable")

    with pytest.raises(RuntimeError):
        await deps.run_with_admin_connection(failing)
    conn.close.assert_called_once_with()
