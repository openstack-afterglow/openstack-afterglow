"""Switch port VLANs on the admin physical-path API: evidence sources, merge rules, the VLAN
table, operator declarations (stored, audited, admin-only) and "not collected" honesty."""

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.deps import get_admin_os_conn
from app.api.identity.admin_physical_paths import DeclaredPortVlanBody
from app.main import app
from app.models.infrastructure_declared_port_vlan import InfrastructureDeclaredPortVlan
from app.services import physical_path as service
from tests.test_physical_paths import HOST, NOW, fake  # noqa: F401 — shared fabric fixture

SWITCH = "switch:sw-1"
BASE = "/api/v1/admin/physical-paths"


def snmp_row(ifindex, basis="q_bridge", pvid=None, untagged="", tagged="", member="", complete=True):
    return dict(
        ifindex=ifindex, basis=basis, pvid=pvid, untagged=untagged, tagged=tagged, member=member, complete=complete
    )


def snmp_vlans(*rows, state="fresh", error=None, names=None):
    return {
        "state": "available",
        "error": None,
        "devices": {
            SWITCH: {
                "state": state,
                "error": error,
                "captured_at": NOW - 60,
                "membership": "current",
                "warnings": [],
                "names": names or {"10": "servers"},
                "ports": list(rows),
            }
        },
    }


def declared(port, mode="access", access=None, native=None, tagged=None, switch=SWITCH, note=None):
    return {
        "id": f"vlan-{port}",
        "switch_id": switch,
        "switch_port": port,
        "mode": mode,
        "access_vlan": access,
        "native_vlan": native,
        "tagged_vlans": tagged,
        "note": note,
    }


@pytest.fixture
def client(admin_client, fake, monkeypatch):  # noqa: F811
    state = {"vlans": {"state": "unconfigured", "error": None, "devices": {}}, "declared": [], "error": None}

    async def vlan_snapshot():
        return state["vlans"]

    async def declared_port_vlans():
        return [dict(row) for row in state["declared"]], state["error"]

    async def override():
        yield fake

    monkeypatch.setattr(service.infrastructure_fabric, "vlan_snapshot", vlan_snapshot)
    monkeypatch.setattr(service, "declared_port_vlans", declared_port_vlans)
    app.dependency_overrides[get_admin_os_conn] = override
    admin_client.vlan_state = state
    return admin_client


async def detail(client, switch_id=SWITCH):
    service.reset_caches()
    response = await client.get(f"{BASE}/switches/{switch_id}")
    assert response.status_code == 200
    body = response.json()
    return body, {row["name"]: row for row in body["ports"]}


async def test_ports_without_evidence_are_not_collected_and_say_why(client):
    client.vlan_state["declared"] = []
    body, ports = await detail(client)
    # Te1/0/2 carries only the VLAN text of a declared cable; the other ports have nothing at all.
    assert ports["Te1/0/1"]["vlan"] is None and ports["Te1/0/1"]["vlan_evidence"] == []
    assert ports["Te1/0/3"]["vlan"] is None
    cable = ports["Te1/0/2"]["vlan"]
    assert (cable["source"], cable["basis"], cable["mode"], cable["member_vlans"]) == (
        "declared",
        "declared_cable",
        None,
        "100-200",
    )
    assert body["vlan_source"] == "declared_only"
    assert body["vlan_collection"]["snmp"]["state"] == "unconfigured"
    assert body["vlan_collection"]["ports_with_evidence"] == 1 and body["vlan_collection"]["ports_total"] == 3
    assert [row["vlan_id"] for row in body["vlans"]] == list(range(100, 201))
    assert body["vlans"][0]["members"] == [{"tagging": "member", "source": "declared", "ports": ["Te1/0/2"]}]


