"""Admission, view and guards for changing a managed resident's vCPU and memory.

The change deletes the server and creates it again from the same volumes and ports. This module never writes to
Nova, Cinder or Neutron; ``gpu_resident_resize_worker`` does, from the journal row committed here.
"""

import asyncio
import logging
import time
from datetime import timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import and_, or_, select, update

from app.models.db import GpuReservation, GpuResidentInstance
from app.models.flavor_composition import FlavorComposition, ResidentSizeOptions
from app.models.gpu_resident_resize import GpuResidentResize as Resize
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan
from app.services import (
    auto_backup,
    flavor_automation_policy,
    flavor_capacity,
    flavor_composition,
    flavor_eligibility,
    gpu_resident,
    gpu_resident_capabilities,
    identity_roles,
    instance_resize,
    nova,
)
from app.services import gpu_reservations as base
from app.services import gpu_resident_resize_native as native
from app.services.work_dispatcher import DispatcherUnavailable, run_native

LOG = logging.getLogger(__name__)
# Releases before SQL128 neither advance, grant on, nor delete the server of a resident in this status.
STATUS = "resizing"
PREFIX = "gpu_resident_resize_"
BOOKING_NOTICE = "gpu_resident_resizing"
ATTENTION = PREFIX + "attention"
# A booking that starts while the server may still be down is shown and confirmed like a running one.
IMMINENT = timedelta(hours=2)
# How long one request waits for a new size to become usable; the caller repeats it after ``preparing``.
PUBLISH_WAIT = 30
PUBLISH_POLL = 3
# Publication outcomes that another attempt settles. Nothing has happened to the instance yet.
PUBLISH_AGAIN = {
    "flavor_composition_readback_unavailable",
    "flavor_composition_native_outcome_unknown",
    "flavor_composition_publication_changed",
    "flavor_composition_policy_changed",
    "flavor_automation_policy_changed",
    "flavor_automation_revision_conflict",
    "Another role change is in progress",
}
PUBLISH_REFUSED = {
    "flavor_composition_not_selectable": "capacity",
    "flavor_composition_unsupported": "size_unsupported",
    "flavor_composition_profile_unavailable": "profile_changed",
}


class ResizeRequest(BaseModel):
    """Either ``vcpus`` and ``ram_mb``, or the ``flavor_id`` that earlier clients send."""

    model_config = ConfigDict(extra="forbid")

    flavor_id: str | None = Field(default=None, min_length=1, max_length=255)
    vcpus: int | None = Field(default=None, ge=1, le=1024, strict=True)
    ram_mb: int | None = Field(default=None, ge=1, le=2**31 - 1, strict=True)
    confirmation: str = Field(max_length=255)
    affected_ids: set[UUID] = Field(default_factory=set, max_length=64)

    @model_validator(mode="after")
    def one_target(self):
        given = [value is not None for value in (self.flavor_id, self.vcpus, self.ram_mb)]
        if given not in ([True, False, False], [False, True, True]):
            raise ValueError("Give vcpus and ram_mb, or flavor_id")
        return self


def error(code: str, status: int = 409) -> HTTPException:
    return HTTPException(status, PREFIX + code)


def display_name(resident) -> str:
    return resident.instance_request.get("instance_name") or resident.name


def dto(row: Resize | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row.id,
        "step": row.step,
        "status": row.result or "working",
        "error_code": row.error_code,
        "restoring": bool(row.facts.get("restoring")),
        "target": row.facts["target"],
        "previous": row.facts["previous"],
        "started_at": row.facts["started_at"] + "Z",
    }


async def _resident(session, domain, resident_id, *, lock=False):
    row = await session.get(GpuResidentInstance, resident_id, with_for_update=lock, populate_existing=lock)
    if row is None or row.domain_id != domain or row.status in gpu_resident_capabilities.LEAVING:
        raise HTTPException(404, "gpu_resident_not_found")
    return row


