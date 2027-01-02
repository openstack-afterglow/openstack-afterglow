"""관리자 엔드포인트 필터 파라미터 단위 테스트 (volumes, instances, topology)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# all-volumes 필터
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


def _make_volume(vid="v1", name="test-vol", status="available", project_id="proj-1"):
    v = MagicMock()
    v.id = vid
    v.name = name
    v.status = status
    v.size = 10
    v.project_id = project_id
    v.created_at = "2026-01-01T00:00:00Z"
    v.volume_type = ""
    v.attachments = []
    return v


def _iter_sdk_volumes(statuses):
    """SDK volume list calls return an iterator, not a paginated response dict."""
    for index, status in enumerate(statuses, start=1):
        volume = MagicMock()
        volume.id = f"vol-{index}"
        volume.status = status
        volume.size = 10
        volume.project_id = "project"
        volume.attachments = []
        yield volume


@pytest.mark.asyncio
async def test_volume_status_summary_counts_all_project_sdk_iterator(admin_client, mock_conn):
    """status-summary counts the full all-project SDK iterator and normalizes status casing."""
    statuses = ["AVAILABLE"] * 25 + ["available", "Error", "IN-USE", None]
    mock_conn.block_storage.volumes.return_value = _iter_sdk_volumes(statuses)
    mock_conn.session.get.side_effect = AssertionError("status summary must not call paginated /volumes/detail")

    resp = await admin_client.get("/api/v1/admin/volumes/status-summary")

    assert resp.status_code == 200
    assert resp.json()["total"] == 29
    assert resp.json()["total_gb"] == 290
    assert resp.json()["statuses"] == [
        {"status": "available", "count": 26},
        {"status": "error", "count": 1},
        {"status": "in-use", "count": 1},
        {"status": "unknown", "count": 1},
    ]
    mock_conn.block_storage.volumes.assert_called_once_with(details=True, all_projects=True)
    mock_conn.session.get.assert_not_called()


@pytest.mark.asyncio
async def test_all_volumes_status_filter(admin_client, mock_conn):
    """Filter complete inventory before applying the marker page."""
    vol = _make_volume(status="available")
    mock_conn.block_storage.volumes.return_value = [vol]

    resp = await admin_client.get("/api/v1/admin/all-volumes?limit=10&status=available")
    assert resp.status_code == 200

    assert [v["id"] for v in resp.json()["items"]] == ["v1"]
    mock_conn.block_storage.volumes.assert_called_once_with(details=True, all_projects=True)


@pytest.mark.asyncio
async def test_all_volumes_project_id_filter(admin_client, mock_conn):
    """An independent native project condition does not rescope the caller."""
    vol = _make_volume(project_id="proj-abc")
    mock_conn.block_storage.volumes.return_value = [vol]

    resp = await admin_client.get("/api/v1/admin/all-volumes?limit=10&project_id=proj-abc")
    assert resp.status_code == 200

    assert [v["project_id"] for v in resp.json()["items"]] == ["proj-abc"]
    mock_conn.block_storage.volumes.assert_called_once_with(details=True, all_projects=True)


@pytest.mark.asyncio
async def test_all_volumes_name_filter(admin_client, mock_conn):
    """Text matches names or IDs across the complete native inventory."""
    vol = _make_volume(name="my-vol")
    mock_conn.block_storage.volumes.return_value = [vol]

    resp = await admin_client.get("/api/v1/admin/all-volumes?limit=10&name=my-vol")
    assert resp.status_code == 200

    assert [v["name"] for v in resp.json()["items"]] == ["my-vol"]
    assert "name~" not in mock_conn.block_storage.volumes.call_args.kwargs


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# all-instances 필터
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


def _make_servers_response(name="test-vm", status="ACTIVE", vid="inst-1"):
    return {
        "servers": [
            {
                "id": vid,
                "name": name,
                "status": status,
                "tenant_id": "proj-1",
                "user_id": "user-1",
                "flavor": {"original_name": "cpu.2c_4g"},
                "OS-EXT-SRV-ATTR:host": "compute1",
                "created": "2026-01-01T00:00:00Z",
            }
        ]
    }


def _make_session_response(data: dict) -> MagicMock:
    mock_resp = MagicMock()
    mock_resp.json.return_value = data
    return mock_resp


@pytest.mark.asyncio
async def test_all_instances_status_filter(admin_client, mock_conn):
    """status 파라미터가 Nova API params로 전달된다."""
    mock_conn.compute.get_endpoint.return_value = "http://nova"
    mock_conn.session.get.return_value = _make_session_response(_make_servers_response(status="ACTIVE"))

    resp = await admin_client.get("/api/v1/admin/all-instances?limit=10&status=ACTIVE")
    assert resp.status_code == 200

    call_kwargs = mock_conn.session.get.call_args[1]
    assert call_kwargs["params"].get("status") == "ACTIVE"


@pytest.mark.asyncio
async def test_all_instances_projects_native_task_state_for_active_rows(admin_client, mock_conn):
    data = _make_servers_response()
    data["servers"].append({**data["servers"][0], "id": "inst-2"})
    data["servers"][0]["OS-EXT-STS:task_state"] = "migrating"
    mock_conn.compute.get_endpoint.return_value = "http://nova"
    mock_conn.session.get.return_value = _make_session_response(data)

    response = await admin_client.get("/api/v1/admin/all-instances?status=ACTIVE")

    assert response.status_code == 200
    assert {row["id"]: (row["status"], row["task_state"]) for row in response.json()["items"]} == {
        "inst-1": ("ACTIVE", "migrating"),
        "inst-2": ("ACTIVE", None),
    }


@pytest.mark.asyncio
async def test_all_instances_projects_valid_applied_expiry(admin_client, mock_conn):
    from datetime import UTC, datetime

    from app.services.instance_usage import adoption_metadata

    response = _make_servers_response()
    server = response["servers"][0]
    server["metadata"] = adoption_metadata(now=datetime(2026, 12, 1, tzinfo=UTC))
    response["servers"].append(
        {**server, "id": "inst-bad", "metadata": {"afterglow_usage_expires_at": "2026-12-08T00:00:00Z"}}
    )
    mock_conn.compute.get_endpoint.return_value = "http://nova"
    mock_conn.session.get.return_value = _make_session_response(response)
    result = await admin_client.get("/api/v1/admin/all-instances")
    assert result.status_code == 200
    assert {row["id"]: row["usage_expires_at"] for row in result.json()["items"]} == {
        "inst-1": "2027-01-01T00:00:00+00:00",
        "inst-bad": None,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("extra_specs", "display_name"),
    [({}, "mem.4c_32g"), (None, None), ({"pci_passthrough:alias": "graphics:1"}, None)],
)
async def test_all_instances_cpu_label_requires_native_snapshot(admin_client, mock_conn, extra_specs, display_name):
    response = _make_servers_response()
    response["servers"][0]["flavor"] = {
        "original_name": "cpu.ag.4c.32g.1616bb0430ce",
        "vcpus": 4,
        "ram": 32768,
        "disk": 0,
        "extra_specs": extra_specs,
    }
    mock_conn.compute.get_endpoint.return_value = "http://nova"
    mock_conn.session.get.return_value = _make_session_response(response)
    result = await admin_client.get("/api/v1/admin/all-instances")
    assert result.status_code == 200
    item = result.json()["items"][0]
    assert item["flavor"] == "cpu.ag.4c.32g.1616bb0430ce"
    assert item["flavor_display_name"] == display_name


@pytest.mark.asyncio
async def test_all_instances_name_filter_uses_literal_full_inventory(admin_client, mock_conn):
    """Literal name/ID filtering is not delegated to Nova's name-only regex."""
    mock_conn.compute.get_endpoint.return_value = "http://nova"
    mock_conn.session.get.return_value = _make_session_response(_make_servers_response(name="test-vm"))

    resp = await admin_client.get("/api/v1/admin/all-instances?limit=10&name=test-vm")
    assert resp.status_code == 200

    assert [v["name"] for v in resp.json()["items"]] == ["test-vm"]
    assert "name" not in mock_conn.session.get.call_args.kwargs["params"]


