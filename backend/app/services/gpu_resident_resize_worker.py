"""Reconcile a resident's CPU and memory change, one durable step at a time.

    preflight -> prepare -> stop -> release -> delete -> deleting -> create -> creating -> building -> verify

Until ``deleting`` the old server still exists and every failure goes back to it (``resume``). After that the disks
and ports are the only copy: a failed new server is removed (``discard``) and the old flavor is created instead, and
when that fails too nothing is removed any more and the change waits for a person (``attention``, then ``recover``).

Every step is committed before the request it describes, and repeating a step is safe: it first looks at what exists.
A server is only requested when no server of this change exists and the boot volume and ports are free. As both can
belong to one server only, a request that arrives late cannot give a second running server.
"""

import logging
from datetime import timedelta
from uuid import uuid4

from fastapi import HTTPException
from openstack.exceptions import HttpException
from sqlalchemy import select, update

from app.models.activity import ActivityLog
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_resident_resize import GpuResidentResize as Resize
from app.models.instance_usage_governance import InstanceUsageExtensionRequest as Extension
from app.services import gpu_reservations as base
from app.services import gpu_resident, gpu_resident_ssh, mail_delivery, nova, space_policy
from app.services import gpu_resident_resize as resize
from app.services import gpu_resident_resize_guest as guest
from app.services import gpu_resident_resize_native as native
from app.services.cache import invalidate
from app.services.cache import invalidation as cache_invalidation
from app.services.work_dispatcher import DispatcherUnavailable, checkpoint, run_native

LOG = logging.getLogger(__name__)
# Time after which a request without a visible result may be repeated, once nothing it needs is in use.
SETTLE = timedelta(minutes=3)
SHUTDOWN = timedelta(minutes=5)
REFRESH = timedelta(minutes=10)
# Requests for each flavor; the old one always gets its own.
MAX_ATTEMPTS = 4
TIMEOUTS = {
    "preflight": timedelta(minutes=10),
    "prepare": timedelta(minutes=10),
    "stop": timedelta(minutes=15),
    "release": timedelta(minutes=10),
    "delete": timedelta(minutes=10),
    "resume": timedelta(minutes=20),
    "deleting": timedelta(minutes=30),
    "create": timedelta(minutes=20),
    "creating": timedelta(minutes=20),
    "building": timedelta(minutes=30),
    "verify": timedelta(minutes=20),
    "discard": timedelta(minutes=30),
    "recover": timedelta(minutes=10),
}
UNTOUCHED = ("preflight", "prepare")
REVERSIBLE = ("stop", "release", "delete")


class Stop(Exception):
    """A definite failure with a stable code; never provider or guest output."""


class Superseded(Exception):
    """Another worker advanced the row."""


def _code(value: str) -> str:
    return value if value.startswith("gpu_") else resize.PREFIX + value


async def _current(session, row) -> Resize | None:
    """The locked row, or None when another worker advanced it. Callers raise outside of the storage block, which
    would report any other exception as a storage outage."""
    current = await session.get(Resize, row.resident_id, with_for_update=True, populate_existing=True)
    if current is None or (current.id, current.revision) != (row.id, row.revision) or current.result is not None:
        return None
    return current


async def _save(row, now, step=None, **facts) -> None:
    await checkpoint()
    at = base._db_time(now)
    values = None
    async with base._storage() as session:
        current = await _current(session, row)
        if current is not None:
            current.due_at = at
            current.revision += 1
            if step is not None:
                current.step, current.step_at = step, at
            if facts:
                current.facts = {**current.facts, **facts}
            values = {key: getattr(current, key) for key in ("due_at", "revision", "step", "step_at", "facts")}
            await session.commit()
    if values is None:
        raise Superseded
    for key, value in values.items():
        setattr(row, key, value)


