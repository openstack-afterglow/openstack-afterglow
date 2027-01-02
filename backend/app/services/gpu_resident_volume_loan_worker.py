"""One journal transition per tick; no native volume mutations other than loan hand-off."""

import asyncio
import base64
import logging
import os
from datetime import timedelta

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException
from openstack.exceptions import ResourceNotFound
from sqlalchemy import or_, select

from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_resident_volume import GpuResidentVolumeLoan as Loan
from app.services import (
    cinder,
    gpu_resident,
    gpu_resident_volume_guest,
    keystone,
    mail_delivery,
    nova,
    space_policy,
    volume_transfers,
)
from app.services import gpu_booking_access_window as access_window
from app.services import gpu_reservations as base
from app.services import gpu_resident_packages as packages
from app.services import gpu_resident_volume_loan_access as source_access
from app.services import gpu_resident_volume_loans as loans
from app.services.cache import invalidate
from app.services.gpu_resident_volume_worker import _observe
from app.services.k3s_crypto import derive_encryption_subkey
from app.services.work_dispatcher import DispatcherUnavailable, checkpoint, run_native

LOG = logging.getLogger(__name__)
SETTLE = timedelta(minutes=2)
CREATE_TIMEOUT = timedelta(minutes=10)
_CRYPTO_DOMAIN = b"afterglow.gpu-volume-loan.v1"
_KEEP = object()
# A single provider timeout is routine; report it only when it persists.
NOTIFY_AFTER = {"busy": 1, "return_quota": 1, "return_blocked": 3, "unmount_blocked": 3, "volume_missing": 3}


RESOLVED_BY_PROGRESS = {loans.PREFIX + code for code in (*loans.RETURN_PROBLEMS, "transfer_wait")}


def _cipher():
    return AESGCM(derive_encryption_subkey(_CRYPTO_DOMAIN))


def _aad(row, transfer_id):
    return f"{row.id}:{row.volume_id}:{row.source_project_id}:{row.project_id}:{transfer_id}".encode("ascii")


def _seal(row, transfer_id, key):
    if not isinstance(key, str) or not key or len(key) > 128:
        raise ValueError("invalid transfer receipt")
    nonce = os.urandom(12)
    return base64.b64encode(nonce + _cipher().encrypt(nonce, key.encode(), _aad(row, transfer_id))).decode("ascii")


def _unseal(row):
    raw = base64.b64decode(row.transfer_ciphertext, validate=True)
    return _cipher().decrypt(raw[:12], raw[12:], _aad(row, row.transfer_id)).decode()


async def _save(row, now, step=None, *, receipt=_KEEP, error=_KEEP, retry=False, released=False, outbound=False):
    await checkpoint()
    async with base._storage() as session:
        current = await session.get(Loan, row.id, with_for_update=True)
        if not current or not current.active_volume_id or current.revision != row.revision:
            return False
        if outbound and current.release_requested:
            return False
        if step is not None:
            current.step = step
            if step == "mounted":
                current.initialize = False  # It has a file system now; never format it again.
            current.step_at = base._db_time(now)
            current.revision += 1
        if error is not _KEEP:
            current.last_error_code = loans.PREFIX + error if error else None
        if receipt is not _KEEP:
            current.transfer_id, current.transfer_ciphertext = receipt
        if released:
            current.active_volume_id = None
        if retry:
            current.attempts += 1
            delay = min(1800, 5 * 2 ** min(current.attempts, 9))
        else:
            # Issuing a new transfer in the same direction is another attempt, not progress.
            again = step in ("out_create", "back_create") and row.step.startswith(step.removesuffix("create"))
            if step is not None and step != row.step and not step.endswith("_pending") and not again:
                current.attempts = 0
                if error is _KEEP and current.last_error_code in RESOLVED_BY_PROGRESS:
                    current.last_error_code = None
            delay = 0 if step is not None else 5
        if current.release_requested and not row.release_requested:
            delay = 0  # A racing release must not be delayed by backoff on the outbound side.
        current.next_at = base._db_time(now + timedelta(seconds=delay))
        await session.commit()
        row.revision = current.revision
        row.step = current.step
        row.step_at = current.step_at
        row.attempts = current.attempts
        row.transfer_id = current.transfer_id
        row.transfer_ciphertext = current.transfer_ciphertext
        return True


async def _terminal(row, now, step, error=_KEEP):
    await _save(row, now, step, receipt=(None, None), error=error, released=True)