@pytest.mark.asyncio
async def test_all_instances_name_filter_escapes_metachar(admin_client, mock_conn):
    """Regex metacharacters remain literal search characters."""
    mock_conn.compute.get_endpoint.return_value = "http://nova"
    mock_conn.session.get.return_value = _make_session_response(_make_servers_response(name="test.vm["))

    resp = await admin_client.get("/api/v1/admin/all-instances?limit=10&name=test.vm%5B")
    assert resp.status_code == 200

    assert [v["name"] for v in resp.json()["items"]] == ["test.vm["]
    assert "name" not in mock_conn.session.get.call_args.kwargs["params"]


@pytest.fixture
def instance_ip_inventory(mock_conn):
    rows = [_make_servers_response(vid=identifier)["servers"][0] for identifier in ("both", "similar", "unassigned")]
    rows[0]["addresses"] = {
        "private": [{"addr": "10.0.0.1", "OS-EXT-IPS:type": "fixed"}],
        "other": [
            {"addr": "2001:db8:1::1", "OS-EXT-IPS:type": "fixed"},
            {"addr": "203.0.113.5", "OS-EXT-IPS:type": "floating"},
            {"addr": "2001:db8:2::5", "OS-EXT-IPS:type": "floating"},
        ],
    }
    rows[1]["addresses"] = {"private": [{"addr": "10.0.0.10", "OS-EXT-IPS:type": "fixed"}]}
    rows[2]["addresses"] = {}
    mock_conn.compute.get_endpoint.return_value = "http://nova"
    mock_conn.session.get.return_value = _make_session_response({"servers": rows})
    return rows


