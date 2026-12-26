"""Admin physical path API: evidence ranking, RBAC and bounded upstream call counts."""

import time
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.api.deps import get_admin_os_conn
from app.api.identity.admin_physical_paths import DeclaredLinkBody
from app.main import app
from app.services import physical_path as service

HOST = "compute:cmp-1"
NOW = time.time()


def interface(name, *, physical, master=None, addresses=(), speed=None, mtu=1500, operstate="UP"):
    return {
        "name": name,
        "mac": "52:54:00:00:00:01",
        "operstate": operstate,
        "addresses": list(addresses),
        "physical": physical,
        "master": master,
        "speed_mbps": speed,
        "mtu": mtu,
        "rates": {"rx_bytes": 1000.0, "tx_bytes": 2000.0, "rx_packets": 1.0, "tx_packets": 1.0},
    }


def snapshot():
    return {
        "enabled": True,
        "error": None,
        "hosts": [
            {
                "id": HOST,
                "name": "cmp-1",
                "role": "compute",
                "observation_state": "fresh",
                "observation": {
                    "captured_at": NOW,
                    "interfaces": [
                        interface("eth0", physical=True, master="bond0", speed=10000),
                        interface("eth1", physical=True, master="bond0", speed=10000),
                        interface("bond0", physical=False, master="ovs-system"),
                        interface("eth2", physical=True, addresses=["10.0.0.11/24"], speed=1000),
                        interface("eth3", physical=True, speed=None, operstate="DOWN"),
                        interface("tap123", physical=False, master="qbr123"),
                    ],
                },
            },
            {"id": "compute:cmp-2", "name": "cmp-2", "role": "compute", "observation": None},
        ],
        "fabric": {
            "state": "available",
            "devices": [{"id": "switch:sw-1", "name": "Core One", "chassis_id": "00:11:22:33:44:55", "state": "fresh"}],
            "ports": [
                {
                    "id": "switch:sw-1:if:1",
                    "device_id": "switch:sw-1",
                    "ifindex": 1,
                    "name": "Te1/0/1",
                    "alias": "cmp-1 eth0",
                    "speed_mbps": 10000,
                    "operstate": "up",
                    "state": "fresh",
                    "physical": True,
                    "rx_bytes_per_second": 10.0,
                    "tx_bytes_per_second": 20.0,
                },
                {
                    "id": "switch:sw-1:if:2",
                    "device_id": "switch:sw-1",
                    "ifindex": 2,
                    "name": "Te1/0/2",
                    "alias": None,
                    "speed_mbps": 10000,
                    "operstate": "up",
                    "state": "fresh",
                    "physical": True,
                },
                {
                    "id": "switch:sw-1:if:3",
                    "device_id": "switch:sw-1",
                    "ifindex": 3,
                    "name": "Te1/0/3",
                    "speed_mbps": 0,
                    "operstate": "down",
                    "state": "fresh",
                    "physical": True,
                },
            ],
            "links": [
                {
                    "id": "fabric-link:a",
                    "source": {"kind": "host", "id": HOST, "port": "eth0"},
                    "target": {"kind": "switch", "id": "switch:sw-1", "port": "Te1/0/1"},
                    "captured_at": NOW,
                    "state": "fresh",
                    "evidence": "lldp",
                    "source_port_id": None,
                    "target_port_id": "switch:sw-1:if:1",
                },
                {
                    "id": "fabric-link:b",
                    "source": {"kind": "switch", "id": "switch:sw-1", "port": "Te1/0/48"},
                    "target": {"kind": "switch", "id": "switch:sw-2", "port": "Te1/0/48"},
                    "captured_at": NOW,
                    "state": "fresh",
                    "evidence": "lldp",
                },
            ],
        },
    }


DECLARED = [
    {
        "id": "11111111-1111-1111-1111-111111111111",
        "host_id": HOST,
        "host_interface": "eth1",
        "switch_id": "switch:sw-1",
        "switch_name": None,
        "switch_port": "Te1/0/2",
        "physical_network": "physnet1",
        "vlans": "100-200",
        "note": "patch panel A3",
    },
    {
        "id": "22222222-2222-2222-2222-222222222222",
        "host_id": HOST,
        "host_interface": "eth2",
        "switch_id": None,
        "switch_name": "mgmt-edge",
        "switch_port": "Gi0/7",
        "physical_network": None,
        "vlans": None,
        "note": None,
    },
]