async def test_snmp_q_bridge_gives_access_trunk_native_and_the_vlan_table(client):
    client.vlan_state["vlans"] = snmp_vlans(
        snmp_row(1, pvid=10, untagged="10"),
        snmp_row(2, pvid=1, untagged="1", tagged="10,100-110"),
        snmp_row(3, pvid=10, untagged="10,20"),
        snmp_row(99, pvid=7, untagged="7"),  # No polled port with this ifIndex: nothing to attach to.
    )
    body, ports = await detail(client)
    access, trunk, hybrid = ports["Te1/0/1"]["vlan"], ports["Te1/0/2"]["vlan"], ports["Te1/0/3"]["vlan"]
    assert (access["mode"], access["access_vlan"], access["source"], access["state"]) == ("access", 10, "snmp", "fresh")
    assert (trunk["mode"], trunk["native_vlan"], trunk["tagged_vlans"], trunk["untagged_vlans"]) == (
        "trunk",
        1,
        "10,100-110",
        "1",
    )
    assert (hybrid["mode"], hybrid["native_vlan"], hybrid["untagged_vlans"]) == ("hybrid", 10, "10,20")
    assert access["captured_at"] == NOW - 60 and access["sources"] == ["snmp"]
    # The declared cable's VLAN note stays visible as its own evidence row, below the measurement.
    assert [row["basis"] for row in ports["Te1/0/2"]["vlan_evidence"]] == ["q_bridge", "declared_cable"]
    assert trunk["sources"] == ["declared", "snmp"] and trunk["conflict"] is False
    table = {row["vlan_id"]: row for row in body["vlans"]}
    assert table[10]["name"] == "servers" and table[10]["members"] == [
        {"tagging": "tagged", "source": "snmp", "ports": ["Te1/0/2"]},
        {"tagging": "untagged", "source": "snmp", "ports": ["Te1/0/1", "Te1/0/3"]},
    ]
    assert table[1]["members"] == [{"tagging": "untagged", "source": "snmp", "ports": ["Te1/0/2"]}]
    assert sorted(table) == [1, 10, 20, *range(100, 111)] and 7 not in table
    assert body["vlan_source"] == "snmp" and body["vlan_collection"]["snmp"]["membership"] == "current"
    assert body["vlan_collection"]["ports_by_source"] == {"snmp": 3, "lldp": 0, "declared": 1}


async def test_pvid_only_evidence_is_a_pvid_never_an_assumed_access_port(client):
    client.vlan_state["vlans"] = snmp_vlans(
        snmp_row(1, pvid=30, complete=False),
        snmp_row(3, basis="lldp_local", pvid=40, member="40,50", complete=False),
    )
    body, ports = await detail(client)
    pvid = ports["Te1/0/1"]["vlan"]
    assert (pvid["mode"], pvid["access_vlan"], pvid["pvid"], pvid["pvid_source"]) == (None, None, 30, "snmp")
    lldp_local = ports["Te1/0/3"]["vlan"]
    assert (lldp_local["mode"], lldp_local["pvid"], lldp_local["member_vlans"], lldp_local["basis"]) == (
        None,
        40,
        "40,50",
        "lldp_local",
    )
    table = {row["vlan_id"]: row["members"] for row in body["vlans"]}
    assert table[30] == [{"tagging": "pvid", "source": "snmp", "ports": ["Te1/0/1"]}]
    assert table[40] == [{"tagging": "member", "source": "snmp", "ports": ["Te1/0/3"]}]