@pytest.mark.asyncio
async def test_all_instances_projects_nova_addresses_without_extra_calls(
    admin_client, mock_conn, instance_ip_inventory
):
    response = await admin_client.get("/api/v1/admin/all-instances")
    assert response.status_code == 200
    rows = {row["id"]: row for row in response.json()["items"]}
    assert rows["both"]["fixed_ips"] == ["10.0.0.1", "2001:db8:1::1"]
    assert rows["both"]["floating_ips"] == ["203.0.113.5", "2001:db8:2::5"]
    assert rows["unassigned"]["fixed_ips"] == rows["unassigned"]["floating_ips"] == []
    mock_conn.session.get.assert_called_once()
    mock_conn.network.ports.assert_not_called()
    mock_conn.network.ips.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("params", "ids"),
    [
        ({"ip": "10.0.0.1"}, ["both"]),
        ({"ip": "10.0.0.10"}, ["similar"]),
        ({"ip": "203.0.113.5"}, ["both"]),
        ({"ip": "2001:0DB8:0001:0000:0000:0000:0000:0001"}, ["both"]),
        ({"ip": "2001:db8:2::5"}, ["both"]),
        ({"ip_cidr": "10.0.0.0/24"}, ["both", "similar"]),
        ({"ip_cidr": "203.0.113.0/24"}, ["both"]),
        ({"ip_cidr": "2001:db8:1::/64"}, ["both"]),
        ({"ip_cidr": "2001:db8:2::/64"}, ["both"]),
        ({"ip": "10.0.0.1", "ip_cidr": "2001:db8:2::/64"}, ["both"]),
        ({"ip": "10.0.0.10", "ip_cidr": "2001:db8:2::/64"}, []),
    ],
)
async def test_all_instances_matches_fixed_and_floating_ips(admin_client, instance_ip_inventory, params, ids):
    response = await admin_client.get("/api/v1/admin/all-instances", params=params)
    assert response.status_code == 200
    assert [row["id"] for row in response.json()["items"]] == ids


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ip", "10.0.0"),
        ("ip", "2001:db8:::1"),
        ("ip", "10.0.0.1/32"),
        ("ip", ""),
        ("ip_cidr", "10.0.0.1"),
        ("ip_cidr", "10.0.0.1/24"),
        ("ip_cidr", "10.0.0.0/255.255.255.0"),
        ("ip_cidr", "2001:db8::/129"),
        ("ip_cidr", ""),
    ],
)
async def test_all_instances_rejects_invalid_ip_filters(admin_client, mock_conn, field, value):
    response = await admin_client.get("/api/v1/admin/all-instances", params={field: value})
    assert response.status_code == 422
    assert response.json()["detail"] == f"inventory_invalid_{field}"
    mock_conn.session.get.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("addresses", [None, {"private": [{"addr": "10.0.0.5"}]}])
