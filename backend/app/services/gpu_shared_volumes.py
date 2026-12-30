"""Shared volumes of resident instances: views and intents.

Only gpu_shared_volume_worker changes Cinder, Nova, Neutron or a guest. docs/adr/0002-shared-volume-file-system.md
explains the file system, its limits and why everything here is off by default.
"""

from uuid import uuid4

from fastapi import HTTPException
from openstack.exceptions import ResourceNotFound
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.config import get_settings
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan
from app.models.gpu_shared_volume import GpuSharedVolume as Volume
from app.models.gpu_shared_volume import GpuSharedVolumeMember as Member
from app.models.gpu_shared_volume import GpuSharedVolumeNode as Node
from app.services import domain_scope, gpu_resident, gpu_resident_capabilities, gpu_shared_volume_fence
from app.services import gpu_reservations as base
from app.services import gpu_resident_volumes as owned
from app.services.gpu_shared_volume_guest import MAX_MEMBERS
from app.services.work_dispatcher import run_native

PREFIX = "gpu_shared_volume_"
MAX_USER_VOLUMES = 4
MAX_NODE_NUMBER = 254  # o2cb
# The instance is prepared, but its address keeps it from the others; the next check may already find that solved.
ADDRESS_ERRORS = {
    PREFIX + code: code
    for code in ("other_network", "address_unknown", "address_in_use", "address_missing", "address_pending")
}
LEFT = "left"  # The member failed and holds nothing any more; the row only tells the user why.


class PrepareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allow_restart: bool = False
    affected_ids: set[str] = Field(default_factory=set, max_length=64)


def error(status: int, code: str) -> HTTPException:
    return HTTPException(status, PREFIX + code)


def enabled() -> bool:
    return get_settings().gpu_resident_shared_volumes_enabled


def _require_enabled() -> None:
    if not enabled():
        raise error(409, "disabled")
    if not gpu_shared_volume_fence.available(get_settings()):
        # A stalled member could not be cut off, and its late writes would destroy the volume. No switch overrides this.
        raise error(409, "fence_missing")


def member_dto(row: Member, resident_id: str, names: dict[str, str]) -> dict:
    return {
        "resident_id": row.resident_id,
        "resident_name": names.get(row.resident_id, ""),
        "here": row.resident_id == resident_id,
        "step": row.step,
        "status": row.status,
        "leaving": row.leaving,
        "home_path": owned.home_path(row) if row.step == "mounted" else None,
        "last_error_code": row.last_error_code,
    }


def dto(row: Volume, members: list[Member], resident_id: str, user: str, names: dict[str, str]) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "size_gb": row.size_gb,
        "is_owner": row.user_id == user,
        "formatted": row.formatted,
        "step": row.step,
        "status": row.status,
        "last_error_code": row.last_error_code,
        "members": [member_dto(member, resident_id, names) for member in members],
    }


def node_dto(node: Node | None) -> dict:
    if node is None:
        return {"ready": False, "status": "none", "step": None, "last_error_code": None}
    return {
        "ready": node.enrolled and node.status == "ready",
        "status": node.status,
        "step": node.step,
        "last_error_code": node.last_error_code,
    }


async def _node(session, resident_id: str, *, lock: bool = False) -> Node | None:
    query = select(Node).where(Node.resident_id == resident_id)
    return await session.scalar(query.with_for_update() if lock else query)


async def _members(session, shared_id: str) -> list[Member]:
    rows = await session.scalars(select(Member).where(Member.shared_id == shared_id).order_by(Member.created_at))
    return list(rows)