async def _attention(row, now, code, *, step=None, receipt=_KEEP):
    previous = row.last_error_code
    if not await _save(row, now, step, error=code, retry=True, receipt=receipt):
        return
    threshold = NOTIFY_AFTER.get(code)
    changed = previous != loans.PREFIX + code
    if threshold is None or row.attempts < threshold or (not changed and row.attempts != threshold):
        return
    # No exception, transfer ID/key, provider message, or guest output enters notices.
    LOG.warning("Resident volume loan needs attention (loan=%s, step=%s, code=%s)", row.id, row.step, code)
    async with base._storage() as session:
        resident = await session.get(GpuResidentInstance, row.resident_id)
    recipients = {row.user_id: row.source_project_id}
    if resident:
        # The domain manager who registered the instance. System administrators
        # see the same rows in GET /admin/notifications.
        recipients.setdefault(resident.created_by, resident.project_id)
    for user, project in recipients.items():
        try:
            await mail_delivery.enqueue_notification(
                user_id=user,
                project_id=project,
                event_key=f"gpu-volume-loan:{row.id}:{code}",
                subject="상주 인스턴스 볼륨 반환 지연",
                body=(
                    f"빌려온 볼륨을 아직 돌려주지 못했습니다. 대여 ID: {row.id}\n"
                    + ("볼륨의 파일을 사용 중인 프로그램을 종료해 주세요.\n" if code == "busy" else "")
                    + "볼륨은 삭제되지 않으며 반환을 계속 다시 시도합니다. 예약 화면에서 상태를 확인해 주세요."
                ),
            )
        except DispatcherUnavailable:
            raise
        except Exception:
            LOG.warning("Resident volume loan email unavailable (loan=%s)", row.id)


async def _wait(row, now, code):
    """Poll an unsettled provider state; once it is overdue, report and back off."""
    if _expired_step(row, now):
        await _attention(row, now, code)
    else:
        await _save(row, now)


def _volume(conn, row):
    volume = conn.block_storage.get_volume(row.volume_id)
    volume_transfers.required_id(volume, "id", row.volume_id)
    return volume, volume_transfers.volume_owner(volume)


def _pending(conn, row, name):
    matches = [item for item in cinder.list_volume_transfers(conn) if item["volume_id"] == row.volume_id]
    if not matches:
        return None
    if len(matches) != 1 or matches[0]["name"] != name:
        raise loans.Refused("pending_transfer")
    key = volume_transfers.provider_uuid(matches[0], "id")
    if row.transfer_id and key != row.transfer_id:
        raise loans.Refused("identity")
    return key


def _expired_step(row, now):
    return base._db_time(now) >= row.step_at + SETTLE


async def _live_source(row):
    try:
        await loans.source_write(row.domain_id, row.source_project_id, row.user_id)
        return True
    except loans.Refused:
        return False
    except HTTPException as exc:
        if exc.status_code in (403, 404):
            return False
        raise


async def _forget_volume_lists(row):
    # The volume moved between two projects' lists; a stale entry only expires late.
    for project in (row.source_project_id, row.project_id):
        try:
            await invalidate(f"afterglow:cinder:{project}:volumes*")
        except Exception:
            LOG.warning("Resident volume loan cache refresh failed (loan=%s)", row.id)


