"""Domain policy for login outside of the compute booking."""

from fastapi import HTTPException

from app.models.db import GpuBookingAccessWindow
from app.models.gpu_reservations import GpuBookingAccessWindowUpdate

DEFAULT = GpuBookingAccessWindowUpdate(pre_enabled=True, pre_minutes=15, post_enabled=True, post_minutes=15)
POST_UNSUPPORTED = "gpu_booking_post_access_unverified"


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
    return {**value.model_dump(), "post_available": False, "post_unavailable_reason": POST_UNSUPPORTED}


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


def open_pre(row, stamp) -> bool:
    return (
        row.status in {"scheduled", "waiting_capacity"}
        and held_pre(row)
        and bool(journal(row).get("opened_at"))
        and row.starts_at > stamp
    )


def login_window(row, now) -> dict | None:
    from datetime import timedelta

    from app.services import gpu_reservations as base

    if row.mode != "resident":
        return None
    stamp = base._db_time(now)
    entry = journal(row)
    booked = row.starts_at <= stamp < row.ends_at
    phase = "pre" if open_pre(row, stamp) else "compute" if row.status == "active" and booked else "closed"
    return {
        "requested_start": base._iso(row.starts_at - timedelta(minutes=entry.get("pre_minutes", 0))),
        "starts_at": entry.get("opened_at")
        if phase == "pre"
        else base._iso(row.starts_at)
        if phase == "compute"
        else None,
        "ends_at": base._iso(row.starts_at if phase == "pre" else row.ends_at) if phase != "closed" else None,
        "phase": phase,
        "pre_limit": entry.get("limit"),
        "post_available": False,
    }