async def test_host_lldp_tlvs_attach_to_the_cabled_switch_port_only(client, monkeypatch):
    snapshot = await service.infrastructure_topology.snapshot()
    observation = snapshot["hosts"][0]["observation"]
    observation["lldp"] = [
        {
            "interface": "eth0",
            "chassis_id": "00:11:22:33:44:55",
            "port_id": "Te1/0/1",
            "pvid": 10,
            "vlans": [{"id": 10, "name": "servers"}, {"id": 20, "name": None}],
        },
        # Another chassis or another port id is not this cable's far end.
        {"interface": "eth0", "chassis_id": "00:11:22:33:44:99", "port_id": "Te1/0/1", "pvid": 99},
        {"interface": "eth0", "chassis_id": "00:11:22:33:44:55", "port_id": "Te1/0/9", "pvid": 98},
        {"interface": "eth1", "chassis_id": "00:11:22:33:44:55", "port_id": "Te1/0/2", "pvid": 97},  # No LLDP cable.
    ]

    async def with_lldp():
        return snapshot

    monkeypatch.setattr(service.infrastructure_topology, "snapshot", with_lldp)
    body, ports = await detail(client)
    lldp = ports["Te1/0/1"]["vlan"]
    assert (lldp["source"], lldp["basis"], lldp["mode"], lldp["pvid"], lldp["member_vlans"]) == (
        "lldp",
        "lldp_host",
        None,
        10,
        "10,20",
    )
    evidence = ports["Te1/0/1"]["vlan_evidence"][0]
    assert (evidence["host_id"], evidence["host_interface"], evidence["truncated"]) == (HOST, "eth0", False)
    assert [row["basis"] for row in ports["Te1/0/2"]["vlan_evidence"]] == ["declared_cable"]
    assert body["vlan_source"] == "lldp" and {row["vlan_id"]: row["name"] for row in body["vlans"]}[10] == "servers"
    # The same label reaches the instance path view's switch port.
    path = (await client.get(f"{BASE}/instances/vm-1")).json()
    core = next(row for row in path["switches"] if row["id"] == SWITCH)
    port = next(row for row in core["ports"] if row["name"] == "Te1/0/1")
    assert port["vlan"]["pvid"] == 10 and "vlan_evidence" not in port


async def test_declarations_fill_gaps_but_never_override_a_fresh_measurement(client):
    client.vlan_state["declared"] = [
        declared("Te1/0/1", access=10),
        declared("Te1/0/2", "trunk", native=1, tagged="100-110", note="uplink"),
        declared("Te1/0/3", access=99),
        declared("Te1/0/40", "trunk", tagged="1-4094"),
    ]
    body, ports = await detail(client)
    assert ports["Te1/0/1"]["vlan"]["source"] == "declared" and ports["Te1/0/1"]["vlan"]["access_vlan"] == 10
    trunk = ports["Te1/0/2"]["vlan"]
    assert (trunk["mode"], trunk["native_vlan"], trunk["tagged_vlans"], trunk["basis"]) == (
        "trunk",
        1,
        "100-110",
        "operator",
    )
    assert ports["Te1/0/2"]["vlan_evidence"][0]["note"] == "uplink"
    # A port known only from its declaration is listed, and a 1-4094 trunk stays one range row.
    assert ports["Te1/0/40"]["state"] == "declared" and ports["Te1/0/40"]["id"] is None
    assert body["vlan_ranges"] == [
        {"range": "1-4094", "tagging": "tagged", "source": "declared", "ports": ["Te1/0/40"]}
    ]
    assert max(row["vlan_id"] for row in body["vlans"]) == 110

    client.vlan_state["vlans"] = snmp_vlans(
        snmp_row(1, pvid=10, untagged="10"),
        snmp_row(2, pvid=1, untagged="1", tagged="100-105"),
        snmp_row(3, basis="lldp_local", pvid=30, complete=False),
    )
    body, ports = await detail(client)
    agree, differs, pvid = ports["Te1/0/1"]["vlan"], ports["Te1/0/2"]["vlan"], ports["Te1/0/3"]["vlan"]
    assert (agree["source"], agree["conflict"], agree["sources"]) == ("snmp", False, ["declared", "snmp"])
    assert (differs["source"], differs["tagged_vlans"], differs["conflict"]) == ("snmp", "100-105", True)
    assert [row["conflict"] for row in ports["Te1/0/2"]["vlan_evidence"] if row["basis"] == "operator"] == [True]
    # Measured PVID 30 against a declared access VLAN 99: the declaration supplies the mode, the
    # measurement keeps the PVID, and the disagreement is flagged instead of hidden.
    assert (pvid["mode"], pvid["access_vlan"], pvid["pvid"], pvid["pvid_source"], pvid["conflict"]) == (
        "access",
        99,
        30,
        "snmp",
        True,
    )

    # A stale measurement no longer outranks the operator's statement and is not a conflict.
    client.vlan_state["vlans"] = snmp_vlans(
        snmp_row(2, pvid=1, untagged="1", tagged="100-105"), state="stale", error="snmp_timeout"
    )
    body, ports = await detail(client)
    stale = ports["Te1/0/2"]["vlan"]
    assert (stale["source"], stale["tagged_vlans"], stale["conflict"]) == ("declared", "100-110", False)
    assert [(row["basis"], row["state"]) for row in ports["Te1/0/2"]["vlan_evidence"]] == [
        ("operator", "declared"),
        ("declared_cable", "declared"),
        ("q_bridge", "stale"),
    ]
    assert body["vlan_collection"]["snmp"]["error"] == "snmp_timeout"


