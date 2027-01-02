"""Instance traffic: what a node may write, what each role may read, and that numbers add up."""

import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from pydantic import ValidationError

from app.api import deps
from app.config import get_settings
from app.main import app
from app.models.network_traffic import NetworkTrafficSettings, TrafficFilters, TrafficNode
from app.services import activity
from app.services import network_traffic as service
from app.services import network_traffic_access as access
from tests import admin_gate

KEY = "node-key-" + "k" * 32
OTHER_KEY = "node-key-" + "o" * 32
MINE, THEIRS = "a" * 32, "b" * 32
SHARED, PRIVATE_NET = "00000000-0000-4000-8000-0000000000aa", "00000000-0000-4000-8000-0000000000bb"
VM_A, VM_B, VM_C = (f"00000000-0000-4000-8000-00000000000{n}" for n in (1, 2, 3))
PORTS = [
    # id, mac, instance, network, project
    ("aaaaaaaa-1111-4000-8000-000000000001", "fa:16:3e:00:00:01", VM_A, SHARED, MINE),
    ("bbbbbbbb-2222-4000-8000-000000000002", "fa:16:3e:00:00:02", VM_B, PRIVATE_NET, MINE),
    ("cccccccc-3333-4000-8000-000000000003", "fa:16:3e:00:00:03", VM_C, SHARED, THEIRS),
]
MEMBER = {"user_id": "u1", "username": "kim", "project_id": MINE, "roles": ["member"], "is_system_admin": False}
READER = {**MEMBER, "roles": ["reader"]}
ADMIN = {"user_id": "root", "username": "ops", "project_id": MINE, "roles": ["admin"], "is_system_admin": True}


def neutron_port(row, owner="compute:nova"):
    return SimpleNamespace(
        id=row[0], mac_address=row[1], device_id=row[2], network_id=row[3], project_id=row[4], device_owner=owner
    )


@pytest.fixture
def cloud():
    conn = MagicMock()

    def ports(project_id=None):
        router = neutron_port(
            ("dddddddd-4444-4000-8000-000000000004", "fa:16:3e:00:00:04", "r", SHARED, MINE), "network:dhcp"
        )
        # Neutron ignoring the filter must not matter: the owner is checked again.
        return [*(neutron_port(row) for row in PORTS), router]

    conn.network.ports.side_effect = ports
    conn.network.networks.return_value = [
        SimpleNamespace(id=SHARED, name="public_provider", is_shared=True),
        SimpleNamespace(id=PRIVATE_NET, name="lab", is_shared=False),
    ]
    conn.compute.servers.return_value = [SimpleNamespace(id=VM_A, name="web"), SimpleNamespace(id=VM_B, name="db")]
    return conn


@pytest.fixture
def api(monkeypatch, cloud):
    settings = NetworkTrafficSettings(
        enabled=True, nodes=[TrafficNode(host_id="compute1", key=KEY), TrafficNode(host_id="compute2", key=OTHER_KEY)]
    )
    monkeypatch.setattr(get_settings(), "network_traffic", settings)
    monkeypatch.setattr(service, "_get_redis", __import__("app.services.cache", fromlist=["x"])._get_redis)
    monkeypatch.setattr(access, "_resident_instances", AsyncMock(return_value=set()))
    service._reports.clear()
    principal = SimpleNamespace(value=dict(MEMBER), settings=settings)
    identity = next(
        call
        for call in _calls(app, "/api/v1/network-traffic/targets")
        if call.__module__ == deps.__name__ and call is not deps.get_os_conn
    )
    gate = next(value for name, value in vars(admin_gate).items() if name.endswith("_admin"))
    app.dependency_overrides[identity] = lambda: principal.value
    app.dependency_overrides[deps.get_os_conn] = lambda: cloud
    app.dependency_overrides[deps.get_admin_os_conn] = lambda: cloud
    app.dependency_overrides[deps.require_admin] = gate
    principal.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    yield principal
    app.dependency_overrides.clear()


def _calls(application, path):
    route = next(route for route in application.routes if getattr(route, "path", "") == path)
    return [dependency.call for dependency in route.dependant.dependencies]


