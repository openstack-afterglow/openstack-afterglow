"""Delete the instance of a resident and keep its boot disk, or delete exactly that disk when the manager asked for it.

The removal lives in ``instance_request["removal"]`` until everything is done, so the resident stays visible as
"removing" while a disk that was to be deleted still exists. Order: stop the schedule, record the proven boot volume
ID, make sure that no disk goes with the server, delete the server, then label the kept disk or delete its snapshots
and the disk. Every request is recorded before it is sent and repeating a step is safe: each pass first looks at what
still exists. Releases before this one ignore the record and keep the disk.

A linked instance belongs to somebody else, so it is deleted only on the explicit request ``delete``: with the caller's
own delegation instead of the one that linked it, without touching its floating IP, and never by an older release or
client, which only unlink it. Ending the management without deleting anything is ``gpu_resident_disconnect``.
"""

import logging
from datetime import timedelta
from typing import NamedTuple
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from openstack.exceptions import HttpException, ResourceNotFound
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select

from app.config import get_settings
from app.models.db import GpuResidentInstance
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan
from app.services import (
    activity,
    auto_backup,
    auto_snapshot,
    cinder,
    gpu_access,
    gpu_management,
    gpu_resident,
    gpu_resident_capabilities,
    gpu_vpn,
    identity_roles,
    nova,
)
from app.services import gpu_reservations as base
from app.services import gpu_resident_resize as resize
from app.services import gpu_resident_resize_native as native
from app.services.cache import invalidate
from app.services.work_dispatcher import DispatcherUnavailable, checkpoint, run_native

LOG = logging.getLogger(__name__)
KEY = "removal"
SERVER = "delete_server"  # Only on a linked instance: it was explicitly asked to be deleted.
_OTHER_OWNERS = (
    "afterglow_gpu_reservation_id",
    "afterglow_consume_id",
    "layer_transport",
    "union_type",
    "union_upper_volume_id",
)
BOOT = "proven_boot_volume_id"  # Not the ``boot_volume_id`` of an instance request, which means "reuse this disk".
ROOT_DEVICES = {"/dev/vda", "/dev/sda", "/dev/hda"}
# A deletion without a visible result is repeated, first quickly and then every half hour, until the disk is gone.
BACKOFF = timedelta(seconds=20)
MAX_BACKOFF = timedelta(minutes=30)
FAILED_AFTER = 4
RETRYING = "gpu_resident_removal_retrying"
BUSY = "gpu_resident_disk_busy"
PENDING = "gpu_resident_disk_delete_pending"
FAILED = "gpu_resident_disk_delete_failed"
UNPROVEN = "gpu_resident_disk_unproven"
CHANGED = "gpu_resident_removal_changed"


class RemoveResidentRequest(BaseModel):
    """Without a body, or with the default, the boot disk is kept."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    delete_boot_disk: bool = Field(default=False, strict=True)
    confirmation: str | None = Field(default=None, max_length=255)
    # What the manager saw and agreed to delete.
    boot_volume_id: str | None = Field(default=None, max_length=64)
    snapshot_ids: set[str] = Field(default_factory=set, max_length=256)


class DeleteInstanceRequest(BaseModel):
    """The explicit deletion of an instance of this cloud. The name is always needed."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    confirmation: str = Field(max_length=255)
    delete_boot_disk: bool = Field(default=False, strict=True)
    boot_volume_id: str | None = Field(default=None, max_length=64)
    snapshot_ids: set[str] = Field(default_factory=set, max_length=256)
    # An instance that does not boot from a volume loses its system disk with the server.
    accept_local_disk: bool = Field(default=False, strict=True)


class LinkedDeletion(NamedTuple):
    disk: dict | None
    trust_id: str
    instance_id: str
    local_disk: bool


class Stop(Exception):
    """Needs a decision; a stable code, never provider output."""


class Waiting(Exception):
    """Not finished; the next pass looks again."""


class Superseded(Exception):
    """The request was changed meanwhile."""


# ---------------------------------------------------------------------------
# Which disk
# ---------------------------------------------------------------------------


def _own_server(server, resident, server_id) -> None:
    if resident.management == "managed":
        native.owned_server(server, resident, server_id)
    elif server.id != server_id or server.project_id != resident.project_id:
        raise native.Unsafe("server_identity")


