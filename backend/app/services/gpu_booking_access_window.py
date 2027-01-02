"""Domain policy for login outside of the compute booking.

After a booking the GPUs and the login end at different times. The journal of a booking says how far that is:
``compute`` -> ``posting`` (the guest is asked to end the GPU use) -> ``post`` (verified: the GPUs may go to the next booking,
login goes on until ``post_until``) -> ``closing`` (full cleanup, repeated until it succeeds). Anything unclear goes to
``closing``, and nothing leaves it.
"""

from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select

from app.models.db import GpuBookingAccessWindow, GpuReservation
from app.models.gpu_reservations import GpuBookingAccessWindowUpdate

DEFAULT = GpuBookingAccessWindowUpdate(pre_enabled=True, pre_minutes=15, post_enabled=True, post_minutes=15)


def _domain(principal: dict) -> str:
    domain_id = principal.get("domain_id")
    if not isinstance(domain_id, str) or not domain_id:
        raise HTTPException(403, "gpu_reservation_project_scope_required")
    return domain_id


async def policy(session, domain_id: str) -> GpuBookingAccessWindowUpdate:
    row = await session.get(GpuBookingAccessWindow, domain_id)
    if row is None:
        return DEFAULT
    return GpuBookingAccessWindowUpdate(**{key: getattr(row, key) for key in GpuBookingAccessWindowUpdate.model_fields})


def _dto(value: GpuBookingAccessWindowUpdate) -> dict:
    return {**value.model_dump(), "post_available": True, "post_unavailable_reason": None}


async def get_settings(principal: dict) -> dict:
    from app.services import gpu_reservations as base

    async with base._storage() as session:
        return _dto(await policy(session, _domain(principal)))


async def update_settings(principal: dict, value: GpuBookingAccessWindowUpdate) -> dict:
    from app.services import gpu_reservations as base

    domain_id = _domain(principal)
    async with base._storage() as session:
        await base._lock_profiles(session, domain_id, {base._MODE_LOCK})
        row = await session.get(GpuBookingAccessWindow, domain_id, with_for_update=True)
        if row is None:
            session.add(GpuBookingAccessWindow(domain_id=domain_id, **value.model_dump()))
        else:
            for key, setting in value.model_dump().items():
                setattr(row, key, setting)
        await session.commit()
    return _dto(value)


# Private worker state in the existing booking journal, never part of an editable instance request.
KEY = "_booking_access_window"
# A booking cancelled after its start ends like one that its user finished.
ENDED = ("completed", "cancelled")
PRE_ACCESS_REPLACED = "gpu_booking_pre_access_replaced"


async def snapshot(session, domain_id: str, request: dict) -> dict:
    value = await policy(session, domain_id)
    return {**request, KEY: {"pre_minutes": value.pre_minutes if value.pre_enabled else 0}}


def journal(row) -> dict:
    return row.instance_request.get(KEY, {})


def with_state(row, **changes) -> dict:
    return {**row.instance_request, KEY: {**journal(row), **changes}}


def held_pre(row) -> bool:
    return row.instance_id is not None and journal(row).get("phase") == "pre"


def can_promote(row) -> bool:
    return held_pre(row) or (row.instance_id is not None and journal(row).get("phase") == "promoting")


def _until(row) -> datetime | None:
    value = journal(row).get("post_until")
    return datetime.fromisoformat(value) if value else None


def gpus_released(row) -> bool:
    """The guest confirmed that nothing of this ended booking uses a GPU, although its account may still be open."""
    return row.status in ENDED and bool(journal(row).get("gpus_released_at"))


def open_post(row, stamp) -> bool:
    return (
        row.status in ENDED
        and row.instance_id is not None
        and row.resource_released_at is None
        and journal(row).get("phase") == "post"
        and _until(row) > stamp
    )


def may_log_in(stamp):
    """SQL for bookings whose person may log in now or later. An ended one is only a candidate; see ``open_post``."""
    from app.services import gpu_reservations as base

    return or_(
        and_(GpuReservation.status.in_(base._HELD), GpuReservation.ends_at > stamp),
        and_(
            GpuReservation.status.in_(ENDED),
            GpuReservation.instance_id.is_not(None),
            GpuReservation.resource_released_at.is_(None),
            GpuReservation.ends_at > stamp - timedelta(minutes=120),
        ),
    )


def withdraw_until(row) -> datetime:
    """When the account is due to be closed; from then on a delay is a failure."""
    until = _until(row) if row.status in ENDED and journal(row).get("phase") in {"posting", "post"} else None
    return max(until, row.ends_at) if until else row.ends_at


async def post_end(session, row, stamp) -> datetime | None:
    """Until when login may go on after this booking, by the policy of now. None when it has to end with the booking."""
    value = await policy(session, row.domain_id)
    until = row.ends_at + timedelta(minutes=value.post_minutes if value.post_enabled else 0)
    if (following := await _next_start(session, row)) is not None:
        until = min(until, following)
    return until if until > stamp else None


async def post_due(session, row, stamp) -> bool:
    # The next booking of the same person may have been made after this window was opened.
    following = await _next_start(session, row)
    return _until(row) <= stamp or (following is not None and following <= stamp)


async def _next_start(session, row) -> datetime | None:
    """An account serves one booking at a time, so the next one of the same person on this server ends the window."""
    from app.services import gpu_reservations as base

    return await session.scalar(
        select(func.min(GpuReservation.starts_at)).where(
            GpuReservation.resident_id == row.resident_id,
            GpuReservation.user_id == row.user_id,
            GpuReservation.reservation_id != row.reservation_id,
            GpuReservation.status.in_(base._HELD),
            GpuReservation.ends_at > row.ends_at,
        )
    )


def open_pre(row, stamp) -> bool:
    return (
        row.status in {"scheduled", "waiting_capacity"}
        and held_pre(row)
        and bool(journal(row).get("opened_at"))
        and row.starts_at > stamp
    )


def login_window(row, now) -> dict | None:
    from app.services import gpu_reservations as base

    if row.mode != "resident":
        return None
    stamp = base._db_time(now)
    entry = journal(row)
    booked = row.starts_at <= stamp < row.ends_at
    if open_post(row, stamp):
        phase, starts, ends = "post", entry["gpus_released_at"], base._iso(_until(row))
    elif open_pre(row, stamp):
        phase, starts, ends = "pre", entry.get("opened_at"), base._iso(row.starts_at)
    elif row.status == "active" and booked:
        phase, starts, ends = "compute", base._iso(row.starts_at), base._iso(row.ends_at)
    else:
        phase, starts, ends = "closed", None, None
    return {
        "requested_start": base._iso(row.starts_at - timedelta(minutes=entry.get("pre_minutes", 0))),
        "starts_at": starts,
        "ends_at": ends,
        "phase": phase,
        "pre_limit": entry.get("limit"),
        "post_available": True,
    }
