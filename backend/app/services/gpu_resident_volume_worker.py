"""Reconcile one durable resident-volume step at a time, without provider waits."""

import asyncio
import logging
from datetime import timedelta
from uuid import UUID

from openstack.exceptions import HttpException, ResourceNotFound
from sqlalchemy import and_, select

from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_resident_volume import GpuResidentVolume as Volume
from app.services import gpu_reservations as base
from app.services import gpu_resident, gpu_resident_ssh, gpu_resident_volume_guest, nova, space_policy
from app.services.gpu_resident_volumes import PREFIX
from app.services.work_dispatcher import DispatcherUnavailable, checkpoint, run_native

LOG = logging.getLogger(__name__)
TAG = "afterglow_gpu_resident_volume_id"
SETTLE = timedelta(minutes=2)
TIMEOUT = timedelta(minutes=35)
_linked: set[str] = set()  # Bookings whose links this process has made or tried; a repeated try changes nothing.


class Stop(Exception):
    """A stable user-facing worker error without provider/guest output."""


def _name(row):
    return f"afterglow-resident-volume-{row.id}"


def _lookup(conn, row):
    storage = conn.block_storage
    if row.volume_id:
        try:
            volume = storage.get_volume(row.volume_id)
        except ResourceNotFound:
            return None
        if volume.project_id is None:
            # Some Cinder policies hide the tenant attribute from members. A
            # positive match in the trust project's non-admin list proves scope.
            if not any(v.id == volume.id for v in storage.volumes(name=_name(row), all_projects=False)):
                raise Stop("identity_unverified")
        elif volume.project_id != row.project_id:
            raise Stop("identity_unverified")
    else:
        matches = [v for v in storage.volumes(name=_name(row), all_projects=False) if v.name == _name(row)]
        if not matches:
            return None
        if len(matches) != 1:
            raise Stop("identity_unverified")
        volume = matches[0]
        if volume.project_id not in (None, row.project_id):
            raise Stop("identity_unverified")
    if (
        volume.name != _name(row)
        or not isinstance(volume.metadata, dict)
        or volume.metadata.get(TAG) != row.id
        or (row.volume_id and volume.id != row.volume_id)
        or str(UUID(volume.id)) != volume.id
    ):
        raise Stop("identity_unverified")
    return volume


async def _observe(conn, resident, row, volume):
    cinder = volume.attachments
    if (
        not isinstance(cinder, list)
        or len(cinder) > 1
        or any(
            not isinstance(item, dict)
            or item.get("server_id") != resident.instance_id
            or item.get("volume_id", volume.id) != volume.id
            for item in cinder
        )
    ):
        raise Stop("identity_unverified")
    attachments = await run_native(nova.list_volume_attachments, conn, resident.instance_id)
    matches = [item for item in attachments if (item.get("volume_id") or item.get("id")) == volume.id]
    if len(matches) > 1 or any(
        item.get("server_id") != resident.instance_id or item.get("delete_on_termination") is True for item in matches
    ):
        raise Stop("identity_unverified")
    if bool(cinder) != bool(matches):
        return "transition"
    if cinder and volume.status == "in-use":
        return "attached"
    if not cinder and volume.status == "available":
        return "available"
    if not cinder and volume.status in {"error", "error_deleting", "error_extending"}:
        return volume.status
    return "transition"


async def _save(row, now, step=None, *, status="working", error=None, volume=None, delete=False, complete=False):
    await checkpoint()
    async with base._storage() as session:
        current = await session.get(Volume, row.id, with_for_update=True)
        if not current or current.status != "working" or current.revision != row.revision:
            return False
        if delete:
            await session.delete(current)
        elif step:
            if volume:
                current.volume_id = volume
            if complete and current.target_size_gb is not None:
                current.size_gb, current.target_size_gb = current.target_size_gb, None
            if step == "restored":
                current.target_size_gb = None
            current.advance(step, now, status=status, error=error)
        else:
            current.updated_at = base._db_time(now)
        await session.commit()
        return True


def _definite(exc):
    # 408 and 5xx are ambiguous. Re-observe after 409 as a concurrent state
    # transition can be the reason for the rejection.
    return isinstance(exc, HttpException) and exc.status_code in (400, 401, 403, 404, 413, 422, 429)


async def _write(row, now, pending, call, *args, **kwargs):
    if not await _save(row, now, pending, error=row.last_error_code):
        return
    row.revision += 1
    row.step = pending
    try:
        await run_native(call, *args, **kwargs)
    except DispatcherUnavailable:
        raise
    except Exception as exc:
        if _definite(exc):
            code = PREFIX + ("quota" if exc.status_code == 413 else "native_rejected")
            if pending == "extend_pending":
                await _save(row, now, "restore_attach", error=code)
            else:
                await _save(row, now, pending.removesuffix("_pending"), status="error", error=code)
        # Unknown result: keep the pending checkpoint. Do not replay this call.


