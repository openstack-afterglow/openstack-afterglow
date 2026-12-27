"""Graphs of the booking calendar: PromQL, time grid, external samples, statuses and who may read them."""

import json
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services import cache, gpu_external_guest, gpu_external_usage, gpu_resident, resident_telemetry
from app.services.prom_query import PromUnavailable

T0 = 1_800_000_000 // 7200 * 7200
PRINCIPAL = {"project_id": "p", "domain_id": "d", "user_id": "u"}
GPU_LINE = "NVIDIA GeForce RTX 4090, 35, 1000, 24564, 120.55, 450.00, 61, [N/A], 2520, 10501, 40"


def at(stamp: int) -> datetime:
    return datetime.fromtimestamp(stamp, UTC)


def resident(name="a", gpus=1, external=False):
    return SimpleNamespace(
        resident_id=f"id-{name}",
        name=name,
        gpu_count=gpus,
        instance_id=f"vm-{name}",
        management="external" if external else "managed",
        floating_ip="192.0.2.1",
        instance_request={},
    )


class Memory:
    def __init__(self):
        self.data = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, ttl):
        self.data[key] = value


@pytest.fixture
def world(monkeypatch):
    """Residents of the caller's domain and a Prometheus that answers from a list."""
    state = SimpleNamespace(rows=[resident()], answers=[], queries=[], now=T0 + 6 * 3600, cached={})

    async def rows(principal):
        if not principal.get("domain_id"):
            raise HTTPException(403, "gpu_reservation_project_scope_required")
        return state.rows, {row.resident_id: row.instance_id for row in state.rows}

    async def query(expr, *, start_ts, end_ts, step_s):
        state.queries.append((expr, start_ts, end_ts, step_s))
        for wanted, answer in state.answers:
            if wanted in expr:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return []

    async def cached(key, ttl, fn, **_):
        if key not in state.cached:
            state.cached[key] = (ttl, json.loads(json.dumps(await fn())))
        return state.cached[key][1]

    monkeypatch.setattr(gpu_resident, "timeline_rows", rows)
    monkeypatch.setattr(resident_telemetry, "query_range_multi", query)
    monkeypatch.setattr(cache, "cached_call", cached)
    monkeypatch.setattr(resident_telemetry.time, "time", lambda: state.now)
    backend = Memory()
    monkeypatch.setattr(cache, "get_backend", lambda: backend)
    gpu_external_usage._sampled.clear()
    state.backend = backend
    return state


async def ask(metrics="gpu_power", start=T0, end=T0 + 3600, step=300, principal=PRINCIPAL, **more):
    return await resident_telemetry.history(
        principal, starts_at=at(start), ends_at=at(end), step=step, metrics=metrics, **more
    )


async def test_one_query_serves_every_instance_and_sums_only_complete_machines(world):
    world.rows = [resident("a", 2), resident("b", 1)]
    world.answers = [
        (
            "POWER_USAGE",
            [
                ({"instance_id": "vm-a", "gpu": "0"}, [(T0 + 300, 100.0), (T0 + 600, 110.04)]),
                ({"instance_id": "vm-a", "gpu": "1"}, [(T0 + 300, 50.0)]),
                ({"instance_id": "vm-a", "gpu": "7"}, [(T0 + 300, 9.0)]),
                ({"instance_id": "vm-b", "gpu": "0"}, [(T0 + 900, 0.0)]),
            ],
        )
    ]
    answer = await ask()
    assert len(world.queries) == 1
    expr, start, end, step = world.queries[0]
    assert 'instance_id=~"vm-a|vm-b"' in expr and "[300s:60s]" in expr
    assert (start, end, step) == (T0 + 300, T0 + 3600, 300)
    assert (answer["start"], answer["step_s"], answer["count"]) == (T0, 300, 12)
    a, b = answer["lanes"]
    # The sample at the end of a step belongs to that step; the second step of the machine lacks one GPU.
    assert a["metrics"]["gpu_power"]["values"][:3] == [150.0, None, None]
    assert a["metrics"]["gpu_power"]["unit"] == "W"
    assert a["gpu_metrics"][0]["gpu_power"]["values"][:3] == [100.0, 110.0, None]
    assert set(a["gpu_metrics"]) == {0, 1}
    # A measured zero stays zero.
    assert b["metrics"]["gpu_power"]["values"][:4] == [None, None, 0.0, None]
    # A single GPU has its own line in the calendar as well.
    assert set(b["gpu_metrics"]) == {0}