NETWORKS = {
    "net-vlan": {
        "id": "net-vlan",
        "name": "provider",
        "provider:network_type": "vlan",
        "provider:physical_network": "physnet1",
        "provider:segmentation_id": 120,
        "mtu": 1500,
        "router:external": True,
    },
    "net-vx": {
        "id": "net-vx",
        "name": "tenant",
        "provider:network_type": "vxlan",
        "provider:segmentation_id": 77,
        "mtu": 1450,
    },
}


def port(port_id, network_id, device_id="vm-1", host="cmp-1.example", owner="compute:nova"):
    return SimpleNamespace(
        id=port_id,
        name="",
        network_id=network_id,
        device_id=device_id,
        device_owner=owner,
        mac_address="fa:16:3e:00:00:01",
        fixed_ips=[{"ip_address": "192.0.2.10"}],
        status="ACTIVE",
        binding_host_id=host,
        binding_vif_type="ovs",
        binding_vif_details={"bridge_name": "br-int"},
        binding_profile={},
        binding_vnic_type="normal",
    )


class FakeNetwork:
    def __init__(self, ports):
        self.calls = []
        self._ports = ports

    def ports(self, **query):
        self.calls.append(("ports", tuple(sorted(query))))
        rows = self._ports
        for key, value in query.items():
            values = value if isinstance(value, list) else [value]
            attr = {"binding:host_id": "binding_host_id"}.get(key, key)
            rows = [
                row
                for row in rows
                if getattr(row, attr) in values
                or (attr == "binding_host_id" and getattr(row, attr).split(".")[0] in values)
            ]
        return iter(rows)

    def get(self, path, params):
        self.calls.append(("get", path))
        assert path == "/networks"
        return SimpleNamespace(json=lambda: {"networks": [NETWORKS[i] for i in params["id"] if i in NETWORKS]})

    def agents(self, **query):
        self.calls.append(("agents",))
        return [
            SimpleNamespace(
                agent_type="Open vSwitch agent",
                host="cmp-1.example",
                is_alive=True,
                configuration={"bridge_mappings": {"physnet1": "br-ex"}, "tunneling_ip": "10.0.0.11"},
            ),
            SimpleNamespace(agent_type="DHCP agent", host="ctl-1", is_alive=True, configuration={}),
        ]

    def find_router(self, router_id, ignore_missing=True):
        self.calls.append(("find_router",))
        if router_id != "r-1":
            return None
        return SimpleNamespace(
            name="edge", external_gateway_info={"network_id": "net-vlan"}, is_ha=False, is_distributed=False
        )


@pytest.fixture
def fake(monkeypatch):
    service.reset_caches()
    ports = [port("p-vlan-000000", "net-vlan"), port("p-vx-00000000", "net-vx")]
    ports += [port(f"p-r{i}", "net-vx", device_id="r-1", owner="network:router_interface") for i in range(2)]
    ports.append(port("p-gw", "net-vlan", device_id="r-1", owner="network:router_gateway"))
    network = FakeNetwork(ports)

    async def fake_snapshot():
        network.calls.append(("snapshot",))
        return snapshot()

    async def fake_declared():
        return [dict(row) for row in DECLARED], None

    monkeypatch.setattr(service.infrastructure_topology, "snapshot", fake_snapshot)
    monkeypatch.setattr(service, "declared_links", fake_declared)
    yield SimpleNamespace(network=network)
    service.reset_caches()


@pytest.fixture
def client(admin_client, fake):
    async def override():
        yield fake

    app.dependency_overrides[get_admin_os_conn] = override
    return admin_client


