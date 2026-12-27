"""Advisory CPU facts reported by a host-key verified guest, not the hypervisor."""

from __future__ import annotations

import json
import re
from datetime import datetime

from sqlalchemy import select

from app.models.db import GpuResidentInstance
from app.services import gpu_reservations as base
from app.services import gpu_resident_ssh

KEY = "_guest_cpu"
# A generic CPU label is not a hardware model (including common QEMU/KVM aliases).
_GENERIC = re.compile(
    r"qemu|kvm|virtual|generic|unknown|common kvm|standard pc|cpu version|^(?:x86|aarch64|armv[78]|host|default)\b",
    re.I,
)


def parse(output: bytes) -> dict:
    entries = json.loads(output)["lscpu"]
    facts = {item["field"].rstrip(":"): item["data"] for item in entries}
    model = facts.get("Model name")
    if isinstance(model, str):
        model = " ".join(model.split())
    if not isinstance(model, str) or not model or len(model) > 160 or not model.isprintable() or _GENERIC.search(model):
        model = None

    def count(name: str) -> int | None:
        value = facts.get(name)
        if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,4}", value):
            return int(value)
        return None

    sockets, cores = count("Socket(s)"), count("Core(s) per socket")
    total = sockets * cores if sockets and cores else None
    return {"model": model, "cores": total if total and total <= 65536 else None}


def dto(row: GpuResidentInstance) -> dict | None:
    observed = row.instance_request.get(KEY)
    if not isinstance(observed, dict):
        return None
    return {"model": observed.get("model"), "cores": observed.get("cores")}


async def observe(row: GpuResidentInstance, now: datetime) -> None:
    """Read unprivileged CPU topology at most daily; failed reads are retried after an hour."""
    if not row.ssh_host_key or not row.floating_ip:
        return
    known = row.instance_request.get(KEY)
    stamp = int(now.timestamp())
    if isinstance(known, dict) and stamp < known.get("retry_at", 0):
        return
    try:
        status, output = await gpu_resident_ssh.run_output(
            row, row.floating_ip, "LC_ALL=C lscpu -J", stdin="", limit=16384
        )
        facts = parse(output) if status == 0 else None
    except (gpu_resident_ssh.ManagementSshError, ValueError, KeyError, TypeError, AttributeError):
        facts = None
    observed = {**(facts or {"model": None, "cores": None}), "retry_at": stamp + (86400 if facts else 3600)}
    async with base._storage() as session:
        current = await session.scalar(
            select(GpuResidentInstance)
            .where(GpuResidentInstance.resident_id == row.resident_id, GpuResidentInstance.status == "ready")
            .with_for_update()
        )
        if current is None or (current.instance_id, current.ssh_host_key, current.floating_ip) != (
            row.instance_id,
            row.ssh_host_key,
            row.floating_ip,
        ):
            return
        current.instance_request = {**current.instance_request, KEY: observed}
        await session.commit()
