"""Prometheus http_sd 타깃 엔드포인트 단위 테스트."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_NODE_TARGET = {
    "targets": ["10.0.0.1:9100"],
    "labels": {
        "instance": "vm-1",
        "instance_id": "vm-uuid-1",
        "project_id": "proj-1",
        "flavor": "m1.medium",
        "gpu_flavor": "false",
        "job": "node_exporter",
    },
}

_GPU_NODE_TARGET = {
    "targets": ["10.0.1.1:9100"],
    "labels": {
        "instance": "gpu-vm",
        "instance_id": "gpu-vm-uuid",
        "project_id": "proj-1",
        "flavor": "gpu.a100x1_80gb",
        "gpu_flavor": "true",
        "job": "node_exporter",
    },
}

_GPU_DCGM_TARGET = {
    "targets": ["10.0.1.1:9400"],
    "labels": {
        "instance": "gpu-vm",
        "instance_id": "gpu-vm-uuid",
        "project_id": "proj-1",
        "flavor": "gpu.a100x1_80gb",
        "gpu_flavor": "true",
        "job": "dcgm_exporter",
    },
}


@pytest.mark.asyncio
async def test_sd_targets_valid_token_returns_targets(client, mock_conn):
    """유효한 Bearer 토큰으로 타깃 목록을 반환한다."""
    fake_settings = MagicMock()
    fake_settings.monitoring_sd_token = "secret-token"

    with (
        patch("app.api.common.sd_targets._collect_targets", return_value=[_NODE_TARGET]),
        patch("app.api.common.sd_targets.get_settings", return_value=fake_settings),
    ):
        resp = await client.get(
            "/api/v1/sd/prometheus/targets",
            headers={"Authorization": "Bearer secret-token"},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["targets"] == ["10.0.0.1:9100"]
    assert data[0]["labels"]["instance"] == "vm-1"
    assert data[0]["labels"]["project_id"] == "proj-1"
    assert data[0]["labels"]["flavor"] == "m1.medium"
    assert data[0]["labels"]["gpu_flavor"] == "false"


@pytest.mark.asyncio
async def test_sd_targets_invalid_token_returns_401(client, mock_conn):
    """잘못된 토큰 → 401."""
    fake_settings = MagicMock()
    fake_settings.monitoring_sd_token = "correct-token"

    with patch("app.api.common.sd_targets.get_settings", return_value=fake_settings):
        resp = await client.get(
            "/api/v1/sd/prometheus/targets",
            headers={"Authorization": "Bearer wrong-token"},
        )

    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_sd_targets_missing_token_returns_401(client, mock_conn):
    """Authorization 헤더 없음 → 401."""
    fake_settings = MagicMock()
    fake_settings.monitoring_sd_token = "correct-token"

    with patch("app.api.common.sd_targets.get_settings", return_value=fake_settings):
        resp = await client.get("/api/v1/sd/prometheus/targets")

    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_sd_targets_gpu_instance_produces_two_entries(client, mock_conn):
    """GPU 플레이버(gpu.*) VM은 9100 + 9400 두 타깃 그룹이 생성된다."""
    fake_settings = MagicMock()
    fake_settings.monitoring_sd_token = "tok"

    with (
        patch(
            "app.api.common.sd_targets._collect_targets",
            return_value=[_GPU_NODE_TARGET, _GPU_DCGM_TARGET],
        ),
        patch("app.api.common.sd_targets.get_settings", return_value=fake_settings),
    ):
        resp = await client.get(
            "/api/v1/sd/prometheus/targets",
            headers={"Authorization": "Bearer tok"},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    targets_ports = {g["targets"][0].split(":")[1] for g in data}
    assert targets_ports == {"9100", "9400"}
    for lbl in [g["labels"] for g in data]:
        assert lbl["instance_id"] == "gpu-vm-uuid"
        assert lbl["gpu_flavor"] == "true"


@pytest.mark.asyncio
async def test_sd_targets_uses_cached_call(client, mock_conn):
    """SD 타깃 엔드포인트가 cached_call을 통해 Nova 호출 결과를 캐싱한다."""
    fake_settings = MagicMock()
    fake_settings.monitoring_sd_token = "tok"

    with (
        patch("app.api.common.sd_targets.get_settings", return_value=fake_settings),
        patch(
            "app.api.common.sd_targets.cached_call",
            new_callable=AsyncMock,
            return_value=[_NODE_TARGET],
        ) as mock_cached,
    ):
        resp = await client.get(
            "/api/v1/sd/prometheus/targets",
            headers={"Authorization": "Bearer tok"},
        )

    assert resp.status_code == 200
    # cached_call이 올바른 키로 호출됐는지 확인
    mock_cached.assert_called_once()
    call_args = mock_cached.call_args
    assert call_args[0][0] == "afterglow:sd:prometheus:targets"


@pytest.mark.asyncio
async def test_collect_targets_uses_config_ports():
    """_collect_targets가 settings의 node/dcgm 포트와 gpu prefix를 사용한다."""
    fake_settings = MagicMock()
    fake_settings.node_exporter_port = 9200
    fake_settings.dcgm_exporter_port = 9500
    fake_settings.gpu_flavor_prefix = "gpu-"

    fake_server = MagicMock()
    fake_server.name = "test-vm"
    fake_server.status = "ACTIVE"
    fake_server.id = "vm-uuid"
    fake_server.project_id = "proj-1"
    fake_server.flavor = {"original_name": "gpu-a100", "id": "gpu-a100"}
    fake_server.addresses = {"network": [{"OS-EXT-IPS:type": "fixed", "addr": "10.0.0.1"}]}

    fake_conn = MagicMock()
    fake_conn.compute.servers.return_value = [fake_server]

    with (
        patch("app.api.common.sd_targets.get_settings", return_value=fake_settings),
        patch("app.api.common.sd_targets._build_admin_conn", return_value=fake_conn),
    ):
        from app.api.common.sd_targets import _collect_targets

        result = _collect_targets()

    ports = {g["targets"][0].split(":")[1] for g in result}
    assert "9200" in ports  # custom node_exporter_port
    assert "9500" in ports  # custom dcgm_exporter_port (GPU VM이므로)
    assert {group["labels"]["instance_id"] for group in result} == {"vm-uuid"}


def test_collect_targets_scrapes_dcgm_on_a_gpu_flavor_without_the_name_prefix():
    """A GPU flavor is recognized by its extra_specs, so a custom flavor name still gets a DCGM target."""
    fake_settings = MagicMock(node_exporter_port=9100, dcgm_exporter_port=9400, gpu_flavor_prefix="gpu.")
    servers = []
    for server_id, flavor in (
        ("gpu-vm", {"original_name": "a100.custom", "extra_specs": {"pci_passthrough:alias": "a100:1"}}),
        ("cpu-vm", {"original_name": "m1.large", "extra_specs": {"hw:cpu_policy": "dedicated"}}),
    ):
        server = MagicMock(id=server_id, project_id="p", flavor=flavor, status="ACTIVE")
        server.name = server_id
        server.addresses = {"net": [{"OS-EXT-IPS:type": "fixed", "addr": "10.0.0.1"}]}
        servers.append(server)
    fake_conn = MagicMock()
    fake_conn.compute.servers.return_value = servers

    with (
        patch("app.api.common.sd_targets.get_settings", return_value=fake_settings),
        patch("app.api.common.sd_targets._build_admin_conn", return_value=fake_conn),
    ):
        from app.api.common.sd_targets import _collect_targets

        result = _collect_targets()

    dcgm = [group["labels"]["instance_id"] for group in result if group["labels"]["job"] == "dcgm_exporter"]
    assert dcgm == ["gpu-vm"]
    assert {group["labels"]["gpu_flavor"] for group in result if group["labels"]["instance_id"] == "gpu-vm"} == {"true"}


_VM_ID = "11111111-2222-3333-4444-555555555555"
_REGISTRATION_ENDPOINT = "/api/v1/sd/dcgm/register"
_DCGM_BODY = 'DCGM_FI_DEV_GPU_UTIL{gpu="0"} 3\n'


def _probe_with(handler):
    """AsyncClient factory whose requests go to `handler` instead of the network."""
    import httpx

    real = httpx.AsyncClient
    return lambda **kwargs: real(transport=httpx.MockTransport(handler), **kwargs)


def _vm_group(instance_id: str, ip: str, job: str = "node_exporter", port: int = 9100) -> dict:
    return {
        "targets": [f"{ip}:{port}"],
        "labels": {
            "instance": "vm",
            "instance_id": instance_id,
            "project_id": "p",
            "flavor": "f",
            "gpu_flavor": "false",
            "job": job,
        },
    }


def test_merge_registered_adds_dcgm_group_from_nova_labels_only():
    from app.api.common import sd_targets

    fake_settings = MagicMock(dcgm_exporter_port=9400)
    groups = [_vm_group(_VM_ID, "10.0.0.5"), _vm_group("other", "10.0.0.6")]
    with patch("app.api.common.sd_targets.get_settings", return_value=fake_settings):
        merged, stale = sd_targets._merge_registered(groups, {_VM_ID: 1})

    added = [g for g in merged if g["labels"]["job"] == "dcgm_exporter"]
    assert [g["targets"] for g in added] == [["10.0.0.5:9400"]]
    assert added[0]["labels"]["instance_id"] == _VM_ID
    assert added[0]["labels"]["registered"] == "true"
    assert stale == set()


def test_merge_registered_does_not_duplicate_flavor_based_dcgm_group():
    from app.api.common import sd_targets

    fake_settings = MagicMock(dcgm_exporter_port=9400)
    groups = [_vm_group(_VM_ID, "10.0.0.5"), _vm_group(_VM_ID, "10.0.0.5", "dcgm_exporter", 9400)]
    with patch("app.api.common.sd_targets.get_settings", return_value=fake_settings):
        merged, _ = sd_targets._merge_registered(groups, {_VM_ID: 1})

    assert len(merged) == 2


def test_merge_registered_prunes_only_old_entries_missing_from_nova():
    import time

    from app.api.common import sd_targets

    fake_settings = MagicMock(dcgm_exporter_port=9400)
    now = int(time.time())
    groups = [_vm_group("alive", "10.0.0.5")]
    registered = {"gone-old": now - 3600, "gone-fresh": now - 30, "alive": now - 3600}
    with patch("app.api.common.sd_targets.get_settings", return_value=fake_settings):
        _, stale = sd_targets._merge_registered(groups, registered)
        _, stale_when_nova_empty = sd_targets._merge_registered([], registered)

    assert stale == {"gone-old"}
    assert stale_when_nova_empty == set()


@pytest.mark.asyncio
async def test_sd_targets_omit_inactive_servers_but_keep_their_registration(client, _fake_redis_global):
    """SHUTOFF·SHELVED VM은 수집 대상에서 빠지지만 Nova에 있으므로 설치기 등록은 지워지지 않는다."""
    import json as _json

    fake_settings = MagicMock(
        monitoring_sd_token="tok", node_exporter_port=9100, dcgm_exporter_port=9400, gpu_flavor_prefix="gpu."
    )
    servers = []
    for server_id, status, addr in ((_VM_ID, "SHELVED_OFFLOADED", "10.0.0.5"), ("active-vm", "ACTIVE", "10.0.0.6")):
        server = MagicMock(id=server_id, project_id="p", flavor={"original_name": "m1"}, status=status)
        server.name = server_id
        server.addresses = {"net": [{"OS-EXT-IPS:type": "fixed", "addr": addr}]}
        servers.append(server)
    fake_conn = MagicMock()
    fake_conn.compute.servers.return_value = servers
    # Registered long ago: past the stale window, so only Nova presence keeps it.
    await _fake_redis_global.hset("afterglow:sd:dcgm:registered", _VM_ID, _json.dumps({"registered_at": 1}))

    with (
        patch("app.api.common.sd_targets.get_settings", return_value=fake_settings),
        patch("app.api.common.sd_targets._build_admin_conn", return_value=fake_conn),
    ):
        response = await client.get("/api/v1/sd/prometheus/targets", headers={"Authorization": "Bearer tok"})

    assert response.status_code == 200
    assert response.json() == [
        {
            "targets": ["10.0.0.6:9100"],
            "labels": {
                "instance": "active-vm",
                "instance_id": "active-vm",
                "project_id": "p",
                "flavor": "m1",
                "gpu_flavor": "false",
                "job": "node_exporter",
            },
        }
    ]
    registered = await _fake_redis_global.hkeys("afterglow:sd:dcgm:registered")
    assert _VM_ID in {k.decode() if isinstance(k, bytes) else k for k in registered}


@pytest.mark.asyncio
async def test_register_validates_exporter_then_sd_serves_it(client, _fake_redis_global):
    """등록은 서버가 확인한 exporter에만 성립하고 SD 응답에 즉시 반영된다. IP는 Nova 값이다."""
    fake_settings = MagicMock(monitoring_sd_token="tok", dcgm_exporter_port=9400)
    seen = []

    def handler(request):
        import httpx

        seen.append(str(request.url))
        return httpx.Response(200, text=_DCGM_BODY)

    with (
        patch("app.api.common.sd_targets.get_settings", return_value=fake_settings),
        patch("app.api.common.sd_targets._lookup_registration_target", return_value=("ACTIVE", "10.0.0.5")),
        patch("app.api.common.sd_targets.httpx.AsyncClient", side_effect=_probe_with(handler)),
        patch("app.api.common.sd_targets._collect_targets", return_value=[_vm_group(_VM_ID, "10.0.0.5")]),
    ):
        registered = await client.post(_REGISTRATION_ENDPOINT, json={"instance_id": _VM_ID})
        targets = await client.get("/api/v1/sd/prometheus/targets", headers={"Authorization": "Bearer tok"})

    assert registered.status_code == 200
    assert registered.json() == {"instance_id": _VM_ID, "target": "10.0.0.5:9400", "registered": True}
    assert seen == ["http://10.0.0.5:9400/metrics"]
    dcgm = [g for g in targets.json() if g["labels"]["job"] == "dcgm_exporter"]
    assert [g["targets"] for g in dcgm] == [["10.0.0.5:9400"]]
    assert dcgm[0]["labels"]["instance_id"] == _VM_ID


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("lookup", "probe", "expected"),
    [
        (("", ""), "ok", 404),
        (("SHUTOFF", "10.0.0.5"), "ok", 409),
        (("ACTIVE", ""), "ok", 409),
        (("ACTIVE", "10.0.0.5"), "no-gpu-sample", 502),
        (("ACTIVE", "10.0.0.5"), "http-503", 502),
        (("ACTIVE", "10.0.0.5"), "unreachable", 502),
    ],
)
async def test_register_rejects_unverifiable_instances_without_writing(
    client, _fake_redis_global, lookup, probe, expected
):
    import httpx

    def handler(request):
        if probe == "unreachable":
            raise httpx.ConnectTimeout("timeout", request=request)
        if probe == "http-503":
            return httpx.Response(503, text=_DCGM_BODY)
        return httpx.Response(200, text="node_cpu_seconds_total 1\n" if probe == "no-gpu-sample" else _DCGM_BODY)

    fake_settings = MagicMock(monitoring_sd_token="tok", dcgm_exporter_port=9400)
    with (
        patch("app.api.common.sd_targets.get_settings", return_value=fake_settings),
        patch("app.api.common.sd_targets._lookup_registration_target", return_value=lookup),
        patch("app.api.common.sd_targets.httpx.AsyncClient", side_effect=_probe_with(handler)),
    ):
        resp = await client.post(_REGISTRATION_ENDPOINT, json={"instance_id": _VM_ID})

    assert resp.status_code == expected
    if expected == 502:
        # The installer prints this detail; the generic 5xx mask hid the cause.
        assert "dcgm_exporter" in resp.json()["detail"]
    assert await _fake_redis_global.hgetall("afterglow:sd:dcgm:registered") == {}


@pytest.mark.asyncio
async def test_register_rejects_a_non_uuid_instance_id_before_any_lookup(client):
    with patch("app.api.common.sd_targets._lookup_registration_target") as lookup:
        resp = await client.post(_REGISTRATION_ENDPOINT, json={"instance_id": "http://169.254.169.254/"})

    assert resp.status_code == 422
    lookup.assert_not_called()


def test_scrape_address_prefers_the_internal_ipv4_over_a_public_provider_address():
    from app.api.common.sd_targets import _scrape_address

    addresses = {
        "public_provider": [{"OS-EXT-IPS:type": "fixed", "addr": "117.16.137.222"}],
        "private_provider": [
            {"OS-EXT-IPS:type": "fixed", "addr": "fd00::5"},
            {"OS-EXT-IPS:type": "fixed", "addr": "172.30.101.13"},
        ],
    }
    assert _scrape_address(addresses) == "172.30.101.13"


def test_scrape_address_uses_the_floating_ip_of_a_tenant_network_behind_a_router():
    from app.api.common.sd_targets import _scrape_address

    # cobalt-summit-edec2c: the tenant address times out from Afterglow; the floating IP serves the exporter.
    tenant = {
        "Default": [
            {"OS-EXT-IPS:type": "fixed", "addr": "192.168.0.131"},
            {"OS-EXT-IPS:type": "floating", "addr": "172.30.100.249"},
        ]
    }
    assert _scrape_address(tenant) == "172.30.100.249"
    # A public provider address still loses to the floating IP; a directly routed internal address wins.
    assert _scrape_address({**tenant, "public": [{"OS-EXT-IPS:type": "fixed", "addr": "117.16.137.9"}]}) == (
        "172.30.100.249"
    )
    assert _scrape_address({**tenant, "private_provider": [{"OS-EXT-IPS:type": "fixed", "addr": "172.30.101.7"}]}) == (
        "172.30.101.7"
    )


def test_scrape_address_falls_back_to_a_public_ipv4_then_nothing():
    from app.api.common.sd_targets import _scrape_address

    assert _scrape_address({"public": [{"OS-EXT-IPS:type": "fixed", "addr": "117.16.137.233"}]}) == "117.16.137.233"
    assert _scrape_address({"net": [{"OS-EXT-IPS:type": "floating", "addr": "fd00::9"}]}) == ""
    assert _scrape_address(None) == ""