def row(peer="8.8.8.8", port=443, flags=1, numbers=(1000, 5000, 10, 20, 2, 1, 0), family=4, proto=6):
    return [family, proto, port, flags, peer, *numbers]


def record(port=0, rows=None, step=300, start=None):
    start = int(time.time()) // step * step if start is None else start
    tap = PORTS[port]
    return {
        "tap": tap[0][:11],
        "mac": tap[1].replace(":", "")[2:],
        "step": step,
        "start": start,
        "rows": rows or [row()],
    }


def payload(*records, **changes):
    return {
        "schema": 1, "session": "0" * 12, "at": int(time.time()), "state": "on", "taps": 3, "pps": 10, "sample": 1,
        "unreadable": 0, "unstored": 0, "lost_windows": 0, "records": list(records), **changes,
    }  # fmt: skip


async def send(api, body, host="compute1", key=KEY):
    headers = {"Authorization": "Bearer " + key}
    return await api.http.post(f"/api/v1/monitoring/network-traffic/nodes/{host}", json=body, headers=headers)


async def read(api, section="overview", **params):
    response = await api.http.get(f"/api/v1/network-traffic/report/{section}", params={"range": "1h", **params})
    service._reports.clear()
    return response


# --- Writing -----------------------------------------------------------------------------------------------------


async def test_a_node_writes_only_with_its_own_key(api):
    assert (await send(api, payload(record()), key="x" * 40)).status_code == 401
    assert (await send(api, payload(record()), host="compute2")).status_code == 401
    assert (await send(api, payload(record()), host="unknown")).status_code == 401
    assert (await send(api, payload(record()))).json() == {"stored": 1, "collect": True}


async def test_disabled_feature_accepts_and_shows_nothing(api, monkeypatch):
    monkeypatch.setattr(get_settings(), "network_traffic", NetworkTrafficSettings())
    assert (await send(api, payload(record()))).status_code == 404
    assert (await read(api)).json()["detail"] == "network_traffic_disabled"
    assert (await api.http.get("/api/v1/network-traffic/targets")).status_code == 404


async def test_a_resent_window_replaces_and_a_second_node_adds(api):
    await send(api, payload(record()))
    await send(api, payload(record(rows=[row(numbers=(1500, 5000, 15, 20, 2, 1, 0))])))
    assert (await read(api)).json()["totals"]["in_bytes"] == 1500
    # A migration inside the window: the other node counted the rest of it.
    await send(api, payload(record(), session="1" * 12), host="compute2", key=OTHER_KEY)
    assert (await read(api)).json()["totals"]["in_bytes"] == 2500


async def test_old_or_invalid_windows_are_refused(api):
    old = int(time.time()) // 300 * 300 - 7200
    assert (await send(api, payload(record(start=old)))).json()["stored"] == 0
    assert (await send(api, payload(at=int(time.time()) - 900))).status_code == 409
    refused = await send(api, payload(record(rows=[row(peer="not-an-address SECRET")])))
    assert refused.status_code == 422 and "SECRET" not in refused.text
    assert (await send(api, payload(record(start=17)))).status_code == 422
    assert (await send(api, payload(record(), extra="x"))).status_code == 422
    huge = await send(api, {"pad": "x" * (256 * 1024)})
    assert huge.status_code == 413


async def test_sessions_per_window_are_bounded(api):
    start = int(time.time()) // 300 * 300
    stored = 0
    for number in range(service.SESSIONS_PER_WINDOW * 12 + 5):
        stored += (await send(api, payload(record(start=start), session=f"{number:012x}"))).json()["stored"]
    assert stored == service.SESSIONS_PER_WINDOW * 12


async def test_stored_windows_expire(api):
    await send(api, payload(record(), record(step=3600)))
    redis = await service._get_redis()
    ttl = {key.rsplit(":", 2)[1]: await redis.ttl(key) for key in await redis.keys("*nettraffic:*{*")}
    assert 24 * 3600 <= ttl["300"] <= 25 * 3600 and 7 * 86400 <= ttl["3600"] <= 8 * 86400


# --- Reading: who sees what --------------------------------------------------------------------------------------


