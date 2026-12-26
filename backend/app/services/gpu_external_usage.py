"""Usage of servers outside of OpenStack, which no Prometheus scrapes.

The worker reads it over the same SSH path every two minutes and keeps it in the shared cache for as long as the timeline
goes back. A server without a sample has a gap; nothing is guessed.
"""

import asyncio
import json
import logging
import time

from app.services import cache, gpu_external_guest, gpu_resident_ssh

LOG = logging.getLogger(__name__)
INTERVAL = 120
_CHUNK = 6 * 3600
_TTL = 15 * 24 * 3600
_METRICS = ("gpu_util", "gpu_mem", "cpu", "memory")
_sampled: dict[str, tuple[float, list | None]] = {}


def _key(resident_id: str, chunk: int) -> str:
    return f"afterglow:gpu-external:usage:{resident_id}:{chunk}"


async def _chunk(resident_id: str, chunk: int) -> list[list]:
    try:
        stored = await cache.get_backend().get(_key(resident_id, chunk))
        return json.loads(stored) if stored else []
    except Exception:
        return []


async def sample(resident, now: float | None = None) -> None:
    """Best effort: a server whose usage cannot be read is still managed."""
    clock = time.time() if now is None else now
    last, counters = _sampled.get(resident.resident_id, (0.0, None))
    if clock - last < INTERVAL:
        return
    try:
        status, output = await gpu_resident_ssh.run_output(
            resident, resident.floating_ip, gpu_external_guest.USAGE, stdin="", limit=gpu_external_guest.MAX_OUTPUT
        )
    except gpu_resident_ssh.ManagementSshError:
        return
    usage = gpu_external_guest.parse_usage(output) if status == 0 else {"cpu": None, "memory": None, "gpus": {}}
    _sampled[resident.resident_id] = (clock, usage["cpu"])
    cpu = None
    if usage["cpu"] and counters and usage["cpu"][0] > counters[0] and usage["cpu"][1] >= counters[1]:
        total = usage["cpu"][0] - counters[0]
        cpu = round(max(0.0, 100 * (1 - (usage["cpu"][1] - counters[1]) / total)), 1)
    chunk = int(clock) // _CHUNK
    rows = await _chunk(resident.resident_id, chunk)
    rows.append([int(clock), cpu, usage["memory"], [[index, *values] for index, values in usage["gpus"].items()]])
    try:
        await cache.get_backend().set(_key(resident.resident_id, chunk), json.dumps(rows), _TTL)
    except Exception:
        LOG.warning("Usage of an external server could not be stored (resident=%s)", resident.resident_id)


def _entry(samples: list[tuple[int, float]], step: int) -> dict:
    buckets: dict[int, list[float]] = {}
    for stamp, value in samples:
        buckets.setdefault(stamp // step * step, []).append(value)
    series = [{"ts": stamp, "value": round(sum(items) / len(items), 1)} for stamp, items in sorted(buckets.items())]
    return {"series": series, "unit": "%", "status": "available" if series else "not_collected"}


async def series(resident, start: int, end: int, step: int) -> tuple[dict, dict]:
    """The same shape as the Prometheus series of the timeline: per metric, and per GPU and metric."""
    step = max(step, INTERVAL)
    chunks = await asyncio.gather(
        *(_chunk(resident.resident_id, number) for number in range(start // _CHUNK, end // _CHUNK + 1))
    )
    rows = [row for chunk in chunks for row in chunk if start <= row[0] <= end]
    devices: dict[int, dict[str, list]] = {
        index: {"gpu_util": [], "gpu_mem": []} for index in range(resident.gpu_count)
    }
    values: dict[str, list] = {metric: [] for metric in _METRICS}
    for stamp, cpu, memory, gpus in rows:
        found: dict[str, list[float]] = {"gpu_util": [], "gpu_mem": []}
        for index, util, mem in gpus:
            for metric, value in (("gpu_util", util), ("gpu_mem", mem)):
                if value is not None and index in devices:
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
