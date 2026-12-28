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