async def _end(row, at, result, *, code, server_id, status, flavor_id) -> tuple[str, str] | None:
    """One transaction; returns the project and name, or None when another worker advanced the row."""
    facts = row.facts
    attention = result == "attention"
    async with base._storage() as session:
        domain = await session.scalar(
            select(GpuResidentInstance.domain_id).where(GpuResidentInstance.resident_id == row.resident_id)
        )
        await base._lock_profiles(session, domain, {gpu_resident._resident_lock(row.resident_id)})
        resident = await session.get(GpuResidentInstance, row.resident_id, with_for_update=True, populate_existing=True)
        current = await _current(session, row)
        if current is None:
            return None
        current.result, current.error_code = result, code
        current.revision += 1
        current.due_at = at
        if attention:
            resident.status, resident.last_error_code = "error", resize.ATTENTION
        else:
            resident.status, resident.last_error_code = status, None
            resident.instance_id = server_id
            if flavor_id:
                resident.instance_request = {**resident.instance_request, "flavor_id": flavor_id}
        resident.updated_at = at
        await session.execute(
            update(GpuReservation)
            .where(
                GpuReservation.resident_id == row.resident_id,
                GpuReservation.last_error_code.in_((resize.BOOKING_NOTICE, resize.ATTENTION)),
            )
            .values(last_error_code=resize.ATTENTION if attention else None)
        )
        if server_id and server_id != facts["old_server"]:
            await session.execute(
                update(GpuReservation)
                .where(
                    GpuReservation.resident_id == row.resident_id,
                    GpuReservation.instance_id == facts["old_server"],
                    GpuReservation.resource_released_at.is_(None),
                )
                .values(instance_id=server_id)
            )
            await session.execute(
                update(Extension)
                .where(
                    Extension.project_id == resident.project_id,
                    Extension.instance_id == facts["old_server"],
                    Extension.status.in_(("pending", "deferred", "applying", "uncertain")),
                )
                .values(instance_id=server_id)
            )
        # In the same transaction, so that a failure is always in the activity history. A failed row also reaches
        # the person who requested the change by e-mail when they enabled resource alerts.
        session.add(
            ActivityLog(
                project_id=resident.project_id,
                user_id=current.actor_id,
                username=current.actor_id,
                resource_type="instance",
                resource_id=server_id or facts.get("new_server") or facts["old_server"],
                resource_name=resize.display_name(resident)[:255],
                action="instance.resident_resize",
                status="success" if result == "succeeded" else "failed",
                error_message=code,
                service="nova",
                source="afterglow",
                extra={
                    "result": result,
                    "step": current.step,
                    "resident_id": row.resident_id,
                    "previous_instance_id": facts["old_server"],
                },
            )
        )
        ended = resident.project_id, resize.display_name(resident)
        await session.commit()
        return ended


async def _finish(row, now, result, *, code=None, server_id=None, status="ready", flavor_id=None) -> None:
    """End the change, moving every reference to the old server in the same transaction."""
    await checkpoint()
    at = base._db_time(now)
    facts = row.facts
    attention = result == "attention"
    ended = await _end(row, at, result, code=code, server_id=server_id, status=status, flavor_id=flavor_id)
    if ended is None:
        raise Superseded
    project_id, name = ended
    if attention:
        LOG.error(
            "Resident CPU and memory change needs attention; all disks and ports are kept (resident=%s, step=%s, %s)",
            row.resident_id,
            row.step,
            code,
        )
    else:
        LOG.info("Resident CPU and memory change ended (resident=%s, %s, %s)", row.resident_id, result, code)
    await _forget_caches(project_id, facts)
    message = (
        f"The CPU and memory change of resident instance {name} did not finish. The instance is unavailable; its disks and "
        "addresses are kept and the manager has been alerted."
        if attention
        else f"Resident instance {name} is available again. Log in with the same address, account and key."
    )
    await _notify(row, f"{result}:{row.revision}", message)


async def _forget_caches(project_id, facts) -> None:
    try:
        for server_id in filter(None, (facts["old_server"], facts.get("new_server"))):
            await invalidate(f"afterglow:nova:*:instance:{server_id}")
            await invalidate(f"afterglow:cinder:{project_id}:vol_attach:{server_id}")
        for pattern in ("nova:{}:instances*", "nova:{}:servers", "cinder:{}:volumes*", "neutron:{}:port_mac_map"):
            await invalidate("afterglow:" + pattern.format(project_id))
        await invalidate("afterglow:admin:instances*")
        await cache_invalidation.invalidate_mutation_count("nova", project_id)
    except Exception:
        LOG.warning("Instance caches could not be cleared after a resident change", exc_info=True)


async def _notify(row, event, message) -> None:
    """Optional e-mail to everyone with an affected booking; the notice on the booking itself is always stored."""
    for user_id, project_id in sorted({(item["user"], item["project"]) for item in row.facts["affected"]}):
        try:
            await mail_delivery.enqueue_notification(
                user_id=user_id,
                project_id=project_id,
                event_key=f"resident-resize:{row.id}:{event}",
                subject="Resident instance maintenance",
                body=message,
            )
        except DispatcherUnavailable:
            raise
        except Exception:
            LOG.warning("Resident change notice could not be queued (resident=%s)", row.resident_id, exc_info=True)