async def test_instance_path_ranks_evidence_and_keeps_unknowns(client, fake):
    response = await client.get("/api/v1/admin/physical-paths/instances/vm-1")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    # One port read, one batched network read, one agent read, one stored snapshot.
    assert sorted(call[0] for call in fake.network.calls) == ["agents", "get", "ports", "snapshot"]
    vnics = {vnic["network"]["id"]: vnic for vnic in body["vnics"]}
    vlan, vx = vnics["net-vlan"], vnics["net-vx"]
    assert vlan["host_id"] == HOST and vlan["provider_bridge"] == "br-ex" and vlan["tap"] == "tapp-vlan-0000"
    assert vlan["network"]["segments"] == [
        {"network_type": "vlan", "physical_network": "physnet1", "segmentation_id": 120}
    ]
    # Declaration proves eth1 carries physnet1; eth0 is not guessed in.
    assert vlan["uplinks"] == [{"interface": "eth1", "basis": "declared"}]
    assert vx["uplinks"] == [{"interface": "eth2", "basis": "tunnel_address"}]
    assert vx["provider_bridge"] == "br-tun"
    cables = {cable["host_interface"]: cable for cable in body["cables"]}
    assert cables["eth0"]["evidence"] == "lldp" and cables["eth0"]["switch_port_id"] == "switch:sw-1:if:1"
    assert cables["eth1"]["evidence"] == "operator_declared" and cables["eth1"]["switch_port_id"] == "switch:sw-1:if:2"
    assert cables["eth2"]["switch_id"] == "declared:mgmt-edge" and cables["eth2"]["switch_port_id"] is None
    assert "eth3" not in cables  # Unknown peer: no invented cable.
    host = body["hosts"][0]
    assert [nic["name"] for nic in host["nics"]] == ["eth0", "eth1", "eth2", "eth3"]
    assert [nic["name"] for nic in host["virtual_interfaces"]] == ["bond0"]
    assert host["agent"]["bridge_mappings"] == {"physnet1": "br-ex"}
    switch = next(row for row in body["switches"] if row["id"] == "switch:sw-1")
    assert [p["name"] for p in switch["ports"]] == ["Te1/0/1", "Te1/0/2"]
    assert switch["ports"][0]["speed_mbps"] == 10000


async def test_many_ports_do_not_multiply_upstream_reads(client, fake):
    fake.network._ports = [port(f"p-{i:02d}", "net-vx" if i % 2 else "net-vlan") for i in range(40)]
    body = (await client.get("/api/v1/admin/physical-paths/instances/vm-1")).json()
    assert len(body["vnics"]) == 40
    assert [call[0] for call in fake.network.calls].count("get") == 1
    assert [call[0] for call in fake.network.calls].count("ports") == 1
    await client.get("/api/v1/admin/physical-paths/instances/vm-1")
    # Agents and the topology snapshot are coalesced across detail-page loads.
    assert [call[0] for call in fake.network.calls].count("agents") == 1
    assert [call[0] for call in fake.network.calls].count("snapshot") == 1


async def test_lldp_agreeing_declaration_is_one_verified_cable(client, fake, monkeypatch):
    async def agreeing():
        return [{**DECLARED[0], "host_interface": "eth0", "switch_port": "Te1/0/1"}], None

    monkeypatch.setattr(service, "declared_links", agreeing)
    body = (await client.get("/api/v1/admin/physical-paths/instances/vm-1")).json()
    eth0 = [cable for cable in body["cables"] if cable["host_interface"] == "eth0"]
    assert len(eth0) == 1 and eth0[0]["evidence"] == "lldp"
    assert eth0[0]["declared_link_id"] == DECLARED[0]["id"] and eth0[0]["conflict"] is False


async def test_conflicting_declaration_is_flagged_not_merged(client, fake, monkeypatch):
    async def conflicting():
        return [{**DECLARED[0], "host_interface": "eth0", "switch_port": "Te1/0/9"}], None

    monkeypatch.setattr(service, "declared_links", conflicting)
    body = (await client.get("/api/v1/admin/physical-paths/instances/vm-1")).json()
    eth0 = sorted((c for c in body["cables"] if c["host_interface"] == "eth0"), key=lambda c: c["evidence"])
    assert [c["evidence"] for c in eth0] == ["lldp", "operator_declared"]
    assert all(c["conflict"] for c in eth0)


async def test_unobserved_host_has_no_physical_claims(client, fake):
    fake.network._ports = [port("p-x", "net-vlan", host="cmp-2")]
    body = (await client.get("/api/v1/admin/physical-paths/instances/vm-1")).json()
    vnic = body["vnics"][0]
    assert vnic["host_id"] == "compute:cmp-2" and vnic["uplinks"] == []
    assert body["cables"] == [] and body["switches"] == []


async def test_network_path_summarises_carriage(client, fake):
    response = await client.get("/api/v1/admin/physical-paths/networks/net-vlan")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["subject"]["name"] == "provider" and body["subject"]["network"]["external"] is True
    assert body["carriage"] == [
        {
            "host_id": HOST,
            "binding_host": "cmp-1.example",
            "port_count": 2,
            "uplinks": [{"interface": "eth1", "basis": "declared"}],
        }
    ]
    assert [call[0] for call in fake.network.calls].count("ports") == 1
    missing = await client.get("/api/v1/admin/physical-paths/networks/nope")
    assert missing.status_code == 404