async def affected_reservations(session, resident_id, now) -> list[GpuReservation]:
    """Bookings that lose their server now, or whose start may fall into the change."""
    rows = await session.scalars(
        select(GpuReservation)
        .where(
            GpuReservation.resident_id == resident_id,
            GpuReservation.ends_at > now,
            or_(
                GpuReservation.status == "active",
                and_(GpuReservation.status.in_(base._EDITABLE), GpuReservation.starts_at <= now + IMMINENT),
            ),
        )
        .order_by(GpuReservation.starts_at, GpuReservation.reservation_id)
    )
    return list(rows)


async def recorded_volumes(session, resident) -> list[tuple[str, str]]:
    """(Cinder volume ID, guest mount path) of every resident data volume; refuses while one of them changes."""
    rows = (
        await session.scalars(select(GpuResidentVolume).where(GpuResidentVolume.resident_id == resident.resident_id))
    ).all()
    if any(row.status != "ready" or not row.volume_id for row in rows):
        raise error("volume_busy")
    if any((row.domain_id, row.project_id) != (resident.domain_id, resident.project_id) for row in rows):
        raise error("volume_identity")
    # A borrowed volume goes back to its project when the booking ends, also in the middle of the change, and is not
    # mounted again after a boot. None can be added meanwhile: that needs a resident that is ready.
    if await session.scalar(
        select(GpuResidentVolumeLoan.id)
        .where(
            GpuResidentVolumeLoan.resident_id == resident.resident_id,
            GpuResidentVolumeLoan.active_volume_id.is_not(None),
        )
        .limit(1)
    ):
        raise error("volumes_borrowed")
    from app.services.gpu_shared_volumes import busy

    if await busy(session, resident.resident_id):
        raise error("volumes_shared")
    return sorted((row.volume_id, row.mount_path) for row in rows)


def _check_ready(resident) -> None:
    gpu_resident_capabilities.require(resident, "resize")
    if resident.management != "managed":
        raise error("linked")
    if not resident.gpu_count:
        raise error("size_unsupported")
    if resident.status == STATUS or (resident.status == "error" and resident.last_error_code == ATTENTION):
        raise error("in_progress")
    if resident.status != "ready" or not resident.instance_id or not resident.ssh_host_key or not resident.floating_ip:
        raise error("not_ready")


async def _candidates(conn, resident, server_id, boot_size=None):
    """The current flavor, and every other one with the same GPUs that this project may use and whose disk fits."""
    info = await run_native(nova.get_server, conn, server_id)
    flavors = await run_native(nova.list_flavors, conn)
    old = native.current_flavor(info, flavors)
    local = await run_native(native.local_disk_flavors, conn)
    if old.id in local:
        raise native.Unsafe("local_disk")
    if boot_size is None:
        boot_size = resident.instance_request.get("boot_volume_size_gb") or old.disk
    offered = [
        flavor
        for flavor in flavors
        if native.same_gpu(old, flavor)
        and (flavor.vcpus, flavor.ram) != (old.vcpus, old.ram)
        and flavor.id not in local
        and native.disk_fits(flavor, old, boot_size)
        and flavor_eligibility.is_flavor_frontend_visible(flavor)
    ]
    return old, offered


async def host_fits(resident, server_id, old, target, zone) -> bool:
    """Room on the resident's own host after it leaves, or free room for a whole new server on another one."""
    unknown = False
    try:
        policy = await flavor_automation_policy.load_policy()
        if await run_native(native.same_host_capacity, resident, server_id, old, target, policy, zone):
            return True
    except DispatcherUnavailable:
        raise
    except Exception:
        LOG.warning("Resident host capacity is unavailable (resident=%s)", resident.resident_id, exc_info=True)
        unknown = True
    free = await flavor_capacity.evaluate_flavor_capacities(
        [target], project_id=resident.project_id, availability_zone=zone, fresh=True
    )
    status = free[target.id].status
    if status == "available":
        return True
    if unknown or status != "insufficient":
        raise error("capacity_unavailable", 503)
    return False


async def _observe(conn, resident, facts) -> dict:
    observed = await run_native(native.snapshot, conn, resident, facts)
    # The volume's own state follows an accepted request only after a moment.
    for volume_id in (observed["boot_volume"], *observed["volume_ids"]):
        if await auto_backup.in_flight(resident.project_id, volume_id):
            raise error("backup_running")
    return observed