# ---------------------------------------------------------------------------
# Failure handling
# ---------------------------------------------------------------------------


async def _fail(row, now, code) -> None:
    code = _code(code)
    if row.step in UNTOUCHED:
        await _finish(row, now, "failed", code=code, server_id=row.facts["old_server"])
    elif row.step in REVERSIBLE:
        await _save(row, now, "resume", failure=code)
    else:
        await _finish(row, now, "attention", code=code)


async def _creation_failed(row, now, code) -> None:
    """The new server did not work: go back to the old flavor once, then stop removing anything."""
    code = _code(code)
    if row.facts.get("restoring"):
        await _finish(row, now, "attention", code=code)
    else:
        LOG.warning("Resident server is created again with its old flavor (resident=%s, %s)", row.resident_id, code)
        attempts = row.facts["attempts"]
        await _save(row, now, "discard", restoring=True, failure=code, tried=len(attempts), given_up=attempts)


async def _wait(row, now) -> None:
    if base._db_time(now) - row.step_at < TIMEOUTS[row.step]:
        await _save(row, now)
    elif row.step in {"building", "verify"}:
        await _creation_failed(row, now, f"{row.step}_timeout")
    else:
        await _fail(row, now, f"{row.step}_timeout")


def _definite(exc) -> bool:
    # 409 is not definite: an earlier request of this change may hold the port or volume. 5xx and 408 are unknown.
    return isinstance(exc, HttpException) and exc.status_code in (400, 403, 404, 413, 422)


def _flavor(row) -> str:
    return row.facts["old_flavor" if row.facts.get("restoring") else "target_flavor"]


def _elapsed(row, now) -> timedelta:
    return base._db_time(now) - row.step_at


def _given_up(row, server) -> bool:
    """Requested with the new flavor before going back began: to be removed, however late it appears."""
    return server.metadata.get(native.ATTEMPT) in row.facts.get("given_up", [])


async def _server(conn, server_id):
    return await run_native(native.optional, conn.compute.get_server, server_id)


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------


async def _preflight(conn, resident, row, now):
    """The request may be minutes old: prove everything again right before the first change."""
    try:
        observed = await resize.inspect(conn, resident, row.facts, row.facts["target_flavor"])
    except HTTPException as exc:
        # A flavor published moments ago may not be readable everywhere yet. Nothing has been changed.
        new = row.facts.get("composed") and _elapsed(row, now) < SETTLE
        if not new or exc.detail != _code("flavor_unavailable"):
            raise
        await _wait(row, now)
        return
    if any(observed[key] != row.facts[key] for key in observed):
        raise Stop("changed")
    target = row.facts["target"]
    await _notify(
        row,
        "started",
        f"Resident instance {resize.display_name(resident)} is being restarted to change it to {target['vcpus']} vCPU and "
        f"{target['ram_mb'] / 1024:g} GiB of memory. Running processes stop. Files, address, account and keys are kept.",
    )
    await _save(row, now, "prepare")


async def _prepare(conn, resident, row, now):
    if await guest.prepare(resident):
        raise Stop("guest_unsupported")
    await _save(row, now, "stop")


async def _stop(conn, resident, row, now):
    server = await run_native(conn.compute.get_server, row.facts["old_server"])
    native.owned_server(server, resident, row.facts["old_server"])
    if server.status == "SHUTOFF" and not server.task_state:
        await _save(row, now, "release")
    elif server.status in {"ACTIVE", "SHUTOFF"}:
        if not server.task_state:
            await run_native(nova.stop_server, conn, server.id)
        await _wait(row, now)
    else:
        raise Stop("not_ready")


async def _release(conn, resident, row, now):
    await run_native(native.release_ports, conn, resident, row.facts)
    await _save(row, now, "delete")


async def _delete(conn, resident, row, now):
    await run_native(native.assert_deletable, conn, resident, row.facts)
    await _save(row, now, "deleting", delete_requested=True)
    try:
        await run_native(nova.delete_server, conn, row.facts["old_server"])
    except DispatcherUnavailable:
        raise
    except Exception as exc:
        LOG.warning("Resident server deletion failed (resident=%s, %s)", row.resident_id, type(exc).__name__)
        if isinstance(exc, HttpException) and exc.status_code in (400, 401, 403):
            await _save(row, now, "resume", failure=_code("delete_rejected"))
        # Otherwise the outcome is unknown and ``deleting`` observes it.