def attached_boot_volume(conn, resident, server_id):
    """The boot volume of this resident's live server, proven from both Nova and Cinder, or refuse."""
    server = conn.compute.get_server(server_id)
    _own_server(server, resident, server_id)
    if getattr(server.image, "id", None) or server.image_id:
        raise native.Unsafe("boot_identity")
    roots = [
        item.get("volumeId")
        for item in native.attachments(conn, server_id)
        if item.get("serverId") == server_id and item.get("device") in ROOT_DEVICES
    ]
    if len(roots) != 1:
        raise native.Unsafe("boot_identity")
    volume = native.volume(conn, resident.project_id, roots[0])
    holders = [item.get("server_id") for item in volume.attachments or []]
    lineage = (volume.volume_image_metadata or {}).get("image_id")
    image = resident.instance_request.get("image_id")
    if str(volume.is_bootable).lower() != "true" or holders != [server_id] or (lineage and image and lineage != image):
        raise native.Unsafe("boot_identity")
    return volume


def recorded_volume(resident) -> str | None:
    """The boot volume that was proven while the server existed."""
    removal = resident.instance_request.get(KEY) or {}
    return removal.get("volume_id") or resident.instance_request.get(BOOT)


async def boot_volume(conn, resident):
    """The boot volume of a live server, or the recorded one when the server is gone. None: it no longer exists."""
    server_id = resident.instance_id
    if server_id and await run_native(native.optional, conn.compute.get_server, server_id) is not None:
        return await run_native(attached_boot_volume, conn, resident, server_id)
    recorded = recorded_volume(resident)
    if not recorded:
        raise native.Unsafe("boot_identity")
    try:
        volume = await run_native(native.volume, conn, resident.project_id, recorded)
    except ResourceNotFound:
        return None
    if str(volume.is_bootable).lower() != "true":
        raise native.Unsafe("boot_identity")
    return volume


async def is_data_volume(session, volume_id) -> bool:
    """Whether Afterglow knows this volume as a data, borrowed or shared volume: never a boot disk to delete."""
    from app.services.gpu_shared_volumes import is_shared

    if await is_shared(session, volume_id):
        return True
    owned = select(GpuResidentVolume.id).where(GpuResidentVolume.volume_id == volume_id).limit(1)
    borrowed = (
        select(GpuResidentVolumeLoan.id)
        .where(or_(GpuResidentVolumeLoan.active_volume_id == volume_id, GpuResidentVolumeLoan.volume_id == volume_id))
        .limit(1)
    )
    return await session.scalar(owned) is not None or await session.scalar(borrowed) is not None


async def snapshots_of(conn, volume_id) -> list[dict]:
    rows = await run_native(cinder.list_snapshots, conn, volume_id)
    return [row for row in rows if row["volume_id"] == volume_id]


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------


async def read_resident(principal, resident_id) -> GpuResidentInstance:
    _, domain, _ = gpu_resident._scope(principal)
    async with base._storage() as session:
        row = await session.get(GpuResidentInstance, resident_id)
    if row is None or row.domain_id != domain:
        raise HTTPException(404, "gpu_resident_not_found")
    return row


def point(row: dict) -> dict:
    return {key: row.get(key) for key in ("id", "name", "size", "status", "created_at")} | {
        "automatic": row.get("origin") == "auto"
    }


async def preview(principal, resident_id) -> dict:
    """What a removal keeps, and what the option to delete the boot disk would delete."""
    resident = await read_resident(principal, resident_id)
    result = {
        "project_id": resident.project_id,
        "confirmation_name": resident.name,
        "can_delete_disk": False,
        "kept_name": None,
        "boot_volume": None,
        "snapshots": [],
        "backups": [],
        # Whether ``delete`` can work for this caller, and what goes with the server.
        "can_delete_instance": resident.management == "managed",
        "delete_blocker": None,
        "local_disk": False,
    }
    if resident.management != "managed":
        result["can_delete_instance"] = False
        return result
    try:
        async with gpu_resident._resident_connection(resident) as conn:
            volume = await boot_volume(conn, resident)
            if volume is None:
                return result
            snapshots = await snapshots_of(conn, volume.id)
            backups = await run_native(cinder.list_backups, conn, volume_id=volume.id)
    except (native.Unsafe, gpu_resident.ResidentDelegationMissing):
        return result
    except DispatcherUnavailable:
        raise
    except Exception:
        LOG.warning("Resident boot disk could not be read (resident=%s)", resident_id, exc_info=True)
        raise HTTPException(503, "gpu_resident_disk_unavailable") from None
    async with base._storage() as session:
        data = await is_data_volume(session, volume.id)
    result.update(
        can_delete_disk=not data,
        kept_name=kept_name(resident, volume.id, base._clock()),
        boot_volume={"id": volume.id, "name": volume.name or "", "size_gb": volume.size},
        snapshots=[point(row) for row in snapshots],
        backups=[point(row) for row in backups if row["volume_id"] == volume.id],
    )
    return result