async def test_all_instances_distinguishes_unavailable_from_empty(admin_client, instance_ip_inventory, addresses):
    instance_ip_inventory[0]["addresses"] = addresses
    response = await admin_client.get("/api/v1/admin/all-instances")
    assert response.status_code == 200
    row = response.json()["items"][0]
    assert row["fixed_ips"] is None and row["floating_ips"] is None

    response = await admin_client.get("/api/v1/admin/all-instances", params={"ip": "10.0.0.5"})
    assert response.status_code == 502


@pytest.mark.asyncio
async def test_all_instances_nova_failure_is_not_empty_inventory(admin_client, mock_conn, instance_ip_inventory):
    mock_conn.session.get.return_value.raise_for_status.side_effect = RuntimeError("Nova unavailable")
    response = await admin_client.get("/api/v1/admin/all-instances", params={"ip_cidr": "10.0.0.0/24"})
    assert response.status_code == 500


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# topology — instance.project_id 필드
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@pytest.mark.asyncio
async def test_topology_instance_includes_project_id(admin_client, mock_conn):
    """topology 응답의 instance 항목에 project_id 필드가 포함된다."""
    from app.models.storage import TopologyData

    mock_server = MagicMock()
    mock_server.id = "inst-1"
    mock_server.name = "my-vm"
    mock_server.status = "ACTIVE"
    mock_server.project_id = "proj-topo"
    mock_server.tenant_id = None
    mock_server.addresses = {}

    mock_conn.compute.servers.return_value = [mock_server]
    mock_conn.network.ports.return_value = []

    topo_data = TopologyData(networks=[], routers=[], instances=[], floating_ips=[])

    with (
        patch("app.api.identity.admin.neutron.get_topology", return_value=topo_data),
        patch("app.api.identity.admin.cached_call", new=AsyncMock(side_effect=lambda key, ttl, fn, **kw: fn())),
    ):
        resp = await admin_client.get("/api/v1/admin/topology")

    assert resp.status_code == 200
    data = resp.json()
    assert len(data["instances"]) == 1
    assert data["instances"][0]["project_id"] == "proj-topo"


def _make_topology_port(port_id, device_id, network_id, ip, mac, device_owner="compute:nova"):
    p = MagicMock()
    p.id = port_id
    p.mac_address = mac
    p.device_id = device_id
    p.device_owner = device_owner
    p.network_id = network_id
    p.fixed_ips = [{"ip_address": ip, "subnet_id": f"subnet-{network_id}"}]
    return p


