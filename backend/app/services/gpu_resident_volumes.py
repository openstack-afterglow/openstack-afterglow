"""Resident volume intents. Only the worker may change Cinder, Nova or the guest."""

import logging
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from app.config import get_settings
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_resident_volume import GpuResidentVolume as Volume
from app.models.gpu_resident_volume import GpuResidentVolumeLoan as Loan
from app.models.gpu_shared_volume import GpuSharedVolume, GpuSharedVolumeMember
from app.services import cinder, domain_scope, gpu_resident
from app.services import gpu_reservations as base
from app.services.work_dispatcher import run_native

LOG = logging.getLogger(__name__)
MAX_USER_VOLUMES = 4
MAX_RESIDENT_VOLUMES = 16
PREFIX = "gpu_resident_volume_"


def error(status: int, code: str) -> HTTPException:
    return HTTPException(status, PREFIX + code)


def home_path(row) -> str | None:
    """The link that the guest makes in the user's home, unless something else has that name."""
    if row.last_error_code and row.last_error_code.endswith("_home_blocked"):
        return None
    return "~/data/" + row.mount_path.rsplit("/", 1)[1]


def dto(row: Volume, user: str) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "size_gb": row.size_gb,
        "target_size_gb": row.target_size_gb,
        "access_user": row.access_user,
        "is_owner": row.user_id == user,
        "mount_path": row.mount_path,
        "home_path": home_path(row),
        "operation": row.operation,
        "step": row.step,
        "status": row.status,
        "last_error_code": row.last_error_code,
        "revision": row.revision,
    }


async def assert_empty(session, resident_id: str) -> None:
    if await session.scalar(select(Volume.id).where(Volume.resident_id == resident_id).limit(1)):
        raise HTTPException(409, "gpu_resident_has_volumes")
    if await session.scalar(
        select(Loan.id).where(Loan.resident_id == resident_id, Loan.active_volume_id.is_not(None)).limit(1)
    ):
        raise HTTPException(409, "gpu_resident_has_volumes")
    from app.services.gpu_shared_volumes import assert_unused

    await assert_unused(session, resident_id)


async def _resident(session, domain: str, resident_id: str, *, lock: bool = False) -> GpuResidentInstance:
    row = await session.get(GpuResidentInstance, resident_id, with_for_update=lock)
    if not row or row.domain_id != domain or row.status == "removing":
        raise HTTPException(404, "gpu_resident_not_found")
    return row


async def link_existing(resident, booking) -> None:
    """Show the volumes of earlier bookings in ~/data. They also work without it, so a failure delays nobody."""
    from app.services import gpu_resident_volume_guest

    try:
        async with base._storage() as session:
            mounted = await session.scalar(
                select(Volume.id)
                .where(
                    Volume.resident_id == resident.resident_id,
                    Volume.user_id == booking.user_id,
                    Volume.access_user == booking.access_user,
                    Volume.step == "mounted",
                )
                .limit(1)
            )
        if mounted and await gpu_resident_volume_guest.link_home(resident, booking.access_user) != 0:
            LOG.warning("Volume links were not made (resident=%s)", resident.resident_id)
    except Exception as exc:
        LOG.warning("Volume links were not made (resident=%s, type=%s)", resident.resident_id, type(exc).__name__)


async def _booking(session, resident, user: str, now) -> str | None:
    return await session.scalar(
        select(GpuReservation.access_user)
        .where(
            GpuReservation.resident_id == resident.resident_id,
            GpuReservation.domain_id == resident.domain_id,
            GpuReservation.user_id == user,
            GpuReservation.mode == "resident",
            GpuReservation.status == "active",
            GpuReservation.starts_at <= now,
            GpuReservation.ends_at > now,
            GpuReservation.access_user.is_not(None),
        )
        .limit(1)
    )