async def _deleting(conn, resident, row, now):
    server = await _server(conn, row.facts["old_server"])
    if server is not None:
        native.owned_server(server, resident, row.facts["old_server"])
        if not server.task_state and _elapsed(row, now) >= SETTLE:
            # Its disks and ports may have been changed since: one that is bound to it could be deleted with it.
            await run_native(native.delete_again, conn, resident, row.facts)
        await _wait(row, now)
    elif await run_native(native.released, conn, resident, row.facts):
        await _save(row, now, "create")
    else:
        await _wait(row, now)


async def _resume(conn, resident, row, now):
    """Give the ports back to the old server and start it; nothing has been deleted."""
    old = row.facts["old_server"]
    server = await _server(conn, old)
    if server is None:
        raise Stop("server_missing")
    native.owned_server(server, resident, old)
    await run_native(native.restore_ports, conn, resident, row.facts)
    if server.status == "ACTIVE" and not server.task_state:
        # ``starting``: the resident worker declares it ready after its own SSH check.
        await _finish(row, now, "failed", code=row.facts["failure"], server_id=old, status="starting")
        return
    if server.status == "SHUTOFF" and not server.task_state:
        # Nova starts a server with the ports it has cached and may have dropped them while they were unbound. Its
        # periodic refresh finds them again; without one they were never dropped.
        cached = {item.get("addr") for items in (server.addresses or {}).values() for item in items}
        known = {item["ip_address"] for port in row.facts["ports"] for item in port["fixed_ips"]}
        if known <= cached or _elapsed(row, now) >= REFRESH:
            await run_native(nova.start_server, conn, old)
    await _wait(row, now)


async def _found(row, now, server) -> None:
    if _given_up(row, server):
        await _save(row, now, "discard")
    else:
        await _save(row, now, "building", new_server=server.id)


async def _create(conn, resident, row, now):
    existing = await run_native(native.servers, conn, resident, row.facts)
    if existing is not None:
        await _found(row, now, existing)
        return
    if await _server(conn, row.facts["old_server"]) is not None:
        raise Stop("old_server_exists")
    if not await run_native(native.released, conn, resident, row.facts):
        await _wait(row, now)
        return
    if len(row.facts["attempts"]) - row.facts.get("tried", 0) >= MAX_ATTEMPTS:
        await _creation_failed(row, now, "create_unconfirmed")
        return
    attempt = str(uuid4())
    # The marker is durable before the request, so that a server created just before a crash is recognized.
    await _save(row, now, "creating", new_server=None, attempts=[*row.facts["attempts"], attempt])
    try:
        server = await run_native(native.create_server, conn, row.facts, _flavor(row), attempt)
    except DispatcherUnavailable:
        raise
    except Exception as exc:
        LOG.warning("Resident server request failed (resident=%s, %s)", row.resident_id, type(exc).__name__)
        if _definite(exc):
            await _creation_failed(row, now, "create_rejected")
        return
    await _save(row, now, "building", new_server=server.id)


async def _creating(conn, resident, row, now):
    """The answer to the request was lost."""
    server = await run_native(native.servers, conn, resident, row.facts)
    if server is not None:
        await _found(row, now, server)
    elif _elapsed(row, now) >= SETTLE and await run_native(native.released, conn, resident, row.facts):
        await _save(row, now, "create")
    else:
        await _wait(row, now)


async def _building(conn, resident, row, now):
    server = await _server(conn, row.facts["new_server"])
    if server is None or server.status == "ERROR":
        await _creation_failed(row, now, "create_failed")
        return
    native.owned_server(server, resident, row.facts["new_server"])
    if server.status == "ACTIVE" and not server.task_state:
        await _save(row, now, "verify")
    else:
        await _wait(row, now)


async def _verify(conn, resident, row, now):
    server = await _server(conn, row.facts["new_server"])
    if server is None or server.status == "ERROR":
        await _creation_failed(row, now, "create_failed")
        return
    try:
        await run_native(native.assert_new_server, conn, resident, row.facts, _flavor(row))
    except native.Unsafe:
        # Cinder and Neutron can report an attachment slightly later than Nova reports ACTIVE.
        if _elapsed(row, now) >= SETTLE:
            raise
        await _wait(row, now)
        return
    # The pinned host key proves that this is the same system on the same address; the mounts that its data is there.
    if await guest.verify(resident, row.facts["mounts"]):
        await _wait(row, now)
        return
    restored = bool(row.facts.get("restoring"))
    await _finish(
        row,
        now,
        "restored" if restored else "succeeded",
        code=row.facts.get("failure") if restored else None,
        server_id=server.id,
        flavor_id=_flavor(row),
    )