async def _wait(row, now, code="operation_timeout"):
    if base._db_time(now) - row.step_at >= TIMEOUT:
        await _save(row, now, row.step, status="error", error=PREFIX + code)
    else:
        await _save(row, now)


async def _guest(resident, row, now, action, size, next_step, **kwargs):
    await checkpoint()
    rc = await gpu_resident_volume_guest.run(resident, row, row.volume_id, action, size)
    if rc == 75:
        raise Stop("busy")
    if rc in {76, 78}:
        await _wait(row, now)
    elif rc == 74 and next_step in {"mounted", "restored"}:
        # Mounted and usable; only the link in the home directory could not be made.
        kwargs.setdefault("error", PREFIX + "home_blocked")
        await _save(row, now, next_step, **kwargs)
    elif rc != 0:
        raise Stop("guest_failed")
    else:
        await _save(row, now, next_step, **kwargs)


async def _advance(conn, resident, row, now):
    server = await run_native(nova.get_server, conn, resident.instance_id)
    if server.id != resident.instance_id or not gpu_resident._server_matches(resident, server):
        raise Stop("identity_unverified")
    if str(server.status).upper() != "ACTIVE":
        raise Stop("resident_unavailable")
    volume = await run_native(_lookup, conn, row)
    step = row.step
    elapsed = base._db_time(now) - row.step_at
    if volume is None:
        if step == "create":
            await _write(
                row,
                now,
                "create_pending",
                conn.block_storage.create_volume,
                name=_name(row),
                size=row.size_gb,
                metadata={TAG: row.id},
            )
        elif step == "create_pending":
            # Cinder has no idempotency key. Absence cannot prove that a POST
            # never arrived. Even user retry may only reconcile this intent.
            if elapsed >= SETTLE:
                raise Stop("create_unconfirmed")
            await _wait(row, now)
        elif step == "delete_pending" or (step in {"discard", "delete"} and not row.volume_id):
            await _save(row, now, delete=True)
        else:
            raise Stop("identity_unverified")
        return
    state = await _observe(conn, resident, row, volume)
    if step in {"create", "create_pending"}:
        if volume.size != row.size_gb or state == "attached":
            raise Stop("identity_unverified")
        await _save(row, now, "attach", volume=volume.id)
        return
    if not row.volume_id:
        raise Stop("identity_unverified")
    if step in {"attach", "attach_pending", "restore_attach", "restore_attach_pending"}:
        restoring = step.startswith("restore_")
        size = row.size_gb if restoring else row.target_size_gb or row.size_gb
        if state == "transition":
            await _wait(row, now)
        elif volume.size != size:
            raise Stop("identity_unverified")
        elif state == "attached":
            await _save(row, now, "restore_mount" if restoring else "mount", error=row.last_error_code)
        elif state != "available":
            raise Stop("restore_failed" if restoring else "native_failed")
        elif not step.endswith("_pending"):
            await _write(row, now, f"{step}_pending", nova.attach_volume, conn, resident.instance_id, volume.id)
        elif elapsed >= SETTLE:
            await _save(row, now, step.removesuffix("_pending"), error=row.last_error_code)
        else:
            await _wait(row, now)
    elif step in {"mount", "restore_mount", "unmount", "cleanup", "discard"}:
        if step == "discard" and state in {"available", "error", "error_deleting", "error_extending"}:
            # The abandoned create never got as far as a guest mount.
            await _save(row, now, "delete")
        elif state == "transition":
            await _wait(row, now)
        elif state != "attached":
            raise Stop("identity_unverified")
        elif step in {"unmount", "cleanup", "discard"}:
            await _guest(resident, row, now, "cleanup" if step == "discard" else step, row.size_gb, "detach")
        elif step == "restore_mount":
            await _guest(
                resident,
                row,
                now,
                "mount",
                row.size_gb,
                "restored",
                status="error",
                error=row.last_error_code or PREFIX + "extend_failed",
            )
        else:
            size = row.target_size_gb or row.size_gb
            action = "create" if row.operation == "create" else "grow"
            await _guest(resident, row, now, action, size, "mounted", status="ready", complete=True)
    elif step in {"detach", "detach_pending"}:
        if state == "available" or (
            row.operation == "remove" and state in {"error", "error_deleting", "error_extending"}
        ):
            await _save(row, now, "extend" if row.operation == "extend" else "delete")
        elif state == "attached" and step == "detach":
            await _write(row, now, "detach_pending", nova.detach_volume, conn, resident.instance_id, volume.id)
        elif state == "attached" and elapsed >= SETTLE:
            await _save(row, now, "detach")
        else:
            await _wait(row, now)
    elif step in {"extend", "extend_pending"}:
        if state == "available" and volume.size == row.target_size_gb:
            await _save(row, now, "attach")
        elif state == "available" and volume.size == row.size_gb:
            if step == "extend":
                await _write(
                    row, now, "extend_pending", conn.block_storage.extend_volume, volume.id, row.target_size_gb
                )
            elif elapsed >= SETTLE:
                await _save(row, now, "restore_attach", error=PREFIX + "extend_failed")
            else:
                await _wait(row, now)
        elif state == "error_extending":
            # Nova cannot attach a volume in this provider state. On retry,
            # re-observe both old and new sizes; never reset Cinder's status.
            raise Stop("restore_failed")
        elif state == "transition":
            await _wait(row, now)
        else:
            raise Stop("identity_unverified")
    elif step in {"delete", "delete_pending"}:
        if state == "error_deleting" and step == "delete_pending":
            await _save(row, now, "delete", status="error", error=PREFIX + "native_failed")
        elif state in {"available", "error", "error_deleting", "error_extending"}:
            if step == "delete":
                await _write(
                    row, now, "delete_pending", conn.block_storage.delete_volume, volume.id, ignore_missing=True
                )
            elif elapsed >= SETTLE:
                await _save(row, now, "delete")
            else:
                await _wait(row, now)
        elif state == "transition":
            await _wait(row, now)
        else:
            raise Stop("identity_unverified")
    else:
        raise Stop("operation_invalid")