async def list_volumes(principal: dict, resident_id: str) -> dict:
    _, domain, user = gpu_resident._scope(principal)
    manager = await domain_scope.principal_is_domain_manager(principal)
    async with base._storage() as session:
        resident = await _resident(session, domain, resident_id)
        query = select(Volume).where(Volume.resident_id == resident_id, Volume.domain_id == domain)
        if not manager:
            query = query.where(Volume.user_id == user)
        rows = await session.scalars(query.order_by(Volume.name, Volume.id))
        can_write = resident.status == "ready" and bool(
            await _booking(session, resident, user, base._db_time(base._clock()))
        )
        return {"volumes": [dto(row, user) for row in rows], "can_write": can_write}


async def _check_limits(
    session, resident, user: str, size: int, *, replacing: Volume | None = None, shared: bool = False
) -> None:
    rows = list(
        await session.scalars(select(Volume).where(Volume.domain_id == resident.domain_id, Volume.user_id == user))
    )
    used = sum(max(row.size_gb, row.target_size_gb or 0) for row in rows if row is not replacing)
    used += sum(
        await session.scalars(
            select(GpuSharedVolume.size_gb).where(
                GpuSharedVolume.domain_id == resident.domain_id, GpuSharedVolume.user_id == user
            )
        )
    )
    limit = get_settings().gpu_resident_volume_user_gb_limit
    if limit and used + size > limit:
        raise error(409, "limit")
    if replacing is None and not shared:
        if sum(row.resident_id == resident.resident_id for row in rows) >= MAX_USER_VOLUMES:
            raise error(409, "count_limit")
        ids = await session.scalars(select(Volume.id).where(Volume.resident_id == resident.resident_id))
        if len(list(ids)) >= MAX_RESIDENT_VOLUMES:
            raise error(409, "count_limit")


async def _check_quota(session, resident, size: int, *, replacing: Volume | None = None) -> None:
    try:
        async with gpu_resident._resident_connection(resident) as conn:
            quota = await run_native(cinder.get_volume_quota, conn, resident.project_id, strict=True)
    except Exception as exc:
        raise error(503, "quota_unavailable") from exc
    # Include accepted intents not yet reflected by Cinder. Conservative while a native write is in flight.
    pending = await session.scalars(
        select(Volume).where(Volume.project_id == resident.project_id, Volume.domain_id == resident.domain_id)
    )
    count, space = (1, size) if replacing is None else (0, size - replacing.size_gb)
    for row in pending:
        if row is replacing:
            continue
        if row.volume_id is None:
            count += 1
            space += row.size_gb
        space += max(0, (row.target_size_gb or 0) - row.size_gb)
    loans = await session.scalars(
        select(Loan).where(
            Loan.project_id == resident.project_id,
            Loan.active_volume_id.is_not(None),
            Loan.step.like("out_%"),
        )
    )
    for loan in loans:
        count += 1
        space += loan.size_gb
    for space_gb in await session.scalars(
        select(GpuSharedVolume.size_gb).where(
            GpuSharedVolume.project_id == resident.project_id, GpuSharedVolume.volume_id.is_(None)
        )
    ):
        count += 1
        space += space_gb
    if any(
        quota[k]["limit"] >= 0 and quota[k]["in_use"] + n > quota[k]["limit"]
        for k, n in (("volumes", count), ("gigabytes", space))
        if n
    ):
        raise error(409, "quota")