async def test_a_shared_network_shows_only_the_own_instances(api):
    await send(api, payload(record(0), record(1), record(2, rows=[row(peer="203.0.113.9")])))
    whole = (await read(api, "instances")).json()
    assert {item["instance_id"] for item in whole["instances"]["items"]} == {VM_A, VM_B}
    shared = await read(api, "peers", network_id=SHARED)
    assert [item["address"] for item in shared.json()["items"]] == ["8.8.8.8"]
    assert "203.0.113.9" not in shared.text
    assert shared.json()["ports"] == 1
    # Somebody else's instance and one that does not exist look the same.
    other, missing = await read(api, instance_id=VM_C), await read(api, instance_id=VM_C.replace("3", "9"))
    assert (
        (other.status_code, other.json())
        == (missing.status_code, missing.json())
        == (404, {"detail": "network_traffic_target_not_found"})
    )
    listed = (await api.http.get("/api/v1/network-traffic/targets")).json()
    assert [(one["name"], one["instances"], one["shared"]) for one in listed["networks"]] == [
        ("lab", 1, False),
        ("public_provider", 1, True),
    ]
    assert [one["name"] for one in listed["instances"]] == ["db", "web"]


async def test_reader_is_refused_everywhere(api):
    api.value = dict(READER)
    assert (await api.http.get("/api/v1/network-traffic/targets")).status_code == 403
    for section in ("overview", "peers", "services", "distribution", "instances"):
        assert (await read(api, section)).json()["detail"] == "network_traffic_member_required"


@pytest.mark.parametrize(("manager", "visible"), [(False, {VM_B}), (True, {VM_A, VM_B})])
async def test_a_bookable_server_is_for_project_managers(api, monkeypatch, manager, visible):
    monkeypatch.setattr(access, "_resident_instances", AsyncMock(return_value={VM_A}))
    grant = AsyncMock(return_value={"is_manager": manager, "is_owner": False, "roles": ["member"]})
    monkeypatch.setattr("app.services.project_service.get_project_access", grant)
    await send(api, payload(record(0), record(1)))
    found = (await read(api, "instances")).json()
    assert {item["instance_id"] for item in found["instances"]["items"]} == visible
    listed = (await api.http.get("/api/v1/network-traffic/targets")).json()
    assert listed["withheld_instances"] == (0 if manager else 1)
    assert (await read(api, instance_id=VM_A)).status_code == (200 if manager else 404)


async def test_an_administrator_without_a_role_must_open_a_recorded_view(api, monkeypatch):
    api.value = dict(ADMIN)
    grant = AsyncMock(return_value={"is_manager": False, "is_owner": False, "roles": []})
    monkeypatch.setattr("app.services.project_service.get_project_access", grant)
    assert (await read(api)).json()["detail"] == "network_traffic_admin_view_required"
    grant.return_value["roles"] = ["member"]
    assert (await read(api)).status_code == 200


async def open_view(api, **body):
    return await api.http.post(
        "/api/v1/admin/network-traffic/views", json={"scope": "all", "reason": "장애 조사 요청", **body}
    )


async def read_view(api, view, section="instances", **params):
    service._reports.clear()
    path = f"/api/v1/admin/network-traffic/views/{view}/report/{section}"
    return await api.http.get(path, params={"range": "1h", **params})


async def test_admin_view_is_recorded_in_every_project_first(api, monkeypatch):
    api.value = dict(ADMIN)
    written = AsyncMock()
    monkeypatch.setattr(activity, "record", written)
    await send(api, payload(record(0), record(2)))
    opened = await open_view(api)
    assert opened.status_code == 201 and opened.json()["projects"] == 2
    calls = [call.kwargs for call in written.await_args_list]
    assert [call["project_id"] for call in calls] == [MINE, THEIRS]
    assert all(call["required"] and call["extra"]["reason"] == "장애 조사 요청" for call in calls)
    found = (await read_view(api, opened.json()["view_id"])).json()
    assert {item["instance_id"] for item in found["instances"]["items"]} == {VM_A, VM_C}