@pytest.mark.asyncio
async def test_admin_topology_exposes_provider_meta_and_port_meta(admin_client, mock_conn):
    """admin topology 는 provider 세그먼트·mtu·SNAT·정적 경로·per-NIC 포트 메타·flavor/image 를 노출한다."""
    from app.models.storage import AdminTopologyData, AdminTopologyNetwork, TopologyRouter

    mock_server = MagicMock()
    mock_server.id = "inst-1"
    mock_server.name = "my-vm"
    mock_server.status = "ACTIVE"
    mock_server.project_id = "proj-topo"
    mock_server.tenant_id = None
    mock_server.flavor = {"original_name": "m1.small", "vcpus": 1}
    mock_server.image = {"id": "img-1"}
    mock_server.addresses = {
        "net-a": [{"addr": "10.0.0.5", "OS-EXT-IPS:type": "fixed"}],
        "net-b": [{"addr": "10.0.1.7", "OS-EXT-IPS:type": "fixed"}],
    }

    mock_conn.compute.servers.return_value = [mock_server]
    mock_conn.network.ports.return_value = [
        _make_topology_port("port-1", "inst-1", "net-a-id", "10.0.0.5", "fa:16:3e:00:00:01"),
        _make_topology_port("port-2", "inst-1", "net-b-id", "10.0.1.7", "fa:16:3e:00:00:02"),
    ]

    topo_data = AdminTopologyData(
        networks=[
            AdminTopologyNetwork(
                id="net-a-id",
                name="net-a",
                status="ACTIVE",
                mtu=1500,
                provider_network_type="vlan",
                provider_segmentation_id=100,
                provider_physical_network="physnet1",
            )
        ],
        routers=[
            TopologyRouter(
                id="r-1",
                name="router-1",
                status="ACTIVE",
                external_gateway_network_id="ext",
                enable_snat=True,
                routes=[{"destination": "192.168.50.0/24", "nexthop": "10.0.0.250"}],
            )
        ],
        instances=[],
        floating_ips=[],
    )

    with (
        patch(
            "app.api.identity.admin.neutron.get_topology_snapshot",
            return_value=(
                topo_data,
                {
                    ("inst-1", "10.0.0.5"): {
                        "network_id": "net-a-id",
                        "port_id": "port-1",
                        "mac_address": "fa:16:3e:00:00:01",
                    },
                    ("inst-1", "10.0.1.7"): {
                        "network_id": "net-b-id",
                        "port_id": "port-2",
                        "mac_address": "fa:16:3e:00:00:02",
                    },
                },
                [],
            ),
        ) as get_topology,
        patch("app.api.identity.admin.cached_call", new=AsyncMock(side_effect=lambda key, ttl, fn, **kw: fn())),
    ):
        resp = await admin_client.get("/api/v1/admin/topology")

    assert resp.status_code == 200
    get_topology.assert_called_once_with(mock_conn)
    data = resp.json()

    network = data["networks"][0]
    assert network["mtu"] == 1500
    assert network["provider_network_type"] == "vlan"
    assert network["provider_segmentation_id"] == 100
    assert network["provider_physical_network"] == "physnet1"

    router = data["routers"][0]
    assert router["enable_snat"] is True
    assert router["routes"] == [{"destination": "192.168.50.0/24", "nexthop": "10.0.0.250"}]

    inst = data["instances"][0]
    assert inst["flavor_name"] == "m1.small"
    assert inst["image_id"] == "img-1"
    by_addr = {ip["addr"]: ip for ip in inst["ip_addresses"]}
    assert by_addr["10.0.0.5"]["network_id"] == "net-a-id"
    assert by_addr["10.0.0.5"]["port_id"] == "port-1"
    assert by_addr["10.0.0.5"]["mac_addr"] == "fa:16:3e:00:00:01"
    assert by_addr["10.0.1.7"]["network_id"] == "net-b-id"
    assert by_addr["10.0.1.7"]["port_id"] == "port-2"
    assert by_addr["10.0.1.7"]["mac_addr"] == "fa:16:3e:00:00:02"


@pytest.mark.asyncio
async def test_admin_topology_flavor_image_null_when_not_dict(admin_client, mock_conn):
    """flavor/image 가 dict 가 아니면(빈 문자열·None) flavor_name/image_id 는 null 이다."""
    from app.models.storage import AdminTopologyData

    mock_server = MagicMock()
    mock_server.id = "inst-2"
    mock_server.name = "vm-noimg"
    mock_server.status = "ACTIVE"
    mock_server.project_id = "proj-topo"
    mock_server.tenant_id = None
    mock_server.flavor = None
    mock_server.image = ""  # 볼륨 부팅 인스턴스는 image 가 빈 문자열
    mock_server.addresses = {}

    mock_conn.compute.servers.return_value = [mock_server]
    mock_conn.network.ports.return_value = []

    with (
        patch("app.api.identity.admin.neutron.get_topology_snapshot", return_value=(AdminTopologyData(), {}, [])),
        patch("app.api.identity.admin.cached_call", new=AsyncMock(side_effect=lambda key, ttl, fn, **kw: fn())),
    ):
        resp = await admin_client.get("/api/v1/admin/topology")

    assert resp.status_code == 200
    inst = resp.json()["instances"][0]
    assert inst["flavor_name"] is None
    assert inst["image_id"] is None


