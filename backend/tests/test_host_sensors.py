"""Host temperatures and guest GPU readings: selection, honest gaps, bounded queries, admin-only access."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.services import host_sensors, prom_query

URL = "/api/v1/admin/host-sensors"
START, END = 1_000_020, 1_000_140  # Three steps.


def temp(chip, sensor, value, instance="10.0.0.1:9100"):
    return {"instance": instance, "chip": chip, "sensor": sensor}, value


def chip_name(chip, name, instance="10.0.0.1:9100"):
    return {"instance": instance, "chip": chip, "chip_name": name}, 1.0


def label(chip, sensor, text, instance="10.0.0.1:9100"):
    return {"instance": instance, "chip": chip, "sensor": sensor, "label": text}, 1.0


NODE = ({"instance": "10.0.0.1:9100", "nodename": "compute-1"}, 1.0)


def one_host(temps, chips=(), labels=()):
    return host_sensors.build_hosts(list(temps), list(chips), list(labels), [NODE])["10.0.0.1:9100"]


def test_headline_is_the_hottest_cpu_package_and_other_chips_are_only_listed():
    host = one_host(
        [
            temp("platform_coretemp_0", "temp1", 61.0),
            temp("platform_coretemp_0", "temp2", 88.0),
            temp("platform_coretemp_1", "temp1", 67.0),
            temp("nvme_nvme0", "temp1", 90.0),
            temp("0000:03:00_0", "temp1", 99.0),
        ],
        [
            chip_name("platform_coretemp_0", "coretemp"),
            chip_name("platform_coretemp_1", "coretemp"),
            chip_name("nvme_nvme0", "nvme"),
            chip_name("0000:03:00_0", "nouveau"),
        ],
        [
            label("platform_coretemp_0", "temp1", "Package id 0"),
            label("platform_coretemp_0", "temp2", "Core 0"),
            label("platform_coretemp_1", "temp1", "Package id 1"),
        ],
    )
    assert (host.address, host.name) == ("10.0.0.1", "compute-1")
    assert (host.cpu.value, host.cpu.packages) == (67.0, 2)
    assert [item.chip for item in host.sensors] == ["coretemp", "coretemp", "coretemp", "nouveau", "nvme"]
    assert [item.cpu_package for item in host.sensors] == [True, True, False, False, False]


@pytest.mark.parametrize(
    ("temps", "chips", "labels", "expected"),
    [
        # Label series missing: the kernel numbers the coretemp package sensor 1.
        ([temp("platform_coretemp_0", "temp1", 55.0)], [], [], 55.0),
        # AMD: the real die temperature wins over the control value with an offset.
        (
            [temp("pci0", "temp1", 80.0), temp("pci0", "temp2", 53.0)],
            [chip_name("pci0", "k10temp")],
            [label("pci0", "temp1", "Tctl"), label("pci0", "temp2", "Tdie")],
            53.0,
        ),
        ([temp("pci0", "temp1", 48.0)], [chip_name("pci0", "k10temp")], [label("pci0", "temp1", "Tctl")], 48.0),
    ],
)
def test_cpu_package_sensor_per_vendor(temps, chips, labels, expected):
    assert one_host(temps, chips, labels).cpu.value == expected


def test_a_host_without_cpu_sensor_or_without_any_sensor_has_no_headline():
    only_board = one_host([temp("acpitz", "temp1", 27.8)], [chip_name("acpitz", "acpitz")])
    assert only_board.cpu is None and len(only_board.sensors) == 1
    assert one_host([]).cpu is None and one_host([]).sensors == []


@pytest.mark.parametrize("reading", [-128.0, 0.0, 127.5, float("nan"), float("inf")])
def test_constants_of_unconnected_inputs_are_not_temperatures(reading):
    host = one_host([temp("platform_coretemp_0", "temp1", reading), temp("asus", "temp3", reading)])
    assert host.cpu.value is None
    assert [item.value for item in host.sensors] == [None, None]


def test_history_keeps_gaps_and_needs_every_package():
    hosts = host_sensors.build_hosts(
        [temp("platform_coretemp_0", "temp1", 60.0), temp("platform_coretemp_1", "temp1", 70.0)], [], [], [NODE]
    )
    first = {"instance": "10.0.0.1:9100", "chip": "platform_coretemp_0", "sensor": "temp1"}
    second = {**first, "chip": "platform_coretemp_1"}
    host_sensors.apply_package_history(
        hosts,
        [(first, [(START, 50.0), (START + 60, 51.0), (END, 60.0)]), (second, [(START, 65.0), (END, 70.0)])],
        START,
        END,
    )
    assert [point.value for point in hosts["10.0.0.1:9100"].cpu.series] == [65.0, None, 70.0]


def test_history_query_escapes_sensor_names():
    hosts = host_sensors.build_hosts([temp("coretemp.0", "temp1", 50.0), temp('coretemp"}', "temp1", 50.0)], [], [], [])
    query = host_sensors.package_history_query(hosts)
    assert 'chip=~"coretemp\\\\.0"' in query and '"}"' not in query
    assert host_sensors.package_history_query({}) is None


def vm(iid, host="compute-1", status="ACTIVE", gpu_count=1):
    return {"id": iid, "name": f"{iid}-name", "host": host, "status": status, "gpu_count": gpu_count}


def gpu(iid, index, value, **extra):
    return {"instance_id": iid, "gpu": index, **extra}, value


def guests(instances, **over):
    values = {
        "temperature": [], "utilization": [], "models": [], "targets": [], "registered": {"installed"},
        "temperature_series": [], "utilization_series": [], "start": START, "end": END, **over,
    }  # fmt: skip
    return {item.id: item for item in host_sensors.build_guests(instances, **values)}


def test_guest_readings_follow_the_nova_host_and_zero_utilization_is_a_value():
    found = guests(
        [vm("a", "compute-2", gpu_count=2), vm("cpu-only", gpu_count=0)],
        temperature=[gpu("a", "0", 71.0), gpu("a", "1", 40.0), gpu("deleted", "0", 80.0)],
        utilization=[gpu("a", "0", 97.0), gpu("a", "1", 0.0)],
        models=[gpu("a", "0", 1.0, modelName="NVIDIA A10")],
        temperature_series=[gpu("a", "0", [(START, 70.0), (END, 71.0)])],
    )
    assert list(found) == ["a"]
    guest = found["a"]
    assert (guest.host, guest.reason) == ("compute-2", None)
    assert [(item.temperature, item.utilization) for item in guest.gpus] == [(71.0, 97.0), (40.0, 0.0)]
    assert (guest.gpus[0].model, guest.gpus[1].model) == ("NVIDIA A10", None)
    assert [point.value for point in guest.gpus[0].temperature_series] == [70.0, None, 71.0]
    assert guest.gpus[1].temperature_series == []


@pytest.mark.parametrize(
    ("iid", "status", "up", "reason"),
    [
        ("plain", "ACTIVE", None, "no_collector"),
        # Service discovery lists GPU flavors without knowing whether an exporter was ever installed.
        ("plain", "ACTIVE", 0.0, "no_collector"),
        ("installed", "ACTIVE", 0.0, "collector_down"),
        ("installed", "ACTIVE", 1.0, "no_samples"),
        ("installed", "SHUTOFF", 0.0, "stopped"),
    ],
)
def test_an_allocated_gpu_without_data_says_why(iid, status, up, reason):
    targets = [] if up is None else [({"instance_id": iid}, up)]
    guest = guests([vm(iid, status=status)], targets=targets)[iid]
    assert guest.gpus == [] and guest.reason == reason


def test_an_unread_target_list_is_not_a_missing_collector():
    assert guests([vm("a")], targets=None)["a"].reason == "unknown"


def test_a_partly_measured_guest_keeps_its_reason():
    guest = guests([vm("a", gpu_count=2)], temperature=[gpu("a", "0", 50.0)], targets=[({"instance_id": "a"}, 1.0)])[
        "a"
    ]
    assert len(guest.gpus) == 1 and guest.reason == "no_samples"


def test_instances_are_placed_servers_with_their_requested_gpus():
    flavor = {"original_name": "gpu.x", "extra_specs": {"pci_passthrough:alias": "RTX3090:2,RTX3090-audio:2"}}
    servers = [
        SimpleNamespace(id="a", name="train", status="ACTIVE", hypervisor_hostname="compute-1", flavor=flavor),
        SimpleNamespace(id="b", name="web", status="ACTIVE", hypervisor_hostname="compute-1", flavor={"original_name": "m1"}),
        SimpleNamespace(id="c", name="old", status="SHELVED_OFFLOADED", hypervisor_hostname=None, flavor=flavor),
    ]  # fmt: skip
    conn = SimpleNamespace(compute=SimpleNamespace(servers=lambda **_: iter(servers)))
    assert [(item["id"], item["gpu_count"]) for item in host_sensors.read_instances(conn)] == [("a", 2), ("b", 0)]


def prometheus(monkeypatch, *, fail=(), hosts=40):
    """Answer by metric name; `fail` lists metric names whose queries raise."""
    calls = []

    def check(expr):
        calls.append(expr)
        if any(name in expr for name in fail):
            raise prom_query.PromUnavailable("down")

    async def instant(expr):
        check(expr)
        if "node_hwmon_temp" in expr:
            return [temp("platform_coretemp_0", "temp1", 50.0 + i, f"10.0.0.{i}:9100") for i in range(hosts)]
        if "DCGM_FI_DEV_GPU_UTIL" in expr:
            return [gpu("a", "0", 90.0)]
        return []

    async def ranged(expr, *, start_ts, end_ts, step_s):
        check(expr)
        assert (end_ts - start_ts) // step_s == 60
        return []

    monkeypatch.setattr(prom_query, "query_instant_multi", instant)
    monkeypatch.setattr(prom_query, "query_range_multi", ranged)
    return calls


async def test_the_query_count_does_not_grow_with_hosts(monkeypatch):
    counts = []
    for hosts in (1, 60):
        calls = prometheus(monkeypatch, hosts=hosts)
        result = await host_sensors.collect(AsyncMock(return_value=[vm(f"v{i}") for i in range(hosts)]))
        assert len(result["hosts"]) == hosts
        counts.append(len(calls))
    assert counts[0] == counts[1] <= 11


async def test_partial_failures_are_marked_and_never_read_as_missing_collectors(monkeypatch):
    prometheus(monkeypatch, fail=("DCGM_FI",))
    result = await host_sensors.collect(AsyncMock(return_value=[vm("a")]))
    assert result["sources"] == {"temperature": True, "gpu": False, "instances": True}
    assert result["guests"][0]["reason"] == "unknown"

    prometheus(monkeypatch, fail=("node_hwmon",))
    result = await host_sensors.collect(AsyncMock(side_effect=RuntimeError("nova")))
    assert result["sources"] == {"temperature": False, "gpu": True, "instances": False}
    assert result["hosts"] == [] and result["guests"] == []


async def test_no_answer_at_all_is_an_error_and_not_an_empty_snapshot(monkeypatch):
    prometheus(monkeypatch, fail=("node_", "DCGM", "up{"))
    with pytest.raises(host_sensors.SensorsUnavailable):
        await host_sensors.collect(AsyncMock(return_value=[]))


async def test_route_requires_admin(non_admin_client):
    assert (await non_admin_client.get(URL)).status_code == 403


async def test_route_returns_the_shared_snapshot(admin_client, monkeypatch):
    prometheus(monkeypatch, hosts=1)
    with patch("app.services.host_sensors.read_instances", return_value=[vm("a")]):
        response = await admin_client.get(URL)
    assert response.status_code == 200
    body = response.json()
    assert body["hosts"][0]["cpu"]["value"] == 50.0
    assert body["guests"][0]["gpus"][0]["utilization"] == 90.0


async def test_route_reports_prometheus_outage(admin_client, monkeypatch):
    prometheus(monkeypatch, fail=("node_", "DCGM", "up{"))
    with patch("app.services.host_sensors.read_instances", return_value=[]):
        response = await admin_client.get(URL, params={"refresh": "true"})
    assert response.status_code == 503