async def test_router_path_includes_gateway_and_interfaces(client, fake):
    body = (await client.get("/api/v1/admin/physical-paths/routers/r-1")).json()
    assert body["subject"]["external_network_id"] == "net-vlan"
    owners = sorted(vnic["device_owner"] for vnic in body["vnics"])
    assert owners == ["network:router_gateway", "network:router_interface", "network:router_interface"]
    assert [call[0] for call in fake.network.calls].count("get") == 1
    assert (await client.get("/api/v1/admin/physical-paths/routers/missing")).status_code == 404


async def test_switch_detail_ports_neighbours_and_attachments(client, fake):
    body = (await client.get("/api/v1/admin/physical-paths/switches/switch:sw-1")).json()
    ports = {row["name"]: row for row in body["ports"]}
    assert list(ports) == ["Te1/0/1", "Te1/0/2", "Te1/0/3"]
    assert ports["Te1/0/1"]["cables"][0]["evidence"] == "lldp"
    assert ports["Te1/0/2"]["cables"][0]["evidence"] == "operator_declared"
    assert ports["Te1/0/3"]["cables"] == [] and ports["Te1/0/3"]["operstate"] == "down"
    assert body["uplinks"][0]["peer_switch_id"] == "switch:sw-2"
    assert body["vlan_source"] == "declared_only"
    attached = body["attachments"][HOST]
    assert {row["device_id"] for row in attached} == {"vm-1", "r-1"}
    # One bound-port read for every attached host.
    assert [call for call in fake.network.calls if call[0] == "ports"] == [("ports", ("binding:host_id",))]

    declared = (await client.get("/api/v1/admin/physical-paths/switches/declared:mgmt-edge")).json()
    assert declared["switch"]["source"] == "declared"
    assert [row["name"] for row in declared["ports"]] == ["Gi0/7"]
    index = (await client.get("/api/v1/admin/physical-paths/switches")).json()["switches"]
    assert {row["id"]: row["source"] for row in index} == {"declared:mgmt-edge": "declared", "switch:sw-1": "snmp"}
    assert (await client.get("/api/v1/admin/physical-paths/switches/switch:none")).status_code == 404


async def test_cable_overview_lists_only_evidenced_cables(client, fake, monkeypatch):
    response = await client.get("/api/v1/admin/physical-paths/cables")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    # The map overlay never reads Neutron ports: one agent read and the stored snapshot only.
    assert sorted(call[0] for call in fake.network.calls) == ["agents", "snapshot"]
    cables = {cable["host_interface"]: cable for cable in body["cables"]}
    assert [cable["id"] for cable in body["cables"]] == sorted(cable["id"] for cable in body["cables"])
    assert set(cables) == {"eth0", "eth1", "eth2"}  # eth3 has no evidence: no invented cable.
    assert cables["eth0"]["evidence"] == "lldp" and cables["eth0"]["conflict"] is False
    assert cables["eth1"]["evidence"] == "operator_declared" and cables["eth1"]["vlans"] == "100-200"
    assert cables["eth1"]["switch_port_id"] == "switch:sw-1:if:2"
    assert cables["eth2"]["switch_id"] == "declared:mgmt-edge" and cables["eth2"]["switch_port_id"] is None
    assert {row["id"]: row["source"] for row in body["switches"]} == {
        "declared:mgmt-edge": "declared",
        "switch:sw-1": "snmp",
    }
    assert body["observer_enabled"] is True and body["errors"] == []

    async def conflicting():
        return [{**DECLARED[0], "host_interface": "eth0", "switch_port": "Te1/0/9"}], "declared_store_unavailable"

    service.reset_caches()
    monkeypatch.setattr(service, "declared_links", conflicting)
    body = (await client.get("/api/v1/admin/physical-paths/cables")).json()
    assert sorted((c["evidence"], c["conflict"]) for c in body["cables"]) == [
        ("lldp", True),
        ("operator_declared", True),
    ]
    assert body["errors"] == ["declared_store_unavailable"]


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/admin/physical-paths/instances/vm-1",
        "/api/v1/admin/physical-paths/networks/net-vlan",
        "/api/v1/admin/physical-paths/routers/r-1",
        "/api/v1/admin/physical-paths/switches",
        "/api/v1/admin/physical-paths/cables",
        "/api/v1/admin/physical-paths/switches/switch:sw-1",
        "/api/v1/admin/physical-paths/declared-links",
    ],
)
async def test_tenants_never_see_physical_infrastructure(non_admin_client, fake, path):
    response = await non_admin_client.get(path)
    assert response.status_code == 403
    assert fake.network.calls == []


