"""History of what resident instances measure, for the graphs of the booking calendar.

One Prometheus query per metric covers every instance of the domain, and each answer is an array on a fixed time grid:
``values[i]`` is the average of ``[start + i * step, start + (i + 1) * step)``, or ``None`` where nothing was collected.
Missing values are never replaced: the status says whether the machine does not provide them or nobody collected them.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from datetime import datetime
from typing import Any

from fastapi import HTTPException

from app.services import cache, gpu_resident_capabilities
from app.services.prom_query import PromBadQuery, PromUnavailable, is_safe_label_value, query_range_multi

_logger = logging.getLogger(__name__)

# Unit, and how the GPUs of one machine become one value.
GPU_METRICS: dict[str, tuple[str, str]] = {
    "gpu_util": ("%", "mean"),
    "gpu_mem": ("%", "mean"),
    "gpu_mem_used": ("B", "sum"),
    "gpu_mem_total": ("B", "sum"),
    "gpu_power": ("W", "sum"),
    "gpu_power_limit": ("W", "sum"),
    "gpu_temp": ("°C", "max"),
    "gpu_mem_temp": ("°C", "max"),
    "gpu_clock": ("MHz", "mean"),
    "gpu_mem_clock": ("MHz", "mean"),
    "gpu_fan": ("%", "max"),
    # Share of the time in which power or heat held the clock down.
    "gpu_throttle": ("%", "max"),
}
MACHINE_METRICS: dict[str, str] = {
    "cpu": "%",
    "memory": "%",
    "disk_usage": "%",
    "disk_read": "B/s",
    "disk_write": "B/s",
    "network_rx": "B/s",
    "network_tx": "B/s",
    "load": "",
    "cpu_temp": "°C",
    "cpu_power": "W",
}
METRICS = (*GPU_METRICS, *MACHINE_METRICS)
UNITS = {**{key: unit for key, (unit, _) in GPU_METRICS.items()}, **MACHINE_METRICS}
# A virtual machine has no sensors, and an exporter serves these only when the hardware or its counters file has them.
_OPTIONAL = frozenset({"gpu_power_limit", "gpu_mem_temp", "gpu_fan", "gpu_throttle", "cpu_temp", "cpu_power"})
STEPS = (60, 120, 300, 900, 1800, 3600, 7200)
MAX_POINTS = 400
MAX_METRICS = 4  # For the whole domain; one instance may ask for everything.
_CONCURRENCY = 4
_MIB = 1024 * 1024


def _expr(metric: str, sel: str) -> str:
    """The metrics that only this module reads; both generations of DCGM counter names."""
    from app.api.compute.instance_metrics import metric_expr

    def gpu(old: str, new: str, *, old_factor: float = 1, new_factor: float = 1, above: str = "") -> str:
        parts = []
        for name, factor in ((old, old_factor), (new, new_factor)):
            scale = "" if factor == 1 else f" * {factor}"
            parts.append(f"(avg by (instance_id, gpu) ({name}{{{sel}}}{above}){scale})")
        return " or ".join(parts)

    match metric:
        case "gpu_mem_used":
            return gpu("DCGM_FI_DEV_FB_USED", "DCGM_FI_DEV_FB_USED_BYTES", old_factor=_MIB)
        case "gpu_mem_total":
            used, free, held = (f"DCGM_FI_DEV_FB_{part}{{{sel}}}" for part in ("USED", "FREE", "RESERVED"))
            return (
                f"(avg by (instance_id, gpu) ({used} + {free} + ({held} or {used} * 0)) * {_MIB}) "
                f"or (avg by (instance_id, gpu) (DCGM_FI_DEV_FB_CAPACITY_BYTES{{{sel}}}))"
            )
        case "gpu_power":
            return gpu("DCGM_FI_DEV_POWER_USAGE", "DCGM_FI_DEV_BOARD_POWER_WATTS")
        case "gpu_power_limit":
            return gpu("DCGM_FI_DEV_POWER_MGMT_LIMIT", "DCGM_FI_DEV_BOARD_POWER_LIMIT_ENFORCED_WATTS", above=" > 0")
        case "gpu_mem_temp":
            # DCGM answers 0 for a GPU without a memory sensor.
            return gpu("DCGM_FI_DEV_MEMORY_TEMP", "DCGM_FI_DEV_MEMORY_TEMP_CELSIUS", above=" > 0")
        case "gpu_clock":
            return gpu("DCGM_FI_DEV_SM_CLOCK", "DCGM_FI_DEV_SM_CLOCK_HERTZ", new_factor=1e-06)
        case "gpu_mem_clock":
            return gpu("DCGM_FI_DEV_MEM_CLOCK", "DCGM_FI_DEV_MEMORY_CLOCK_HERTZ", new_factor=1e-06)
        case "gpu_fan":
            return gpu("DCGM_FI_DEV_FAN_SPEED", "DCGM_FI_DEV_FAN_SPEED_RATIO", new_factor=100)
        case "gpu_throttle":
            # Bits 2 and 3 (power cap, hardware slowdown) and 5 to 7 (heat, power brake) of the clock event reasons.
            def held_down(name: str) -> str:
                bits = f"(floor({name}{{{sel}}} / 4) % 4) + (floor({name}{{{sel}}} / 32) % 8)"
                return f"(avg by (instance_id, gpu) (clamp_max({bits}, 1)) * 100)"

            return " or ".join(
                map(held_down, ("DCGM_FI_DEV_CLOCK_THROTTLE_REASONS", "DCGM_FI_DEV_CLOCKS_EVENT_REASONS"))
            )
        case "load":
            return f"avg by (instance_id) (node_load1{{{sel}}})"
        case "cpu_temp":
            chips = f'node_hwmon_chip_names{{{sel},chip_name=~"coretemp|k10temp|zenpower|cpu_thermal"}}'
            return f"max by (instance_id) (node_hwmon_temp_celsius{{{sel}}} * on (instance, chip) group_left {chips})"
        case "cpu_power":
            return f"sum by (instance_id) (rate(node_rapl_package_joules_total{{{sel}}}[2m]))"
        case _:
            return metric_expr(metric, sel, per_gpu=metric in GPU_METRICS)


class Grid:
    """Equal steps from ``start``. The last one may still be running."""

    def __init__(self, start: int, end: int, step: int, now: int):
        self.step = step
        self.start = start // step * step
        self.count = max(0, -(-(min(end, now) - self.start) // step))
        self.end = self.start + self.count * step
        self.closed = self.end + 600 < now

    def slot(self, stamp: float) -> int | None:
        index = int(stamp - self.start) // self.step
        return index if stamp >= self.start and index < self.count else None


async def _query(expr: str, grid: Grid) -> list[list[Any]]:
    """[instance, gpu, values] of every series, shared by everyone who looks at the same part of the calendar."""

    async def read() -> list[list[Any]]:
        # Averages of samples inside each step, so that a coarse step does not show one accidental moment.
        inner = max(60, grid.step // 6)
        rows = await query_range_multi(
            f"avg_over_time(({expr})[{grid.step}s:{inner}s])",
            start_ts=grid.start + grid.step,
            end_ts=grid.end,
            step_s=grid.step,
        )
        result = []
        for labels, samples in rows:
            values: list[float | None] = [None] * grid.count
            for stamp, value in samples:
                slot = grid.slot(stamp - grid.step)
                if slot is not None:
                    values[slot] = round(value, 1)
            result.append([labels.get("instance_id"), labels.get("gpu"), values])
        return result

    digest = hashlib.sha256(expr.encode()).hexdigest()[:32]
    key = f"afterglow:resident-telemetry:{digest}:{grid.start}:{grid.count}:{grid.step}"
    return await cache.cached_call(key, 3600 if grid.closed else 45, read)


def entry(metric: str, values: list[float | None], missing: str) -> dict[str, Any]:
    found = any(value is not None for value in values)
    return {"unit": UNITS[metric], "status": "available" if found else missing, "values": values if found else []}


def aggregate(metric: str, devices: list[list[float | None]], expected: int, count: int) -> list[float | None]:
    """One value of several GPUs. A sum is only a sum when every GPU was measured."""
    how = GPU_METRICS[metric][1]
    result: list[float | None] = []
    for slot in range(count):
        found = [values[slot] for values in devices if values[slot] is not None]
        if not found or (how == "sum" and len(found) < expected):
            result.append(None)
        elif how == "sum":
            result.append(round(sum(found), 1))
        else:
            result.append(round(max(found) if how == "max" else sum(found) / len(found), 1))
    return result


async def _prometheus(metric: str, instances: list[str], grid: Grid) -> tuple[dict[str, dict[str, list]], str]:
    """Per instance and GPU label ("" for the machine) the values, and the status of whatever is missing."""
    from app.api.compute.instance_metrics import libvirt_expr

    def selector(names: list[str]) -> str:
        return f'instance_id=~"{"|".join(names)}"'

    found: dict[str, dict[str, list]] = {}
    try:
        rows = await _query(_expr(metric, selector(instances)), grid)
        rest = sorted(set(instances) - {row[0] for row in rows if any(value is not None for value in row[2])})
        fallback = libvirt_expr(metric, selector(rest)) if rest else None
        if fallback:
            rows = [*rows, *await _query(fallback, grid)]
    except (PromUnavailable, PromBadQuery):
        _logger.warning("Resident telemetry could not be read (metric=%s)", metric)
        return {}, "unavailable"
    for instance, gpu, values in rows:
        label = gpu if metric in GPU_METRICS else ""
        if instance and label is not None:
            found.setdefault(instance, {}).setdefault(label, values)
    return found, "not_provided" if metric in _OPTIONAL else "not_collected"


def _chosen(metrics: str, one: bool) -> list[str]:
    keys = list(dict.fromkeys(key.strip() for key in metrics.split(",") if key.strip()))
    if not keys or any(key not in UNITS for key in keys) or (not one and len(keys) > MAX_METRICS):
        raise HTTPException(422, "gpu_resident_metric_invalid")
    return keys


async def history(
    principal: dict, *, starts_at: datetime, ends_at: datetime, step: int, metrics: str, resident_id: str | None = None
) -> dict[str, Any]:
    from app.services import gpu_external_usage, gpu_resident

    keys = _chosen(metrics, resident_id is not None)
    start, end = int(starts_at.timestamp()), int(ends_at.timestamp())
    if step not in STEPS or end <= start or (end - start) / step > MAX_POINTS:
        raise HTTPException(422, "gpu_reservation_window_invalid")
    rows, servers = await gpu_resident.timeline_rows(principal)
    if resident_id is not None:
        rows = [row for row in rows if row.resident_id == resident_id]
        if not rows:
            raise HTTPException(404, "gpu_resident_not_found")
    grid = Grid(start, end, step, int(time.time()))
    lanes = {
        row.resident_id: {
            "resident_id": row.resident_id,
            "gpu_count": row.gpu_count,
            "gpu_models": {},
            "metrics": {},
            "gpu_metrics": {},
        }
        for row in rows
    }
    external = [row for row in rows if gpu_resident_capabilities.is_external(row)]
    inside = [row for row in rows if row not in external and is_safe_label_value(servers[row.resident_id])]
    gate = asyncio.Semaphore(_CONCURRENCY)

    def put(row, metric: str, devices: dict[int, list], machine: list, missing: str) -> None:
        lane = lanes[row.resident_id]
        if metric in GPU_METRICS:
            machine = aggregate(metric, list(devices.values()), row.gpu_count, grid.count)
            # One GPU has its own line in the calendar too.
            if row.gpu_count > 0:
                for index in range(row.gpu_count):
                    lane["gpu_metrics"].setdefault(index, {})[metric] = entry(metric, devices.get(index, []), missing)
        lane["metrics"][metric] = entry(metric, machine, missing)

    async def from_prometheus(metric: str) -> None:
        async with gate:
            found, missing = await _prometheus(metric, sorted({servers[row.resident_id] for row in inside}), grid)
        for row in inside:
            series = found.get(servers[row.resident_id], {})
            devices = {int(label): values for label, values in series.items() if label.isdecimal()}
            if row.gpu_count > 1:
                devices = {index: values for index, values in devices.items() if index < row.gpu_count}
            put(row, metric, devices, series.get("", []), missing)

    async def from_samples(row) -> None:
        async with gate:
            found = await gpu_external_usage.history(row, keys, grid)
        lanes[row.resident_id]["gpu_models"] = found.models
        if found.memory_split is not None:
            missing = "not_provided" if found.sampled else "not_collected"
            lanes[row.resident_id]["memory_split"] = {
                part: {"unit": "B", "status": "available" if values else missing, "values": values}
                for part, values in found.memory_split.items()
            }
        for metric in keys:
            put(row, metric, found.devices.get(metric, {}), found.machine.get(metric, []), found.missing(metric))

    await asyncio.gather(
        *(from_prometheus(metric) for metric in (keys if inside and grid.count else [])),
        *(from_samples(row) for row in external),
    )
    for lane in lanes.values():
        for metric in keys:  # Nothing could be asked, for example about a part of the calendar that has not come yet.
            lane["metrics"].setdefault(metric, entry(metric, [], "not_collected"))
    return {"start": grid.start, "step_s": step, "count": grid.count, "lanes": list(lanes.values())}
