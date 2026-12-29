"""Start and observe package operations: ``queued`` -> ``starting`` -> ``running`` -> an outcome.

Every tick repeats one idempotent command per operation. ``starting`` is durable before the first command, and the guest
starts an operation ID once, so neither a crash nor a lost reply can run it twice. Once the guest has confirmed the
start, a guest that no longer knows the operation is an error and never a reason to start again.
"""

import asyncio
import logging
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import or_, select, update

from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_resident_package import GpuResidentPackageOperation as Operation
from app.services import (
    gpu_apt_templates,
    gpu_resident,
    gpu_resident_package_inventory,
    gpu_resident_ssh,
    mail_delivery,
    space_policy,
)
from app.services import gpu_package_requests as requests
from app.services import gpu_reservations as base
from app.services import gpu_resident_package_guest as guest
from app.services import gpu_resident_packages as packages
from app.services import gpu_resident_resize as resize
from app.services.work_dispatcher import DispatcherUnavailable, checkpoint

LOG = logging.getLogger(__name__)
# Guests of one domain that work at the same time, and SSH commands in flight at once.
MAX_RUNNING = 4
PARALLEL = 4
QUEUE_LIMIT = timedelta(minutes=30)
UNREACHABLE_AFTER = timedelta(minutes=10)
SLOW_AFTER = timedelta(hours=2)
MAX_DELAY = timedelta(minutes=5)
NOTICES = (packages.BOOKING_NOTICE, packages.REBOOT_NOTICE)


async def _current(session, row) -> Operation | None:
    current = await session.get(Operation, row.id, with_for_update=True, populate_existing=True)
    # A cancellation also raises the revision; the next pass then carries it to the guest.
    return current if current is not None and current.outcome is None and current.revision == row.revision else None


async def _save(row, now, **values) -> bool:
    await checkpoint()
    async with base._storage() as session:
        current = await _current(session, row)
        if current is None:
            return False
        for key, value in {"due_at": base._db_time(now), **values}.items():
            setattr(current, key, value)
        current.revision += 1
        await session.commit()
        row.revision = current.revision
        for key, value in values.items():
            setattr(row, key, value)
        return True


async def _notice(session, row, at) -> None:
    """Shown on every booking that is active or about to start, also when it was not when the work began."""
    code = packages.REBOOT_NOTICE if row.kind == "reboot" else packages.BOOKING_NOTICE
    affected = await resize.affected_reservations(session, row.resident_id, at)
    ids = [item.reservation_id for item in affected if item.last_error_code is None]
    if ids:
        await session.execute(
            update(GpuReservation)
            .where(GpuReservation.reservation_id.in_(ids), GpuReservation.last_error_code.is_(None))
            .values(last_error_code=code)
        )


async def _finish(row, now, outcome, *, code=None, report=None, log=None) -> None:
    await checkpoint()
    at = base._db_time(now)
    inventory = None
    if report and (raw := report.pop("inventory", None)):
        inventory = await asyncio.to_thread(gpu_resident_package_inventory.read, raw, report)
    async with base._storage() as session:
        resident = await session.get(GpuResidentInstance, row.resident_id)
        current = await _current(session, row)
        if current is None or resident is None:
            return
        current.outcome, current.active_resident_id = outcome, None
        current.error_code = packages.PREFIX + code if code else None
        current.report, current.log = report, log
        current.phase = None
        current.finished_at = current.due_at = at
        current.revision += 1
        if inventory:
            await gpu_resident_package_inventory.store(session, row.resident_id, row.domain_id, row.id, at, inventory)
        asked = await requests.progress(session, current, resident, outcome=outcome)
        if row.kind not in packages.QUIET:
            await session.execute(
                update(GpuReservation)
                .where(GpuReservation.resident_id == row.resident_id, GpuReservation.last_error_code.in_(NOTICES))
                .values(last_error_code=None)
            )
        done = "success" if outcome == "succeeded" else "failed"
        session.add(packages.activity(current, resident, status=done, result=outcome))
        await session.commit()
    LOG.info("Resident package operation ended (operation=%s, kind=%s, %s)", row.id, row.kind, outcome)
    if asked is not None:
        await requests.notify(asked, resident)
    if row.kind == "reboot" and outcome == "succeeded":
        name = resize.display_name(resident)
        await _mail(
            row, "finished", f"Resident instance {name} was restarted. Log in with the same address, account and key."
        )