async def request(
    principal: dict,
    resident_id: str,
    operation: str,
    *,
    volume: str | None = None,
    name: str | None = None,
    size: int | None = None,
    revision: int | None = None,
) -> dict:
    _, domain, user = gpu_resident._scope(principal)
    manager = operation in {"remove", "retry"} and await domain_scope.principal_is_domain_manager(principal)
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {gpu_resident._resident_lock(resident_id)})
        resident = await _resident(session, domain, resident_id, lock=True)
        from app.services import gpu_resident_packages
        from app.services.gpu_resident_resize import assert_idle

        await assert_idle(session, resident_id)
        await gpu_resident_packages.assert_idle(session, resident_id)
        # Same lock key across this project's resident VMs; user totals are serialized across the domain.
        await base._lock_profiles(session, domain, {f"volume-project:{resident.project_id}", f"volume-user:{user}"})
        now = base._clock()
        row = await session.get(Volume, volume, with_for_update=True) if volume else None
        if volume and (
            not row
            or row.resident_id != resident_id
            or row.domain_id != domain
            or (row.user_id != user and not (manager and (operation == "remove" or row.operation == "remove")))
        ):
            raise error(404, "not_found")
        access_user = None
        if operation in {"create", "extend"}:
            access_user = await _booking(session, resident, user, base._db_time(now))
            if not access_user:
                raise error(409, "active_booking_required")
            if resident.status != "ready" or not resident.ssh_host_key or not resident.trust_id:
                raise error(409, "resident_unavailable")
        if operation == "create":
            existing = await session.scalar(
                select(Volume.id).where(Volume.resident_id == resident_id, Volume.user_id == user, Volume.name == name)
            )
            # A borrowed or shared volume may already use this name in the same ~/data directory.
            borrowed = await session.scalars(
                select(Loan.mount_path).where(
                    Loan.resident_id == resident_id, Loan.user_id == user, Loan.active_volume_id.is_not(None)
                )
            )
            shared = await session.scalars(
                select(GpuSharedVolumeMember.mount_path).where(
                    GpuSharedVolumeMember.resident_id == resident_id, GpuSharedVolumeMember.access_user == access_user
                )
            )
            if existing or any(path.endswith(f"/{name}") for path in [*borrowed, *shared]):
                raise error(409, "name_taken")
            assert size is not None and access_user is not None
            await _check_limits(session, resident, user, size)
            await _check_quota(session, resident, size)
            identifier = str(uuid4())
            row = Volume(
                id=identifier,
                resident_id=resident_id,
                domain_id=domain,
                project_id=resident.project_id,
                user_id=user,
                access_user=access_user,
                name=name,
                size_gb=size,
                fs_uuid=identifier,
                mount_path=f"/mnt/afterglow/{access_user}/{name}",
                operation="create",
                step="create",
                status="working",
                revision=1,
                created_at=base._db_time(now),
                updated_at=base._db_time(now),
                step_at=base._db_time(now),
            )
            session.add(row)
        elif operation == "extend":
            if row.revision != revision:
                raise error(409, "revision_conflict")
            if row.status != "ready" or access_user != row.access_user:
                raise error(409, "in_progress")
            if size is None or size <= row.size_gb:
                raise error(409, "size_not_larger")
            await _check_limits(session, resident, user, size, replacing=row)
            await _check_quota(session, resident, size, replacing=row)
            row.operation, row.target_size_gb = "extend", size
            row.advance("unmount", now)
        elif operation == "remove":
            if name != row.name:
                raise error(409, "confirmation_required")
            if row.operation == "remove":
                return dto(row, user)
            if (
                row.status == "working"
                or row.step in {"create_pending", "attach_pending"}
                or (row.operation == "extend" and row.step not in {"unmount", "restored", "mounted"})
            ):
                raise error(409, "in_progress")
            # Failed creates that never reached the guest may be discarded
            # while detached. A once-mounted volume always needs guest cleanup.
            step = "discard" if row.operation == "create" and row.step in {"create", "attach"} else "cleanup"
            row.operation = "remove"
            row.advance(step, now)
        elif operation == "retry":
            if row.status != "error":
                return dto(row, user)
            if row.step == "restored":
                # A definitively rejected extension is over. Start a new revision only via /extend.
                row.target_size_gb = None
                row.advance("mounted", now, status="ready")
            else:
                if row.step == "create" and not await _booking(session, resident, user, base._db_time(now)):
                    raise error(409, "active_booking_required")
                row.advance(row.step, now, error=row.last_error_code if row.step.startswith("restore_") else None)
        await session.commit()
        return dto(row, user)