async def test_what_is_missing_says_why_and_is_never_a_number(world):
    answer = await ask("gpu_fan,gpu_temp,cpu_power,cpu")
    metrics = answer["lanes"][0]["metrics"]
    assert {key: item["status"] for key, item in metrics.items()} == {
        "gpu_fan": "not_provided",
        "gpu_temp": "not_collected",
        "cpu_power": "not_provided",
        "cpu": "not_collected",
    }
    assert all(item["values"] == [] for item in metrics.values())
    world.cached.clear()
    world.answers = [("node_cpu", PromUnavailable("http://secret-host refused"))]
    answer = await ask("cpu")
    assert answer["lanes"][0]["metrics"]["cpu"] == {"unit": "%", "status": "unavailable", "values": []}


async def test_hosts_measure_an_instance_without_an_exporter(world):
    world.rows = [resident("a"), resident("b")]
    world.answers = [
        ("node_memory", [({"instance_id": "vm-a"}, [(T0 + 300, 40.0)])]),
        ("libvirt_domain_memory", [({"instance_id": "vm-b"}, [(T0 + 300, 60.0)])]),
    ]
    answer = await ask("memory")
    assert [lane["metrics"]["memory"]["values"][0] for lane in answer["lanes"]] == [40.0, 60.0]
    assert 'instance_id=~"vm-b"' in world.queries[1][0]


async def test_the_same_part_of_the_calendar_is_read_once_and_the_past_is_kept_longer(world):
    await ask()
    await ask(start=T0 + 7, end=T0 + 3600 - 5)  # The same steps.
    assert len(world.queries) == 1
    assert [ttl for ttl, _ in world.cached.values()] == [3600]
    await ask(start=world.now - 600, end=world.now + 86_400)
    assert [ttl for ttl, _ in world.cached.values()] == [3600, 45]


async def test_the_future_has_no_steps_and_asks_nobody(world):
    answer = await ask(start=world.now + 3600, end=world.now + 7200)
    assert answer["count"] == 0 and world.queries == []
    assert answer["lanes"][0]["metrics"]["gpu_power"]["status"] == "not_collected"


@pytest.mark.parametrize(
    "change",
    [
        {"metrics": "gpu_power,up"},
        {"metrics": ""},
        {"metrics": "cpu,memory,load,gpu_util,gpu_mem"},
        {"step": 30},
        {"end": T0},
        {"end": T0 + 401 * 300},
    ],
)
async def test_requests_stay_small(world, change):
    with pytest.raises(HTTPException) as refused:
        await ask(**change)
    assert refused.value.status_code == 422 and world.queries == []


async def test_only_instances_of_the_domain_can_be_read(world):
    with pytest.raises(HTTPException) as refused:
        await ask(resident_id="id-of-another-domain")
    assert refused.value.status_code == 404
    with pytest.raises(HTTPException) as refused:
        await ask(principal={})
    assert refused.value.status_code == 403
    assert world.queries == []
    answer = await ask(",".join(resident_telemetry.METRICS), resident_id="id-a")
    assert set(answer["lanes"][0]["metrics"]) == set(resident_telemetry.METRICS)


async def test_unsafe_server_names_never_reach_a_query(world):
    world.rows[0].instance_id = 'x"} or up{a="'
    answer = await ask()
    assert world.queries == [] and answer["lanes"][0]["metrics"]["gpu_power"]["values"] == []