async def confirm(principal, resident_id, request: RemoveResidentRequest | None, *, linked=False) -> dict | None:
    """Prove the disk to delete before anything is recorded. None: keep it."""
    if request is None or not request.delete_boot_disk:
        return None
    resident = await read_resident(principal, resident_id)
    gpu_resident_capabilities.require(resident, "delete_disk")  # Refuses an external server.
    if resident.management != "managed" and not linked:
        raise HTTPException(422, "gpu_resident_disk_linked")
    if request.confirmation != resident.name:
        raise HTTPException(409, "gpu_resident_removal_confirmation")
    await base._verify_project_writer(resident.project_id, principal["user_id"])
    shown = await preview(principal, resident_id)
    if not shown["can_delete_disk"]:
        raise HTTPException(409, UNPROVEN)
    if shown["boot_volume"]["id"] != request.boot_volume_id or {row["id"] for row in shown["snapshots"]} != (
        request.snapshot_ids
    ):
        raise HTTPException(409, CHANGED)
    return {
        "instance_id": resident.instance_id,
        "volume_id": request.boot_volume_id,
        "snapshots": sorted(request.snapshot_ids),
    }


def accept(row: GpuResidentInstance, user_id: str, disk: dict | None, now) -> None:
    """Record the request on the locked row."""
    if row.management != "managed":
        return
    previous = row.instance_request.get(KEY) or {}
    if disk is None and previous.get("disk_requested"):
        return  # Cinder already has the request to delete the disk; it cannot be taken back.
    if disk is not None and disk["instance_id"] != row.instance_id:
        raise HTTPException(409, CHANGED)
    removal = {
        # What has already happened stays true for a changed request.
        **{key: previous[key] for key in ("volume_id", "volume_name", "disk_requested") if key in previous},
        "id": str(uuid4()),
        "by": user_id,
        "requested_at": base._db_time(now).isoformat(),
        "delete_disk": disk is not None,
        "snapshots": disk["snapshots"] if disk else [],
    }
    if disk is not None:
        removal["volume_id"] = disk["volume_id"]
    row.instance_request = {**row.instance_request, KEY: removal}


def accept_linked(row: GpuResidentInstance, user_id: str, deletion: LinkedDeletion, now) -> None:
    """Record the deletion of a linked instance on the locked row. From here the caller's own delegation is used."""
    if row.management != "linked" or row.instance_id != deletion.instance_id:
        raise HTTPException(409, CHANGED)
    disk = deletion.disk
    row.trust_id = deletion.trust_id
    row.instance_request = {
        **row.instance_request,
        KEY: {
            "id": str(uuid4()),
            "by": user_id,
            "requested_at": base._db_time(now).isoformat(),
            SERVER: True,
            "local_disk": deletion.local_disk,
            "delete_disk": disk is not None,
            "snapshots": disk["snapshots"] if disk else [],
            **({"volume_id": disk["volume_id"]} if disk else {}),
        },
    }


# ---------------------------------------------------------------------------
# Deleting the instance, asked for by that name
# ---------------------------------------------------------------------------


def _linked_facts_sync(conn, resident) -> tuple[str | None, bool]:
    from app.services import instance_cleanup
    from app.services.waygate_managed import server_is_waygate_managed

    server = conn.compute.get_server(resident.instance_id)
    _own_server(server, resident, resident.instance_id)
    labels = server.metadata or {}
    # These have something outside of the instance that only the page of the instance knows how to take back.
    if (
        server_is_waygate_managed(server)
        or instance_cleanup.storage_grants(server)
        or any(key in labels for key in _OTHER_OWNERS)
    ):
        return "gpu_resident_delete_elsewhere", False
    local = bool(getattr(server.image, "id", None) or server.image_id)
    return None, local