async def list_shared(principal: dict, resident_id: str) -> dict:
    from app.services.gpu_resident_resize import affected_reservations

    _, domain, user = gpu_resident._scope(principal)
    manager = await domain_scope.principal_is_domain_manager(principal)
    now = base._db_time(base._clock())
    async with base._storage() as session:
        resident = await owned._resident(session, domain, resident_id)
        query = select(Volume).where(Volume.domain_id == domain, Volume.project_id == resident.project_id)
        if not manager:
            query = query.where(Volume.user_id == user)
        volumes = list(await session.scalars(query.order_by(Volume.name, Volume.id)))
        members: dict[str, list[Member]] = {row.id: [] for row in volumes}
        names: dict[str, str] = {}
        if volumes:
            rows = await session.execute(
                select(Member, GpuResidentInstance.name)
                .join(GpuResidentInstance, GpuResidentInstance.resident_id == Member.resident_id)
                .where(Member.shared_id.in_(members))
                .order_by(Member.created_at, Member.id)
            )
            for member, name in rows:
                members[member.shared_id].append(member)
                names[member.resident_id] = name
        affected = await affected_reservations(session, resident_id, now) if manager and enabled() else []
        return {
            "enabled": enabled(),
            "protected": gpu_shared_volume_fence.available(get_settings()),
            "node": node_dto(await _node(session, resident_id)),
            "can_prepare": manager,
            "can_write": resident.status == "ready" and bool(await owned._booking(session, resident, user, now)),
            "max_members": MAX_MEMBERS,
            "volumes": [dto(row, members[row.id], resident_id, user, names) for row in volumes],
            "affected": [
                {
                    "id": row.reservation_id,
                    "user": row.access_user,
                    "status": row.status,
                    "starts_at": base._iso(row.starts_at),
                    "ends_at": base._iso(row.ends_at),
                }
                for row in affected
            ],
        }


async def _open(session, domain: str, resident_id: str, user: str) -> GpuResidentInstance:
    """Lock the instance and its project, in the same order as the other volume requests."""
    from app.services import gpu_resident_packages
    from app.services.gpu_resident_resize import assert_idle

    await base._lock_profiles(session, domain, {gpu_resident._resident_lock(resident_id)})
    resident = await owned._resident(session, domain, resident_id, lock=True)
    gpu_resident_capabilities.require(resident, "shared_volumes")
    await assert_idle(session, resident_id)
    await gpu_resident_packages.assert_idle(session, resident_id)
    await base._lock_profiles(session, domain, {f"volume-project:{resident.project_id}", f"volume-user:{user}"})
    return resident


async def _assert_can_join(session, resident, user: str, name: str) -> str:
    access_user = await owned._booking(session, resident, user, base._db_time(base._clock()))
    if not access_user:
        raise error(409, "active_booking_required")
    if resident.status != "ready" or not resident.trust_id or not resident.ssh_host_key:
        raise error(409, "resident_unavailable")
    node = await _node(session, resident.resident_id)
    if node is None or not node.enrolled or node.status != "ready":
        raise error(409, ADDRESS_ERRORS.get(node and node.last_error_code, "not_prepared"))
    # The names of all volumes of one user share the ~/data directory of this instance.
    own = await session.scalar(
        select(GpuResidentVolume.id).where(
            GpuResidentVolume.resident_id == resident.resident_id,
            GpuResidentVolume.user_id == user,
            GpuResidentVolume.name == name,
        )
    )
    borrowed = await session.scalars(
        select(GpuResidentVolumeLoan.mount_path).where(
            GpuResidentVolumeLoan.resident_id == resident.resident_id,
            GpuResidentVolumeLoan.user_id == user,
            GpuResidentVolumeLoan.active_volume_id.is_not(None),
        )
    )
    if own or any(path.endswith(f"/{name}") for path in borrowed):
        raise error(409, "name_taken")
    return access_user


def _new_member(shared: Volume, resident, access_user: str, now) -> Member:
    identifier = str(uuid4())
    return Member(
        id=identifier,
        shared_id=shared.id,
        resident_id=resident.resident_id,
        access_user=access_user,
        mount_path=f"/mnt/afterglow/{access_user}/shared-{identifier}/{shared.name}",
        leaving=False,
        status="working",
        step="wait",
        revision=1,
        created_at=now,
        updated_at=now,
        step_at=now,
    )