async def test_the_route_needs_a_login_and_passes_only_checked_values(world):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from app.api import deps
    from app.api.compute import gpu_reservations as routes

    app = FastAPI()
    app.include_router(routes.router)
    path = "/gpu-reservations/resident-metrics/history"
    params = {"from": at(T0).isoformat(), "to": at(T0 + 3600).isoformat(), "step": 300, "metrics": "gpu_power"}
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        assert (await client.get(path, params=params)).status_code in {401, 403}
        assert world.queries == []
        principal = next(
            parameter.call
            for route in routes.router.routes
            if route.path == path
            for parameter in route.dependant.dependencies
            if parameter.name == "principal"
        )
        assert principal.__module__ == deps.__name__
        app.dependency_overrides[principal] = lambda: PRINCIPAL
        answer = await client.get(path, params=params)
        assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
        assert answer.json()["lanes"][0]["resident_id"] == "id-a"
        for change in ({"step": "x"}, {"from": "2026-01-01"}, {"resident_id": "../x"}, {"metrics": "a" * 401}):
            assert (await client.get(path, params=params | change)).status_code == 422


def test_queries_know_both_generations_of_counters_and_convert_units():
    sel = 'instance_id=~"vm"'
    exprs = {metric: resident_telemetry._expr(metric, sel) for metric in resident_telemetry.METRICS}
    assert all(sel in expr for expr in exprs.values())
    assert all("by (instance_id, gpu)" in exprs[metric] for metric in resident_telemetry.GPU_METRICS)
    assert "DCGM_FI_DEV_POWER_USAGE{" in exprs["gpu_power"] and "BOARD_POWER_WATTS{" in exprs["gpu_power"]
    assert "DCGM_FI_DEV_FB_USED{" in exprs["gpu_mem_used"] and "* 1048576" in exprs["gpu_mem_used"]
    assert "* 1e-06" in exprs["gpu_clock"] and "SM_CLOCK_HERTZ" in exprs["gpu_clock"]
    assert "GPU_TEMP_CELSIUS" in exprs["gpu_temp"]
    # DCGM answers 0 for a memory sensor that does not exist.
    assert re.search(r"MEMORY_TEMP\{[^}]*\} > 0", exprs["gpu_mem_temp"])


# --- servers outside of OpenStack ----------------------------------------------


def test_a_field_that_a_gpu_does_not_have_is_missing_not_zero():
    usage = gpu_external_guest.parse_usage(
        (
            f"uptime 100.5\ncpu 1000 900\nmemory 1000 250\nroot 200 50\nload 1.25\ndisk 4096 8192\nnetwork 5 6\n"
            f"cpu_temp 41000\ncpu_temp 52500\nenergy 1000000\nenergy 3000000\ngpu 0, {GPU_LINE}, 0x0000000000000004\n"
            "gpu 1, NVIDIA RTX PRO 4000 Blackwell, 0, 1, [N/A], N/A, [Not Supported], [Unknown Error], , -5, 1e9, x, 0x1\n"
            "gpu 2, Tesla K80, 5\n"
        ).encode()
    )
    assert usage["gauges"] == {"memory": 75.0, "disk_usage": 75.0, "load": 1.25, "cpu_temp": 52.5}
    assert usage["counters"]["cpu_energy"] == 4_000_000
    first, second, third = usage["gpus"].values()
    assert (first["gpu_power"], first["gpu_power_limit"], first["gpu_temp"]) == (120.55, 450.0, 61.0)
    assert first["gpu_mem_used"] == 1000 * 1024**2 and first["gpu_mem"] == 4.1
    assert first["gpu_mem_temp"] is None and first["gpu_throttle"] == 100.0
    assert second["gpu_util"] == 0.0 and second["gpu_throttle"] == 0.0
    assert {key for key, value in second.items() if value is not None} == {"gpu_util", "gpu_mem_used", "gpu_throttle"}
    assert {key for key, value in third.items() if value is not None} == {"gpu_util"}
    assert usage["models"] == {0: "NVIDIA GeForce RTX 4090", 1: "NVIDIA RTX PRO 4000 Blackwell", 2: "Tesla K80"}