async def _linked_facts(principal, resident) -> tuple[str | None, bool]:
    """Why this caller cannot delete a linked instance, and whether its system disk is part of the server."""
    if gpu_resident._scope(principal)[0] != resident.project_id:
        return "gpu_resident_delete_other_project", False
    try:
        await base._verify_project_writer(resident.project_id, principal["user_id"])
        async with gpu_resident._resident_connection(resident) as conn:
            return await run_native(_linked_facts_sync, conn, resident)
    except ResourceNotFound:
        return "gpu_resident_instance_not_found", False
    except native.Unsafe:
        return "gpu_resident_instance_identity_unverified", False
    except HTTPException as exc:
        if exc.status_code >= 500:
            raise
        code = exc.detail if str(exc.detail).startswith("gpu_") else "gpu_resident_delete_elsewhere"
        return code, False
    except gpu_resident.ResidentDelegationMissing:
        return "gpu_resident_delegation_missing", False
    except DispatcherUnavailable:
        raise
    except Exception:
        LOG.warning("Linked instance could not be read (resident=%s)", resident.resident_id, exc_info=True)
        raise HTTPException(503, "gpu_resident_disk_unavailable") from None


@identity_roles._complete_mutation
async def delete(conn, principal, resident_id: str, request: DeleteInstanceRequest) -> dict:
    """Delete the server. The boot disk is kept unless it was chosen, and data volumes always are."""
    resident = await read_resident(principal, resident_id)
    gpu_resident_capabilities.require(resident, "delete_instance")
    if request.confirmation != resident.name:
        raise HTTPException(409, "gpu_resident_removal_confirmation")
    body = RemoveResidentRequest(
        delete_boot_disk=request.delete_boot_disk,
        confirmation=request.confirmation,
        boot_volume_id=request.boot_volume_id,
        snapshot_ids=request.snapshot_ids,
    )
    result = await gpu_resident.remove_resident(principal, resident_id, body)
    await _requested(principal, resident, request)
    return result


async def _requested(principal, resident, request: DeleteInstanceRequest) -> None:
    await activity.record(
        project_id=resident.project_id,
        user_id=principal["user_id"],
        username=str(principal.get("username") or principal["user_id"]),
        resource_type="instance",
        action="instance.resident_delete_request",
        status="started",
        resource_id=resident.instance_id,
        resource_name=resize.display_name(resident)[:255],
        service="nova",
        source="afterglow",
        extra={"kind": resident.management, "delete_boot_disk": request.delete_boot_disk},
    )


def dto(row: GpuResidentInstance) -> dict | None:
    removal = row.instance_request.get(KEY)
    if not removal:
        return None
    return {
        "delete_boot_disk": bool(removal.get("delete_disk")),
        # A linked instance without this is only unlinked.
        "deletes_instance": row.management == "managed" or bool(removal.get(SERVER)),
        "boot_volume_id": removal.get("volume_id"),
        "requested_at": removal["requested_at"] + "Z",
    }


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


def _removal(row) -> dict:
    return row.instance_request.get(KEY) or {}


async def _save(row, now, *, code=None, status=None, **facts) -> None:
    """Commit progress on exactly this request; ``row`` follows."""
    await checkpoint()
    values = None
    async with base._storage() as session:
        current = await session.get(GpuResidentInstance, row.resident_id, with_for_update=True)
        if (
            current is not None
            and current.status == "removing"
            and _removal(current).get("id") == _removal(row).get("id")
        ):
            if facts:
                current.instance_request = {**current.instance_request, KEY: {**_removal(current), **facts}}
            current.last_error_code = code
            current.status = status or current.status
            current.updated_at = base._db_time(now)
            values = current.instance_request, current.last_error_code, current.status
            await session.commit()
    if values is None:
        raise Superseded
    row.instance_request, row.last_error_code, row.status = values


async def stop_schedule(project_id, volume_id) -> None:
    """Only the policies go; recovery points and an operation that was already submitted stay."""
    await auto_snapshot.disable_auto_snapshot(project_id, volume_id)
    await auto_backup.disable_auto_backup(project_id, volume_id)