async def test_declared_and_lldp_only_switches_report_no_snmp_target(client):
    client.vlan_state["vlans"] = snmp_vlans()
    client.vlan_state["declared"] = [
        declared("Gi0/7", access=5, switch="declared:mgmt-edge"),
        declared("Gi0/1", access=6, switch="declared:lab"),
    ]
    body, ports = await detail(client, "declared:mgmt-edge")
    assert body["vlan_collection"]["snmp"]["state"] == "not_target" and ports["Gi0/7"]["vlan"]["access_vlan"] == 5
    # A switch known only from a VLAN declaration is still a (declared) switch with that port.
    body, ports = await detail(client, "declared:lab")
    assert body["switch"]["source"] == "declared" and list(ports) == ["Gi0/1"]
    index = (await client.get(f"{BASE}/switches")).json()["switches"]
    assert {row["id"] for row in index} == {"declared:lab", "declared:mgmt-edge", SWITCH}


async def test_store_failures_are_reported_and_malformed_stored_lists_are_no_evidence(client, monkeypatch):
    client.vlan_state["error"] = "declared_vlan_store_unavailable"
    client.vlan_state["vlans"] = snmp_vlans(snmp_row(1, pvid=10, untagged="bogus", complete=False))
    body, ports = await detail(client)
    assert "declared_vlan_store_unavailable" in body["errors"]
    assert ports["Te1/0/1"]["vlan"]["untagged_vlans"] is None and ports["Te1/0/1"]["vlan"]["pvid"] == 10

    async def broken():
        raise RuntimeError("store connection string must never reach the response")

    service.reset_caches()
    monkeypatch.setattr(service.infrastructure_fabric, "vlan_snapshot", broken)
    body, _ = await detail(client)
    assert body["vlan_collection"]["snmp"] == {
        "state": "unavailable",
        "error": "snmp_store_unavailable",
        "captured_at": None,
        "membership": None,
        "warnings": [],
    }
    assert "connection string" not in str(body)


def test_declared_port_vlan_body_validation():
    access = DeclaredPortVlanBody(switch_id=SWITCH, switch_port=" Te1/0/4 ", mode="access", access_vlan=20)
    assert access.switch_port == "Te1/0/4" and access.tagged_vlans is None
    trunk = DeclaredPortVlanBody(
        switch_id="declared:edge", switch_port="Gi0/1", mode="trunk", native_vlan=1, tagged_vlans="1, 300, 100-110"
    )
    assert trunk.tagged_vlans == "100-110,300"  # Canonical, and the untagged native VLAN is not "tagged".
    for bad in (
        {"mode": "access"},
        {"mode": "access", "access_vlan": 20, "tagged_vlans": "30"},
        {"mode": "access", "access_vlan": 20, "native_vlan": 1},
        {"mode": "access", "access_vlan": 4095},
        {"mode": "trunk"},
        {"mode": "trunk", "access_vlan": 20, "tagged_vlans": "30"},
        {"mode": "trunk", "tagged_vlans": "5000"},
        {"mode": "trunk", "tagged_vlans": "20-10"},
        {"mode": "trunk", "tagged_vlans": "abc"},
        {"mode": "trunk", "native_vlan": 30, "tagged_vlans": "30"},
        {"mode": "hybrid", "access_vlan": 20},
    ):
        with pytest.raises(ValidationError):
            DeclaredPortVlanBody(switch_id=SWITCH, switch_port="Te1/0/4", **bad)
    for switch_id in ("sw-1", "host:cmp-1", "switch:"):
        with pytest.raises(ValidationError):
            DeclaredPortVlanBody(switch_id=switch_id, switch_port="Te1/0/4", mode="access", access_vlan=20)
    with pytest.raises(ValidationError):
        DeclaredPortVlanBody(switch_id=SWITCH, switch_port="Te1\x07", mode="access", access_vlan=20)