async def test_admin_view_needs_reason_audit_and_its_own_user(api, monkeypatch):
    api.value = dict(ADMIN)
    assert (await open_view(api, reason="    a    ")).status_code == 422
    assert (await open_view(api, scope="project")).status_code == 422
    monkeypatch.setattr(activity, "record", AsyncMock(side_effect=activity.ActivityNotRecorded))
    assert (await open_view(api)).json()["detail"] == "network_traffic_audit_unavailable"
    monkeypatch.setattr(activity, "record", AsyncMock())
    view = (await open_view(api, scope="project", target_id=THEIRS)).json()["view_id"]
    await send(api, payload(record(0), record(2)))
    found = (await read_view(api, view)).json()
    assert {item["instance_id"] for item in found["instances"]["items"]} == {VM_C}
    assert (await read_view(api, view, instance_id=VM_A)).status_code == 404
    api.value = {**ADMIN, "user_id": "another"}
    assert (await read_view(api, view)).json()["detail"] == "network_traffic_view_expired"
    api.value = dict(MEMBER)
    assert (await read_view(api, view)).status_code == 403
    assert (await open_view(api)).status_code == 403


async def test_a_project_reads_who_looked_at_it(api, monkeypatch):
    stored = [
        {
            "created_at": "2026-12-30T00:00:00Z",
            "username": "ops",
            "extra": {"scope": "all", "reason": "점검", "route": "x"},
        }
    ]
    listing = AsyncMock(return_value=stored)
    monkeypatch.setattr(activity, "list_for_project", listing)
    api.value = dict(READER)
    items = (await api.http.get("/api/v1/network-traffic/access-log")).json()["items"]
    assert items == [{"at": "2026-12-30T00:00:00Z", "username": "ops", "scope": "all", "reason": "점검"}]
    assert listing.await_args.args == (MINE,)


async def test_admin_pauses_a_node_and_the_node_is_told(api, monkeypatch):
    monkeypatch.setattr("app.api.monitoring.network_traffic.rec", AsyncMock())
    path = "/api/v1/admin/network-traffic/nodes"
    assert (await api.http.get(path)).status_code == 403
    api.value = dict(ADMIN)
    assert (await api.http.put(f"{path}/compute1/paused", json={"paused": True})).status_code == 204
    assert (await send(api, payload())).json()["collect"] is False
    states = {row["host_id"]: row for row in (await api.http.get(path)).json()["items"]}
    assert states["compute1"]["paused"] and states["compute1"]["state"] == "on"
    assert states["compute2"]["state"] == "silent" and states["compute2"]["last_report_at"] is None
    assert (await api.http.put(f"{path}/compute1/paused", json={"paused": False})).status_code == 204
    assert (await send(api, payload())).json()["collect"] is True
    assert (await api.http.put(f"{path}/nowhere/paused", json={"paused": True})).status_code == 404


# --- Reading: the numbers ----------------------------------------------------------------------------------------

MIXED = [
    row(),  # HTTPS served by the instance to a public address
    row(peer="10.0.0.9", port=5432, flags=8, numbers=(300, 100, 3, 1, 1, 0, 1)),  # the instance as a client
    row(peer="2001:4860:4860::8888", port=53, flags=0, numbers=(40, 60, 1, 1, 1, 0, 0), family=6, proto=17),
    row(peer=None, port=443, flags=3, numbers=(500, 700, 5, 7, 4, 3, 0)),  # folded tail
    row(peer=None, port=0, flags=4, numbers=(50, 0, 1, 0, 0, 0, 0), proto=17),  # broadcast
]


async def test_sums_are_exact_with_a_folded_tail(api):
    await send(api, payload(record(rows=MIXED)))
    overview = (await read(api)).json()
    assert overview["totals"] == {
        "in_bytes": 1890, "out_bytes": 5860, "in_packets": 20, "out_packets": 29, "flows": 8, "unanswered": 4,
        "resets": 1, "peers": 3,
    }  # fmt: skip
    point = next(one for one in overview["series"] if one["in_bytes"])
    assert point["ipv4"] == 7650 and point["ipv6"] == 100 and point["internal"] == 450 and point["external"] == 7300
    assert len(overview["series"]) == 12 and overview["step_seconds"] == 300
    peers = (await read(api, "peers")).json()
    assert [item["address"] for item in peers["items"]] == ["8.8.8.8", "10.0.0.9", "2001:4860:4860::8888"]
    assert peers["unlisted"]["in_bytes"] == 550
    services = (await read(api, "services")).json()["items"]
    assert (services[0]["name"], services[0]["side"], services[0]["in_bytes"]) == ("HTTPS", "instance", 1500)
    assert services[1]["name"] == "PostgreSQL" and services[1]["side"] == "peer"