async def _prepare(conn, row, server_id, now) -> None:
    """Everything that must hold before the server, and with it the proof of its boot disk, is deleted."""
    removal = _removal(row)
    try:
        volume = await run_native(attached_boot_volume, conn, row, server_id)
    except native.Unsafe:
        if removal.get("delete_disk"):
            raise Stop(UNPROVEN) from None
        LOG.warning("Boot disk of a removed resident is not identified; every disk is kept (%s)", row.resident_id)
        volume = None
    if volume is not None:
        if removal.get("delete_disk"):
            async with base._storage() as session:
                data = await is_data_volume(session, volume.id)
            if data or volume.id != removal["volume_id"]:
                raise Stop(UNPROVEN)
        await _save(row, now, volume_id=volume.id, volume_name=volume.name or "")
        await stop_schedule(row.project_id, volume.id)
        # Cinder gives the volume its earlier state back when the copy ends, even if its server is gone by then.
        if volume.status in {"backing-up", "creating-snapshot"} or await auto_backup.in_flight(
            row.project_id, volume.id, now=now
        ):
            await _save(row, now, code=BUSY)
            raise Waiting
    # Nova deletes a disk with this flag together with the server, whatever the manager chose here.
    for item in await run_native(native.attachments, conn, server_id):
        if item.get("delete_on_termination") is not False:
            await checkpoint()
            await run_native(nova.update_volume_attachment_delete_flag, conn, server_id, item["volumeId"], False)
    try:
        await run_native(native.assert_disks_outlive, conn, server_id)
    except native.Unsafe:
        raise Stop("gpu_resident_disk_not_protected") from None


async def _servers(conn, row, private) -> list:
    if row.instance_id:
        try:
            return [await run_native(nova.get_server, conn, row.instance_id)]
        except ResourceNotFound:
            return []
    # A crash or a lost answer may have left a private server whose ID was never recorded.
    return await gpu_resident._find_resident_servers(conn, row.resident_id) if private else []


async def _delete_server(conn, row, now, private) -> None:
    """Returns when the server, and what Afterglow created for the management path of a private one, are gone."""
    servers = await _servers(conn, row, private)
    if not all(gpu_resident._server_matches(row, server) for server in servers):
        raise Stop("gpu_resident_instance_identity_unverified")
    for server in servers:
        server_id = base._native_field(server, "id")
        if getattr(server, "task_state", None) == "deleting":
            continue
        await _prepare(conn, row, server_id, now)
        if private:
            await gpu_management.release_addresses(conn, row, server_id)
        elif row.floating_ip and row.management == "managed":
            await gpu_access.release_floating_ip(conn, server_id, row.floating_ip)
        await _save(row, now)
        await run_native(nova.delete_server, conn, server_id)
    if servers and await _servers(conn, row, private):
        raise Waiting
    if private:
        await gpu_management.release_addresses(conn, row, None)
        await gpu_management.release_group(conn, row)


def kept_name(row, volume_id, now) -> str:
    day = now.astimezone(ZoneInfo(get_settings().gpu_resident_protection_timezone)).strftime("%Y%m%d")
    return f"{resize.display_name(row)[:160]}-boot-removed-{day}-{volume_id[:8]}"


async def _label(conn, row, volume, now) -> None:
    name, stamp = resize.display_name(row), base._iso(now)
    try:
        await run_native(
            conn.block_storage.set_volume_metadata,
            volume.id,
            afterglow_former_instance=name[:255],
            afterglow_former_instance_id=row.instance_id or "",
            afterglow_former_resident_id=row.resident_id,
            afterglow_removed_at=stamp,
        )
        await run_native(
            conn.block_storage.update_volume,
            volume.id,
            name=kept_name(row, volume.id, now),
            description=f"Boot disk of the removed GPU instance {name}, removed {stamp}"[:255],
        )
    except HttpException as exc:
        if exc.status_code not in (400, 403, 404):
            raise
        LOG.warning("Kept boot disk could not be labelled (volume=%s, HTTP %s)", volume.id, exc.status_code)


async def _retry_later(row, now, *, failed=False, **facts) -> None:
    """Record a deletion request and when it may be repeated, before it is sent."""
    tries = _removal(row).get("tries", 0) + 1
    delay = min(MAX_BACKOFF, BACKOFF * 2 ** min(tries - 1, 10))
    code = FAILED if failed or tries >= FAILED_AFTER else PENDING
    await _save(row, now, code=code, tries=tries, next_at=base._db_time(now + delay).isoformat(), **facts)