async def _one(row, resident, now):
    if not await space_policy.allows_deferred_work(row.domain_id):
        return
    try:
        if (
            not resident
            or resident.domain_id != row.domain_id
            or resident.project_id != row.project_id
            or not resident.instance_id
            or not resident.floating_ip
            or not resident.ssh_host_key
        ):
            raise Stop("resident_unavailable")
        async with gpu_resident._resident_connection(resident) as conn:
            await _advance(conn, resident, row, now)
    except DispatcherUnavailable:
        raise
    except (Stop, gpu_resident_ssh.ManagementSshError) as exc:
        code = PREFIX + str(exc) if isinstance(exc, Stop) else str(exc)
        await _save(row, now, row.step, status="error", error=code)
    except (gpu_resident.ResidentDelegationMissing, ResourceNotFound):
        await _save(row, now, row.step, status="error", error=PREFIX + "resident_unavailable")
    except Exception:
        LOG.warning("Resident volume step failed (id=%s, step=%s)", row.id, row.step)
        await _wait(row, now)


async def _link_existing(now) -> None:
    """Show volumes from before ~/data existed in the home directory of the current booking.

    The volumes also work without the links, so a failure is not repeated until the next booking or restart.
    """
    at = base._db_time(now)
    async with base._storage() as session:
        rows = await session.execute(
            select(GpuReservation.reservation_id, Volume.access_user, GpuResidentInstance)
            .join(GpuResidentInstance, GpuResidentInstance.resident_id == Volume.resident_id)
            .join(
                GpuReservation,
                and_(
                    GpuReservation.resident_id == Volume.resident_id,
                    GpuReservation.user_id == Volume.user_id,
                    GpuReservation.access_user == Volume.access_user,
                ),
            )
            .where(
                Volume.step.in_(("mounted", "restored")),
                GpuResidentInstance.status == "ready",
                GpuReservation.status == "active",
                GpuReservation.instance_id.is_not(None),
                GpuReservation.starts_at <= at,
                GpuReservation.ends_at > at,
            )
        )
        bookings = {booking: (user, resident) for booking, user, resident in rows}
    _linked.intersection_update(bookings)
    for booking in sorted(bookings.keys() - _linked)[:4]:
        user, resident = bookings[booking]
        if not await space_policy.allows_deferred_work(resident.domain_id):
            continue
        _linked.add(booking)
        try:
            await checkpoint()
            result = await gpu_resident_volume_guest.link_home(resident, user)
        except gpu_resident_ssh.ManagementSshError as exc:
            result = str(exc)
        if result:
            LOG.warning("Volume links were not made (reservation=%s, result=%s)", booking, result)


async def tick(*, now=None) -> int:
    now = base._clock(now)
    await _link_existing(now)
    async with base._storage() as session:
        work = (
            await session.execute(
                select(Volume, GpuResidentInstance)
                .join(GpuResidentInstance, Volume.resident_id == GpuResidentInstance.resident_id)
                .where(Volume.status == "working")
                .order_by(Volume.updated_at, Volume.id)
                .limit(16)
            )
        ).all()
    # Separate failures and bound concurrent native operations; wait only for
    # the current round of provider requests, never for the provider transition.
    for offset in range(0, len(work), 4):
        results = await asyncio.gather(
            *(_one(row, resident, now) for row, resident in work[offset : offset + 4]), return_exceptions=True
        )
        for result in results:
            if isinstance(result, (DispatcherUnavailable, asyncio.CancelledError)):
                raise result
            if isinstance(result, BaseException):
                LOG.warning("Could not checkpoint resident volume step", exc_info=result)
    return len(work)
