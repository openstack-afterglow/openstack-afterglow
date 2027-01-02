"""Afterglow-owned DCGM on external hosts; no Prometheus targets or new network path."""

import asyncio
import logging
import random
import re
from pathlib import Path

from sqlalchemy import select

from app.models.db import GpuResidentInstance
from app.services import gpu_resident_ssh
from app.services.gpu_resident_capabilities import EXTERNAL
from app.services.work_dispatcher import DispatcherUnavailable, checkpoint

KEY = "dcgm"
SCRIPT = (Path(__file__).parents[1] / "data" / "install-external-dcgm.sh").read_text()
LOG = logging.getLogger(__name__)
REASONS = frozenset(
    {
        "apt_failed",
        "busy",
        "metrics_unavailable",
        "operation_failed",
        "ownership_conflict",
        "package_conflict",
        "package_layout",
        "partial_install",
        "prerequisites",
        "repo_missing",
        "service_conflict",
        "ssh_failed",
        "unsupported_os",
    }
)


def dto(row) -> dict:
    return row.instance_request.get(KEY) or {"state": "not_installed", "reason": None}


def set_state(row, state: str, reason: str | None = None) -> None:
    row.instance_request = {**row.instance_request, KEY: {"state": state, "reason": reason}}


async def run(row, mode: str) -> str:
    # Pass only a fixed script and the UUID; never interpolate IPs or package names into a root command.
    command = gpu_resident_ssh.root_script(SCRIPT, mode, row.resident_id)
    try:
        status, output = await gpu_resident_ssh.run_output(
            row, row.floating_ip, command, stdin="", limit=128, before=checkpoint, timeout=195
        )
    except (gpu_resident_ssh.ManagementSshError, TimeoutError):
        return "ssh_failed"
    token = output.decode("ascii", "replace").strip()
    if status == 0 and token == ("installed" if mode == "install" else "removed"):
        return token
    return token if status != 0 and token in REASONS else "operation_failed"


async def tick() -> None:
    from app.services import gpu_reservations as base

    predicate = (
        GpuResidentInstance.management == EXTERNAL,
        GpuResidentInstance.status == "ready",
        GpuResidentInstance.instance_request[KEY]["state"].as_string() == "queued",
    )
    async with base._storage() as session:
        ids = list((await session.scalars(select(GpuResidentInstance.resident_id).where(*predicate).limit(16))).all())

    async def work(resident_id: str) -> None:
        async with base._storage() as session:
            # Share the row lock with disconnect/recheck/settings. A late install cannot outlive a normal disconnect.
            row = await session.scalar(
                select(GpuResidentInstance)
                .where(GpuResidentInstance.resident_id == resident_id, *predicate)
                .with_for_update()
            )
            if row is None:
                return
            result = await run(row, "install")
            set_state(
                row, "installed" if result == "installed" else "blocked", None if result == "installed" else result
            )
            await session.commit()

    # Keep a slow APT transaction separate from booking grants, revocations and sampling.
    for index in range(0, len(ids), 4):
        await asyncio.gather(*(work(resident_id) for resident_id in ids[index : index + 4]))


async def worker_loop() -> None:
    while True:
        try:
            await tick()
        except DispatcherUnavailable:
            raise
        except Exception:
            LOG.exception("External DCGM installation cycle failed")
        await asyncio.sleep(random.uniform(13, 17))


# DCGM's older gauges and their newer SI equivalents; apply the same units as resident Prometheus history.
_MIB = 1024 * 1024
_FIELDS = {
    "gpu_util": (("GPU_UTIL", 1), ("GPU_UTIL_RATIO", 100)),
    "gpu_power": (("POWER_USAGE", 1), ("BOARD_POWER_WATTS", 1)),
    "gpu_power_limit": (("POWER_MGMT_LIMIT", 1), ("BOARD_POWER_LIMIT_ENFORCED_WATTS", 1)),
    "gpu_temp": (("GPU_TEMP", 1), ("GPU_TEMP_CELSIUS", 1)),
    "gpu_mem_temp": (("MEMORY_TEMP", 1), ("MEMORY_TEMP_CELSIUS", 1)),
    "gpu_clock": (("SM_CLOCK", 1), ("SM_CLOCK_HERTZ", 1e-6)),
    "gpu_mem_clock": (("MEM_CLOCK", 1), ("MEMORY_CLOCK_HERTZ", 1e-6)),
    "gpu_fan": (("FAN_SPEED", 1), ("FAN_SPEED_RATIO", 100)),
    "gpu_throttle": (("CLOCK_THROTTLE_REASONS", 1), ("CLOCKS_EVENT_REASONS", 1)),
}
_NAMES = {name for pairs in _FIELDS.values() for name, _ in pairs} | {
    "FB_USED",
    "FB_FREE",
    "FB_RESERVED",
    "FB_USED_BYTES",
    "FB_CAPACITY_BYTES",
}
_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_SAMPLE = re.compile(rf"^DCGM_FI_DEV_([A-Z0-9_]+)\{{(.*)\}}\s+({_NUMBER})(?:\s+\d+)?\s*$")
_LABEL = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"(?:,|$)')


def parse(lines: list[str], *, unified: bool) -> tuple[dict, dict]:
    from app.services import gpu_external_guest as guest

    raw: dict[int, dict[str, float]] = {}
    models: dict[int, str] = {}
    for line in lines:
        match = _SAMPLE.fullmatch(line)
        if not match or match[1] not in _NAMES:
            continue
        labels = dict(_LABEL.findall(match[2]))
        index = labels.get("gpu", "")
        # Do not merge MIG instance counters into the physical device history.
        if not re.fullmatch(r"\d{1,2}", index) or "GPU_I_ID" in labels or "GPU_I_PROFILE" in labels:
            continue
        gpu = int(index)
        if gpu >= guest.MAX_GPUS:
            continue
        if label := guest._label(labels.get("modelName", "")):
            models[gpu] = label
        point = raw.setdefault(gpu, {})
        value = float(match[3])
        # DCGM blank/not-supported values are 32- or 64-bit signed integer sentinels.
        if 0 <= value < 2**53 and not 2147483632 <= value <= 2147483647:
            point.setdefault(match[1], value)
    gpus = {}
    for gpu, point in raw.items():
        values = gpus[gpu] = {}
        for key, names in _FIELDS.items():
            for name, scale in names:
                if name not in point:
                    continue
                value = point[name] * scale
                if key in {"gpu_power_limit", "gpu_mem_temp"} and value <= 0:
                    continue
                if key in {"gpu_util", "gpu_fan"} and value > 100:
                    continue
                if key == "gpu_throttle":
                    if not value.is_integer():
                        continue
                    value = 100.0 if int(value) & guest._HELD_DOWN else 0.0
                values[key] = value
                break
        if not unified and not guest.unified_gpu(models.get(gpu, "")):
            used, total = point.get("FB_USED_BYTES"), point.get("FB_CAPACITY_BYTES")
            if "FB_USED" in point:
                used = point["FB_USED"] * _MIB
                if "FB_FREE" in point:
                    total = (point["FB_USED"] + point["FB_FREE"] + point.get("FB_RESERVED", 0)) * _MIB
            values.update(gpu_mem_used=used, gpu_mem_total=total)
            if used is not None and total is not None:
                values["gpu_mem"] = guest._percent(used, total)
    return gpus, models