async def create(principal: dict, resident_id: str, name: str, size: int) -> dict:
    _require_enabled()
    _, domain, user = gpu_resident._scope(principal)
    async with base._storage() as session:
        resident = await _open(session, domain, resident_id, user)
        access_user = await _assert_can_join(session, resident, user, name)
        rows = list(await session.scalars(select(Volume).where(Volume.domain_id == domain, Volume.user_id == user)))
        if any(row.name == name for row in rows):
            raise error(409, "name_taken")
        if len(rows) >= MAX_USER_VOLUMES:
            raise error(409, "count_limit")
        await owned._check_limits(session, resident, user, size, shared=True)
        await owned._check_quota(session, resident, size)
        now = base._db_time(base._clock())
        shared = Volume(
            id=str(uuid4()),
            domain_id=domain,
            project_id=resident.project_id,
            user_id=user,
            name=name,
            size_gb=size,
            formatted=False,
            status="working",
            step="create",
            revision=1,
            created_at=now,
            updated_at=now,
            step_at=now,
        )
        member = _new_member(shared, resident, access_user, now)
        session.add(shared)
        await session.flush()
        session.add(member)
        await session.commit()
        return dto(shared, [member], resident_id, user, {resident_id: resident.name})


async def _shared(session, resident, shared_id: str, user: str, *, manager: bool = False) -> Volume:
    row = await session.get(Volume, shared_id, with_for_update=True)
    if (
        row is None
        or (row.domain_id, row.project_id) != (resident.domain_id, resident.project_id)
        or (row.user_id != user and not manager)
    ):
        raise error(404, "not_found")
    return row


def outside_attachments(volume, servers: set[str]) -> bool:
    """Whether Cinder shows an attachment that is not one of the members, for example made in Horizon."""
    attachments = volume.attachments
    return not isinstance(attachments, list) or any(
        not isinstance(item, dict) or item.get("server_id") not in servers for item in attachments
    )


async def _assert_attachable(resident, shared: Volume, servers: set[str]) -> None:
    try:
        async with gpu_resident._resident_connection(resident) as conn:
            volume = await run_native(conn.block_storage.get_volume, shared.volume_id)
    except ResourceNotFound:
        raise error(409, "volume_missing") from None
    except Exception as exc:
        raise error(503, "unavailable") from exc
    if volume.is_multiattach is not True:
        raise error(409, "type")
    if outside_attachments(volume, servers):
        raise error(409, "outside_attachment")


async def join(principal: dict, resident_id: str, shared_id: str) -> dict:
    _require_enabled()
    _, domain, user = gpu_resident._scope(principal)
    async with base._storage() as session:
        resident = await _open(session, domain, resident_id, user)
        shared = await _shared(session, resident, shared_id, user)
        access_user = await _assert_can_join(session, resident, user, shared.name)
        members = await _members(session, shared_id)
        existing = next((row for row in members if row.resident_id == resident_id), None)
        if existing and existing.step != LEFT:
            raise error(409, "already_joined")
        active = [row.resident_id for row in members if row.step != LEFT]
        if shared.status != "ready" or not shared.volume_id or (active and not shared.formatted):
            raise error(409, "not_formatted")
        if len(active) >= MAX_MEMBERS:
            raise error(409, "member_limit")
        if active and await session.scalar(
            select(Node.id)
            .where(Node.resident_id.in_(active), Node.last_error_code == PREFIX + "address_pending")
            .limit(1)
        ):
            raise error(409, "peer_address_pending")
        servers = await session.scalars(
            select(GpuResidentInstance.instance_id).where(GpuResidentInstance.resident_id.in_([*active, resident_id]))
        )
        await _assert_attachable(resident, shared, set(servers))
        if existing:
            await session.delete(existing)
            await session.flush()
        member = _new_member(shared, resident, access_user, base._db_time(base._clock()))
        session.add(member)
        await session.commit()
        return member_dto(member, resident_id, {resident_id: resident.name})


async def leave(principal: dict, resident_id: str, shared_id: str) -> dict:
    """Also with the feature switched off: a volume must always be able to go."""
    _, domain, user = gpu_resident._scope(principal)
    manager = await domain_scope.principal_is_domain_manager(principal)
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {gpu_resident._resident_lock(resident_id)})
        resident = await owned._resident(session, domain, resident_id, lock=True)
        shared = await _shared(session, resident, shared_id, user, manager=manager)
        member = await session.scalar(
            select(Member).where(Member.shared_id == shared.id, Member.resident_id == resident_id).with_for_update()
        )
        if member is None:
            raise error(404, "not_found")
        if member.step == LEFT:
            await session.delete(member)
        else:
            member.leaving = True
        await session.commit()
        return {"leaving": True}