async def test_tenant_cannot_declare_cables(non_admin_client):
    body = {"host_id": HOST, "host_interface": "eth1", "switch_id": "switch:sw-1", "switch_port": "Te1/0/2"}
    assert (await non_admin_client.post("/api/v1/admin/physical-paths/declared-links", json=body)).status_code == 403


def test_declared_link_body_validation():
    ok = DeclaredLinkBody(
        host_id=HOST, host_interface="eth1", switch_name="edge", switch_port="Gi0/1", vlans="100, 200-210"
    )
    assert ok.vlans == "100,200-210"
    for bad in (
        {"switch_port": "Gi0/1"},
        {"switch_id": "switch:sw-1", "switch_name": "edge", "switch_port": "Gi0/1"},
        {"switch_name": "edge", "switch_port": "Gi0/1", "vlans": "5000"},
        {"switch_name": "edge", "switch_port": "Gi0/1", "vlans": "abc"},
        {"switch_name": "ed\x07ge", "switch_port": "Gi0/1"},
    ):
        with pytest.raises(ValidationError):
            DeclaredLinkBody(host_id=HOST, host_interface="eth1", **bad)


async def test_declared_link_mutations_are_audited(client, monkeypatch):
    events = []

    async def record(**kwargs):
        events.append(kwargs)

    row = {"id": "33333333-3333-3333-3333-333333333333", "host_id": HOST, "host_interface": "eth3"}

    async def create(body, actor):
        assert actor
        return row

    async def update(link_id, body, actor):
        return row, {**row, "switch_port": "Gi0/2"}

    async def delete(link_id):
        return row

    monkeypatch.setattr(service, "create_declared_link", create)
    monkeypatch.setattr(service, "update_declared_link", update)
    monkeypatch.setattr(service, "delete_declared_link", delete)
    monkeypatch.setattr("app.services.activity.record", record)
    body = {"host_id": HOST, "host_interface": "eth3", "switch_name": "edge", "switch_port": "Gi0/2"}
    base = "/api/v1/admin/physical-paths/declared-links"
    assert (await client.post(base, json=body)).status_code == 201
    assert (await client.put(f"{base}/{row['id']}", json=body)).status_code == 200
    assert (await client.delete(f"{base}/{row['id']}")).status_code == 204
    assert [event["action"] for event in events] == [
        "infrastructure_link.declare",
        "infrastructure_link.update",
        "infrastructure_link.delete",
    ]
    assert all(event["resource_type"] == "infrastructure_link" for event in events)
    assert events[1]["extra"]["before"] == row


def test_ovn_bridge_mapping_strings_parse():
    assert service._parse_mappings("physnet1:br-ex, physnet2:br-vlan") == {"physnet1": "br-ex", "physnet2": "br-vlan"}
    assert service._parse_mappings(None) == {}


def test_ovs_provider_bridge_mac_names_the_carrying_nic():
    """Real OVS shape (dms-controller1): both NICs report master=ovs-system; the bridge MAC decides."""

    def nic(name, mac, *, physical=True):
        row = interface(name, physical=physical, master="ovs-system" if physical else None, speed=1000)
        row["mac"] = mac
        return row

    host = {
        "id": HOST,
        "name": "cmp-1",
        "role": "compute",
        "observation": {
            "interfaces": [
                nic("eno1", "ac:1f:6b:14:4d:1e"),
                nic("eno2", "AC:1F:6B:14:4D:1F"),
                nic("br-tenant", "ac:1f:6b:14:4d:1e", physical=False),
                nic("br-provider", "ac:1f:6b:14:4d:1f", physical=False),
            ]
        },
    }
    agents = {"cmp-1": {"agent_type": "Open vSwitch agent", "bridge_mappings": {"physnet1": "br-provider"}}}
    fabric = service.Fabric({"hosts": [host], "fabric": {}}, [], agents, [])
    vlan = [{"network_type": "vlan", "physical_network": "physnet1", "segmentation_id": 101}]
    assert fabric.uplinks(host, vlan) == [{"interface": "eno2", "basis": "bridge_mac"}]
    # Without a MAC match both OVS members stay weak candidates, never a single guessed cable.
    agents["cmp-1"]["bridge_mappings"] = {"physnet1": "br-missing"}
    assert {row["basis"] for row in fabric.uplinks(host, vlan)} == {"ovs_member"}