async def _transfer(resident, row, now, releasing, volume, owner):
    returning = row.step.startswith("back_")
    prefix = "back_" if returning else "out_"
    origin, target = (row.project_id, row.source_project_id) if returning else (row.source_project_id, row.project_id)
    name = f"afterglow-loan-{prefix}{row.id}"
    step = row.step.removeprefix(prefix)
    # Ownership is the only proof of acceptance. A late commit may also become
    # visible after we moved on to cancelling; nobody else may hold the loan name.
    if owner == target and (returning or step != "create"):
        await _forget_volume_lists(row)
        if returning:
            await _terminal(row, now, "returned")
        else:
            await _save(row, now, "detach" if releasing else "attach", receipt=(None, None), error=None)
        return
    if not returning and step == "create" and owner not in (origin, target):
        await _terminal(row, now, "refused", "not_found")  # Moved elsewhere before we sent anything.
        return
    if owner != origin:
        raise loans.Refused("identity")

    refused = row.last_error_code == loans.PREFIX + "transfer_refused"
    stopped = not returning and (releasing or refused or not await _live_source(row))
    stop_error = None if releasing else "transfer_refused" if refused else "permission"
    if stopped and step == "create":
        await _terminal(row, now, "refused" if stop_error else "returned", stop_error)
        return
    # Re-prove the scoped executor before each mutation. There is no human token
    # on disk. Outbound needs live human write; cleanup uses only the journal.
    unsent = not returning and step == "create"
    async with source_access.source_connection(row, fallback=not unsent) as source:  # noqa: SIM117
        async with gpu_resident._resident_connection(resident) as dest:
            await run_native(loans.prove_scope, dest, row.project_id, row.domain_id)
            sender, recipient = (dest, source) if returning else (source, dest)
            try:
                pending = await run_native(_pending, sender, row, name)
            except loans.Refused:
                if not returning and step == "create":
                    await _terminal(row, now, "refused", "pending_transfer")
                    return
                raise
            wait_code = "return_blocked" if returning else "transfer_wait"
            if pending and (volume.status != "awaiting-transfer" or volume.attachments != []):
                return await _wait(row, now, wait_code)
            if not pending:
                if step == "create":
                    if returning:
                        if volume.status != "available" or volume.attachments != []:
                            raise loans.Refused("identity")
                    else:
                        try:
                            await run_native(loans.eligibility, sender, volume)
                            await run_native(loans.return_quota, sender, origin)
                            if volume.size != row.size_gb:
                                raise loans.Refused("unavailable")
                            await volume_transfers.assert_unmanaged(volume, origin)
                        except loans.Refused as exc:
                            await _terminal(row, now, "refused", str(exc))
                            return
                        except volume_transfers.TransferError as exc:
                            if exc.status_code != 409:
                                raise
                            await _terminal(row, now, "refused", "managed")
                            return
                    _cipher()  # Don't issue an unrecoverable key with broken at-rest encryption.
                    if not await _save(row, now, prefix + "create_pending", outbound=not returning):
                        return
                    try:
                        receipt = await run_native(cinder.create_volume_transfer, sender, row.volume_id, name)
                        tid = volume_transfers.provider_uuid(receipt, "id")
                        if receipt["volume_id"] != row.volume_id or receipt["name"] != name:
                            raise ValueError("invalid transfer receipt")
                        sealed = _seal(row, tid, receipt["auth_key"])
                    except DispatcherUnavailable:
                        raise
                    except Exception:
                        await _attention(row, now, wait_code)
                        # Do not retain/log the native exception (it may contain the one-time key).
                        return
                    await _save(row, now, receipt=(tid, sealed))
                elif volume.status == "available" and volume.attachments == [] and _expired_step(row, now):
                    if stopped:
                        await _terminal(row, now, "refused" if stop_error else "returned", stop_error)
                    else:
                        await _save(row, now, prefix + "create", receipt=(None, None))
                else:
                    await _wait(row, now, wait_code)
                return

            if step == "cancel_pending" and not _expired_step(row, now):
                return await _save(row, now)
            if step == "accept_pending" and not _expired_step(row, now):
                return await _save(row, now)
            try:
                key = _unseal(row) if pending == row.transfer_id and row.transfer_ciphertext else None
            except (ValueError, RuntimeError):
                key = None
            except Exception:  # Bad tag, old wrapping key, etc.: rotate only this exact pending transfer.
                key = None
            if stopped or not key or step == "cancel_pending":
                if await _save(row, now, prefix + "cancel_pending"):
                    await run_native(cinder.delete_volume_transfer, sender, pending)
                return
            if not await _save(row, now, prefix + "accept_pending", outbound=not returning):
                return
            try:
                await run_native(cinder.accept_volume_transfer, recipient, pending, key)
            except DispatcherUnavailable:
                raise
            except Exception as exc:
                status = getattr(exc, "status_code", None)
                if returning:
                    await _attention(
                        row,
                        now,
                        "return_quota" if status == 413 else "return_blocked",
                        receipt=(pending, None) if status == 400 else _KEEP,
                    )
                elif status in (400, 401, 403, 413):
                    # Cancel our transfer if forward acceptance was definitely refused.
                    # The next read still checks for a committed ownership change.
                    await _save(row, now, receipt=(pending, None), error="transfer_refused")


