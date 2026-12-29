"""End the management of a resident server and take back everything that was made for it. The server keeps running.

This is one of two separate actions; the other one, deleting an OpenStack instance, is in ``gpu_resident_removal``. A
server outside of OpenStack only has this one.

The request lives in ``instance_request["disconnect"]`` and the row in status ``disconnecting`` until the end is proven:

``clean``   the guest script removes booking accounts, sshd rules, mounts and state, and reports what it kept.
``finish``  the guest removes the management login by itself. Only a refused key from outside proves that.
``cloud``   for an instance of this cloud: Afterglow's own address, rules and labels go, and nothing else.

Every step is stored before it is sent and may be repeated. Releases before this status existed never delete such a row's
server.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException
from openstack.exceptions import ResourceNotFound
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, select

from app.models.activity import ActivityLog
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_reservations import normalize_ssh_public_key
from app.models.gpu_resident_resize import GpuResidentResize
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan
from app.models.gpu_vpn import GpuResidentVpn
from app.services import (
    gpu_access,
    gpu_external_servers,
    gpu_management,
    gpu_resident,
    gpu_resident_expiry,
    gpu_resident_packages,
    gpu_resident_ssh,
    gpu_shared_volume_network,
    gpu_shared_volumes,
    gpu_vpn,
    identity_roles,
    nova,
)
from app.services import gpu_reservations as base
from app.services import gpu_resident_cleanup_guest as guest
from app.services import gpu_resident_removal as removal
from app.services.cache import invalidate
from app.services.gpu_resident_capabilities import DISCONNECTING, is_external
from app.services.work_dispatcher import DispatcherUnavailable, checkpoint, run_native

LOG = logging.getLogger(__name__)
KEY = "disconnect"
PREFIX = "gpu_resident_disconnect_"
ACTION = "gpu.resident_disconnect"
REQUEST_ACTION = "gpu.resident_disconnect_request"
GUEST_SECONDS = 60  # Asks sshd about every account of the server.
RETRY = timedelta(seconds=50)
# The unit on the server waits for sessions and processes to end, and starts again ten seconds after a failure.
LOGIN_LIMIT = timedelta(minutes=10)
VPN_PENDING = "gpu_resident_vpn_release_pending"


def error(code: str, status: int = 409) -> HTTPException:
    return HTTPException(status, PREFIX + code)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class DisconnectRequest(_Strict):
    confirmation: str = Field(max_length=255)
    # Home directories of booking accounts are people's data. They are kept unless this was ticked.
    delete_homes: bool = Field(default=False, strict=True)
    # For the image's own account, when nobody but Afterglow could log in afterwards.
    ssh_public_key: str | None = Field(default=None, max_length=4096)

    @field_validator("ssh_public_key")
    @classmethod
    def _key(cls, value):
        return normalize_ssh_public_key(value) if value else None


class AbandonRequest(gpu_external_servers.AbandonRequest):
    """The bookings that end with it, as the manager saw them, and the name."""


class Waiting(Exception):
    """Not finished; the next pass looks again."""


class Superseded(Exception):
    """The request was changed meanwhile."""


# ---------------------------------------------------------------------------
# Stored state
# ---------------------------------------------------------------------------


def _state(row) -> dict:
    return (row.instance_request or {}).get(KEY) or {}


def dto(row: GpuResidentInstance) -> dict | None:
    state = _state(row)
    if not state:
        return None
    return {
        "step": state["step"],
        "requested_at": state["requested_at"] + "Z",
        "delete_homes": state["delete_homes"],
        "abandoned": state.get("abandoned", False),
        "report": _shown(state.get("report")),
    }


def _shown(report: dict | None) -> dict | None:
    keys = ("removed", "kept", "logins", "management", "reason")
    return {key: report.get(key) for key in keys} if report else None


async def _save(row, now, *, code=None, **facts) -> None:
    """Commit progress on exactly this request; ``row`` follows."""
    await checkpoint()
    values = None
    async with base._storage() as session:
        current = await session.get(GpuResidentInstance, row.resident_id, with_for_update=True)
        if (
            current is not None
            and current.status == DISCONNECTING
            and _state(current).get("id") == _state(row).get("id")
        ):
            if facts:
                current.instance_request = {**current.instance_request, KEY: {**_state(current), **facts}}
            if facts or current.last_error_code != code:
                current.last_error_code = code
                current.updated_at = base._db_time(now)
            values = current.instance_request, current.last_error_code
            await session.commit()
    if values is None:
        raise Superseded
    row.instance_request, row.last_error_code = values


# ---------------------------------------------------------------------------
# What stands in the way
# ---------------------------------------------------------------------------


async def _exists(session, query) -> bool:
    return await session.scalar(query.limit(1)) is not None


async def blockers(session, row: GpuResidentInstance) -> list[str]:
    """Every reason not to begin. A person has to end these; nothing is ended silently."""
    resident_id = row.resident_id
    found = []
    booking = select(GpuReservation.reservation_id).where(GpuReservation.resident_id == resident_id)
    if await _exists(session, booking.where(GpuReservation.status.in_(base._HELD))):
        found.append("bookings")
    elif await _exists(
        session,
        booking.where(GpuReservation.instance_id.is_not(None), GpuReservation.resource_released_at.is_(None)),
    ):
        found.append("access_open")  # Ended, and Afterglow is still closing the account.
    if await gpu_resident_packages.active(session, resident_id) is not None:
        found.append("package_running")
    resize = await session.get(GpuResidentResize, resident_id)
    if resize is not None and (resize.result is None or resize.result == "attention"):
        found.append("resizing")
    if await _exists(session, select(GpuResidentVolume.id).where(GpuResidentVolume.resident_id == resident_id)):
        found.append("volumes")
    loans = select(GpuResidentVolumeLoan.id).where(GpuResidentVolumeLoan.resident_id == resident_id)
    if await _exists(session, loans.where(GpuResidentVolumeLoan.active_volume_id.is_not(None))):
        found.append("borrowed_volumes")
    if await gpu_shared_volumes.busy(session, resident_id):
        found.append("shared_volumes")
    return found


async def _read(principal: dict, resident_id: str) -> GpuResidentInstance:
    return await removal.read_resident(principal, resident_id)


def _own(row: GpuResidentInstance) -> int:
    if row.ssh_user != gpu_resident_ssh.management_account(row.domain_id):
        return 0
    return 2 if row.management == "managed" else 1


async def _ask(row: GpuResidentInstance, address: str | None, *arguments: str) -> dict:
    if not address or not row.ssh_host_key:
        # Never managed, or without an address: there is nothing that could be asked.
        code = gpu_resident_ssh.UNREACHABLE if is_external(row) else gpu_resident_ssh.UNAVAILABLE
        raise gpu_resident_ssh.ManagementSshError(code)
    status, output = await gpu_resident_ssh.run_output(
        row,
        address,
        gpu_resident_ssh.root_script(guest.SCRIPT, *arguments),
        stdin="",
        limit=guest.MAX_OUTPUT,
        timeout=GUEST_SECONDS,
    )
    if status != 0:
        raise guest.ReplyInvalid
    return guest.parse(output)


async def _inspect(row: GpuResidentInstance) -> tuple[dict | None, str | None]:
    """What the server says about itself, or why it cannot be asked. Changes nothing."""
    public_key = await gpu_resident_ssh.ensure_management_key(row.domain_id)
    own = str(int(_own(row)))
    try:
        return await _ask(row, row.floating_ip, "inspect", row.ssh_user, own, guest.key_blob(public_key)), None
    except gpu_resident_ssh.ManagementSshError as exc:
        return None, str(exc)
    except guest.ReplyInvalid:
        return None, PREFIX + "guest_failed"


def _decided(row: GpuResidentInstance) -> bool:
    """A removal that cannot turn into this one. One that an older client began on an external server can: it only
    closes accounts there, and it would never end without contact."""
    return row.status == "removing" and not is_external(row)


def _stuck(row: GpuResidentInstance) -> bool:
    """The server answers, but the work on it does not go on; then a person may end it by hand too."""
    return row.status == DISCONNECTING and bool(row.last_error_code)


async def _open_bookings(session, resident_id: str, *, lock: bool = False) -> list[GpuReservation]:
    query = gpu_external_servers._open_bookings(resident_id)
    return list((await session.scalars(query.with_for_update() if lock else query)).all())


async def preview(principal: dict, resident_id: str) -> dict:
    """What a disconnection removes and keeps, what stands in its way, and what to do by hand without contact."""
    row = await _read(principal, resident_id)
    async with base._storage() as session:
        found = await blockers(session, row)
        vpn = await session.get(GpuResidentVpn, resident_id)
        bookings = await _open_bookings(session, resident_id)
        accounts = (
            await session.scalars(
                select(GpuReservation.access_user)
                .where(
                    GpuReservation.resident_id == resident_id,
                    GpuReservation.instance_id.is_not(None),
                    GpuReservation.access_user.is_not(None),
                )
                .distinct()
                .order_by(GpuReservation.access_user)
                .limit(256)
            )
        ).all()
    if row.management == "managed" and not row.instance_id:
        found.append("not_created")
    seen, code = (None, None) if "not_created" in found else await _inspect(row)
    if seen is not None:
        found += [item for item in seen["busy"] if item not in found]
    public_key = await gpu_resident_ssh.ensure_management_key(row.domain_id)
    return {
        "resident_id": resident_id,
        "kind": row.management,
        "confirmation_name": row.name,
        "disconnecting": row.status == DISCONNECTING,
        "reachable": seen is not None,
        "error_code": code,
        "can_abandon": seen is None or _stuck(row),
        "blockers": found,
        "management_account": row.ssh_user,
        # "delete": Afterglow made it. "keep": it loses only our key and our sudo rule, for this reason.
        "management": seen["management"] if seen else ("delete" if _own(row) else "keep"),
        "management_reason": seen["reason"] if seen else (None if _own(row) else "named"),
        "accounts": seen["accounts"] if seen else list(accounts),
        "logins": seen["logins"] if seen else None,
        "login_user": seen["default_user"] if seen else None,
        # An instance of this cloud has no console login by default, so nobody may be locked out of it.
        "needs_key": seen is not None and not is_external(row) and not seen["logins"],
        # Without the reservation VPN and Afterglow's address, only its own network reaches it.
        "private_only": vpn is not None and vpn.private_only,
        "shared_volumes": bool(seen and seen["shared"]),
        "packages": bool(seen and seen["packages"]),
        "cleanup_command": guest.manual_command(row.ssh_user, own=_own(row), public_key=public_key),
        "bookings": [
            {
                "id": item.reservation_id,
                "user": item.access_user,
                "status": item.status,
                "starts_at": base._iso(item.starts_at),
                "ends_at": base._iso(item.ends_at),
                "access_open": item.instance_id is not None and item.resource_released_at is None,
            }
            for item in bookings
        ],
    }


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------


def _activity(row: GpuResidentInstance, user: str, action: str, status: str, **extra) -> ActivityLog:
    entry = gpu_external_servers._activity(row, user, action, domain_id=row.domain_id, kind=row.management, **extra)
    entry.status = status
    return entry


@identity_roles._complete_mutation
async def request(principal: dict, resident_id: str, body: DisconnectRequest) -> dict:
    """Begin, or change a request whose work on the server has not ended yet."""
    _, domain, user = gpu_resident._scope(principal)
    row = await _read(principal, resident_id)
    if body.confirmation != row.name:
        raise error("confirmation")
    if _decided(row):
        raise HTTPException(404, "gpu_resident_not_found")
    if row.management == "managed" and not row.instance_id:
        raise error("not_created")
    async with base._storage() as session:
        if found := await blockers(session, row):
            raise error(found[0])
    seen, code = await _inspect(row)
    if seen is None:
        raise HTTPException(409, code)
    if seen["busy"]:
        raise error(seen["busy"][0])
    if body.ssh_public_key and not seen["default_user"]:
        raise error("no_login_account")
    if not is_external(row) and not seen["logins"] and not body.ssh_public_key:
        raise error("no_login")
    now = base._clock()
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {gpu_resident._resident_lock(resident_id)})
        row = await session.get(GpuResidentInstance, resident_id, with_for_update=True, populate_existing=True)
        if row is None or row.domain_id != domain or _decided(row):
            raise HTTPException(404, "gpu_resident_not_found")
        previous = _state(row) if row.status == DISCONNECTING else {}
        if previous.get("step", "clean") != "clean":
            raise error("finishing")
        if found := await blockers(session, row):
            raise error(found[0])
        await gpu_shared_volumes.assert_unused(session, resident_id)  # Messages of members that left go along.
        row.instance_request = {
            **row.instance_request,
            KEY: {
                "id": str(uuid4()),
                "by": user,
                "requested_at": base._db_time(now).isoformat(),
                "step": "clean",
                "attempt": 1,
                "delete_homes": body.delete_homes,
                "login_key": body.ssh_public_key,
            },
        }
        row.status, row.last_error_code, row.updated_at = DISCONNECTING, None, base._db_time(now)
        session.add(_activity(row, user, REQUEST_ACTION, "started", delete_homes=body.delete_homes))
        result = gpu_resident._resident_dto(row, manager=True, vpn=await session.get(GpuResidentVpn, resident_id))
        await session.commit()
    gpu_external_servers._retry_at.pop(resident_id, None)
    return result


@identity_roles._complete_mutation
async def abandon(principal: dict, resident_id: str, body: AbandonRequest) -> dict:
    """End the management of a server that cannot be cleaned. What Afterglow made stays there; bookings end."""
    _, domain, user = gpu_resident._scope(principal)
    row = await _read(principal, resident_id)
    if _decided(row) or (row.management == "managed" and not row.instance_id):
        raise HTTPException(404, "gpu_resident_not_found")
    if body.confirmation != row.name:
        raise error("confirmation")
    if not _stuck(row) and (await _inspect(row))[0] is not None:
        raise HTTPException(409, "gpu_external_still_reachable")
    from app.services.gpu_resident_resize import assert_idle
    from app.services.gpu_resident_volumes import assert_empty

    now = base._clock()
    stamp = base._db_time(now)
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {gpu_resident._resident_lock(resident_id)})
        row = await session.get(GpuResidentInstance, resident_id, with_for_update=True, populate_existing=True)
        if row is None or row.domain_id != domain or _decided(row):
            raise HTTPException(404, "gpu_resident_not_found")
        await assert_idle(session, resident_id)
        await gpu_resident_packages.release_for_removal(session, resident_id, stamp)
        await assert_empty(session, resident_id)
        bookings = await _open_bookings(session, resident_id, lock=True)
        if {item.reservation_id for item in bookings} != {str(item) for item in body.booking_ids}:
            raise HTTPException(409, "gpu_external_removal_changed")
        accounts = sorted({item.access_user for item in bookings if item.instance_id and item.access_user})
        for item in bookings:
            if item.status in base._HELD:
                ran = item.instance_id and item.starts_at <= stamp
                base.end_now(item, "completed" if ran else "cancelled", now)
            item.last_error_code = "gpu_external_server_removed"
            item.resource_released_at = item.resource_released_at or stamp
            item.updated_at = stamp
        row.instance_request = {
            **row.instance_request,
            KEY: {
                "id": str(uuid4()),
                "by": user,
                "requested_at": stamp.isoformat(),
                "step": "cloud",
                "delete_homes": False,
                "abandoned": True,
                "accounts": accounts,
                "report": _state(row).get("report"),
            },
        }
        row.status, row.last_error_code, row.updated_at = DISCONNECTING, None, stamp
        session.add(_activity(row, user, REQUEST_ACTION, "started", abandoned=True, accounts=accounts))
        await session.commit()
    if is_external(row):
        await _complete(row, now)  # Nothing in a cloud belongs to it.
    LOG.warning("Resident management ended without contact (resident=%s, accounts=%d)", resident_id, len(accounts))
    return {"resident_id": resident_id, "accounts": accounts}


async def status(principal: dict, resident_id: str) -> dict:
    """How far it is, and afterwards the result: the row is gone by then, so it is read from the activity log."""
    _, domain, _ = gpu_resident._scope(principal)
    async with base._storage() as session:
        row = await session.get(GpuResidentInstance, resident_id)
        if row is not None and row.domain_id == domain:
            return {
                "state": "running" if row.status == DISCONNECTING else "none",
                "error_code": row.last_error_code if row.status == DISCONNECTING else None,
                "name": row.name,
                **(dto(row) or {"step": None, "report": None}),
            }
        entry = await session.scalar(
            select(ActivityLog)
            .where(
                ActivityLog.resource_type == "instance",
                ActivityLog.resource_id == resident_id,
                ActivityLog.action == ACTION,
            )
            .order_by(ActivityLog.id.desc())
            .limit(1)
        )
    extra = entry.extra or {} if entry is not None else {}
    if entry is None or extra.get("domain_id") != domain:
        raise HTTPException(404, "gpu_resident_not_found")
    return {
        "state": "done",
        "error_code": None,
        "name": entry.resource_name,
        "step": None,
        "ended_at": base._iso(entry.created_at),
        **{
            key: extra.get(key)
            for key in ("abandoned", "server_missing", "cloud_left", "guest_cleanup_unverified", "report")
        },
    }


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


async def advance(row: GpuResidentInstance, now) -> None:
    """One pass. Every failure is a code on the row, and the next pass goes on where this one stopped."""
    if _state(row).get("next_at", "") > base._db_time(now).isoformat():
        return
    if is_external(row) and gpu_external_servers.backing_off(row.resident_id):
        return
    try:
        await _advance(row, now)
    except (Waiting, Superseded):
        return
    except DispatcherUnavailable:
        raise
    except Exception as exc:
        if isinstance(exc, gpu_resident_ssh.ManagementSshError):
            code = str(exc)
            if is_external(row):
                gpu_external_servers.note_failure(row.resident_id, code)
        elif isinstance(exc, guest.ReplyInvalid):
            code = PREFIX + "guest_failed"
        elif isinstance(exc, gpu_resident.ResidentDelegationMissing):
            code = "gpu_resident_delegation_missing"
        else:
            code = PREFIX + "retrying"
            LOG.warning("Resident disconnection remains unresolved (resident=%s)", row.resident_id, exc_info=True)
        try:
            await _save(row, now, code=code)
        except Superseded:
            pass


async def _advance(row: GpuResidentInstance, now) -> None:
    if is_external(row):
        if not _state(row).get("abandoned"):
            await _on_guest(row, row.floating_ip, now)
        await _complete(row, now)
        return
    if not await gpu_vpn.withdrawn(row):
        # No profile may reach the instance once it is not part of the reservations any more.
        await _save(row, now, code=VPN_PENDING)
        raise Waiting
    try:
        async with gpu_resident._resident_connection(row) as conn:
            try:
                server = await run_native(nova.get_server, conn, row.instance_id)
            except ResourceNotFound:
                await _complete(row, now, server_missing=True)
                return
            if not _is_it(row, server):
                await _save(row, now, code="gpu_resident_instance_identity_unverified")
                raise Waiting
            if row.management == "managed":
                await _stop_protection(conn, row)
            if _state(row)["step"] != "cloud":
                address = row.floating_ip
                if row.management == "linked":
                    address = await gpu_access.linked_ssh_address(conn, row.instance_id) or address
                await _on_guest(row, address, now)
            await _hand_over(conn, row)
    except gpu_resident.ResidentDelegationMissing:
        if not _state(row).get("abandoned"):
            raise
        await _complete(row, now, cloud_left=True)
        return
    await _complete(row, now)


def _is_it(row, server) -> bool:
    """As ``_server_matches``, but the label of a managed instance may be gone after an interruption."""
    metadata = base._native_field(server, "metadata", {}) or {}
    labels = {None} if row.management == "linked" else {None, row.resident_id}
    label = metadata.get(gpu_management.RESIDENT_KEY) if row.management == "managed" else None
    return base._native_field(server, "project_id") == row.project_id and label in labels


async def _stop_protection(conn, row) -> None:
    """The policies end, or a later pass would delete old recovery points of a disk nobody manages. The points stay."""
    volume_id = removal.recorded_volume(row)
    if not volume_id:
        try:
            volume_id = (await run_native(removal.attached_boot_volume, conn, row, row.instance_id)).id
        except removal.native.Unsafe:
            return  # Without a proven boot disk there never was a policy.
    await removal.stop_schedule(row.project_id, volume_id)


async def _hand_over(conn, row) -> None:
    await run_native(gpu_shared_volume_network.detach, conn, row.instance_id, row.project_id)
    if row.management != "managed":
        return
    server = await run_native(conn.compute.get_server, row.instance_id)
    if gpu_management.RESIDENT_KEY in (server.metadata or {}):
        # An instance without a schedule would get the default one of ordinary instances, which ends in a shutdown.
        await gpu_resident_expiry.remove_default(conn, row, server)
        if gpu_resident_expiry.is_default(await run_native(conn.compute.get_server, row.instance_id)):
            raise RuntimeError("the usage schedule is not settled yet")
    await gpu_management.hand_over(conn, row)


# ---------------------------------------------------------------------------
# On the server
# ---------------------------------------------------------------------------


async def _on_guest(row, address, now) -> None:
    """Returns when the management key is refused, which is the last thing that the server does."""
    if _state(row)["step"] == "clean":
        await _clean(row, address, now)
    if _state(row)["step"] == "finish":
        await _finish(row, address, now)


async def _again(row, now, code: str, **facts) -> None:
    """A new attempt after a while; the same number would only repeat the old answer."""
    after = base._db_time(now + RETRY).isoformat()
    await _save(row, now, code=code, attempt=_state(row)["attempt"] + 1, next_at=after, **facts)
    raise Waiting


async def _clean(row, address, now) -> None:
    state = _state(row)
    public_key = await gpu_resident_ssh.ensure_management_key(row.domain_id)
    reply = await _ask(
        row,
        address,
        "start",
        str(UUID(state["id"])),
        str(state["attempt"]),
        row.ssh_user,
        str(int(_own(row))),
        str(int(state["delete_homes"])),
        guest.key_blob(public_key),
        state.get("login_key") or "",
    )
    if reply["phase"] == "running":
        await _save(row, now)
        raise Waiting
    report = {key: reply[key] for key in ("removed", "kept", "logins", "management", "reason")}
    if reply["phase"] == "failed":
        await _again(row, now, f"{PREFIX}{reply['code']}", report=report)
    if reply["phase"] == "cleaned":
        if not is_external(row) and not reply["logins"]:
            # Somebody took the other login away meanwhile. This is the last moment to notice.
            await _again(row, now, PREFIX + "no_login", report=report)
        await _save(row, now, step="finish", report=report)
        return
    if reply["phase"] != "finishing":
        raise guest.ReplyInvalid
    await _save(row, now, step="finish")


async def _finish(row, address, now) -> None:
    state = _state(row)
    if state.get("sent_at"):
        try:
            await gpu_resident_ssh.run_status(row, address, "true")
        except gpu_resident_ssh.ManagementSshError as exc:
            if not exc.denied:
                raise
            await _save(row, now, step="cloud")
            return
    else:
        # Stored first: from here on a refused login is the expected end, not a fault.
        await _save(row, now, sent_at=base._db_time(now).isoformat())
    try:
        reply = await _ask(row, address, "finish", str(UUID(state["id"])))
    except guest.ReplyInvalid:
        # The connection or sudo permission can disappear when the guest unit runs.
        reply = {"phase": "finishing"}
    except gpu_resident_ssh.ManagementSshError as exc:
        if exc.denied:
            raise Waiting from None  # The next pass proves it.
        raise
    if reply["phase"] == "unprepared":
        await _again(row, now, PREFIX + "retrying", step="clean", sent_at=None)
    late = _state(row)["sent_at"] < base._db_time(now - LOGIN_LIMIT).isoformat()
    await _save(row, now, code=PREFIX + "login_remains" if late else None)
    raise Waiting


# ---------------------------------------------------------------------------
# The end
# ---------------------------------------------------------------------------


async def _complete(row, now, *, server_missing: bool = False, cloud_left: bool = False) -> None:
    await checkpoint()
    async with base._storage() as session:
        stored = await session.get(GpuResidentInstance, row.resident_id, with_for_update=True, populate_existing=True)
        if stored is None or stored.status != DISCONNECTING or _state(stored).get("id") != _state(row).get("id"):
            return
        state, trust_id = _state(stored), stored.trust_id
        session.add(
            _activity(
                stored,
                state["by"],
                ACTION,
                "success",
                instance_id=None if is_external(stored) else stored.instance_id,
                abandoned=state.get("abandoned", False),
                access_withdrawn=not state.get("abandoned", False) and not server_missing,
                accounts=state.get("accounts", []),
                server_missing=server_missing,
                cloud_left=cloud_left,
                # The owner's key is refused, but the final unit uses that same login to report.
                guest_cleanup_unverified=not state.get("abandoned", False) and not server_missing,
                report=_shown(state.get("report")),
            )
        )
        await session.execute(delete(GpuResidentResize).where(GpuResidentResize.resident_id == stored.resident_id))
        await session.execute(delete(GpuResidentVpn).where(GpuResidentVpn.resident_id == stored.resident_id))
        await gpu_external_servers._forget(session, stored)
        await session.commit()
    gpu_external_servers._retry_at.pop(row.resident_id, None)
    await gpu_resident._delete_trust(trust_id)
    try:
        for pattern in ("instances", "servers"):
            await invalidate(f"afterglow:nova:{row.project_id}:{pattern}")
        await invalidate("afterglow:admin:instances*")
    except Exception:
        LOG.warning("Instance caches could not be cleared after a disconnection", exc_info=True)