async def remove(principal: dict, resident_id: str, shared_id: str, confirmation: str) -> dict:
    _, domain, user = gpu_resident._scope(principal)
    manager = await domain_scope.principal_is_domain_manager(principal)
    async with base._storage() as session:
        resident = await _open(session, domain, resident_id, user)
        shared = await _shared(session, resident, shared_id, user, manager=manager)
        if confirmation != shared.name:
            raise error(409, "confirmation_required")
        members = await _members(session, shared_id)
        if any(row.step != LEFT for row in members):
            raise error(409, "in_use")
        if shared.status == "working" and shared.step not in {"delete", "delete_pending"}:
            raise error(409, "in_progress")
        if shared.status != "working":
            shared.advance("delete", base._clock())
        for row in members:
            await session.delete(row)
        await session.commit()
        return dto(shared, [], resident_id, user, {})


async def prepare(principal: dict, resident_id: str, request: PrepareRequest) -> dict:
    """The manager's explicit decision. A restart ends every job, so each affected booking must be confirmed."""
    from app.services.gpu_resident_resize import affected_reservations

    _require_enabled()
    _, domain, user = gpu_resident._scope(principal)
    async with base._storage() as session:
        resident = await _open(session, domain, resident_id, user)
        if resident.status != "ready" or not resident.floating_ip or not resident.ssh_host_key:
            raise error(409, "resident_unavailable")
        now = base._clock()
        affected = {row.reservation_id for row in await affected_reservations(session, resident_id, base._db_time(now))}
        if affected and request.affected_ids != affected:
            raise error(409, "booking_confirmation")
        node = await _node(session, resident_id, lock=True)
        if node is not None and node.status == "working":
            raise error(409, "in_progress")
        if await session.scalar(
            select(Member.id).where(Member.resident_id == resident_id, Member.step != LEFT).limit(1)
        ):
            raise error(409, "in_use")
        if node is None:
            highest = await session.scalar(select(func.max(Node.number)).where(Node.project_id == resident.project_id))
            if (highest or 0) >= MAX_NODE_NUMBER:
                raise error(409, "node_limit")
            node = Node(
                id=str(uuid4()),
                resident_id=resident_id,
                domain_id=domain,
                project_id=resident.project_id,
                number=(highest or 0) + 1,
                address="",  # The worker reads it from Neutron.
                enrolled=False,
                retired=False,
                changes=0,
                table_ack=0,
                revision=0,
                created_at=base._db_time(now),
            )
            session.add(node)
        node.allow_restart = request.allow_restart
        node.confirmed_ids = sorted(affected)
        node.advance("prepare", now)
        await session.commit()
        return node_dto(node)


async def assert_unused(session, resident_id: str) -> None:
    """Before an instance is removed. Rows of finished members only carry a message, so they go along."""
    if await session.scalar(select(Member.id).where(Member.resident_id == resident_id, Member.step != LEFT).limit(1)):
        raise HTTPException(409, "gpu_resident_has_volumes")
    for row in await session.scalars(select(Member).where(Member.resident_id == resident_id)):
        await session.delete(row)


async def busy(session, resident_id: str) -> bool:
    """A member or a running preparation, which a rebuild of the server would pull the ground from under."""
    member = select(Member.id).where(Member.resident_id == resident_id, Member.step != LEFT).limit(1)
    node = select(Node.id).where(Node.resident_id == resident_id, Node.status == "working", Node.step != "retiring")
    return bool(await session.scalar(member) or await session.scalar(node))


async def is_shared(session, volume_id: str) -> bool:
    return bool(await session.scalar(select(Volume.id).where(Volume.volume_id == volume_id).limit(1)))


async def interrupted_bookings(session, resident_id: str, now) -> list[GpuReservation]:
    """Bookings that a restart at this moment would hit."""
    rows = await session.scalars(
        select(GpuReservation).where(
            GpuReservation.resident_id == resident_id,
            GpuReservation.status == "active",
            GpuReservation.ends_at > now,
        )
    )
    return list(rows)