async def _guest_step(row, resident, now, *, mount):
    step = "mount_pending" if mount else "unmount_pending"
    if row.step != step and not await _save(row, now, step, outbound=mount):
        return
    rc = await gpu_resident_volume_guest.run(
        resident,
        row,
        row.volume_id,
        ("borrow_init" if row.initialize else "borrow_mount") if mount else "borrow_unmount",
        row.size_gb,
    )
    if rc == 0 or (rc == 74 and mount):
        # 74: mounted, but the name is already taken in the user's home directory.
        note = "home_blocked" if rc else None
        await _save(row, now, "mounted" if mount else "detach", error=note if mount else _KEEP)
    elif rc == 78 or (rc == 76 and mount):
        if mount and _expired_step(row, now):
            # Do not wait forever for udev. Unmount reconciles even if mount starts late.
            await _save(row, now, "unmount", error="mount_failed")
        else:
            await _save(row, now)
    elif not mount:
        await _attention(row, now, "busy" if rc == 75 else "unmount_blocked", step="unmount")
    else:
        await _save(row, now, "unmount", error="filesystem" if rc == 79 else "mount_failed")


def _untouched(volume, row):
    """Cinder's side of the proof that nothing can be lost; the guest checks the disk itself again."""
    field = volume_transfers.field
    tags = field(volume, "metadata")
    return (
        isinstance(tags, dict)
        and tags.get(loans.TAG) == row.id
        and not any(field(volume, name) for name in ("snapshot_id", "source_volume_id", "source_volid"))
        and field(volume, "is_bootable") is False
        and field(volume, "is_multiattach") is False
        and volume.size == row.size_gb
    )


async def _new(row, now, releasing, volume, owner):
    """Wait until Cinder made the volume. Whatever happens here, it stays in the user's own project."""
    if owner != row.source_project_id:
        await _terminal(row, now, "refused", "not_found")
    elif releasing:
        await _terminal(row, now, "returned")
    elif volume.status == "available" and volume.attachments == []:
        if _untouched(volume, row):
            await _save(row, now, "attach" if row.source_project_id == row.project_id else "out_create")
        else:
            await _terminal(row, now, "refused", "not_new")
    elif volume.status == "creating" and base._db_time(now) < row.step_at + CREATE_TIMEOUT:
        await _save(row, now)
    else:
        await _terminal(row, now, "refused", "create_failed")


async def _home(row, now, **kwargs):
    """The unattached volume goes back; one that never changed project is already there."""
    if row.source_project_id == row.project_id:
        await _terminal(row, now, "returned", **kwargs)
    else:
        await _save(row, now, "back_create", **kwargs)


async def _advance(row, resident, now, releasing):
    if not resident or (resident.domain_id, resident.project_id) != (row.domain_id, row.project_id):
        raise loans.Refused("identity")
    async with loans.connection(keystone.get_admin_project_connection) as operator:
        try:
            volume, owner = await run_native(_volume, operator, row)
        except ResourceNotFound:
            if row.step in ("new", "out_create"):  # Nothing was sent yet.
                await _terminal(row, now, "refused", "not_found")
            else:
                await _attention(row, now, "volume_missing")
            return
    if row.step == "new":
        await _new(row, now, releasing, volume, owner)
        return
    if row.step.startswith(("out_", "back_")):
        await _transfer(resident, row, now, releasing, volume, owner)
        return
    if owner != row.project_id:
        raise loans.Refused("identity")
    if row.step == "mounted":
        if releasing:
            await _save(row, now, "unmount")
        return
    detaching = row.step in ("unmount", "unmount_pending", "detach", "detach_pending")
    if detaching and volume.status == "available" and volume.attachments == []:
        # Also covers a server that was deleted: Cinder itself shows nothing attached.
        await _home(row, now)
        return
    async with gpu_resident._resident_connection(resident) as conn:
        await run_native(loans.prove_scope, conn, row.project_id, row.domain_id)
        server = await run_native(nova.get_server, conn, resident.instance_id)
        if not gpu_resident._server_matches(resident, server):
            raise loans.Refused("identity")
        state = await _observe(conn, resident, row, volume)
        if row.step in ("attach", "attach_pending"):
            if state == "attached":
                await _save(row, now, "detach" if releasing else "mount")
            elif state == "available":
                if row.step == "attach_pending" and not _expired_step(row, now):
                    await _save(row, now)
                elif releasing:
                    await _home(row, now)
                elif row.step == "attach_pending":
                    # A timeout/rejection plus a settled, unattached observation
                    # is a failed loan, not a reason to keep trying to attach.
                    await _home(row, now, error="attach_failed")
                elif await _save(row, now, "attach_pending", outbound=True):
                    await run_native(nova.attach_volume, conn, resident.instance_id, row.volume_id)
            else:
                await _wait(row, now, "return_blocked" if releasing else "transfer_wait")
        elif row.step in ("mount", "mount_pending", "unmount", "unmount_pending"):
            mounting = row.step.startswith("mount")
            if mounting and releasing:
                # If the launcher reply was lost, its systemd unit fences the unmount.
                await _save(row, now, "unmount")
            elif mounting and state != "attached":
                await _attention(row, now, "mount_failed", step="unmount")
            elif not mounting and base._native_field(server, "status") == "SHUTOFF":
                await _save(row, now, "detach")  # A stopped guest has nothing mounted or open.
            else:
                await _guest_step(row, resident, now, mount=mounting)
        elif row.step in ("detach", "detach_pending"):
            if state == "attached" and row.step == "detach":
                if await _save(row, now, "detach_pending"):
                    await run_native(nova.detach_volume, conn, resident.instance_id, row.volume_id)
            elif state == "attached" and _expired_step(row, now):
                await _attention(row, now, "return_blocked", step="detach")
            else:
                await _wait(row, now, "return_blocked")