@pytest.mark.asyncio
async def test_admin_topology_http_exception_propagates(admin_client, mock_conn):
    """admin topology 조회 도중 HTTPException 은 상태 코드를 유지한 채 전달된다."""
    from fastapi import HTTPException

    with (
        patch(
            "app.api.identity.admin.neutron.get_topology_snapshot",
            side_effect=HTTPException(status_code=503, detail="인증 서비스 지연"),
        ),
        patch("app.api.identity.admin.cached_call", new=AsyncMock(side_effect=lambda key, ttl, fn, **kw: fn())),
    ):
        resp = await admin_client.get("/api/v1/admin/topology")
    assert resp.status_code == 503


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# topology — is_database (Trove DB 인스턴스 표시)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


def _make_topology_server(sid, addresses, project_id="proj-topo"):
    s = MagicMock()
    s.id = sid
    s.name = f"vm-{sid}"
    s.status = "ACTIVE"
    s.project_id = project_id
    s.tenant_id = None
    s.flavor = None
    s.image = None
    s.addresses = addresses
    return s


@pytest.mark.asyncio
async def test_admin_topology_flags_database_instances(admin_client, mock_conn):
    """admin topology 도 Trove fixed IP 매칭으로 is_database 를 표시하고, 전체 프로젝트 목록을 조회한다."""
    from app.models.storage import AdminTopologyData

    db_server = _make_topology_server("inst-db", {"net-a": [{"addr": "10.0.0.11", "OS-EXT-IPS:type": "fixed"}]})
    plain_server = _make_topology_server("inst-plain", {"net-a": [{"addr": "10.0.0.12", "OS-EXT-IPS:type": "fixed"}]})
    # floating IP 가 Trove IP 와 우연히 같은 경우는 표시하지 않는다
    fip_server = _make_topology_server("inst-fip", {"net-a": [{"addr": "203.0.113.11", "OS-EXT-IPS:type": "floating"}]})

    mock_conn.compute.servers.return_value = [db_server, plain_server, fip_server]
    mock_conn.network.ports.return_value = []

    with (
        patch("app.api.identity.admin.neutron.get_topology_snapshot", return_value=(AdminTopologyData(), {}, [])),
        patch(
            "app.api.identity.admin.trove.topology_database_ips",
            return_value={"10.0.0.11", "203.0.113.11"},
        ) as db_ips,
        patch("app.api.identity.admin.cached_call", new=AsyncMock(side_effect=lambda key, ttl, fn, **kw: fn())),
    ):
        resp = await admin_client.get("/api/v1/admin/topology")

    assert resp.status_code == 200
    by_id = {i["id"]: i for i in resp.json()["instances"]}
    assert by_id["inst-db"]["is_database"] is True
    assert by_id["inst-plain"]["is_database"] is False
    assert by_id["inst-fip"]["is_database"] is False
    assert db_ips.call_args.kwargs.get("all_projects") is True


@pytest.mark.asyncio
async def test_admin_topology_database_flag_fails_soft(admin_client, mock_conn):
    """Trove 조회 예외 시에도 admin topology 는 200 이며 is_database 는 모두 false 다."""
    from app.models.storage import AdminTopologyData

    server = _make_topology_server("inst-1", {"net-a": [{"addr": "10.0.0.11", "OS-EXT-IPS:type": "fixed"}]})
    mock_conn.compute.servers.return_value = [server]
    mock_conn.network.ports.return_value = []

    with (
        patch("app.api.identity.admin.neutron.get_topology_snapshot", return_value=(AdminTopologyData(), {}, [])),
        patch(
            "app.api.identity.admin.trove.topology_database_ips",
            side_effect=RuntimeError("Trove mgmt 미지원"),
        ),
        patch("app.api.identity.admin.cached_call", new=AsyncMock(side_effect=lambda key, ttl, fn, **kw: fn())),
    ):
        resp = await admin_client.get("/api/v1/admin/topology")

    assert resp.status_code == 200
    assert resp.json()["instances"][0]["is_database"] is False