async def _check_target(conn, resident, server_id, old, target, zone) -> None:
    """The same approved GPUs, quota for the increase, and a host with room."""
    for flavor in (old, target):
        _, _, profile, resource_class, count, fingerprint, _, _ = await base._profile_for_flavor(
            conn, resident.project_id, flavor.id, resident.domain_id, native_flavor=flavor
        )
        if (profile["name"], resource_class, count, fingerprint) != (
            resident.gpu_profile,
            resident.resource_class,
            resident.gpu_count,
            resident.profile_fingerprint,
        ):
            raise error("profile_changed")
    try:
        # Only the increase over the allocation that is given back counts against quota.
        await flavor_eligibility.require_flavor_eligible(conn, resident.project_id, target, current_flavor=old)
    except flavor_eligibility.FlavorEligibilityDenied:
        raise error("quota") from None
    except flavor_eligibility.FlavorEligibilityUnavailable:
        raise error("quota_unavailable", 503) from None
    if not await host_fits(resident, server_id, old, target, zone):
        raise error("capacity")


async def inspect(conn, resident, facts, flavor_id) -> dict:
    """Every check that must pass while the existing server still runs. Reads only."""
    observed = await _observe(conn, resident, facts)
    old, offered = await _candidates(conn, resident, facts["old_server"], observed["boot_size"])
    target = next((flavor for flavor in offered if flavor.id == flavor_id), None)
    if target is None:
        raise error("flavor_unavailable")
    await _check_target(conn, resident, facts["old_server"], old, target, observed["zone"])
    observed.update(old_flavor=old.id, target_flavor=target.id, previous=_size(old), target=_size(target))
    return observed


def _of_size(offered, old, vcpus, ram_mb, *, audio=True):
    """The offered flavor of this size that is most like the current one; they all have the same GPUs.

    Without ``audio`` the GPU model lost its audio function, so a flavor that still requests it comes last.
    """
    return min(
        (flavor for flavor in offered if (flavor.vcpus, flavor.ram) == (vcpus, ram_mb)),
        key=lambda flavor: (
            not audio and native.has_audio(flavor),
            flavor.extra_specs != old.extra_specs,
            native.without_audio(flavor) != native.without_audio(old),
            flavor.name,
            flavor.id,
        ),
        default=None,
    )


def _target(old) -> instance_resize.ResizeTarget:
    # The boot volume stays, so the flavor's root disk does not matter.
    return instance_resize.ResizeTarget(current=old, image_backed=False)


async def _publish(conn, resident, principal, old, size: FlavorComposition, zone, fits) -> bool:
    """Create the flavor or make it usable by the project. False: not usable yet, to be tried again."""
    try:
        await flavor_composition.save(
            conn,
            resident.project_id,
            # The composition service proves the caller's own write role in this project with Keystone again.
            {**principal, "project_id": resident.project_id},
            size,
            availability_zone=zone,
            resize=_target(old),
            fits=fits,
        )
    except HTTPException as exc:
        # Some details are objects, which cannot be looked up.
        code = exc.detail if isinstance(exc.detail, str) else ""
        if code in PUBLISH_AGAIN:
            return False
        LOG.warning("Resident size could not be provided (resident=%s, %s)", resident.resident_id, exc.detail)
        # Keystone answers 401 when a manager of the domain has no role in the resident's project. The login is fine.
        elsewhere = principal["project_id"] != resident.project_id
        if exc.status_code == 403 or (elsewhere and code == "flavor_composition_native_session_invalid"):
            raise error("project_role", 403) from None
        if exc.status_code == 401:
            raise
        if exc.status_code >= 500:
            raise error("capacity_unavailable", 503) from None
        raise error(PUBLISH_REFUSED.get(code, "flavor_unavailable")) from None
    return True