def _access_closing(row, booking, now):
    """The booking ended, but its account is not withdrawn yet.

    Withdrawing ends the user's processes, which closes their files. The unmount after it is an ordinary one: a volume
    that something else still uses stays mounted and is tried again. A withdrawal that does not finish only delays the
    unmount for a while, because an ordinary unmount is safe without it too.
    """
    return (
        row.step in ("mounted", "unmount")
        and not row.release_requested
        and booking is not None
        and booking.instance_id is not None
        and booking.resource_released_at is None
        # While login goes on after the booking, its volumes stay for copying data.
        and base._db_time(now) < access_window.withdraw_until(booking) + SETTLE
    )


async def _one(row, resident, booking, now):
    releasing = (
        row.release_requested or not booking or booking.status != "active" or booking.ends_at <= base._db_time(now)
    )
    try:
        if not releasing and not await space_policy.allows_deferred_work(row.domain_id):
            return
        if releasing and _access_closing(row, booking, now):
            await _save(row, now)
            return
        await _advance(row, resident, now, releasing)
    except DispatcherUnavailable:
        raise
    except Exception as exc:
        if isinstance(exc, source_access.Unavailable) and row.step == "out_create":
            # Nothing was sent, and it could not be brought back.
            await _terminal(row, now, "refused", "return_unavailable")
            return
        code = "return_blocked" if releasing or row.step.startswith(("back_", "unmount", "detach")) else "transfer_wait"
        await _attention(row, now, code)


async def tick(*, now=None):
    now = base._clock(now)
    async with base._storage() as session:
        work = (
            await session.execute(
                select(Loan, GpuResidentInstance, GpuReservation)
                .join(GpuResidentInstance, Loan.resident_id == GpuResidentInstance.resident_id)
                .outerjoin(GpuReservation, Loan.reservation_id == GpuReservation.reservation_id)
                .where(
                    Loan.active_volume_id.is_not(None),
                    Loan.next_at <= base._db_time(now),
                    # Mounting, returning and package work take turns; a return waits until the packages are done.
                    ~packages.changing(Loan.resident_id),
                    or_(
                        Loan.step != "mounted",
                        Loan.release_requested.is_(True),
                        GpuReservation.status != "active",
                        GpuReservation.ends_at <= base._db_time(now),
                        GpuReservation.reservation_id.is_(None),
                    ),
                )
                .order_by(Loan.next_at, Loan.id)
                .limit(16)
            )
        ).all()
    for offset in range(0, len(work), 4):
        results = await asyncio.gather(
            *(_one(*item, now) for item in work[offset : offset + 4]), return_exceptions=True
        )
        for result in results:
            if isinstance(result, (DispatcherUnavailable, asyncio.CancelledError)):
                raise result
            if isinstance(result, BaseException):
                LOG.warning("Could not checkpoint resident volume loan (type=%s)", type(result).__name__)
    try:
        await source_access.cleanup(now)
    except DispatcherUnavailable:
        raise
    except Exception as exc:
        LOG.warning("Resident volume loan access cleanup failed (type=%s)", type(exc).__name__)
    return len(work)
