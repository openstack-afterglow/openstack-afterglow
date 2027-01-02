"""CPU and memory that the on-demand bookings of a domain may promise.

A booking without a GPU has the resource class ``CPU`` and a GPU count of zero. What a booking takes of CPU and memory is
recorded in ``instance_request["compute"]``, also for a booking with a GPU, because both draw on the same limits.

The limits are those that already decide about ordinary instances: CPU and memory of the domain's compute pool with its
project ceilings (``compute_pools``), and the project's Nova quota. Other instances count as used at any time, because
nothing says when they end. The instance of a booking counts only during its booking: it is reclaimed when a later one
needs the room.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from openstack.exceptions import NotFoundException
from sqlalchemy import select

from app.models.db import GpuReservation
from app.services import compute_pools, nova
from app.services.work_dispatcher import run_native

_logger = logging.getLogger(__name__)
# The resource class of a booking without a GPU, and the lock that everything that promises CPU or memory takes.
SYSTEM = "CPU"
KEY = "compute"
RESOURCES = ("CPU", "MEMORY_MB")
# No GPU was promised, so there is none that could change. The promised size is compared by itself.
FINGERPRINT = hashlib.sha256(b"compute").hexdigest()
_QUOTA = {"CPU": "cores", "MEMORY_MB": "ram"}
# States in which Placement holds exactly the allocation of the server's flavor. A server in any other state is counted
# as if it did not belong to a booking, which can refuse a booking but never promise too much.
_ALLOCATED = frozenset(
    {"ACTIVE", "SHUTOFF", "PAUSED", "SUSPENDED", "SHELVED", "REBOOT", "HARD_REBOOT", "PASSWORD", "RESCUE"}
)


@dataclass(frozen=True)
class Limits:
    """What all bookings may hold together, by resource. A resource that is not listed has no limit."""

    domain: dict[str, int] = field(default_factory=dict)
    project: dict[str, int] = field(default_factory=dict)

    def finite(self) -> bool:
        return any(resource in side for side in (self.domain, self.project) for resource in RESOURCES)


def of_flavor(flavor: Any) -> dict[str, int]:
    return {"CPU": flavor.vcpus, "MEMORY_MB": flavor.ram}


async def requirements(conn, flavor: Any, snapshot: dict[str, Any]) -> dict[str, int]:
    """What the compute pool counts for the flavor, GPUs included; without a pool the size of the flavor."""
    if snapshot["state"] != "active":
        return of_flavor(flavor)
    return await compute_pools.flavor_pool_requirements(conn, flavor, snapshot=snapshot)


def label(taken: dict[str, int]) -> str:
    """The profile name of a booking without a GPU, for clients that only know ``gpu_profile``."""
    return f"{taken['CPU']} vCPU / {taken['MEMORY_MB'] / 1024:g} GiB"


def recorded(request: Any) -> dict[str, int] | None:
    value = request.get(KEY) if isinstance(request, dict) else None
    return value if isinstance(value, dict) else None


def size(request: Any) -> dict[str, int] | None:
    """As shown in the API."""
    value = recorded(request)
    return {"vcpus": value["CPU"], "ram_mb": value["MEMORY_MB"]} if value else None


def with_size(request: dict[str, Any], taken: dict[str, int]) -> dict[str, Any]:
    return {**request, KEY: {resource: taken[resource] for resource in RESOURCES}}


def without(request: Any) -> Any:
    """The request as the person sent it."""
    return {key: value for key, value in request.items() if key != KEY} if isinstance(request, dict) else request


async def _native_servers(operator, project_id: str) -> list[Any]:
    return await run_native(
        lambda: list(operator.compute.servers(details=True, all_projects=True, project_id=project_id))
    )


async def running(operator, domain_id: str) -> dict[str, tuple[str, dict[str, int]]] | None:
    """Servers of bookings that hold CPU and memory now, by ID; ``None`` if that cannot be told."""
    from app.services import gpu_reservations as base

    async with base._storage() as session:
        rows = (
            await session.scalars(
                select(GpuReservation).where(
                    GpuReservation.domain_id == domain_id,
                    GpuReservation.mode == "on_demand",
                    GpuReservation.instance_id.is_not(None),
                    GpuReservation.resource_released_at.is_(None),
                )
            )
        ).all()
    # A booking that is not known to be active is counted by its window and by the usage; see ``_ALLOCATED``.
    owned = {row.instance_id: row for row in rows if row.status in {"active", *base._ENDED}}
    found: dict[str, tuple[str, dict[str, int]]] = {}
    try:
        for project_id in sorted({row.project_id for row in owned.values()}):
            for server in await _native_servers(operator, project_id):
                row = owned.get(base._native_field(server, "id"))
                flavor = base._native_field(server, "flavor") or {}
                vcpus, ram = (base._native_field(flavor, name) for name in ("vcpus", "ram"))
                if (
                    row is None
                    or base._native_field(server, "project_id") != project_id
                    or str(base._native_field(server, "status", "")).upper() not in _ALLOCATED
                    or type(vcpus) is not int
                    or type(ram) is not int
                ):
                    continue
                promised = recorded(row.instance_request) or {"CPU": vcpus, "MEMORY_MB": ram}
                found[row.instance_id] = (
                    project_id,
                    {"CPU": min(vcpus, promised["CPU"]), "MEMORY_MB": min(ram, promised["MEMORY_MB"])},
                )
    except Exception:
        _logger.warning("servers of bookings could not be read (domain=%s)", domain_id, exc_info=True)
        return None
    return found


async def limits(conn, operator, project_id: str, snapshot: dict[str, Any], before) -> Limits:
    """``before`` is the answer of ``running`` from before the snapshot was taken.

    Only a server that is there before and after it is certain to be part of the usage in between.
    """
    ceilings: Limits = Limits()
    if snapshot.get("state") == "active":
        for resource in RESOURCES:
            limit = snapshot.get("limits", {}).get(resource, -1)
            if limit != -1:
                ceilings.domain[resource] = limit - snapshot["usage"].get(resource, 0)
            cap = snapshot.get("project_limits", {}).get(resource)
            if cap is not None and cap != -1:
                ceilings.project[resource] = cap - snapshot["project_usage"].get(resource, 0)
    try:
        quota = await run_native(nova.get_project_quota, conn, project_id, strict=True)
        for resource, name in _QUOTA.items():
            entry = quota[name]
            if entry["limit"] != -1:
                free = int(entry["limit"]) - int(entry["in_use"]) - int(entry.get("reserved", 0))
                ceilings.project[resource] = min(free, ceilings.project.get(resource, free))
    except Exception as exc:
        raise HTTPException(503, "gpu_reservation_policy_unavailable") from exc
    if not ceilings.finite() or before == {}:
        return ceilings
    after = await running(operator, snapshot["domain_id"])
    if before is None or after is None:
        raise HTTPException(503, "gpu_reservation_policy_unavailable")
    for server_id in before.keys() & after.keys():
        owner, held = after[server_id]
        for resource in RESOURCES:
            amount = min(held[resource], before[server_id][1][resource])
            if resource in ceilings.domain:
                ceilings.domain[resource] += amount
            if owner == project_id and resource in ceilings.project:
                ceilings.project[resource] += amount
    return ceilings


async def demands(operator, rows: list[GpuReservation], limit: Limits) -> dict[str, dict[str, int]]:
    """What each booking takes, by booking ID. Bookings from before this was recorded are looked up by their flavor.

    That is left out if ``limit`` has no limit of CPU or memory.
    """
    result: dict[str, dict[str, int]] = {}
    flavors: dict[str, dict[str, int]] = {}

    async def look_up(flavor_id: str) -> dict[str, int]:
        if flavor_id not in flavors:
            try:
                flavors[flavor_id] = of_flavor(await run_native(operator.compute.get_flavor, flavor_id))
            except NotFoundException:
                flavors[flavor_id] = {}  # No instance can be created with it any more.
            except Exception as exc:
                raise HTTPException(503, "gpu_reservation_policy_unavailable") from exc
        return flavors[flavor_id]

    for row in rows:
        taken = recorded(row.instance_request)
        if taken is None:
            taken = await look_up(row.instance_request["flavor_id"]) if limit.finite() else {}
        result[row.reservation_id] = {**taken, **({row.resource_class: row.gpu_count} if row.gpu_count else {})}
    return result


def first_shortage(
    rows: list[GpuReservation],
    taken: dict[str, dict[str, int]],
    limit: Limits,
    wanted: dict[str, int],
    project_id: str,
    start: datetime,
    end: datetime,
) -> tuple[datetime, str] | None:
    """The first moment in the window at which there is no room for ``wanted`` as well, and which limit it is."""
    for moment in sorted({start, *(row.starts_at for row in rows if start < row.starts_at < end)}):
        held = [row for row in rows if row.starts_at <= moment < row.ends_at]
        for name, side, counted in (
            ("domain_capacity", limit.domain, held),
            ("project_capacity", limit.project, [row for row in held if row.project_id == project_id]),
        ):
            for resource, amount in wanted.items():
                total = amount + sum(taken[row.reservation_id].get(resource, 0) for row in counted)
                if amount and resource in side and total > side[resource]:
                    return moment, name
    return None


def fits_alone(limit: Limits, wanted: dict[str, int]) -> bool:
    return not any(
        amount > side[resource]
        for side in (limit.domain, limit.project)
        for resource, amount in wanted.items()
        if amount and resource in side
    )