async def resolve_size(conn, resident, principal, facts, vcpus, ram_mb) -> str:
    """The flavor for a size, created when it does not exist yet. Nothing happens to the instance meanwhile."""
    observed = await _observe(conn, resident, facts)
    server_id, boot_size, zone = facts["old_server"], observed["boot_size"], observed["zone"]
    old, offered = await _candidates(conn, resident, server_id, boot_size)
    if (vcpus, ram_mb) == (old.vcpus, old.ram):
        raise error("unchanged")
    policy = await flavor_automation_policy.load_policy()
    detached = {profile["name"] for profile in policy["gpu_profiles"] if profile.get("detached_audio")}
    found = _of_size(offered, old, vcpus, ram_mb, audio=resident.gpu_profile not in detached)
    if found is not None and await flavor_composition.retained(found):
        return found.id
    try:
        size = FlavorComposition(
            vcpus=vcpus, ram_mb=ram_mb, gpu_profile_id=resident.gpu_profile, gpu_count=resident.gpu_count
        )
        target = await flavor_composition.compose(size)
    except ValidationError:
        target = None
    if target is None or not native.same_gpu(old, target):
        if found is not None:
            return found.id
        raise error("size_unsupported")
    # Never publish a size that the change would refuse afterwards.
    await _check_target(conn, resident, server_id, old, target, zone)

    async def fits(flavor) -> bool:
        try:
            return await host_fits(resident, server_id, old, flavor, zone)
        except HTTPException:
            return False

    deadline = time.monotonic() + PUBLISH_WAIT
    while True:
        if await _publish(conn, resident, principal, old, size, zone, fits):
            _, offered = await _candidates(conn, resident, server_id, boot_size)
            if any(flavor.id == target.id for flavor in offered):
                return target.id
        if time.monotonic() >= deadline:
            raise error("preparing")
        await asyncio.sleep(PUBLISH_POLL)


def _size(flavor) -> dict:
    return {"name": flavor.name, "vcpus": flavor.vcpus, "ram_mb": flavor.ram}


