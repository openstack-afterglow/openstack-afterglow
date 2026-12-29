"""Extending an active booking into time that nobody else has booked. Its worker also installs added keys.

The new end is stored first, under the lock that every new booking of the same instance or pool takes. From then on nothing ends the
booking at the old end. What still carries the old end is changed afterwards by the worker: the expiry of the keys on a
resident instance, or the usage schedule of an instance that was created for the booking. Until that is confirmed the
booking says ``pending`` and shows how long new logins work; the worker tries again until it succeeds or the booking ends.
Sessions and programs that already run do not depend on it.

``instance_request["extension"]`` of an extended booking keeps ``access_until``, the end that is confirmed in effect.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, or_, select

from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_reservations import MAX_RESERVATION_DURATION, ExtendGpuReservationRequest, floor_to_step, on_step
from app.services import (
    compute_pools,
    gpu_booking_keys,
    gpu_github_keys,
    gpu_resident_capabilities,
    identity_roles,
    nova,
    reservation_compute,
    space_policy,
)
from app.services import gpu_reservations as base
from app.services.work_dispatcher import DispatcherUnavailable, run_native

_logger = logging.getLogger(__name__)
INTERVAL_SECONDS = 5
_FAILURE_SECONDS = 15
# An extension is stored at least about this long before the old end, so that nobody can see that end as passed.
_MARGIN = timedelta(seconds=3)
_CONCURRENCY = 4
SCHEDULE_UNAVAILABLE = "gpu_reservation_schedule_unavailable"
ACCESS_UNAVAILABLE = "gpu_resident_access_unavailable"
SCHEDULE_REASON = "Reservation extended by its owner."
# Why the booking cannot get longer, and the refusal of a request beyond that point.
_REFUSED = {
    "max_length": (422, "gpu_reservation_extension_too_long"),
    "next_booking": (409, "gpu_resident_window_taken"),
    "own_booking": (409, "gpu_resident_user_window_taken"),
    "domain_capacity": (409, "gpu_reservation_domain_window_full"),
    "project_capacity": (409, "gpu_reservation_project_window_full"),
}


# ---------------------------------------------------------------------------
# What is recorded about an extension
# ---------------------------------------------------------------------------

_stored = base._stored_extension


def pending(row: GpuReservation) -> bool:
    value = _stored(row)
    return value is not None and datetime.fromisoformat(value["access_until"]) < row.ends_at


async def _record(reservation_id: str, *, access_until: datetime | None = None, error_code: str | None = None) -> bool:
    """Confirm an end, or note why the last attempt failed; return whether that is new.

    A late confirmation of an earlier end changes nothing.
    """
    async with base._storage() as session:
        row = await session.get(GpuReservation, reservation_id, with_for_update=True, populate_existing=True)
        value = _stored(row) if row is not None else None
        if value is None:
            return False
        confirmed = datetime.fromisoformat(value["access_until"])
        if access_until is not None:
            confirmed = max(confirmed, access_until)
        if confirmed >= row.ends_at:
            error_code = None
        elif access_until is not None:
            error_code = value.get("error_code")
        changed = {"access_until": confirmed.isoformat(), "error_code": error_code}
        if changed != value:
            row.instance_request = {**row.instance_request, base._EXTENSION: changed}
            await session.commit()
        return changed != value


async def confirm(reservation_id: str, access_until: datetime) -> None:
    """The keys of this booking are known to work until then."""
    await _record(reservation_id, access_until=access_until)


# ---------------------------------------------------------------------------
# How far a booking can be extended
# ---------------------------------------------------------------------------


async def _latest_end(session, row: GpuReservation, claim: base._Claim | None, *, lock: bool) -> tuple[datetime, str]:
    """The latest end that can be asked for, on a quarter hour, and what sets it (see ``_limit_end``)."""
    latest, reason = await _limit_end(session, row, claim, lock=lock)
    return floor_to_step(latest), reason


async def _limit_end(session, row: GpuReservation, claim: base._Claim | None, *, lock: bool) -> tuple[datetime, str]:
    """The latest possible end and what sets it; with ``lock`` under the lock of the instance or resource class."""
    from app.services import gpu_resident

    latest, reason = row.starts_at + MAX_RESERVATION_DURATION, "max_length"
    statement = select(GpuReservation).where(
        GpuReservation.reservation_id != row.reservation_id,
        GpuReservation.status.in_(base._HELD),
        GpuReservation.starts_at < latest,
        GpuReservation.ends_at > row.ends_at,
    )
    if row.mode == "resident":
        statement = statement.where(GpuReservation.resident_id == row.resident_id)
    else:
        statement = statement.where(
            GpuReservation.domain_id == row.domain_id,
            GpuReservation.mode == "on_demand",
        )
    if lock:  # A locking read sees what was committed while this waited for the lock.
        statement = statement.with_for_update()
    rows = list((await session.scalars(statement)).all())
    if row.mode != "resident":
        assert claim is not None
        async with compute_pools._operator() as operator:
            taken = await reservation_compute.demands(operator, rows, claim.limit)
        shortage = reservation_compute.first_shortage(
            rows, taken, claim.limit, claim.wanted, row.project_id, row.ends_at, latest
        )
        return shortage or (latest, reason)
    for other in rows:
        same_account = gpu_resident._same_account(other, row.user_id)
        if not same_account and not gpu_resident._shares_gpu(other, row.gpu_indices):
            continue
        start = max(other.starts_at, row.ends_at)
        if start < latest:
            latest, reason = start, "own_booking" if other.user_id == row.user_id else "next_booking"
    return latest, reason


async def _pool_claim(conn, operator, row: GpuReservation) -> base._Claim:
    """What the booking holds and the limits now; refuses while the pool is paused or after its profile changed."""
    before = await reservation_compute.running(operator, row.domain_id)
    snapshot = await base._pool_snapshot(conn, row.project_id, row.domain_id)
    if snapshot.get("state") != "active" and (row.gpu_count or snapshot.get("state") != "unmanaged"):
        raise HTTPException(409, "gpu_reservation_pool_inactive")
    if snapshot["state"] == "active" and snapshot.get("policy_ready") is not True:
        raise HTTPException(503, "gpu_reservation_policy_unavailable")
    if row.gpu_count and not any(
        item.get("enabled") is True
        and item.get("resource_class") == row.resource_class
        and item.get("name") == row.gpu_profile
        for item in snapshot.get("gpu_profiles", [])
    ):
        raise HTTPException(409, "gpu_reservation_profile_changed")
    limit = await reservation_compute.limits(conn, operator, row.project_id, snapshot, before)
    wanted = (await reservation_compute.demands(operator, [row], limit))[row.reservation_id]
    if row.gpu_count:
        limit.domain[row.resource_class], limit.project[row.resource_class] = base._finite_capacity(
            snapshot, row.resource_class
        )
    return base._Claim(row.gpu_profile, row.resource_class, row.gpu_count, row.profile_fingerprint, wanted, limit)


def _require_running(row: GpuReservation, margin: timedelta = timedelta(0)) -> None:
    # The time is read here, after waiting for a lock: an end that has come is final, noticed by the worker or not.
    if row.status == "completed" or row.ends_at <= base._db_time(base._clock() + margin):
        raise HTTPException(409, "gpu_reservation_extension_ended")
    if row.status != "active":
        raise HTTPException(409, "gpu_reservation_not_active")


async def _require_usable(session, row: GpuReservation) -> None:
    from app.services import gpu_resident_resize

    if row.mode != "resident":
        return
    resident = await session.get(GpuResidentInstance, row.resident_id)
    if resident is None or resident.domain_id != row.domain_id or resident.status in gpu_resident_capabilities.LEAVING:
        raise HTTPException(404, "gpu_resident_not_found")
    await gpu_resident_resize.assert_idle(session, row.resident_id)


async def _own(principal: dict, reservation_id: str) -> GpuReservation:
    """The caller's own booking; anybody else's does not exist for them."""
    from app.services import gpu_resident

    project_id, domain_id, user_id = gpu_resident._scope(principal)
    row = await base._read_reservation(reservation_id)
    if not base._owned_by(row, project_id, domain_id, user_id):
        raise HTTPException(404, "gpu_reservation_not_found")
    return row


def _lock_names(row: GpuReservation) -> set[str]:
    from app.services import gpu_resident

    if row.mode == "resident":
        return {gpu_resident._resident_lock(row.resident_id)}
    return base._promise_locks(row.resource_class)


async def options(conn, principal: dict, reservation_id: str) -> dict[str, Any]:
    """What the dialog shows: the latest possible end, what sets it, and why nothing is possible if so."""
    row = await _own(principal, reservation_id)
    blocked_code, latest, limit = None, row.ends_at, None
    try:
        _require_running(row)
        claim = None
        if row.mode != "resident":
            async with compute_pools._operator() as operator:
                claim = await _pool_claim(conn, operator, row)
        async with base._storage() as session:
            await _require_usable(session, row)
            latest, limit = await _latest_end(session, row, claim, lock=False)
            latest = max(latest, row.ends_at)
    except compute_pools.ComputePoolUnavailable as exc:
        raise HTTPException(503, "gpu_reservation_policy_unavailable") from exc
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        blocked_code, latest, limit = str(exc.detail), row.ends_at, None
    if blocked_code is None and latest <= row.ends_at:
        blocked_code = _REFUSED[limit][1]
    return {
        "reservation_id": row.reservation_id,
        "starts_at": base._iso(row.starts_at),
        "ends_at": base._iso(row.ends_at),
        "latest_ends_at": base._iso(latest),
        "limit": limit,
        "max_hours": int(MAX_RESERVATION_DURATION.total_seconds() // 3600),
        "extendable": blocked_code is None,
        "blocked_code": blocked_code,
        "extension": base._extension_dto(row),
    }


async def _store(principal: dict, seen: GpuReservation, end: datetime, claim, lease=None) -> dict[str, Any]:
    from app.services import gpu_resident

    project_id, domain_id, user_id = gpu_resident._scope(principal)
    async with base._storage() as session:
        await base._lock_profiles(session, seen.domain_id, _lock_names(seen))
        row = await session.get(GpuReservation, seen.reservation_id, with_for_update=True, populate_existing=True)
        if not base._owned_by(row, project_id, domain_id, user_id):
            raise HTTPException(404, "gpu_reservation_not_found")
        _require_running(row)
        now = base._clock()
        if end < row.ends_at:
            raise HTTPException(409, "gpu_reservation_extension_not_later")
        if end > row.ends_at:  # The same end again is a repeated request, and already done.
            await _require_usable(session, row)
            if not on_step(end):
                raise HTTPException(422, "gpu_reservation_time_step_invalid")
            latest, limit = await _latest_end(session, row, claim, lock=True)
            if end > latest:
                raise HTTPException(*_REFUSED[limit])
            confirmed = (_stored(row) or {}).get("access_until") or row.ends_at.isoformat()
            row.instance_request = {
                **row.instance_request,
                base._EXTENSION: {"access_until": confirmed, "error_code": None},
            }
            if lease is not None:
                await lease.assert_owned()
            _require_running(row, _MARGIN)
            row.ends_at = end
            row.revision = secrets.token_hex(16)
            row.updated_at = base._db_time(now)
            base._log_booking_change(session, principal, row, "extend")
        result = base._dto(row, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now)
        await session.commit()
        return result


@identity_roles._complete_mutation
async def extend(conn, principal: dict, reservation_id: str, request: ExtendGpuReservationRequest) -> dict[str, Any]:
    end = base._db_time(request.ends_at)
    row = await _own(principal, reservation_id)
    await base._verify_project_writer(principal["project_id"], principal["user_id"])
    if row.mode == "resident":
        return await _store(principal, row, end, None)
    try:
        async with compute_pools._operator() as operator, identity_roles._graph_lock(operator) as lease:
            # New on-demand bookings and changes of the pool limits hold this lock too.
            claim = await _pool_claim(conn, operator, row) if end != row.ends_at else None
            return await _store(principal, row, end, claim, lease)
    except compute_pools.ComputePoolUnavailable as exc:
        raise HTTPException(503, "gpu_reservation_policy_unavailable") from exc


# ---------------------------------------------------------------------------
# Worker: bring the keys or the usage schedule in line with the new end
# ---------------------------------------------------------------------------


async def _apply_resident(row: GpuReservation) -> str | None:
    """Move the expiry of the keys. It changes only an account that is open for exactly this booking."""
    from app.services import gpu_resident, gpu_resident_ssh

    async with base._storage() as session:
        resident = await session.get(GpuResidentInstance, row.resident_id)
    if resident is None or resident.domain_id != row.domain_id or resident.status in gpu_resident_capabilities.LEAVING:
        return "gpu_resident_unavailable"
    if resident.status == "resizing":
        return "gpu_resident_resizing"
    if not resident.floating_ip or not resident.ssh_host_key or not row.access_user:
        return "gpu_resident_not_ready"
    if gpu_booking_keys.open_early(row):
        return await gpu_booking_keys.install_early(resident, row)
    keys = gpu_github_keys.granted_keys(row)
    try:
        async with gpu_booking_keys.writing(row.reservation_id, keys):
            in_place = await gpu_resident_ssh.extend(
                resident,
                resident.floating_ip,
                row.reservation_id,
                row.access_user,
                keys,
                row.ends_at,
                gpu_resident._chosen_gpus(row, resident),
            )
            if not in_place:
                # The regular check of the instance opens the account again, with what is stored now.
                raise gpu_resident_ssh.ManagementSshError(ACCESS_UNAVAILABLE)
    except gpu_resident_ssh.ManagementSshError as exc:
        return str(exc)
    return None


async def _apply_on_demand(row: GpuReservation) -> str | None:
    """Its keys have no expiry; the schedule of the instance shows when its time ends."""
    from app.models.instance_usage import UsageScheduleExtension, aware_timestamp
    from app.services import instance_usage as usage

    end = row.ends_at.replace(tzinfo=UTC)
    async with base._reservation_connection(row.project_id) as conn:
        server = await run_native(nova.get_server, conn, row.instance_id)
        labels = base._native_field(server, "metadata", {})
        if (
            base._native_field(server, "project_id") != row.project_id
            or not isinstance(labels, dict)
            or labels.get("afterglow_gpu_reservation_id") != row.reservation_id
        ):
            return "gpu_reservation_instance_identity_unverified"
        schedule = usage.parse_schedule(server)
        if schedule is None or schedule.expires_at is None or aware_timestamp(schedule.expires_at) >= end:
            return None
        await usage.extend_schedule(
            conn,
            server,
            UsageScheduleExtension(expires_at=end, reason=SCHEDULE_REASON, revision=schedule.revision),
            user_id=row.user_id,
        )
    return None


def _open(row: GpuReservation) -> bool:
    return (row.status == "active" and pending(row)) or gpu_booking_keys.waiting(row)


async def _apply(row: GpuReservation) -> bool:
    # The others of this pass may have taken a while, and a key may have been added since.
    row = await base._read_reservation(row.reservation_id)
    if row is None or not _open(row):
        return True
    if not await space_policy.allows_deferred_work(row.domain_id):
        return False
    resident = row.mode == "resident"
    try:
        error_code = await (_apply_resident(row) if resident else _apply_on_demand(row))
    except DispatcherUnavailable:
        raise
    except Exception:
        _logger.debug("GPU reservation extension failure", exc_info=True)
        error_code = ACCESS_UNAVAILABLE if resident else SCHEDULE_UNAVAILABLE
    if error_code is None:
        await _record(row.reservation_id, access_until=row.ends_at)
    else:
        news = await _record(row.reservation_id, error_code=error_code)
        if await gpu_booking_keys.record_failure(row.reservation_id, error_code) or news:
            _logger.warning(
                "GPU reservation extension is not in effect yet (reservation=%s code=%s)",
                row.reservation_id,
                error_code,
            )
    return error_code is None


async def tick(*, now: datetime | None = None) -> bool:
    """Try every extension and added key that is not in effect yet; return whether none of them failed."""
    async with base._storage() as session:
        active = (
            await session.scalars(
                select(GpuReservation)
                .where(
                    or_(
                        GpuReservation.status == "active",
                        and_(GpuReservation.status.in_(base._EDITABLE), GpuReservation.instance_id.is_not(None)),
                    ),
                    GpuReservation.ends_at > base._db_time(base._clock(now)),
                )
                .order_by(GpuReservation.ends_at, GpuReservation.reservation_id)
            )
        ).all()
    rows = [row for row in active if _open(row)]
    # People who wait for a key come first, then those whose keys expire first.
    rows.sort(key=lambda row: "" if gpu_booking_keys.waiting(row) else _stored(row)["access_until"])
    settled = True
    for offset in range(0, len(rows), _CONCURRENCY):
        results = await asyncio.gather(
            *(_apply(row) for row in rows[offset : offset + _CONCURRENCY]), return_exceptions=True
        )
        for result in results:
            if isinstance(result, BaseException):
                raise result
            settled = settled and result
    return settled


async def loop() -> None:
    """A background role of its own, so that an unreachable instance elsewhere does not delay an extension."""
    while True:
        delay = _FAILURE_SECONDS
        try:
            if await tick():
                delay = INTERVAL_SECONDS
        except (asyncio.CancelledError, DispatcherUnavailable):
            raise
        except Exception:
            _logger.warning("GPU reservation extension tick failed", exc_info=True)
        await asyncio.sleep(delay)
