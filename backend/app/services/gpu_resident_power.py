"""Switches the registered GPU instances of a non-resident (``on_demand``) domain on for bookings and off afterwards.

``instance_request["power"]`` of the resident holds the record of the last switch; ``status`` says ``off`` or
``stopping`` meanwhile, so everything that needs a ``ready`` instance is refused without knowing about this module::

    ready --idle--> stopping --Nova SHUTOFF--> off --booking is near--> starting --management SSH--> ready

Every pass first looks at Nova. A request is recorded before it is sent, and only the worker whose record was accepted
sends it, so a restart or a second worker repeats a look but not a request. A request without a visible result is sent
again after a delay. Only the power is saved: a switched off instance keeps its GPU and host resources in OpenStack.

Only instances that Afterglow created are switched. A linked instance belongs to somebody who may use it outside of
bookings, and an external server could not be switched on again; both stay on.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from openstack.exceptions import ConflictException
from sqlalchemy import func, select, update

from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_resident_package import GpuResidentPackageOperation
from app.models.gpu_resident_resize import GpuResidentResize
from app.services import cinder, gpu_resident_capabilities, gpu_resident_ssh, nova
from app.services import gpu_reservations as base
from app.services.work_dispatcher import DispatcherUnavailable, checkpoint, run_native

LOG = logging.getLogger(__name__)
KEY = "power"
OFF = "off"
STOPPING = "stopping"
STARTING = "starting"
SWITCHED = frozenset({OFF, STOPPING})

FAILED = "gpu_resident_power_on_failed"
WAITING = "gpu_resident_power_starting"
CONFIRMATION = "gpu_reservation_power_off_confirmation"

# An instance goes on this long before a booking, measured by its own last boots and at most the lead time.
MIN_WARMUP = timedelta(minutes=10)
# It stays on when the next booking starts within the warm-up and this much more.
CLOSE_BOOKINGS = timedelta(minutes=30)
# Somebody switched it on outside of Afterglow, for example a manager who wants to update packages.
HOLD_BY_HAND = timedelta(hours=2)
STOP_RETRY = timedelta(minutes=3)
STOP_ATTEMPTS = 3
STOP_FAILED_HOLD = timedelta(minutes=30)
START_RETRY = timedelta(minutes=2)
MAX_START_RETRY = timedelta(minutes=15)
# Nova records a request before it answers; a shorter silence may be a request that is just being sent.
SETTLE = timedelta(minutes=1)
# Until then a guest that does not answer is still starting.
BOOT_GRACE = timedelta(minutes=10)
_BOOT_CHECK = "case $(systemctl is-system-running) in initializing|starting) exit 3;; esac"

RESIDENT, BOOKED, SOON, IDLE = "resident", "booked", "soon", "idle"


def record(row: GpuResidentInstance) -> dict[str, Any]:
    value = row.instance_request.get(KEY) if isinstance(row.instance_request, dict) else None
    return value if isinstance(value, dict) else {}


def _time(value: dict[str, Any], key: str) -> datetime | None:
    return datetime.fromisoformat(value[key]) if value.get(key) else None


def switched(row: GpuResidentInstance) -> bool:
    """Whether Afterglow switches this instance on and off at all."""
    return gpu_resident_capabilities.capabilities(row)["power"]


def warmup(row: GpuResidentInstance) -> timedelta:
    """How long before a booking the instance is switched on: twice its slowest recent boot and some reserve."""
    lead = base.on_demand_lead()
    boots = record(row).get("boots")
    if not boots:
        return lead
    return min(lead, max(MIN_WARMUP, timedelta(seconds=2 * max(boots), minutes=5)))


def dto(row: GpuResidentInstance) -> dict[str, Any]:
    power = record(row)
    if row.status in SWITCHED:
        state = row.status
    else:
        state = STARTING if row.status != "ready" and power.get("state") == STARTING else "on"
    return {
        "state": state,
        "failed": row.last_error_code == FAILED,
        # Why an instance that nobody has booked is still on.
        "kept_on": power.get("kept_on") if state == "on" else None,
    }


def waiting_code(resident: GpuResidentInstance) -> str:
    """What a booking says while its instance is not usable yet."""
    if resident.last_error_code == FAILED:
        return FAILED
    if resident.status in SWITCHED or (resident.status == "starting" and record(resident).get("state") == STARTING):
        return WAITING
    return "gpu_resident_not_ready"


def booting(row: GpuResidentInstance, now: datetime) -> bool:
    """Whether the instance was switched on so recently that no answer from the guest is no problem yet."""
    power = record(row)
    asked = _time(power, "asked_at")
    return power.get("state") == STARTING and asked is not None and base._db_time(now) - asked < BOOT_GRACE


# ---------------------------------------------------------------------------
# Who needs the instance
# ---------------------------------------------------------------------------


async def _demand(session, row: GpuResidentInstance, now: datetime, mode: str | None = None) -> str:
    if (mode or await base.domain_mode(session, row.domain_id)) == "resident":
        return RESIDENT
    at = base._db_time(now)
    start = await session.scalar(
        select(func.min(GpuReservation.starts_at)).where(
            GpuReservation.resident_id == row.resident_id,
            GpuReservation.status.in_(base._HELD),
            GpuReservation.ends_at > at,
        )
    )
    if start is None or start > at + warmup(row) + CLOSE_BOOKINGS:
        return IDLE
    return BOOKED if start <= at + warmup(row) else SOON


async def in_use(session, row: GpuResidentInstance, now: datetime, mode: str | None = None) -> str | None:
    """Why the instance must stay on, in this mode if one is given.

    Decided again under the lock that every one of these uses takes.
    """
    from app.services import gpu_resident_packages, gpu_resident_protection, gpu_resident_resize

    demand = await _demand(session, row, now, mode)
    if demand != IDLE:
        return demand
    if await session.scalar(
        select(GpuReservation.reservation_id)
        .where(
            GpuReservation.resident_id == row.resident_id,
            GpuReservation.instance_id.is_not(None),
            GpuReservation.resource_released_at.is_(None),
            GpuReservation.status.in_((*base._EDITABLE, "active", "completed")),
        )
        .limit(1)
    ):
        return "access"  # The account of an ended booking is not closed yet.
    if await session.scalar(
        select(GpuResidentPackageOperation.id)
        .where(GpuResidentPackageOperation.active_resident_id == row.resident_id)
        .limit(1)
    ):
        return "packages"
    volumes = await gpu_resident_packages.volumes_blocker(session, row.resident_id, reboot=True)
    if volumes:
        return "shared_volume" if volumes == "volumes_shared" else "volumes"
    resize = await session.get(GpuResidentResize, row.resident_id)
    if resize is not None and gpu_resident_resize.unresolved(resize):
        return "resize"
    protection = row.instance_request.get(gpu_resident_protection.KEY)
    if isinstance(protection, dict) and protection.get("state") == "pending":
        return "protection"
    hold = _time(record(row), "hold_until")
    if hold is not None and hold > base._db_time(now):
        return record(row).get("hold") or "by_hand"
    return None


def _disk_work(conn, server_id: str) -> bool:
    """Whether Cinder is changing, copying or backing up one of the disks."""
    for attachment in conn.compute.volume_attachments(server_id):
        volume = conn.block_storage.get_volume(attachment.volume_id)
        if volume.status != "in-use":
            return True
        copies = [*cinder.list_snapshots(conn, volume.id), *cinder.list_backups(conn, volume_id=volume.id)]
        if any(copy.get("status") in {"creating", "deleting", "restoring"} for copy in copies):
            return True
    return False


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------


async def _save(
    row: GpuResidentInstance, now: datetime, status: str, power: dict[str, Any], *, error=None, idle=False
) -> bool:
    """Record a step if nobody changed the instance since ``row`` was read. With ``idle`` only while nobody uses it."""
    from app.services import gpu_resident

    await checkpoint()
    async with base._storage() as session:
        if idle:
            # The mode, a booking and every kind of work on the instance are decided under these two locks.
            names = {base._MODE_LOCK, gpu_resident._resident_lock(row.resident_id)}
            await base._lock_profiles(session, row.domain_id, names)
        stored = await session.get(GpuResidentInstance, row.resident_id, with_for_update=True, populate_existing=True)
        seen = (row.status, row.instance_id, record(row))
        if stored is None or (stored.status, stored.instance_id, record(stored)) != seen:
            return False
        if idle and await in_use(session, stored, now) is not None:
            return False
        if (stored.status, stored.last_error_code, record(stored)) != (status, error, power):
            stored.status, stored.last_error_code = status, error
            stored.instance_request = {**stored.instance_request, KEY: power}
            stored.updated_at = base._db_time(now)
            await _tell(session, stored, now)
            await session.commit()
    row.status, row.last_error_code = status, error
    row.instance_request = {**row.instance_request, KEY: power}
    return True


async def _tell(session, row: GpuResidentInstance, now: datetime) -> None:
    """Show a failed start on the bookings it endangers, also before they start, and take it back afterwards."""
    bookings = update(GpuReservation).where(
        GpuReservation.resident_id == row.resident_id, GpuReservation.status.in_(base._EDITABLE)
    )
    if row.last_error_code == FAILED:
        await session.execute(
            bookings.where(
                GpuReservation.starts_at <= base._db_time(now) + warmup(row), GpuReservation.last_error_code.is_(None)
            ).values(last_error_code=FAILED)
        )
    elif record(row).get("state") in {"on", OFF}:
        await session.execute(bookings.where(GpuReservation.last_error_code == FAILED).values(last_error_code=None))


def _next(row: GpuResidentInstance, state: str, now: datetime, retry) -> dict[str, Any]:
    """The record of the next request. A repeated one counts up and keeps the time of the first."""
    power, at = record(row), base._db_time(now)
    again = power.get("state") == state
    attempts = power["attempts"] + 1 if again else 1
    return {
        "state": state,
        "attempts": attempts,
        "since": power["since"] if again else at.isoformat(),
        "asked_at": at.isoformat(),
        "next_at": (at + retry(attempts)).isoformat(),
        "boots": power.get("boots", []),
    }


def _settled(row: GpuResidentInstance, state: str, **extra) -> dict[str, Any]:
    return {"state": state, "boots": record(row).get("boots", []), **extra}


def _due(row: GpuResidentInstance, state: str, now: datetime) -> bool:
    power = record(row)
    return power.get("state") != state or base._db_time(now) >= datetime.fromisoformat(power["next_at"])


async def _start(conn, row: GpuResidentInstance, now: datetime) -> None:
    if not _due(row, STARTING, now):
        return
    power = _next(row, STARTING, now, lambda attempts: min(MAX_START_RETRY, START_RETRY * 2 ** min(attempts - 1, 8)))
    # Still off after a request: the start before this one has failed.
    if not await _save(row, now, "starting", power, error=FAILED if power["attempts"] > 1 else None):
        return
    LOG.info("Switching on GPU instance (resident=%s, attempt=%s)", row.resident_id, power["attempts"])
    try:
        await run_native(nova.start_server, conn, row.instance_id)
    except DispatcherUnavailable:
        raise
    except ConflictException:
        LOG.warning("Nova is busy with GPU instance (resident=%s)", row.resident_id)
    except Exception:
        LOG.warning("GPU instance could not be switched on (resident=%s)", row.resident_id, exc_info=True)
        await _save(row, now, "starting", power, error=FAILED)


async def _stop(conn, row: GpuResidentInstance, now: datetime) -> bool:
    """Nova asks the guest to shut down and cuts the power only when the guest has not finished within its timeout."""
    power = _next(row, STOPPING, now, lambda _: STOP_RETRY)
    if not await _save(row, now, STOPPING, power, idle=True):
        return False
    LOG.info("Switching off GPU instance (resident=%s, attempt=%s)", row.resident_id, power["attempts"])
    try:
        await run_native(nova.stop_server, conn, row.instance_id)
    except DispatcherUnavailable:
        raise
    except Exception:
        LOG.warning("GPU instance could not be switched off (resident=%s)", row.resident_id, exc_info=True)
    return True


async def _keep_or_stop(conn, row: GpuResidentInstance, now: datetime) -> bool:
    async with base._storage() as session:
        reason = await in_use(session, row, now)
    if reason is None and await run_native(_disk_work, conn, row.instance_id):
        reason = "protection"
    if reason is None:
        return await _stop(conn, row, now)
    # Bookings are on the schedule anyway; everything else is worth a word to the manager.
    kept_on = None if reason in {RESIDENT, BOOKED, SOON} else reason
    power = record(row)
    if power.get("kept_on") != kept_on:
        changed = {**power, "kept_on": kept_on}
        await _save(row, now, row.status, changed, error=row.last_error_code)
    return False


async def _still_on(conn, row: GpuResidentInstance, now: datetime) -> bool:
    """Nova shows an instance as running that was asked to stop."""
    power, at = record(row), base._db_time(now)
    asked = _time(power, "asked_at")
    if asked is not None and at - asked < SETTLE:
        return True
    async with base._storage() as session:
        reason = await in_use(session, row, now)
    if reason is not None:
        await _save(row, now, "starting", _settled(row, "on"))
        return False
    if not _due(row, STOPPING, now):
        return True
    if power.get("attempts", 0) < STOP_ATTEMPTS:
        await _stop(conn, row, now)
        return True
    hold = {"hold": "stop_failed", "kept_on": "stop_failed", "hold_until": (at + STOP_FAILED_HOLD).isoformat()}
    await _save(row, now, "starting", _settled(row, "on", **hold))
    return False


async def advance(conn, row: GpuResidentInstance, server: Any, now: datetime) -> bool:
    """One look at the power. True when there is nothing else to do with this instance in this pass."""
    if not switched(row):
        return False
    state = str(base._native_field(server, "status", "")).upper()
    busy = bool(base._native_field(server, "task_state"))
    if state == "SHUTOFF":
        if busy:
            return True
        async with base._storage() as session:
            demand = await _demand(session, row, now)
        if demand in {RESIDENT, BOOKED}:
            await _start(conn, row, now)
        elif row.status != OFF:
            # A start that never worked stays visible to the manager after its booking has ended.
            failed = FAILED if row.last_error_code == FAILED else None
            await _save(row, now, OFF, _settled(row, OFF), error=failed)
        return True
    if state == "ERROR" and record(row).get("state") == STARTING and row.status != "ready":
        # Nova takes no start in this state. Keep looking, so that a repair by an administrator is noticed.
        await _save(row, now, "starting", record(row), error=FAILED)
        return True
    if state == "ACTIVE":
        if row.status == STOPPING:
            return True if busy else await _still_on(conn, row, now)
        if row.status == OFF:
            until = (base._db_time(now) + HOLD_BY_HAND).isoformat()
            held = _settled(row, "on", hold="by_hand", kept_on="by_hand", hold_until=until)
            await _save(row, now, "starting", held)
            return row.status == OFF
        return row.status == "ready" and not busy and await _keep_or_stop(conn, row, now)
    if row.status in SWITCHED:
        async with base._storage() as session:
            return await _demand(session, row, now) not in {RESIDENT, BOOKED}
    return False


async def booted(row: GpuResidentInstance, address: str, now: datetime) -> bool:
    """Whether the guest has finished starting its services, volumes and drivers after it was switched on."""
    return not booting(row, now) or await gpu_resident_ssh.run_status(row, address, _BOOT_CHECK) != 3


async def came_up(row: GpuResidentInstance, now: datetime) -> None:
    """The instance is ``ready``: remember how long that took."""
    power = record(row)
    if power.get("state") != STARTING:
        return
    took = int((base._db_time(now) - datetime.fromisoformat(power["since"])).total_seconds())
    boots = [*power.get("boots", []), max(0, took)][-3:]
    await _save(row, now, "ready", {"state": "on", "boots": boots}, error=row.last_error_code)


# ---------------------------------------------------------------------------
# Changing the mode
# ---------------------------------------------------------------------------


async def _registered(session, domain_id: str) -> list[GpuResidentInstance]:
    rows = await session.scalars(
        select(GpuResidentInstance)
        .where(GpuResidentInstance.domain_id == domain_id, GpuResidentInstance.status != "removing")
        .order_by(GpuResidentInstance.name)
    )
    return list(rows)


async def preview(principal: dict, mode: str) -> dict[str, Any]:
    """What a change of the mode does to every registered instance. Callers are proven domain managers."""
    from app.services import gpu_resident

    _, domain_id, _ = gpu_resident._scope(principal)
    now = base._clock()
    async with base._storage() as session:
        current = await base.domain_mode(session, domain_id)
        items = []
        for row in await _registered(session, domain_id):
            reason = None
            if not switched(row):
                effect = "stays_on"
            elif mode == "resident":
                effect = "power_on" if row.status in SWITCHED else "stays_on"
            elif row.status == OFF:
                effect = "is_off"
            else:
                reason = await in_use(session, row, now, mode)
                effect = "power_off_later" if reason else "power_off"
            items.append(
                {
                    "resident_id": row.resident_id,
                    "name": row.name,
                    "management": row.management,
                    "effect": effect,
                    "reason": reason,
                }
            )
    return {
        "current_mode": current,
        "mode": mode,
        "lead_minutes": base.on_demand_lead_minutes(),
        "instances": items,
        "power_off_ids": [item["resident_id"] for item in items if item["effect"].startswith("power_off")],
    }


async def require_confirmation(session, domain_id: str, confirmed: list[UUID] | None) -> None:
    """Every instance that the new mode may switch off must be one that the manager saw and agreed to."""
    affected = {row.resident_id for row in await _registered(session, domain_id) if switched(row) and row.status != OFF}
    if not affected <= {str(value) for value in confirmed or []}:
        raise HTTPException(409, CONFIRMATION)