async def view(principal, resident_id) -> dict:
    """Database state only, so that the page can poll it while the server does not exist."""
    _, domain, _ = gpu_resident._scope(principal)
    async with base._storage() as session:
        resident = await _resident(session, domain, resident_id)
        operation = await session.get(Resize, resident_id)
        affected = await affected_reservations(session, resident_id, base._db_time(base._clock()))
        return {
            "operation": dto(operation),
            "can_start": gpu_resident_capabilities.capabilities(resident)["resize"] and resident.status == "ready",
            "confirmation_name": display_name(resident),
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


async def options(principal, resident_id) -> dict:
    _, domain, _ = gpu_resident._scope(principal)
    async with base._storage() as session:
        resident = await _resident(session, domain, resident_id)
    _check_ready(resident)
    try:
        async with gpu_resident._resident_connection(resident) as conn:
            old, offered = await _candidates(conn, resident, resident.instance_id)
            evaluated = await flavor_eligibility.evaluate_project_flavors(
                conn, resident.project_id, offered, current_flavor=old
            )
    except native.Unsafe as exc:
        raise error(str(exc)) from None
    except gpu_resident.ResidentDelegationMissing:
        raise HTTPException(409, "gpu_resident_delegation_missing") from None
    return {
        "current": {"id": old.id, **_size(old)},
        "flavors": [
            {
                "id": flavor.id,
                **_size(flavor),
                "selectable": flavor.eligibility.selectable,
                "blockers": [blocker.code for blocker in flavor.eligibility.blockers],
            }
            for flavor in evaluated
        ],
    }


async def size_options(principal, resident_id) -> ResidentSizeOptions:
    """The vCPU and memory ranges for the instance's own GPUs, evaluated by the flavor composer."""
    _, domain, _ = gpu_resident._scope(principal)
    async with base._storage() as session:
        resident = await _resident(session, domain, resident_id)
    _check_ready(resident)
    server_id = resident.instance_id
    try:
        async with gpu_resident._resident_connection(resident) as conn:
            server = await run_native(conn.compute.get_server, server_id)
            native.owned_server(server, resident, server_id)
            old, offered = await _candidates(conn, resident, server_id)

            async def own_host(probe):
                try:
                    policy = await flavor_automation_policy.load_policy()
                    return await run_native(
                        native.own_host_region, resident, server_id, old, probe, policy, server.availability_zone
                    )
                except DispatcherUnavailable:
                    raise
                except Exception:
                    LOG.warning("Resident host range is unavailable (resident=%s)", resident_id, exc_info=True)
                    return None

            result = await flavor_composition.options(
                conn,
                resident.project_id,
                availability_zone=server.availability_zone,
                resize=_target(old),
                fixed_gpu=flavor_composition.FixedGpu(
                    profile_id=resident.gpu_profile,
                    count=resident.gpu_count,
                    own_host=own_host,
                    same_gpu=lambda probe: native.same_gpu(old, probe),
                    existing=tuple((flavor.vcpus, flavor.ram) for flavor in offered),
                ),
            )
    except native.Unsafe as exc:
        raise error(str(exc)) from None
    except gpu_resident.ResidentDelegationMissing:
        raise HTTPException(409, "gpu_resident_delegation_missing") from None
    eligibility = next((row.preview.eligibility for row in result.variants if row.preview), None)
    quota = None
    if eligibility is not None and not any("unavailable" in item.code for item in eligibility.blockers):
        # The instance gives its own allocation back.
        quota = {
            axis: None if left == -1 else left + used
            for axis, left, used in (
                ("vcpus", eligibility.remaining.cores, old.vcpus),
                ("ram_mb", eligibility.remaining.ram_mb, old.ram),
            )
        }
    return ResidentSizeOptions(
        **result.model_dump(),
        current={
            "vcpus": old.vcpus,
            "ram_mb": old.ram,
            "gpu_profile_id": resident.gpu_profile,
            "gpu_count": resident.gpu_count,
        },
        quota=quota,
    )


async def _admit(session, resident, request: ResizeRequest, now):
    """Database conditions; evaluated again under the resident lock when the change is recorded."""
    _check_ready(resident)
    from app.services import gpu_resident_packages

    await gpu_resident_packages.assert_idle(session, resident.resident_id)
    affected = await affected_reservations(session, resident.resident_id, now)
    if request.confirmation != display_name(resident) or {str(item) for item in request.affected_ids} != {
        row.reservation_id for row in affected
    }:
        raise error("confirmation")
    # An SSH grant whose outcome is not known yet may still be running.
    if await session.scalar(
        select(GpuReservation.reservation_id)
        .where(
            GpuReservation.resident_id == resident.resident_id,
            GpuReservation.status.in_(base._EDITABLE),
            GpuReservation.instance_id.is_not(None),
            GpuReservation.resource_released_at.is_(None),
        )
        .limit(1)
    ):
        raise error("grant_busy")
    return affected, await recorded_volumes(session, resident)


@identity_roles._complete_mutation
async def start(principal, resident_id, request: ResizeRequest) -> dict:
    _, domain, user = gpu_resident._scope(principal)
    async with base._storage() as session:
        resident = await _resident(session, domain, resident_id)
        _, volumes = await _admit(session, resident, request, base._db_time(base._clock()))
    await base._verify_project_writer(resident.project_id, user)
    facts = {"old_server": resident.instance_id, "recorded_volumes": [volume for volume, _ in volumes]}
    try:
        async with gpu_resident._resident_connection(resident) as conn:
            flavor_id = request.flavor_id
            if flavor_id is None:
                flavor_id = await resolve_size(conn, resident, principal, facts, request.vcpus, request.ram_mb)
                facts["composed"] = True
            observed = await inspect(conn, resident, facts, flavor_id)
    except native.Unsafe as exc:
        raise error(str(exc)) from None
    except gpu_resident.ResidentDelegationMissing:
        raise HTTPException(409, "gpu_resident_delegation_missing") from None
    now = base._db_time(base._clock())
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {gpu_resident._resident_lock(resident_id)})
        resident = await _resident(session, domain, resident_id, lock=True)
        affected, volumes = await _admit(session, resident, request, now)
        if (resident.instance_id, [volume for volume, _ in volumes]) != (
            facts["old_server"],
            facts["recorded_volumes"],
        ):
            raise error("changed")
        row = await session.get(Resize, resident_id, with_for_update=True)
        if row is not None and unresolved(row):
            raise error("in_progress")
        if row is None:
            row = Resize(resident_id=resident_id, revision=0)
            session.add(row)
        row.id = str(uuid4())
        row.actor_id = user
        row.step = "preflight"
        row.result = row.error_code = None
        row.revision += 1
        row.step_at = row.due_at = now
        # The disk and port IDs and everything needed to build the server again are durable before anything stops.
        row.facts = {
            **facts,
            **observed,
            "mounts": [path for _, path in volumes],
            "affected": [
                {"reservation": item.reservation_id, "user": item.user_id, "project": item.project_id}
                for item in affected
            ],
            "attempts": [],
            "started_at": now.isoformat(),
        }
        # Without a server ID, a release before SQL128 has nothing to delete or to report as missing.
        resident.status, resident.instance_id, resident.last_error_code = STATUS, None, None
        resident.updated_at = now
        for item in affected:
            item.last_error_code = BOOKING_NOTICE
        await session.commit()
        return dto(row)