@pytest.mark.asyncio
async def test_admin_topology_projects_native_domain_ownership_without_network_duplication(admin_client, mock_conn):
    projects = [
        {"id": "project-a", "name": "A", "domain_id": "domain-a"},
        {"id": "project-b", "name": "B", "domain_id": "domain-b"},
        {"id": "project-deleted-domain", "name": "C", "domain_id": "deleted-domain"},
    ]
    mock_conn.identity.projects.return_value = projects
    mock_conn.identity.domains.return_value = [
        {"id": "domain-a", "name": "Research"},
        {"id": "domain-b", "name": "Research"},
    ]
    networks = [
        {
            "id": "a",
            "name": "same",
            "status": "ACTIVE",
            "project_id": "project-a",
            "is_external": True,
            "is_shared": True,
        },
        {"id": "a2", "name": "same", "status": "ACTIVE", "project_id": "project-a"},
        {"id": "b", "name": "same", "status": "ACTIVE", "project_id": "project-b"},
        {"id": "gone", "name": "gone", "status": "ACTIVE", "project_id": "deleted-project"},
        {"id": "gone-domain", "name": "gone-domain", "status": "ACTIVE", "project_id": "project-deleted-domain"},
        {"id": "unowned", "name": "unowned", "status": "ACTIVE", "project_id": None},
    ]
    cached = {"networks": networks, "routers": [], "instances": [], "floating_ips": [], "load_balancers": []}
    with patch("app.api.identity.admin.cached_call", new=AsyncMock(return_value=cached)):
        response = await admin_client.get("/api/v1/admin/topology")
        assert response.status_code == 200
        by_id = {row["id"]: row for row in response.json()["networks"]}
        assert len(by_id) == 6
        assert by_id["a"]["domain_id"] == by_id["a2"]["domain_id"] == "domain-a"
        assert by_id["b"]["domain_id"] == "domain-b"
        assert by_id["a"]["domain_name"] == by_id["b"]["domain_name"] == "Research"
        assert by_id["gone"]["owner_status"] == "deleted_project"
        assert by_id["gone"]["domain_id"] is None
        assert by_id["gone-domain"]["owner_status"] == "deleted_domain"
        assert by_id["gone-domain"]["domain_id"] == "deleted-domain"
        assert by_id["unowned"]["owner_status"] == "unknown_owner"
        # Ownership is fresh even while the structural topology cache is reused.
        mock_conn.identity.projects.return_value = [{**row, "domain_id": "domain-b"} for row in projects]
        response = await admin_client.get("/api/v1/admin/topology")
        assert response.json()["networks"][0]["domain_id"] == "domain-b"
        assert "domain_id" not in cached["networks"][0]


@pytest.mark.asyncio
async def test_admin_topology_domain_filter_uses_owner_not_shared_visibility(admin_client, mock_conn):
    mock_conn.identity.get_domain.return_value = {"id": "domain-a", "name": "Research"}
    mock_conn.identity.projects.return_value = [
        {"id": "project-a", "name": "A", "domain_id": "domain-a"},
        {"id": "project-b", "name": "B", "domain_id": "domain-b"},
    ]
    mock_conn.identity.domains.return_value = [
        {"id": "domain-a", "name": "Research"},
        {"id": "domain-b", "name": "Research"},
    ]
    mock_conn.network.subnets.return_value = []
    cached = {
        "networks": [
            {"id": "own", "name": "own", "status": "ACTIVE", "project_id": "project-a"},
            {
                "id": "foreign-shared",
                "name": "shared",
                "status": "ACTIVE",
                "project_id": "project-b",
                "is_shared": True,
            },
            {"id": "unknown", "name": "unknown", "status": "ACTIVE"},
        ]
    }
    with patch("app.api.identity.admin.cached_call", new=AsyncMock(return_value=cached)):
        response = await admin_client.get("/api/v1/admin/topology?domain_id=domain-a")
    assert response.status_code == 200
    assert [row["id"] for row in response.json()["networks"]] == ["own"]