async def _discard(conn, resident, row, now):
    """Remove the server that did not work, then create the next one. Its disks and ports are proven to stay."""
    server = await run_native(native.servers, conn, resident, row.facts)
    if server is None:
        if await run_native(native.released, conn, resident, row.facts):
            await _save(row, now, "create", new_server=None)
        else:
            await _wait(row, now)
    elif server.task_state and server.status != "ERROR":
        await _wait(row, now)
    elif server.status == "ACTIVE" and _elapsed(row, now) < SHUTDOWN:
        # It may have written to the disks; let the guest close its file systems.
        await run_native(nova.stop_server, conn, server.id)
        await _wait(row, now)
    else:
        await run_native(native.delete_failed, conn, resident, row.facts, server)
        await _wait(row, now)


async def _recover(conn, resident, row, now):
    """A manager asked to continue: decide from what exists, never from the step that failed."""
    old = await _server(conn, row.facts["old_server"])
    if old is not None:
        native.owned_server(old, resident, old.id)
        if old.status in {"ACTIVE", "SHUTOFF"} and old.task_state != "deleting":
            await _save(row, now, "resume", failure=row.facts.get("failure") or _code("interrupted"))
        elif row.facts.get("delete_requested"):
            await _save(row, now, "deleting")
        else:
            raise Stop("server_error")
        return
    tried = len(row.facts["attempts"])
    server = await run_native(native.servers, conn, resident, row.facts)
    if server is None:
        await _save(row, now, "create", tried=tried)
    elif server.status == "ERROR" or _given_up(row, server):
        await _save(row, now, "discard", tried=tried)
    else:
        if server.status == "SHUTOFF" and not server.task_state:
            await run_native(nova.start_server, conn, server.id)
        await _save(row, now, "building", new_server=server.id, tried=tried)


STEPS = {
    "preflight": _preflight,
    "prepare": _prepare,
    "stop": _stop,
    "release": _release,
    "delete": _delete,
    "deleting": _deleting,
    "resume": _resume,
    "create": _create,
    "creating": _creating,
    "building": _building,
    "verify": _verify,
    "discard": _discard,
    "recover": _recover,
}


async def _one(row, resident, now) -> None:
    if not await space_policy.allows_deferred_work(resident.domain_id):
        return
    try:
        async with gpu_resident._resident_connection(resident) as conn:
            await STEPS[row.step](conn, resident, row, now)
    except (DispatcherUnavailable, Superseded):
        raise
    except (Stop, native.Unsafe) as exc:
        await _fail(row, now, str(exc))
    except gpu_resident.ResidentDelegationMissing:
        await _fail(row, now, "gpu_resident_delegation_missing")
    except gpu_resident_ssh.ManagementSshError as exc:
        if str(exc) == gpu_resident_ssh.HOST_KEY_MISMATCH:
            await _fail(row, now, str(exc))
        else:
            await _wait(row, now)  # Not reachable yet, for example while it boots.
    except HTTPException as exc:
        if exc.status_code < 500 and isinstance(exc.detail, str):
            await _fail(row, now, exc.detail)
        else:
            await _wait(row, now)
    except Exception:
        LOG.warning("Resident change step failed (resident=%s, step=%s)", row.resident_id, row.step, exc_info=True)
        await _wait(row, now)


async def tick(*, now=None) -> int:
    async with base._storage() as session:
        work = (
            await session.scalars(select(Resize.resident_id).where(Resize.result.is_(None)).order_by(Resize.due_at))
        ).all()
    for resident_id in work:
        # Follow the steps that need no waiting at once; the instance is down meanwhile.
        for _ in range(len(STEPS)):
            async with base._storage() as session:
                row = await session.get(Resize, resident_id)
                resident = await session.get(GpuResidentInstance, resident_id)
            if row is None or row.result is not None or resident is None:
                break
            step = row.step
            try:
                await _one(row, resident, base._clock(now))
            except DispatcherUnavailable:
                raise
            except Superseded:
                break
            except Exception:
                LOG.warning("Could not checkpoint resident change (resident=%s)", resident_id, exc_info=True)
                break
            if row.step == step:
                break
    return len(work)