@pytest.mark.parametrize(
    ("filters", "in_bytes", "out_bytes"),
    [
        ({"family": 6}, 40, 60),
        ({"protocol": "udp"}, 90, 60),
        ({"scope": "internal"}, 350, 100),
        ({"port": 443}, 1500, 5700),
        ({"peer": "10.0.0.9"}, 300, 100),
        ({"direction": "in"}, 1890, 0),
        ({"direction": "out", "port": 5432}, 0, 100),
    ],
)
async def test_filters(api, filters, in_bytes, out_bytes):
    await send(api, payload(record(rows=MIXED)))
    totals = (await read(api, **filters)).json()["totals"]
    assert (totals["in_bytes"], totals["out_bytes"]) == (in_bytes, out_bytes)


async def test_country_of_public_peers_only(api, monkeypatch):
    asked = []

    def lookup(address):
        asked.append(address)
        return ("US" if address == "8.8.8.8" else "XX"), "located"

    geo = SimpleNamespace(lookup=lookup, state="offline_mmdb", attribution="DB-IP")
    monkeypatch.setattr(service, "country_lookup", lambda filename: geo)
    await send(api, payload(record(rows=MIXED)))
    countries = (await read(api, "distribution")).json()["countries"]["items"]
    assert [(one["country"], one["in_bytes"]) for one in countries] == [("US", 1000), ("XX", 40)]
    assert "10.0.0.9" not in asked
    assert (await read(api, country="US")).json()["totals"]["in_bytes"] == 1000


async def test_bad_filters_are_refused_and_empty_is_empty(api):
    for params in ({"port": 0}, {"peer": "x"}, {"country": "usa"}, {"range": "90d"}, {"family": 5}):
        assert (await read(api, **params)).status_code == 422
    empty = (await read(api)).json()
    assert empty["series"] == [] and empty["totals"]["in_bytes"] == 0 and empty["first_observed_at"] is None


async def test_a_day_of_many_ports_uses_hourly_windows(api, monkeypatch):
    monkeypatch.setattr(service, "FINE_DAY_PORTS", 1)
    await send(api, payload(record(rows=[row(numbers=(1, 1, 1, 1, 0, 0, 0))]), record(step=3600)))
    day = (await read(api, range="24h")).json()
    assert day["step_seconds"] == 3600 and day["totals"]["in_bytes"] == 1000
    one = (await read(api, range="24h", instance_id=VM_A)).json()
    assert one["step_seconds"] == 900 and one["totals"]["in_bytes"] == 1


async def test_panels_share_one_computation(api, monkeypatch):
    await send(api, payload(record()))
    reads = AsyncMock(side_effect=service._read)
    monkeypatch.setattr(service, "_read", reads)
    port = access._ports({"ports": [list(PORTS[0])]})
    for _ in range(3):
        await service.report(port, "1h", TrafficFilters())
    assert reads.await_count == 1


def test_settings_reject_weak_or_shared_keys():
    with pytest.raises(ValidationError):
        TrafficNode(host_id="compute1", key="short")
    with pytest.raises(ValidationError):
        NetworkTrafficSettings(nodes=[TrafficNode(host_id="a", key=KEY), TrafficNode(host_id="b", key=KEY)])
    assert KEY not in repr(TrafficNode(host_id="a", key=KEY))
    assert json.loads(NetworkTrafficSettings().model_dump_json())["enabled"] is False


@pytest.mark.parametrize("enabled", [False, True])
def test_the_public_flag_that_shows_the_pages_follows_the_setting(enabled):
    from app.services.site_branding import configured_public_site_config

    assert NetworkTrafficSettings().enabled is False
    settings = get_settings().model_copy(update={"network_traffic": NetworkTrafficSettings(enabled=enabled)})
    assert configured_public_site_config(settings)["services"]["network_traffic"] is enabled