def test_rates_need_two_samples_of_the_same_start():
    before = {"uptime": 100.0, "cpu_total": 1000, "cpu_idle": 900, "disk_read": 0, "network_rx": 500, "cpu_energy": 0}
    after = {"uptime": 220.0, "cpu_total": 2000, "cpu_idle": 1400, "disk_read": 1_200_000, "network_rx": 400}
    # The network counter went back, for example because a card was replaced.
    assert gpu_external_guest.rates(before, after) == {"disk_read": 10_000.0, "cpu": 50.0}
    assert gpu_external_guest.rates(before, {"uptime": 220.0, "cpu_energy": 12e9}) == {"cpu_power": 100.0}
    assert gpu_external_guest.rates({}, after) == {}
    assert gpu_external_guest.rates(after, before) == {}


@pytest.fixture
def server(world, monkeypatch):
    world.rows = [resident("x", 2, external=True)]
    world.report = {"n": 0}

    async def run(row, address, command, *, stdin, limit):
        n = world.report["n"] = world.report["n"] + 1
        lines = [
            f"uptime {n * 120}",
            f"cpu {n * 1000} {n * 900}",
            "memory 1000 500",
            f"gpu 0, {GPU_LINE}, 0x0",
            "gpu 1, NVIDIA RTX PRO 4000 Blackwell, 10, 100, 24467, 40, 140, 50, [N/A], 200, 400, [N/A], 0x0",
        ]
        return 0, "\n".join(lines).encode()

    monkeypatch.setattr(gpu_external_usage.gpu_resident_ssh, "run_output", run)
    return world


async def sample(world, stamps):
    for stamp in stamps:
        await gpu_external_usage.sample(world.rows[0], now=stamp)


async def test_external_samples_become_graphs_with_gaps_and_models(server):
    await sample(server, [T0, T0 + 60, T0 + 120, T0 + 900])
    assert server.report["n"] == 4  # One scrape per minute.
    metrics = "gpu_power,gpu_power_limit,cpu,load"
    (lane,) = (await ask(metrics))["lanes"]
    assert lane["gpu_models"] == {0: "NVIDIA GeForce RTX 4090", 1: "NVIDIA RTX PRO 4000 Blackwell"}
    assert lane["metrics"]["gpu_power"]["values"][:5] == [160.5, None, None, 160.5, None]
    assert lane["gpu_metrics"][1]["gpu_power_limit"]["values"][0] == 140.0
    assert lane["metrics"]["cpu"]["values"][:4] == [10.0, None, None, 10.0]
    assert lane["metrics"]["load"]["status"] == "not_provided"
    (lane,) = (await ask("gpu_fan,gpu_mem_temp,disk_read"))["lanes"]
    assert lane["metrics"]["gpu_fan"]["status"] == "available"
    assert lane["gpu_metrics"][1]["gpu_fan"] == {"unit": "%", "status": "not_provided", "values": []}
    assert lane["metrics"]["gpu_mem_temp"]["status"] == "not_provided"
    (lane,) = (await ask("gpu_power", start=T0 - 7200, end=T0 - 3600))["lanes"]
    assert lane["metrics"]["gpu_power"]["status"] == "not_collected"
    assert server.queries == []  # Prometheus does not know this server.


async def test_wide_steps_read_averages_that_equal_the_samples(server):
    stamps = range(T0, T0 + 4 * 3600, 120)
    await sample(server, stamps)
    (fine,) = (await ask("gpu_temp", end=T0 + 4 * 3600, step=900))["lanes"]
    (wide,) = (await ask("gpu_temp", end=T0 + 4 * 3600, step=3600))["lanes"]
    assert set(fine["metrics"]["gpu_temp"]["values"]) == {61.0}
    assert wide["metrics"]["gpu_temp"]["values"] == [61.0] * 4
    kinds = [key.split(":")[4] for key in server.backend.data]
    assert kinds.count("mean") <= 2 and "models" in kinds