async def _mail(row, event, message) -> None:
    """Optional e-mail; the notice on the booking itself is always stored."""
    for user_id, project_id in sorted({(item["user"], item["project"]) for item in row.affected}):
        try:
            await mail_delivery.enqueue_notification(
                user_id=user_id,
                project_id=project_id,
                event_key=f"resident-packages:{row.id}:{event}",
                subject="Resident instance maintenance",
                body=message,
            )
        except DispatcherUnavailable:
            raise
        except Exception:
            LOG.warning("Resident package notice could not be queued (operation=%s)", row.id, exc_info=True)


async def _template_denied(session, request) -> str | None:
    if request.get("removals") and (request.get("repository") or request.get("request_id")):
        return "removal_required"
    if repository := request.get("repository"):
        if not repository.get("template_id"):
            return "template_required"
        try:
            await gpu_apt_templates.approved(session, repository["template_id"], repository["template_version"])
        except HTTPException:
            return "template_changed"
    return None


async def _begin(row, resident, now) -> bool:
    """Leave the queue, if what was confirmed still holds."""
    at = base._db_time(now)
    if row.cancel_requested:
        await _finish(row, now, "cancelled", code="cancelled")
        return False
    async with base._storage() as session:
        await base._lock_profiles(session, row.domain_id, {gpu_resident._resident_lock(row.resident_id)})
        current = await _current(session, row)
        if current is None:
            return False
        fresh = await session.get(GpuResidentInstance, row.resident_id, populate_existing=True)
        refused = packages.denied(fresh, row.kind, row.request) or await _template_denied(session, row.request)
        blocker = packages.resident_blocker(fresh)
        if refused is None and blocker is None and row.kind not in packages.QUIET:
            blocker = await packages.volumes_blocker(session, row.resident_id, reboot=row.kind == "reboot")
            affected = await resize.affected_reservations(session, row.resident_id, at)
            if not {item.reservation_id for item in affected} <= {item["reservation"] for item in row.affected}:
                refused = "confirmation"  # A booking nobody confirmed has come close while this waited.
        if refused is None and blocker:
            if row.created_at > at - QUEUE_LIMIT:
                current.due_at = at + timedelta(seconds=30)
                await session.commit()
                return False
            refused = blocker
        if refused is None:
            current.step, current.started_at, current.contact_at, current.due_at = "starting", at, at, at
            current.revision += 1
            if row.kind not in packages.QUIET:
                await _notice(session, row, at)
            await requests.progress(session, current, fresh)
            await session.commit()
            row.step, row.started_at, row.contact_at, row.revision = "starting", at, at, current.revision
    if refused:
        await _finish(row, now, "failed", code=refused)
        return False
    if row.kind not in packages.QUIET:
        name = resize.display_name(resident)
        message = (
            f"Resident instance {name} is being restarted. Running processes stop; files, address, account and keys are kept."
            if row.kind == "reboot"
            else f"Packages are being updated on resident instance {name}. It stays available, but services can restart."
        )
        await _mail(row, "started", message)
    return True


async def _unreachable(row, now, code=None) -> None:
    """Keep the operation: only the guest knows whether it is still working."""
    silent = base._db_time(now) - (row.contact_at or row.started_at)
    values = {"due_at": base._db_time(now) + min(MAX_DELAY, max(timedelta(0), silent / 4))}
    # During a restart a short silence is expected.
    if code or silent >= UNREACHABLE_AFTER:
        values["error_code"] = code or packages.UNREACHABLE
    await _save(row, now, **values)


async def _denied(row) -> str | None:
    """Why this must not go on, from the setting as it is stored now and not as this pass read it."""
    async with base._storage() as session:
        fresh = await session.get(GpuResidentInstance, row.resident_id, populate_existing=True)
        if fresh is None:
            return packages.REBOOT_DENIED
        return packages.denied(fresh, row.kind, row.request) or await _template_denied(session, row.request)