@identity_roles._complete_mutation
async def retry(principal, resident_id) -> dict:
    """Continue a change that needed attention. It looks at what exists first and never starts from the beginning."""
    _, domain, user = gpu_resident._scope(principal)
    now = base._db_time(base._clock())
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {gpu_resident._resident_lock(resident_id)})
        resident = await _resident(session, domain, resident_id, lock=True)
        row = await session.get(Resize, resident_id, with_for_update=True)
        if row is None or row.result != "attention":
            raise error("nothing_to_retry")
        row.actor_id, row.step, row.result, row.error_code = user, "recover", None, None
        row.revision += 1
        row.step_at = row.due_at = now
        resident.status, resident.last_error_code, resident.updated_at = STATUS, None, now
        # The people waiting see that it is being worked on again, not that it is stuck.
        await session.execute(
            update(GpuReservation)
            .where(GpuReservation.resident_id == resident_id, GpuReservation.last_error_code == ATTENTION)
            .values(last_error_code=BOOKING_NOTICE)
        )
        await session.commit()
        return dto(row)


# ---------------------------------------------------------------------------
# Guards used by the rest of the application
# ---------------------------------------------------------------------------


def unresolved(row: Resize) -> bool:
    return row.result is None or row.result == "attention"


async def assert_idle(session, resident_id: str) -> None:
    row = await session.get(Resize, resident_id)
    if row is not None and unresolved(row):
        raise error("in_progress")


async def _held() -> set[str]:
    """Every server, disk, port and floating IP that an unfinished resize depends on."""
    if base.get_session_factory() is None:
        return set()
    async with base._storage() as session:
        rows = (
            await session.scalars(
                select(Resize.facts).where(or_(Resize.result.is_(None), Resize.result == "attention"))
            )
        ).all()
    held = set()
    for facts in rows:
        held |= {facts["old_server"], facts.get("new_server"), facts["boot_volume"], *facts["volume_ids"]}
        for port in facts["ports"]:
            held |= {port["id"], *(item["id"] for item in port["floating_ips"])}
    return held - {None}


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _strings(item)


async def holds(arguments) -> bool:
    """Whether a change names something, at any depth, that an unfinished resize depends on.

    The disks and ports are attached to nothing for a while, so their own state does not protect them.
    """
    held = await _held()
    return bool(held) and not held.isdisjoint(_strings(arguments))


def busy() -> HTTPException:
    return HTTPException(
        409,
        {
            "code": PREFIX + "in_progress",
            "message": "상주 인스턴스의 CPU·메모리를 변경하는 중입니다. 완료된 뒤 다시 시도하세요",
        },
    )


async def changing(server) -> bool:
    """Whether a server belongs to a resident with an unfinished resize, also before its ID has been recorded.

    For background work that reads servers itself: schedules must not stop, shelve or delete one of them.
    """
    labels = server.get("metadata") if isinstance(server, dict) else getattr(server, "metadata", None)
    resident_id = labels.get(native.RESIDENT) if isinstance(labels, dict) else None
    if not resident_id or base.get_session_factory() is None:
        return False
    async with base._storage() as session:
        row = await session.get(Resize, resident_id)
    return row is not None and unresolved(row)


async def guard_resources(request: Request) -> None:
    """Router dependency: refuse a write whose path, query or JSON body names a held resource."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    held = await _held()
    if not held:
        return
    named = {*_strings(dict(request.path_params)), *request.query_params.values()}
    try:
        named.update(_strings(await request.json()))
    except ValueError:
        pass  # No JSON body: an ID can only be in the URL.
    if named & held:
        raise busy()
