"""Usage of servers outside of OpenStack, which no Prometheus scrapes.

The worker reads it over the same SSH path every minute and keeps it in the shared cache for as long as the timeline
goes back. A server without a sample has a gap; nothing is guessed.

Samples are kept twice: every one of them in pieces of six hours, and averages of half an hour in pieces of a day, so that
a calendar of weeks does not read thousands of samples.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field

from app.services import cache, gpu_external_guest, gpu_resident_ssh

LOG = logging.getLogger(__name__)
INTERVAL = 60
_CHUNK = 6 * 3600
_DAY = 24 * 3600
_AVERAGE = 1800
_TTL = 15 * 24 * 3600
_METRICS = ("gpu_util", "gpu_mem", "cpu", "memory")
# Positions in a stored row: [time, [machine], [[index, gpu...], ...]]. Only ever append; a shorter row is an older one.
_MACHINE = (
    "cpu",
    "memory",
    "disk_usage",
    "disk_read",
    "disk_write",
    "network_rx",
    "network_tx",
    "load",
    "cpu_temp",
    "cpu_power",
    "memory_gpu",
    "memory_system",
    "memory_total",
)
_GPU = (
    "gpu_util",
    "gpu_mem",
    "gpu_mem_used",
    "gpu_mem_total",
    "gpu_power",
    "gpu_power_limit",
    "gpu_temp",
    "gpu_mem_temp",
    "gpu_clock",
    "gpu_mem_clock",
    "gpu_fan",
    "gpu_throttle",
)
_sampled: dict[str, tuple[float, dict[str, float]]] = {}


def _key(resident_id: str, kind: str, number: int | str) -> str:
    return f"afterglow:gpu-external:usage2:{resident_id}:{kind}:{number}"


async def _stored(key: str, empty):
    try:
        stored = await cache.get_backend().get(key)
        return json.loads(stored) if stored else empty
    except Exception:
        return empty


async def _store(key: str, value) -> None:
    await cache.get_backend().set(key, json.dumps(value, separators=(",", ":")), _TTL)


async def _chunk(resident_id: str, chunk: int) -> list[list]:
    """The samples of six hours, with those that were stored before GPUs had more than two values."""
    old, new = await asyncio.gather(
        _stored(f"afterglow:gpu-external:usage:{resident_id}:{chunk}", []),
        _stored(_key(resident_id, "all", chunk), []),
    )
    return [[stamp, [cpu, memory], gpus] for stamp, cpu, memory, gpus in old] + new


def _mean(rows: list[list], stamp: int) -> list:
    """One row with the averages of several; a value that no row has stays missing."""

    def column(lists: list[list], size: int) -> list:
        result = []
        for position in range(size):
            found = [items[position] for items in lists if len(items) > position and items[position] is not None]
            result.append(round(sum(found) / len(found), 1) if found else None)
        return result

    devices: dict[int, list[list]] = {}
    for _, _, gpus in rows:
        for index, *values in gpus:
            devices.setdefault(index, []).append(values)
    return [
        stamp,
        column([machine for _, machine, _ in rows], len(_MACHINE)),
        [[index, *column(lists, len(_GPU))] for index, lists in sorted(devices.items())],
    ]


def _averages(rows: list[list]) -> dict[int, list]:
    buckets: dict[int, list[list]] = {}
    for row in rows:
        buckets.setdefault(row[0] // _AVERAGE * _AVERAGE, []).append(row)
    return {stamp: _mean(items, stamp) for stamp, items in buckets.items()}


async def hardware(resident_id: str, inspected: dict | None) -> dict | None:
    """What the server has: what it last reported while being monitored, over what was seen when it was looked at.

    Servers that were registered before the inspection asked for sizes get them this way, without being checked again.
    """
    measured = await _stored(_key(resident_id, "hardware", 0), {})
    found = {**(inspected or {}), **{key: value for key, value in measured.items() if value is not None}}
    return found or None


async def sample(resident, now: float | None = None) -> None:
    """Best effort: a server whose usage cannot be read is still managed."""
    clock = time.time() if now is None else now
    last, counters = _sampled.get(resident.resident_id, (0.0, {}))
    if clock - last < INTERVAL:
        return
    try:
        status, output = await gpu_resident_ssh.run_output(
            resident,
            resident.floating_ip,
            gpu_external_guest.USAGE,
            stdin="",
            limit=gpu_external_guest.MAX_USAGE_OUTPUT,
        )
    except (gpu_resident_ssh.ManagementSshError, TimeoutError):
        return
    usage = gpu_external_guest.parse_usage(output if status == 0 else b"", unified=_unified(resident))
    _sampled[resident.resident_id] = (clock, usage["counters"])
    machine = {**usage["gauges"], **gpu_external_guest.rates(counters, usage["counters"])}
    stamp = int(clock)
    chunk = stamp // _CHUNK
    rows = await _chunk(resident.resident_id, chunk)
    row = [
        stamp,
        [machine.get(name) for name in _MACHINE],
        [[index, *(values.get(name) for name in _GPU)] for index, values in sorted(usage["gpus"].items())],
    ]
    day = _key(resident.resident_id, "mean", stamp // _DAY)
    means = {item[0]: item for item in await _stored(day, [])}
    current = stamp // _AVERAGE * _AVERAGE
    # Also what is missing: the time before this worker kept averages, or before it was restarted.
    means.update({at: item for at, item in _averages([*rows, row]).items() if at == current or at not in means})
    try:
        await _store(_key(resident.resident_id, "all", chunk), [*rows, row])
        await _store(day, [means[at] for at in sorted(means)])
        if any(value is not None for value in usage["hardware"].values()):
            await _store(_key(resident.resident_id, "hardware", 0), usage["hardware"])
        if usage["models"]:
            await _store(_key(resident.resident_id, "models", 0), usage["models"])
    except Exception:
        LOG.warning("Usage of an external server could not be stored (resident=%s)", resident.resident_id)


async def _rows(resident_id: str, start: int, end: int, step: int) -> list[list]:
    """Rows of [start, end): averages for wide steps, and the samples themselves where there are no averages."""
    pieces = list(range(start // _CHUNK, (end - 1) // _CHUNK + 1))
    rows: list[list] = []
    if step >= _AVERAGE:
        days = await asyncio.gather(
            *(_stored(_key(resident_id, "mean", day), []) for day in range(start // _DAY, (end - 1) // _DAY + 1))
        )
        rows = [row for day in days for row in day]
        covered = {row[0] // _CHUNK for row in rows}
        pieces = [piece for piece in pieces if piece not in covered]
    for chunk in await asyncio.gather(*(_chunk(resident_id, piece) for piece in pieces)):
        rows.extend(chunk)
    return sorted((row for row in rows if start <= row[0] < end), key=lambda row: row[0])


@dataclass
class History:
    models: dict[int, str]
    machine: dict[str, list[float | None]] = field(default_factory=dict)
    devices: dict[str, dict[int, list[float | None]]] = field(default_factory=dict)
    asked: set[str] = field(default_factory=set)
    # Only for one pool shared by CPU and GPU: bytes held by GPU processes, by everything else, and the pool.
    memory_split: dict[str, list[float | None]] | None = None
    sampled: bool = False

    def missing(self, metric: str) -> str:
        """The server was asked for it and had no answer, or nobody asked."""
        return "not_provided" if metric in self.asked else "not_collected"


def _unified(resident) -> bool:
    return (getattr(resident, "instance_request", None) or {}).get("memory_kind") == "unified"


async def history(resident, metrics: list[str], grid) -> History:
    models = await _stored(_key(resident.resident_id, "models", 0), {})
    result = History({int(index): name for index, name in models.items() if int(index) < resident.gpu_count})
    if not grid.count:
        return result
    rows = await _rows(resident.resident_id, grid.start, grid.end, grid.step)

    def series(samples: list[tuple[int, float]]) -> list[float | None]:
        slots: list[list[float]] = [[] for _ in range(grid.count)]
        for stamp, value in samples:
            if (slot := grid.slot(stamp)) is not None:
                slots[slot].append(value)
        values = [round(sum(items) / len(items), 1) if items else None for items in slots]
        # A sample every two minutes drifts past a slot of two minutes now and then. One empty slot between
        # two measured ones is that drift, not an outage.
        for slot in range(1, len(values) - 1):
            before, after = values[slot - 1], values[slot + 1]
            if grid.step == 120 and not slots[slot] and slots[slot - 1] and slots[slot + 1]:
                values[slot] = round((before + after) / 2, 1)
        return values

    result.sampled = bool(rows)
    if "memory" in metrics and (_unified(resident) or any(map(gpu_external_guest.unified_gpu, models.values()))):
        result.memory_split = {}
        for part in ("gpu", "system", "total"):
            position = _MACHINE.index(f"memory_{part}")
            found = [
                (stamp, machine[position])
                for stamp, machine, _ in rows
                if len(machine) > position and machine[position] is not None
            ]
            result.memory_split[part] = series(found) if found else []

    for metric in metrics:
        if metric in gpu_external_guest.GPU_MEMORY_METRICS and _unified(resident):
            result.asked.add(metric)
            continue
        if metric in _MACHINE:
            position = _MACHINE.index(metric)
            values = [(stamp, machine[position]) for stamp, machine, _ in rows if len(machine) > position]
            found = [(stamp, value) for stamp, value in values if value is not None]
            if found:
                result.machine[metric] = series(found)
            # The first sample after a start has no rates yet, so one empty answer proves nothing.
            elif len(values) > 1:
                result.asked.add(metric)
        else:
            position = _GPU.index(metric)
            devices: dict[int, list[tuple[int, float]]] = {}
            for stamp, _, gpus in rows:
                for index, *values in gpus:
                    if index < resident.gpu_count and len(values) > position:
                        result.asked.add(metric)
                        if values[position] is not None:
                            devices.setdefault(index, []).append((stamp, values[position]))
            result.devices[metric] = {index: series(samples) for index, samples in devices.items()}
    return result


def _entry(samples: list[tuple[int, float]], step: int) -> dict:
    buckets: dict[int, list[float]] = {}
    for stamp, value in samples:
        buckets.setdefault(stamp // step * step, []).append(value)
    series = [{"ts": stamp, "value": round(sum(items) / len(items), 1)} for stamp, items in sorted(buckets.items())]
    return {"series": series, "unit": "%", "status": "available" if series else "not_collected"}


async def series(resident, start: int, end: int, step: int) -> tuple[dict, dict]:
    """The same shape as the Prometheus series of the timeline: per metric, and per GPU and metric."""
    step = max(step, INTERVAL)
    rows = await _rows(resident.resident_id, start, end + 1, step)
    devices: dict[int, dict[str, list]] = {
        index: {"gpu_util": [], "gpu_mem": []} for index in range(resident.gpu_count)
    }
    values: dict[str, list] = {metric: [] for metric in _METRICS}
    shared = _unified(resident)
    for stamp, (cpu, memory, *_), gpus in rows:
        found: dict[str, list[float]] = {"gpu_util": [], "gpu_mem": []}
        for index, util, mem, *_ in gpus:
            for metric, value in (("gpu_util", util), ("gpu_mem", mem)):
                if value is not None and index in devices and not (shared and metric == "gpu_mem"):
                    found[metric].append(value)
                    devices[index][metric].append((stamp, value))
        for metric, items in found.items():
            if items:
                values[metric].append((stamp, sum(items) / len(items)))
        for metric, value in (("cpu", cpu), ("memory", memory)):
            if value is not None:
                values[metric].append((stamp, value))
    totals = {metric: _entry(samples, step) for metric, samples in values.items()}
    per_gpu = {
        index: {metric: _entry(samples, step) for metric, samples in metrics.items()}
        for index, metrics in devices.items()
    }
    return totals, per_gpu if resident.gpu_count > 1 else {}
