"""Domain-wide per-user booking allowance, shared by all reservation creators."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import func, select

from app.models.db import GpuBookingQuota, GpuReservation
from app.services import domain_iam

DEFAULT_BOOKING_LIMIT = 4  # applies until a domain manager saves another value
_DEFAULT = ""  # not a valid identity ID
_TERMINAL = ("completed", "cancelled", "failed")


def _scope(principal: dict) -> tuple[str, str]:
    domain_id, user_id = principal.get("domain_id"), principal.get("user_id")
    if not all(isinstance(value, str) and value for value in (domain_id, user_id)):
        raise HTTPException(403, "gpu_reservation_domain_scope_required")
    return domain_id, user_id


def _unfinished(domain_id: str, now: datetime):
    return (
        GpuReservation.domain_id == domain_id,
        GpuReservation.ends_at > now.astimezone(UTC).replace(tzinfo=None),
        GpuReservation.status.not_in(_TERMINAL),
    )


def _iso(value: datetime | None) -> str | None:
    return value.replace(tzinfo=UTC).isoformat() if value is not None else None


async def _usage(session, domain_id: str, user_id: str, now: datetime) -> dict:
    limits = dict(
        (
            await session.execute(
                select(GpuBookingQuota.user_id, GpuBookingQuota.booking_limit).where(
                    GpuBookingQuota.domain_id == domain_id, GpuBookingQuota.user_id.in_((_DEFAULT, user_id))
                )
            )
        ).all()
    )
    limit = limits.get(user_id, limits.get(_DEFAULT, DEFAULT_BOOKING_LIMIT))
    filters = (*_unfinished(domain_id, now), GpuReservation.user_id == user_id)
    used, earliest_end = (
        await session.execute(select(func.count(), func.min(GpuReservation.ends_at)).where(*filters))
    ).one()
    available_at = None
    if 0 < limit <= used:
        # If the manager lowered the quota below usage, one expiry may not suffice.
        available_at = await session.scalar(
            select(GpuReservation.ends_at)
            .where(*filters)
            .order_by(GpuReservation.ends_at)
            .offset(used - limit)
            .limit(1)
        )
    return {
        "used": used,
        "limit": limit,
        "next_release_at": _iso(earliest_end),
        "next_available_at": _iso(available_at),
    }


async def require_available(session, domain_id: str, user_id: str, now: datetime) -> None:
    """Caller must hold the domain mode lock before the transaction's first consistent read, through commit."""
    usage = await _usage(session, domain_id, user_id, now)
    limit = usage["limit"]
    if usage["used"] < limit:
        return
    available = usage["next_available_at"]
    release = usage["next_release_at"]
    message = f"Booking quota reached: {usage['used']} used, limit {limit}."
    if release:
        message += f" Next booking ends at {release}."
    if available and available != release:
        message += f" A new booking is expected to be available at {available}."
    if limit == 0:
        message += " New bookings are disabled."
    raise HTTPException(409, {"code": "gpu_booking_quota_exceeded", "message": message, **usage})


async def own_usage(principal: dict) -> dict:
    from app.services import gpu_reservations as base

    domain_id, user_id = _scope(principal)
    async with base._storage() as session:
        return await _usage(session, domain_id, user_id, base._clock())


async def manager_settings(principal: dict) -> dict:
    from app.services import gpu_reservations as base

    domain_id, _ = _scope(principal)
    # Only return directory users in this domain and the quota data needed by the table.
    directory = [domain_iam.user_dto(user) for user in await domain_iam.directory_users(domain_id, skip_missing=True)]
    async with base._storage() as session:
        limits = dict(
            (
                await session.execute(
                    select(GpuBookingQuota.user_id, GpuBookingQuota.booking_limit).where(
                        GpuBookingQuota.domain_id == domain_id
                    )
                )
            ).all()
        )
        used = dict(
            (
                await session.execute(
                    select(GpuReservation.user_id, func.count())
                    .where(*_unfinished(domain_id, base._clock()))
                    .group_by(GpuReservation.user_id)
                )
            ).all()
        )
    default = limits.get(_DEFAULT)
    return {
        "default_limit": default,
        "system_default": DEFAULT_BOOKING_LIMIT,
        "users": [
            {
                "user_id": user["id"],
                "name": user["name"],
                "used": used.get(user["id"], 0),
                "override": limits.get(user["id"]),
                "limit": limits.get(user["id"], DEFAULT_BOOKING_LIMIT if default is None else default),
            }
            for user in sorted(directory, key=lambda item: (item["name"].casefold(), item["id"]))
        ],
    }


async def _set_limit(domain_id: str, user_id: str, limit: int | None) -> None:
    from app.services import gpu_reservations as base

    async with base._storage() as session:
        await base._lock_profiles(session, domain_id, {base._MODE_LOCK})
        row = await session.get(GpuBookingQuota, (domain_id, user_id))
        if limit is None:
            if row is not None:
                await session.delete(row)
        elif row is None:
            session.add(GpuBookingQuota(domain_id=domain_id, user_id=user_id, booking_limit=limit))
        else:
            row.booking_limit = limit
        await session.commit()


async def set_default(principal: dict, limit: int | None) -> dict:
    domain_id, _ = _scope(principal)
    await _set_limit(domain_id, _DEFAULT, limit)
    return {"default_limit": limit}


async def set_override(principal: dict, user_id: str, limit: int | None) -> dict:
    domain_id, _ = _scope(principal)
    await domain_iam.assert_joined_user(domain_id, user_id)
    await _set_limit(domain_id, user_id, limit)
    return {"user_id": user_id, "override": limit}