async def _delete_disk(conn, row, now) -> None:
    """Delete the confirmed snapshots and then the disk. Returns only when Cinder no longer has the disk."""
    removal = _removal(row)
    volume_id = removal["volume_id"]
    try:
        volume = await run_native(native.volume, conn, row.project_id, volume_id)
    except ResourceNotFound:
        return
    if volume.attachments and any(item.get("server_id") != row.instance_id for item in volume.attachments):
        raise Stop(UNPROVEN)  # Somebody uses it elsewhere since the removal began.
    if removal.get("next_at", "") > base._db_time(now).isoformat():
        raise Waiting
    if volume.attachments or volume.status in {
        "deleting",
        "in-use",
        "attaching",
        "detaching",
        "backing-up",
        "creating-snapshot",
    }:
        await _save(row, now, code=FAILED if row.last_error_code == FAILED else PENDING)
        raise Waiting
    snapshots = await snapshots_of(conn, volume_id)
    # The schedule may have added one after the confirmation; anything else was not agreed to.
    if any(item["id"] not in removal["snapshots"] and item.get("origin") != "auto" for item in snapshots):
        raise Stop("gpu_resident_disk_snapshots_changed")
    if snapshots:
        await _retry_later(row, now, failed=any(item["status"] == "error_deleting" for item in snapshots))
        for item in snapshots:
            if item["status"] != "deleting":
                await _save(row, now, code=row.last_error_code)  # Not after the manager changed the request.
                await run_native(cinder.delete_snapshot, conn, item["id"])
        if await snapshots_of(conn, volume_id):
            raise Waiting
        await _save(row, now, code=PENDING, tries=0)
    await _retry_later(row, now, failed=volume.status == "error_deleting", disk_requested=True)
    await run_native(cinder.delete_volume, conn, volume_id)
    try:
        await run_native(conn.block_storage.get_volume, volume_id)
    except ResourceNotFound:
        return
    raise Waiting


async def _disk(conn, row, now) -> str:
    volume_id = recorded_volume(row)
    if not volume_id:
        return "unidentified"
    await stop_schedule(row.project_id, volume_id)
    if _removal(row).get("delete_disk"):
        await _delete_disk(conn, row, now)
        return "deleted"
    try:
        volume = await run_native(native.volume, conn, row.project_id, volume_id)
    except (ResourceNotFound, native.Unsafe):
        return "missing"
    await _label(conn, row, volume, now)
    return "kept"


async def advance(row: GpuResidentInstance, now) -> bool:
    """One pass. True when the server, and the disk if that was chosen, are proven gone."""
    if row.management != "managed" and not _removal(row).get(SERVER):
        return True
    vpn = await gpu_vpn.resident_settings(row.resident_id)
    # A linked instance was never given a management path, whatever its address is.
    private = vpn is not None and vpn.private_only and row.management == "managed"
    if not (private or row.instance_id or recorded_volume(row)):
        return True
    outcome = None
    try:
        async with gpu_resident._resident_connection(row) as conn:
            await _delete_server(conn, row, now, private)
            outcome = await _disk(conn, row, now)
    except (Waiting, Superseded):
        return False
    except (DispatcherUnavailable, gpu_resident.ResidentDelegationMissing):
        raise
    except Exception as exc:
        code, status = FAILED if _removal(row).get("disk_requested") else RETRYING, None
        if isinstance(exc, Stop):
            code, status = str(exc), "error"
        elif isinstance(exc, native.Unsafe):
            code, status = UNPROVEN, "error"
        elif isinstance(exc, gpu_management.Unusable):
            code = str(exc)
        else:
            LOG.warning("GPU resident removal remains unresolved (resident=%s)", row.resident_id, exc_info=True)
        try:
            await _save(row, now, code=code, status=status)
        except Superseded:
            pass
        return False
    if row.instance_id or recorded_volume(row):
        await _report(row, outcome, now)
    return True


async def _report(row, outcome, now) -> None:
    removal, volume_id = _removal(row), recorded_volume(row)
    name = kept_name(row, volume_id, now) if outcome == "kept" else removal.get("volume_name")
    try:
        for kind in ("volumes", "snapshots"):
            await invalidate(f"afterglow:cinder:{row.project_id}:{kind}*")
    except Exception:
        LOG.warning("Volume caches could not be cleared after a resident removal", exc_info=True)
    actor = removal.get("by") or row.created_by
    await activity.record(
        project_id=row.project_id,
        user_id=actor,
        username=actor,
        resource_type="instance",
        action="instance.resident_remove",
        status="success",
        resource_id=row.instance_id,
        resource_name=resize.display_name(row)[:255],
        service="nova",
        source="afterglow",
        extra={
            **({"linked": True} if row.management == "linked" else {}),
            "boot_disk": outcome,
            "boot_volume_id": volume_id,
            "boot_volume_name": name,
        },
    )