async def _one(row, resident, now) -> None:
    if not await space_policy.allows_deferred_work(resident.domain_id):
        return
    if row.step == "queued" and not await _begin(row, resident, now):
        return
    if (
        not resident.floating_ip
        or not resident.ssh_host_key
        or resident.ssh_user != (gpu_resident_ssh.management_account(resident.domain_id))
    ):
        await _unreachable(row, now)
        return
    asks = packages.needs_permission(resident, row.kind, row.request) or any(
        row.request.get(key) for key in ("repository", "removals")
    )
    denied = await _denied(row) if asks else None

    async def permitted() -> bool:
        return await _denied(row) is None

    try:
        phase, report, log = await guest.sync(
            resident,
            row,
            # A guest that already knows the operation stops it before the restart or before its next step.
            cancel=row.cancel_requested or denied is not None,
            started=row.step == "running",
            permitted=permitted if asks else None,
        )
    except guest.NotPermitted:
        # Turned off while the connection was made, so nothing was sent. The next pass tells the guest to stop.
        await _save(row, now)
        return
    except gpu_resident_ssh.ManagementSshError as exc:
        mismatch = str(exc) == gpu_resident_ssh.HOST_KEY_MISMATCH
        await _unreachable(row, now, str(exc) if mismatch else None)
        return
    except guest.GuestReplyInvalid:
        LOG.warning("Resident package reply was not understood (operation=%s)", row.id)
        await _unreachable(row, now, packages.PREFIX + "reply_invalid")
        return
    if phase == "done":
        outcome = report.pop("outcome")
        code = report.pop("code", None)
        if denied and code == "cancelled" and not row.cancel_requested:
            code = denied
        await _finish(row, now, outcome, code=code, report=report, log=log)
        return
    at = base._db_time(now)
    slow = at - row.started_at >= SLOW_AFTER
    values = {
        "phase": phase,
        "log": log,
        "contact_at": at,
        "error_code": packages.PREFIX + "slow" if slow else None,
    }
    if phase != "queued" or row.step == "running":
        values["step"] = "running"
    if await _save(row, now, **values) and row.kind not in packages.QUIET:
        async with base._storage() as session:
            await _notice(session, row, at)
            await session.commit()


async def _work(now) -> list[tuple[Operation, GpuResidentInstance]]:
    """Operations that are due, with at most ``MAX_RUNNING`` guests of a domain at work."""
    at = base._db_time(now)
    async with base._storage() as session:
        rows = (
            await session.execute(
                select(Operation, GpuResidentInstance)
                .join(GpuResidentInstance, GpuResidentInstance.resident_id == Operation.resident_id)
                .where(
                    Operation.outcome.is_(None),
                    or_(Operation.due_at <= at, Operation.step != "queued"),
                )
                .order_by(Operation.created_at, Operation.id)
            )
        ).all()
    running: dict[str, int] = {}
    for row, _ in rows:
        # A guest that is lost or hangs must not keep the others waiting.
        if row.step != "queued" and row.error_code is None:
            running[row.domain_id] = running.get(row.domain_id, 0) + 1
    work = []
    for row, resident in rows:
        if row.step == "queued" and not row.cancel_requested:
            if running.get(row.domain_id, 0) >= MAX_RUNNING:
                continue
            running[row.domain_id] = running.get(row.domain_id, 0) + 1
        if row.due_at <= at:
            work.append((row, resident))
    return work


async def tick(*, now=None) -> int:
    now = base._clock(now)
    work = await _work(now)
    for offset in range(0, len(work), PARALLEL):
        results = await asyncio.gather(
            *(_one(*item, now) for item in work[offset : offset + PARALLEL]), return_exceptions=True
        )
        for (row, _), result in zip(work[offset : offset + PARALLEL], results, strict=True):
            if isinstance(result, (DispatcherUnavailable, asyncio.CancelledError)):
                raise result
            if isinstance(result, BaseException):
                LOG.warning(
                    "Could not checkpoint resident package operation (operation=%s, %s)", row.id, type(result).__name__
                )
    return len(work)