async def test_a_late_sample_leaves_no_hole_but_an_outage_does(server):
    # 121 s apart drifts past a 120 s slot once; five missing minutes are a real gap.
    await sample(server, [T0 + 110, T0 + 241, T0 + 370])
    await sample(server, [T0 + 900])
    (lane,) = (await ask("gpu_temp", end=T0 + 960, step=120))["lanes"]
    values = lane["metrics"]["gpu_temp"]["values"]
    assert values[:4] == [61.0] * 4
    assert values[4:7] == [None] * 3 and values[7] == 61.0


async def test_samples_from_before_the_update_stay_readable(server):
    chunk = (T0 - 86_400) // gpu_external_usage._CHUNK
    stamp = chunk * gpu_external_usage._CHUNK + 1800
    old = [[stamp, 12.5, 40.0, [[0, 30.0, 20.0], [1, None, None]]], [stamp + 120, None, None, []]]
    server.backend.data[f"afterglow:gpu-external:usage:id-x:{chunk}"] = json.dumps(old)
    for step in (300, 3600):
        (lane,) = (await ask("cpu,gpu_util,gpu_power", start=stamp - 1800, end=stamp + 1800, step=step))["lanes"]
        assert 12.5 in lane["metrics"]["cpu"]["values"]
        assert 30.0 in lane["gpu_metrics"][0]["gpu_util"]["values"]
        assert lane["metrics"]["gpu_power"]["status"] == "not_collected"
    totals, devices = await gpu_external_usage.series(server.rows[0], stamp - 1800, stamp + 1800, 300)
    assert totals["memory"]["series"][0]["value"] == 40.0 and devices[0]["gpu_mem"]["series"][0]["value"] == 20.0


async def test_a_grid_covers_whole_steps_and_stops_now():
    grid = resident_telemetry.Grid(T0 + 10, T0 + 86_400, 300, T0 + 1000)
    assert (grid.start, grid.count, grid.end, grid.closed) == (T0, 4, T0 + 1200, False)
    assert [grid.slot(T0 + n) for n in (-1, 0, 299, 300, 1199, 1200)] == [None, 0, 0, 1, 3, None]


def test_the_longest_window_of_the_calendar_fits():
    assert timedelta(days=14).total_seconds() / 7200 <= resident_telemetry.MAX_POINTS


def test_dcgm_overrides_smi_and_keeps_unavailable_metrics_missing():
    gpu = 'gpu="0",modelName="NVIDIA RTX A6000"'
    output = f"""memory 1000 250
    gpu 0, NVIDIA RTX A6000, 99, 10, 100
    dcgm_begin 1
    dcgm DCGM_FI_DEV_GPU_UTIL_RATIO{{{gpu}}} 0
    dcgm DCGM_FI_DEV_FB_USED_BYTES{{{gpu}}} 1024
    dcgm DCGM_FI_DEV_FB_CAPACITY_BYTES{{{gpu}}} 4096
    dcgm DCGM_FI_DEV_FAN_SPEED{{{gpu}}} 9223372036854775794
    dcgm DCGM_FI_DEV_MEMORY_TEMP{{{gpu}}} 0
    dcgm DCGM_FI_DEV_SM_CLOCK_HERTZ{{{gpu}}} 1200000000
    dcgm DCGM_FI_DEV_CLOCKS_EVENT_REASONS{{{gpu}}} 128
    dcgm DCGM_FI_DEV_GPU_TEMP{{{gpu},GPU_I_ID="0"}} 50
    """
    output = "\n".join(line.strip() for line in output.splitlines()).encode()
    usage = gpu_external_guest.parse_usage(output)
    assert usage["models"] == {0: "NVIDIA RTX A6000"}
    assert usage["gauges"]["memory"] == 75
    assert usage["gpus"][0] == {
        "gpu_util": 0,
        "gpu_mem_used": 1024,
        "gpu_mem_total": 4096,
        "gpu_mem": 25,
        "gpu_clock": 1200,
        "gpu_throttle": 100,
    }
    assert "gpu_mem" not in gpu_external_guest.parse_usage(output, unified=True)["gpus"][0]