@pytest.fixture
async def vlan_store(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(InfrastructureDeclaredPortVlan.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(service, "get_session_factory", lambda: factory)
    try:
        yield factory
    finally:
        await engine.dispose()


async def test_declared_port_vlans_are_stored_unique_per_port_and_audited(admin_client, vlan_store, monkeypatch):
    events = []

    async def record(**kwargs):
        events.append(kwargs)

    monkeypatch.setattr("app.services.activity.record", record)
    url = f"{BASE}/declared-port-vlans"
    body = {"switch_id": SWITCH, "switch_port": "Te1/0/4", "mode": "access", "access_vlan": 20, "note": "rack A"}
    created = await admin_client.post(url, json=body)
    assert created.status_code == 201
    row = created.json()
    assert (row["mode"], row["access_vlan"], row["tagged_vlans"], row["note"]) == ("access", 20, None, "rack A")
    assert row["created_by_user_id"] and row["created_at"]
    assert (await admin_client.post(url, json=body)).status_code == 409
    assert (await admin_client.post(url, json={**body, "mode": "trunk"})).status_code == 422
    listed = await admin_client.get(url)
    assert listed.headers["cache-control"] == "no-store"
    assert listed.json()["error"] is None and [item["id"] for item in listed.json()["items"]] == [row["id"]]
    trunk = {
        "switch_id": SWITCH,
        "switch_port": "Te1/0/4",
        "mode": "trunk",
        "native_vlan": 1,
        "tagged_vlans": "30,10-20",
    }
    updated = await admin_client.put(f"{url}/{row['id']}", json=trunk)
    assert updated.status_code == 200
    assert (updated.json()["mode"], updated.json()["access_vlan"], updated.json()["tagged_vlans"]) == (
        "trunk",
        None,
        "10-20,30",
    )
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await admin_client.put(f"{url}/{missing}", json=trunk)).status_code == 404
    assert (await admin_client.delete(f"{url}/{missing}")).status_code == 404
    assert (await admin_client.delete(f"{url}/{row['id']}")).status_code == 204
    assert (await admin_client.get(url)).json()["items"] == []
    assert [event["action"] for event in events] == [
        "infrastructure_port_vlan.declare",
        "infrastructure_port_vlan.update",
        "infrastructure_port_vlan.delete",
    ]
    assert all(
        event["resource_type"] == "infrastructure_port_vlan" and event["resource_id"] == row["id"] for event in events
    )
    assert events[1]["extra"]["before"]["mode"] == "access" and events[1]["extra"]["after"]["mode"] == "trunk"


async def test_missing_vlan_store_is_a_fixed_503_and_an_empty_listed_error(admin_client, monkeypatch):
    monkeypatch.setattr(service, "get_session_factory", lambda: None)
    url = f"{BASE}/declared-port-vlans"
    assert (await admin_client.get(url)).json() == {"items": [], "error": "declared_vlan_store_unavailable"}
    body = {"switch_id": SWITCH, "switch_port": "Te1/0/4", "mode": "access", "access_vlan": 20}
    response = await admin_client.post(url, json=body)
    assert response.status_code == 503 and "declared_vlan_store_unavailable" in response.text


async def test_tenants_cannot_read_or_declare_port_vlans(non_admin_client):
    url = f"{BASE}/declared-port-vlans"
    body = {"switch_id": SWITCH, "switch_port": "Te1/0/4", "mode": "access", "access_vlan": 20}
    assert (await non_admin_client.get(url)).status_code == 403
    assert (await non_admin_client.post(url, json=body)).status_code == 403
    assert (await non_admin_client.put(f"{url}/00000000-0000-0000-0000-000000000000", json=body)).status_code == 403
    assert (await non_admin_client.delete(f"{url}/00000000-0000-0000-0000-000000000000")).status_code == 403