@pytest.mark.asyncio
async def test_admin_topology_names_owners_of_projects_without_networks(admin_client, mock_conn):
    mock_conn.identity.get_domain.return_value = {"id": "domain-a", "name": "Research"}
    mock_conn.identity.projects.return_value = [
        {"id": "project-net", "name": "Net", "domain_id": "domain-a"},
        {"id": "project-vm", "name": "Compute", "domain_id": "domain-b"},
        {"id": "project-idle", "name": "Idle", "domain_id": "domain-b"},
    ]
    mock_conn.identity.domains.return_value = [
        {"id": "domain-a", "name": "Research"},
        {"id": "domain-b", "name": "Teaching"},
    ]
    mock_conn.network.subnets.return_value = []
    cached = {
        "networks": [{"id": "n", "name": "n", "status": "ACTIVE", "project_id": "project-net", "is_shared": True}],
        "instances": [
            {"id": "vm", "name": "vm", "status": "ACTIVE", "project_id": "project-vm"},
            {"id": "old", "name": "old", "status": "ACTIVE", "project_id": "removed"},
            {"id": "none", "name": "none", "status": "ACTIVE", "project_id": None},
        ],
    }
    with patch("app.api.identity.admin.cached_call", new=AsyncMock(return_value=cached)):
        everything = (await admin_client.get("/api/v1/admin/topology")).json()["owners"]
        scoped = (await admin_client.get("/api/v1/admin/topology?domain_id=domain-a")).json()["owners"]
    by_id = {row["project_id"]: row for row in everything}
    assert set(by_id) == {"project-net", "project-vm", "removed"}
    assert (by_id["project-vm"]["project_name"], by_id["project-vm"]["domain_name"]) == ("Compute", "Teaching")
    assert by_id["removed"]["owner_status"] == "deleted_project"
    assert [row["project_id"] for row in scoped] == ["project-net"]


@pytest.mark.asyncio
async def test_admin_topology_directory_failure_is_not_unknown_ownership_success(admin_client, mock_conn):
    mock_conn.identity.projects.side_effect = RuntimeError("directory unavailable")
    with patch("app.api.identity.admin.cached_call", new=AsyncMock(return_value={"networks": []})):
        response = await admin_client.get("/api/v1/admin/topology")
    assert response.status_code == 503
    assert response.json()["detail"] == "inventory_directory_unavailable"


@pytest.mark.asyncio
async def test_admin_topology_reuses_request_subnets_but_rechecks_cached_ownership(admin_client, mock_conn):
    from types import SimpleNamespace

    from app.models.storage import AdminTopologyData, AdminTopologyNetwork, SubnetDetail

    network = AdminTopologyNetwork(
        id="net",
        name="net",
        status="ACTIVE",
        project_id="project-a",
        subnet_details=[
            SubnetDetail(id="subnet-a", name="a", cidr="10.0.0.0/24", ip_version=4, dhcp_enabled=True),
            SubnetDetail(id="subnet-b", name="b", cidr="10.1.0.0/24", ip_version=4, dhcp_enabled=True),
        ],
    )
    raw_subnets = [
        SimpleNamespace(id="subnet-a", project_id="project-a"),
        SimpleNamespace(id="subnet-b", project_id="project-b"),
    ]
    cached = {}

    async def cache(_key, _ttl, fetch, **_kwargs):
        if not cached:
            cached.update(fetch())
        return cached

    with (
        patch("app.api.identity.admin.cached_call", side_effect=cache),
        patch(
            "app.api.identity.admin.neutron.get_topology_snapshot",
            return_value=(AdminTopologyData(networks=[network]), {}, raw_subnets),
        ) as snapshot,
        patch("app.api.identity.admin.get_topology_lbs", return_value=[]),
        patch("app.api.identity.admin.trove.topology_database_ips", return_value=set()),
    ):
        mock_conn.compute.servers.return_value = []
        first = await admin_client.get("/api/v1/admin/topology?project_id=project-a")
        assert first.status_code == 200
        assert [row["id"] for row in first.json()["networks"][0]["subnet_details"]] == ["subnet-a"]
        mock_conn.network.subnets.assert_not_called()
        # The structural cache must not preserve a previous ownership decision.
        mock_conn.network.subnets.return_value = [
            SimpleNamespace(id="subnet-a", project_id="project-b"),
            SimpleNamespace(id="subnet-b", project_id="project-a"),
        ]
        second = await admin_client.get("/api/v1/admin/topology?project_id=project-a")
    assert second.status_code == 200
    assert [row["id"] for row in second.json()["networks"][0]["subnet_details"]] == ["subnet-b"]
    snapshot.assert_called_once()
    mock_conn.network.subnets.assert_called_once_with()
