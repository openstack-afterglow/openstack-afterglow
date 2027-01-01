"""Domain-scoped reservations for Nova instances with an approved GPU, or for high-performance ones without."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import secrets
import time
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from prometheus_client import Counter
from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select, true
from sqlalchemy.dialects.mysql import insert as mysql_insert

from app.config import get_settings
from app.database import get_session_factory, is_db_available, is_db_configured
from app.models.activity import ActivityLog
from app.models.db import GpuReservation, GpuReservationCapacityLock, GpuReservationDomainSettings, GpuResidentInstance
from app.models.gpu_reservations import (
    MAX_RESERVATION_HORIZON,
    RESERVATION_STEP,
    CreateGpuReservationRequest,
    UpdateGpuReservationRequest,
    on_step,
)
from app.services import (
    compute_pools,
    gpu_access,
    gpu_audio,
    gpu_booking_quota,
    gpu_github_keys,
    high_performance,
    identity_roles,
    nova,
    reservation_compute,
    space_policy,
    worker_phases,
)
from app.services import (
    gpu_booking_access_window as access_window,
)
from app.services.gpu_inventory import is_gpu_flavor
from app.services.work_dispatcher import DispatcherUnavailable, close_connection, open_connection, run_native

_logger = logging.getLogger(__name__)
_STORAGE_TIMEOUT_SECONDS = 15
_PASS_SECONDS = 30.0  # between full passes of the scheduler
_PASS_JITTER = 0.1  # share of it, so that passes do not stay in step with other periodic work
_STEP_SECONDS = 5.0  # between steps of volume and package work
_WATCH_SECONDS = 60.0
_STALL_WARNING_SECONDS = 300.0
# Far above every limit within a pass. The role then ends as in a normal handover and any controller takes it again.
_STALL_END_SECONDS = 1800.0
WORKER_STALLS = Counter(
    "afterglow_gpu_worker_stalls_total", "GPU worker steps that took too long, per minute of delay", ["stage"]
)
_PAGE_LIMIT = 128
_HELD = ("scheduled", "waiting_capacity", "checking", "preempting", "provisioning", "starting", "active", "unknown")
_EDITABLE = ("scheduled", "waiting_capacity")
_TERMINAL = ("completed", "cancelled", "failed")
# A booking cancelled after its start ends like one that its user finished; one cancelled before it never had any time.
_ENDED = access_window.ENDED
_CANCELLED_AT = "_cancelled_at"


def _clock(now: datetime | None = None) -> datetime:
    value = now or datetime.now(UTC)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("GPU reservation clock must be timezone-aware")
    return value.astimezone(UTC).replace(microsecond=0)


def _db_time(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)).isoformat()


def _factory():
    factory = get_session_factory()
    if factory is None or not is_db_available():
        raise HTTPException(503, "gpu_reservation_storage_unavailable")
    return factory


@asynccontextmanager
async def _storage():
    try:
        async with asyncio.timeout(_STORAGE_TIMEOUT_SECONDS), _factory()() as session:
            yield session
    except HTTPException:
        raise
    except TimeoutError as exc:
        raise HTTPException(503, "gpu_reservation_storage_unavailable") from exc
    except Exception as exc:
        raise HTTPException(503, "gpu_reservation_storage_unavailable") from exc


def _profile_fingerprint(profile: dict[str, Any]) -> str:
    # Removing the audio function does not change which GPUs were promised, so it does not change the digest.
    profile = gpu_audio.with_audio(profile)
    evidence = {
        key: profile.get(key)
        for key in ("name", "resource_class", "resource_requirements", "extra_specs", "alias_resource_classes")
    }
    body = json.dumps(evidence, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


def _finite_capacity(snapshot: dict[str, Any], resource_class: str) -> tuple[int, int]:
    domain_limit = snapshot.get("limits", {}).get(resource_class, 0)
    project_limit = snapshot.get("project_limits", {}).get(resource_class, domain_limit)
    if type(domain_limit) is not int:
        raise HTTPException(409, "gpu_reservation_domain_capacity_not_configured")
    if domain_limit == -1:
        used = snapshot.get("usage", {}).get(resource_class)
        free = snapshot.get("available", {}).get(resource_class)
        if type(used) is not int or type(free) is not int or free < 0:
            raise HTTPException(503, "gpu_reservation_capacity_unbounded")
        domain_limit = used + free
    elif domain_limit <= 0:
        raise HTTPException(409, "gpu_reservation_domain_capacity_not_configured")
    if domain_limit <= 0:
        raise HTTPException(409, "gpu_reservation_domain_capacity_not_configured")
    if project_limit == -1:
        project_limit = domain_limit
    if type(project_limit) is not int or project_limit <= 0:
        raise HTTPException(409, "gpu_reservation_project_capacity_not_configured")
    return domain_limit, min(domain_limit, project_limit)


async def _profile_for_flavor(
    conn, project_id: str, flavor_id: str | None, expected_domain: str, *, native_flavor=None, promised=False
):
    """What a booking or resident with this flavor holds.

    Without a GPU the profile is the size, the GPU count is zero and the two GPU limits at the end are zero. Whether the
    flavor is high-performance decides only when something new is booked: a later change of the administrator's limits
    must not take away what was ``promised``.
    """
    try:
        snapshot = await compute_pools.project_pool_snapshot(conn, project_id)
        if snapshot.get("domain_id") != expected_domain:
            raise HTTPException(403, "gpu_reservation_domain_mismatch")
        # Without a pool of its own a domain has no approved GPUs, but the quotas of its projects still hold.
        if snapshot.get("state") not in {"active", "unmanaged"}:
            raise HTTPException(409, "gpu_reservation_pool_inactive")
        if snapshot["state"] == "active" and snapshot.get("policy_ready") is not True:
            raise HTTPException(503, "gpu_reservation_policy_unavailable")
        flavor = native_flavor
        if flavor is None:
            flavors = await run_native(nova.list_flavors, conn)
            flavor = next((item for item in flavors if item.id == flavor_id), None)
            if flavor is None:
                raise HTTPException(422, "gpu_reservation_flavor_unavailable")
        demand = await reservation_compute.requirements(conn, flavor, snapshot)
        gpu_demand = {
            resource: amount
            for resource, amount in demand.items()
            if snapshot.get("_resource_kinds", {}).get(resource) == "gpu"
        }
        if not gpu_demand and not is_gpu_flavor(flavor):
            if not promised and not high_performance.qualifies(flavor, await high_performance.load_policy()):
                raise HTTPException(422, "gpu_reservation_requires_one_approved_gpu_profile")
            system = {"name": reservation_compute.label(demand)}
            return snapshot, flavor, system, reservation_compute.SYSTEM, 0, reservation_compute.FINGERPRINT, 0, 0
        if snapshot["state"] != "active":
            raise HTTPException(409, "gpu_reservation_pool_inactive")
        capabilities = {
            "policy_ready": snapshot["policy_ready"],
            "gpu_profiles": snapshot.get("gpu_profiles", []),
            "pci_aliases": snapshot.get("_pci_aliases", []),
            "resource_kinds": snapshot.get("_resource_kinds", {}),
        }
        projection = await compute_pools.approved_gpu_projection(flavor.extra_specs, capabilities)
        profile_names = {item["profile_name"] for item in projection["gpu_primary_aliases"]}
        if len(gpu_demand) != 1 or len(profile_names) != 1:
            raise HTTPException(422, "gpu_reservation_requires_one_approved_gpu_profile")
        resource_class, gpu_count = next(iter(gpu_demand.items()))
        profile_name = next(iter(profile_names))
        profiles = [
            item
            for item in snapshot["gpu_profiles"]
            if item.get("enabled") is True
            and item.get("resource_class") == resource_class
            and item.get("name") == profile_name
        ]
        if len(profiles) != 1 or projection["gpu_count"] != gpu_count:
            raise HTTPException(409, "gpu_reservation_profile_changed")
        domain_limit, project_limit = _finite_capacity(snapshot, resource_class)
        if gpu_count > min(domain_limit, project_limit):
            raise HTTPException(409, "gpu_reservation_capacity_exceeded")
        return (
            snapshot,
            flavor,
            profiles[0],
            resource_class,
            gpu_count,
            _profile_fingerprint(profiles[0]),
            domain_limit,
            project_limit,
        )
    except compute_pools.ComputePoolUnavailable as exc:
        raise HTTPException(503, "gpu_reservation_policy_unavailable") from exc


@dataclass(frozen=True)
class _Claim:
    """What a new, changed or extended booking takes, and the limits that all bookings share."""

    profile: str
    resource_class: str
    gpu_count: int
    fingerprint: str
    wanted: dict[str, int]
    limit: reservation_compute.Limits

    def recorded_in(self, request: dict[str, Any]) -> dict[str, Any]:
        return reservation_compute.with_size(request, self.wanted)


async def _claim(conn, operator, project_id: str, flavor_id: str, domain_id: str) -> _Claim:
    """Called with the identity lock held, which changes of the pool take as well."""
    before = await reservation_compute.running(operator, domain_id)
    snapshot, flavor, profile, resource_class, amount, fingerprint, *gpu_limits = await _profile_for_flavor(
        conn, project_id, flavor_id, domain_id
    )
    demand = await reservation_compute.requirements(conn, flavor, snapshot)
    wanted = {resource: demand[resource] for resource in reservation_compute.RESOURCES}
    limit = await reservation_compute.limits(conn, operator, project_id, snapshot, before)
    if amount:
        wanted[resource_class] = amount
        limit.domain[resource_class], limit.project[resource_class] = gpu_limits
    if not reservation_compute.fits_alone(limit, wanted):
        raise HTTPException(409, "gpu_reservation_capacity_exceeded")
    return _Claim(profile["name"], resource_class, amount, fingerprint, wanted, limit)


async def _require_room(
    session,
    operator,
    claim: _Claim,
    project_id: str,
    domain_id: str,
    start: datetime,
    end: datetime,
    *,
    exclude_id=None,
) -> None:
    """Called under the locks of ``_promise_locks``; a locking read sees what others committed while this waited."""
    held = (
        await session.scalars(
            select(GpuReservation)
            .where(
                GpuReservation.domain_id == domain_id,
                GpuReservation.mode == "on_demand",
                GpuReservation.status.in_(_HELD),
                GpuReservation.reservation_id != (exclude_id or ""),
                GpuReservation.starts_at < _db_time(end),
                GpuReservation.ends_at > _db_time(start),
            )
            .with_for_update()
        )
    ).all()
    taken = await reservation_compute.demands(operator, held, claim.limit)
    shortage = reservation_compute.first_shortage(
        held, taken, claim.limit, claim.wanted, project_id, _db_time(start), _db_time(end)
    )
    if shortage is not None:
        side = "domain" if shortage[1] == "domain_capacity" else "project"
        raise HTTPException(409, f"gpu_reservation_{side}_window_full")


def _promise_locks(*resource_classes: str) -> set[str]:
    """Every booking takes CPU and memory, so all bookings of a domain take that lock as well as the one of their GPU."""
    return {*resource_classes, reservation_compute.SYSTEM}


_EXTENSION = "extension"


def _stored_extension(row: GpuReservation) -> dict[str, Any] | None:
    """See ``gpu_reservation_extension``."""
    value = row.instance_request.get(_EXTENSION) if isinstance(row.instance_request, dict) else None
    return value if isinstance(value, dict) else None


def _extension_dto(row: GpuReservation) -> dict[str, Any] | None:
    """Whether an extension is in effect everywhere; until then new logins may work only until ``access_until``."""
    value = _stored_extension(row)
    if value is None:
        return None
    until = datetime.fromisoformat(value["access_until"])
    waiting = until < row.ends_at
    return {
        "state": "pending" if waiting else "applied",
        "access_until": _iso(min(until, row.ends_at)),
        "error_code": value.get("error_code") if waiting else None,
    }


def _access_dto(row: GpuReservation, now: datetime | None = None) -> dict[str, Any] | None:
    if not row.access_user or not row.floating_ip:
        return None
    port = row.instance_request.get("ssh_port", 22)  # Only a server outside of OpenStack uses another one.
    # A resident booking has an address from the start, but its account name is only certain once access was granted:
    # the wanted name may belong to somebody else on that server.
    window = access_window.login_window(row, now or datetime.now(UTC))
    user = None if window is not None and (window["phase"] == "closed" or not row.instance_id) else row.access_user
    return {
        "user": user,
        "host": row.floating_ip,
        "internal_ip": row.fixed_ip,
        "command": gpu_access.ssh_command(user, row.floating_ip, port) if user else None,
    }


_GPU_DEVICE_LIMIT = "_gpu_device_limit"
_RESOURCE_LIMIT = "_resource_limit"


async def _record_gpu_limit(reservation_id, resident_id, user, enabled, observation, now) -> None:
    from app.services.gpu_resident_capabilities import gpu_device_limit_enabled, resource_limits

    observation = dict(observation) if observation else observation
    resources = observation.pop("resources", None) if observation else None

    async with _storage() as session:
        resident = await session.get(GpuResidentInstance, resident_id)
        row = await session.get(GpuReservation, reservation_id, with_for_update=True)
        if (
            resident is None
            or gpu_device_limit_enabled(resident) != enabled
            or row is None
            or row.resident_id != resident_id
            or row.access_user != user
            or row.status != "active"
        ):
            return
        request = dict(row.instance_request)
        if observation is None:
            if _GPU_DEVICE_LIMIT not in request:
                return
            request.pop(_GPU_DEVICE_LIMIT)
            request.pop(_RESOURCE_LIMIT, None)
        else:
            request[_GPU_DEVICE_LIMIT] = {**observation, "observed_at": _iso(_db_time(now))}
        if resources and resources["setting"] == resource_limits(resident):
            request[_RESOURCE_LIMIT] = {
                **{key: value for key, value in resources.items() if key != "setting"},
                "observed_at": _iso(_db_time(now)),
            }
        row.instance_request = request
        await session.commit()


def _recent(row: GpuReservation, key: str, now: datetime) -> dict | None:
    result = row.instance_request.get(key)
    if isinstance(result, dict):
        from contextlib import suppress

        with suppress(KeyError, TypeError, ValueError):
            if _db_time(now) - _db_time(datetime.fromisoformat(result["observed_at"])) <= timedelta(minutes=5):
                return result
    return None


_UNKNOWN_LIMIT = {"state": "unknown", "reason": None, "ways": [], "observed_at": None}


def _gpu_device_limit_dto(row: GpuReservation, now: datetime) -> dict:
    return _recent(row, _GPU_DEVICE_LIMIT, now) or dict(_UNKNOWN_LIMIT)


def _resource_limit_dto(row: GpuReservation, now: datetime) -> dict:
    return _recent(row, _RESOURCE_LIMIT, now) or {
        **_UNKNOWN_LIMIT,
        "cpu_percent": None,
        "memory_mib": None,
        "tasks": None,
    }


def _session_end_status(row: GpuReservation) -> str | None:
    if row.mode != "resident" or row.status not in _ENDED or not row.instance_id:
        return None
    if row.resource_released_at is None:
        return "login_open" if access_window.journal(row).get("phase") == "post" else "checking"
    return "ended" if row.session_end_report and row.session_end_report.get("clean") else None


def _owned_by(row: GpuReservation | None, project_id: str, domain_id: str, user_id: str) -> bool:
    return (
        row is not None
        and (row.domain_id, row.user_id) == (domain_id, user_id)
        and (row.project_id == project_id or row.mode == "resident")
    )


def _owned_scope(project_id: str, domain_id: str, user_id: str):
    return and_(
        GpuReservation.domain_id == domain_id,
        GpuReservation.user_id == user_id,
        or_(GpuReservation.project_id == project_id, GpuReservation.mode == "resident"),
    )


def _log_booking_change(
    session, principal: dict, row: GpuReservation, action: str, details: dict[str, Any] | None = None
) -> None:
    session.add(
        ActivityLog(
            project_id=principal["project_id"],
            user_id=principal["user_id"],
            username=str(principal.get("username") or principal["user_id"])[:255],
            resource_type="gpu_reservation",
            resource_id=row.reservation_id,
            action=f"gpu.reservation_{action}",
            status="success",
            service="afterglow",
            source="afterglow",
            extra={"booking_project_id": row.project_id, **(details or {})},
        )
    )


def _public_status(status: str) -> str:
    """What others learn about a booking. The calendar draws "closed" and "cancelled": those had the time they show."""
    if status in _HELD:
        return "reserved"
    return "closed" if status == "completed" else status


def end_now(row: GpuReservation, status: str, now: datetime) -> None:
    """End a booking early. One that has started keeps the time it really had; what never started keeps its plan."""
    stamp = _db_time(now)
    row.status = status
    if status == "cancelled":
        row.instance_request = {**row.instance_request, _CANCELLED_AT: _iso(stamp)}
    if row.starts_at <= stamp:
        row.ends_at = min(row.ends_at, stamp)


async def cancel_times(session, rows) -> dict[str, datetime]:
    """When each cancelled booking was cancelled, by ID.

    Earlier releases left it only in the activity log. Without an entry there, the last change of the row is the best
    that is known; it is never before the cancellation.
    """
    cancelled = [row for row in rows if row.status == "cancelled"]
    times = {
        row.reservation_id: _db_time(datetime.fromisoformat(row.instance_request[_CANCELLED_AT]))
        for row in cancelled
        if row.instance_request.get(_CANCELLED_AT)
    }
    if unknown := [row for row in cancelled if row.reservation_id not in times]:
        logged = await session.execute(
            select(ActivityLog.resource_id, func.min(ActivityLog.created_at))
            .where(
                ActivityLog.resource_type == "gpu_reservation",
                ActivityLog.resource_id.in_([row.reservation_id for row in unknown]),
                ActivityLog.action == "gpu.reservation_cancel",
                ActivityLog.status == "success",
            )
            .group_by(ActivityLog.resource_id)
        )
        found = {
            reservation_id: _db_time(at.replace(tzinfo=UTC) if at.tzinfo is None else at)
            for reservation_id, at in logged
        }
        times.update({row.reservation_id: found.get(row.reservation_id, row.updated_at) for row in unknown})
    return times


def shown_end(row: GpuReservation, times: dict[str, datetime]) -> datetime | None:
    """The end to show, or None for a booking that was cancelled before it started: nobody is shown that one."""
    if row.status != "cancelled":
        return row.ends_at
    at = times[row.reservation_id]
    return None if at < row.starts_at else min(row.ends_at, at)


def _dto(
    row: GpuReservation,
    *,
    project_id: str,
    domain_id: str,
    user_id: str,
    now: datetime | None = None,
    ends_at: datetime | None = None,
) -> dict[str, Any]:
    own_project = (row.domain_id, row.project_id) == (domain_id, project_id)
    own_reservation = _owned_by(row, project_id, domain_id, user_id)
    ends_at = ends_at or row.ends_at
    stamp = _db_time(now or datetime.now(UTC))
    ended = ends_at <= stamp
    reachable = row.status != "failed" and (row.status != "cancelled" or access_window.open_post(row, stamp))
    return {
        "reservation_id": row.reservation_id,
        "mode": row.mode,
        "resident_id": row.resident_id,
        "gpu_indices": row.gpu_indices,
        "gpu_profile": row.gpu_profile,
        "gpu_count": row.gpu_count,
        "compute": reservation_compute.size(row.instance_request),
        "starts_at": _iso(row.starts_at),
        "ends_at": _iso(ends_at),
        "note": row.note,
        "booked_by": row.access_user if row.mode == "resident" else None,
        "status": row.status if own_project or own_reservation else _public_status(row.status),
        "revision": row.revision if own_reservation else None,
        # A server outside of OpenStack has no instance page; its own ID only marks that access was opened.
        "instance_id": row.instance_id if own_project and row.instance_id != row.resident_id else None,
        "instance_request": reservation_compute.without(
            gpu_github_keys.request_with(
                {key: value for key, value in row.instance_request.items() if not key.startswith("_")}, None
            )
        )
        if own_reservation and row.status in _EDITABLE
        else None,
        "last_error_code": row.last_error_code if own_reservation else None,
        "running_after_end": bool(
            own_project and row.mode == "on_demand" and ended and row.instance_id and row.resource_released_at is None
        ),
        "can_manage": own_reservation,
        "session_end_status": _session_end_status(row) if own_reservation else None,
        "login_window": access_window.login_window(row, now or datetime.now(UTC)) if own_reservation else None,
        "access": _access_dto(row, now) if own_reservation and reachable else None,
        "extension": _extension_dto(row) if own_reservation and row.status == "active" else None,
        "ssh_access": gpu_github_keys.access_dto(row) if own_reservation and row.mode == "resident" else None,
        "resource_limit": _resource_limit_dto(row, now or datetime.now(UTC))
        if own_reservation and row.mode == "resident" and row.status == "active" and not ended
        else None,
        "gpu_device_limit": _gpu_device_limit_dto(row, now or datetime.now(UTC))
        if own_reservation and row.mode == "resident" and row.status == "active" and not ended
        else None,
    }


_MODE_LOCK = "mode"


async def domain_mode(session, domain_id: str) -> str:
    row = await session.get(GpuReservationDomainSettings, domain_id)
    return row.mode if row is not None else "on_demand"


def require_step(start: datetime, end: datetime, row: GpuReservation | None = None) -> None:
    """Refuse times off the 5-minute grid. A time that ``row`` already has stays valid: older bookings."""
    start, end = _db_time(start), _db_time(end)
    old = (row.starts_at, row.ends_at) if row is not None else (None, None)
    if (start, end) == old:
        return
    moved = [value for value, before in zip((start, end), old, strict=True) if value != before]
    if end - start < RESERVATION_STEP or not all(on_step(value) for value in moved):
        raise HTTPException(422, "gpu_reservation_time_step_invalid")


def on_demand_lead_minutes() -> int:
    """The one setting for the shortest notice of a booking in the non-resident mode; clients read it from the API."""
    return get_settings().gpu_on_demand_lead_minutes


def on_demand_lead() -> timedelta:
    return timedelta(minutes=on_demand_lead_minutes())


def require_lead(start: datetime, now: datetime) -> None:
    if start < now + on_demand_lead():
        raise HTTPException(422, "gpu_reservation_start_too_soon")


async def _lock_profiles(session, domain_id: str, resource_classes: set[str]) -> None:
    for resource_class in sorted(resource_classes):
        statement = mysql_insert(GpuReservationCapacityLock).values(
            domain_id=domain_id,
            resource_class=resource_class,
            touched_at=datetime.now(UTC),
        )
        await session.execute(statement.on_duplicate_key_update(touched_at=statement.inserted.touched_at))
        await session.execute(
            select(GpuReservationCapacityLock)
            .where(
                GpuReservationCapacityLock.domain_id == domain_id,
                GpuReservationCapacityLock.resource_class == resource_class,
            )
            .with_for_update()
        )


async def _verify_project_writer(project_id: str, user_id: str) -> dict:
    from app.services import keystone
    from app.services.project_service import _provider_call, get_project_access

    ks = await _provider_call(keystone._get_admin_ks_client)
    user = await _provider_call(ks.users.get, user_id)
    enabled = user.get("enabled") if isinstance(user, dict) else getattr(user, "enabled", None)
    native_user_id = user.get("id") if isinstance(user, dict) else getattr(user, "id", None)
    if native_user_id != user_id or enabled is not True:
        raise HTTPException(403, "gpu_reservation_requester_disabled")
    access = await get_project_access(project_id, user_id, ks=ks)
    write_roles = {"project_owner", "project_admin", "owner", "admin", "member"}
    if not set(access.get("roles", [])) & write_roles:
        raise HTTPException(403, "gpu_reservation_project_write_required")
    return access


async def _verify_booking_owner(row: GpuReservation) -> None:
    """A resident booking lasts while its user can still book from some project of the booking's domain."""
    try:
        await _verify_project_writer(row.project_id, row.user_id)
        return
    except HTTPException as exc:
        if exc.status_code not in {403, 404}:
            raise
        refused = exc
    from app.services.project_service import assigned_project_ids

    for project_id in await assigned_project_ids(row.user_id):
        if project_id == row.project_id:
            continue
        try:
            await _verify_project_domain(project_id, row.domain_id)
            await _verify_project_writer(project_id, row.user_id)
            return
        except HTTPException as exc:
            if exc.status_code not in {403, 404}:
                raise
    raise refused


async def _pool_snapshot(conn, project_id: str, expected_domain_id: str):
    try:
        snapshot = await compute_pools.project_pool_snapshot(conn, project_id)
    except compute_pools.ComputePoolUnavailable as exc:
        raise HTTPException(503, "gpu_reservation_policy_unavailable") from exc
    if snapshot.get("domain_id") != expected_domain_id:
        raise HTTPException(403, "gpu_reservation_domain_mismatch")
    if snapshot.get("state") not in {"active", "paused", "unmanaged"}:
        raise HTTPException(503, "gpu_reservation_policy_unavailable")
    return snapshot


async def _verify_project_domain(project_id: str, expected_domain_id: str) -> None:
    try:
        async with compute_pools._operator() as operator:
            project = await asyncio.to_thread(compute_pools._Native(operator).exact, "projects", project_id)
    except compute_pools.ComputePoolUnavailable as exc:
        raise HTTPException(503, "gpu_reservation_policy_unavailable") from exc
    except Exception as exc:
        raise HTTPException(503, "gpu_reservation_policy_unavailable") from exc
    if project.get("id") != project_id or project.get("domain_id") != expected_domain_id:
        raise HTTPException(403, "gpu_reservation_domain_mismatch")


@identity_roles._complete_mutation
async def create_reservation(conn, token_info: dict, request: CreateGpuReservationRequest) -> dict[str, Any]:
    project_id = token_info.get("project_id")
    domain_id = token_info.get("domain_id")
    user_id = token_info.get("user_id")
    if not all(isinstance(value, str) and value for value in (project_id, domain_id, user_id)):
        raise HTTPException(403, "gpu_reservation_project_scope_required")
    now = _clock()
    start = request.starts_at.astimezone(UTC)
    end = request.ends_at.astimezone(UTC)
    if start < now - timedelta(minutes=1):
        raise HTTPException(422, "gpu_reservation_start_must_be_future")
    if start > now + MAX_RESERVATION_HORIZON:
        raise HTTPException(422, "gpu_reservation_start_too_far")
    require_step(start, end)
    await _verify_project_writer(project_id, user_id)
    try:
        async with compute_pools._operator() as operator, identity_roles._graph_lock(operator) as lease:
            claim = await _claim(conn, operator, project_id, request.instance.flavor_id, domain_id)
            access_user = gpu_access.linux_username(token_info.get("username"), user_id)
            public_key = (
                await gpu_access.resolve_public_key(conn, request.instance.key_name)
                if request.instance.key_name
                else None
            )
            existing_request = request.instance.model_dump(mode="json")
            reservation_id = str(request.reservation_id)
            async with _storage() as session:
                await _lock_profiles(session, domain_id, {*_promise_locks(claim.resource_class), _MODE_LOCK})
                existing = await session.get(GpuReservation, reservation_id)
                if existing is not None:
                    if (
                        existing.project_id == project_id
                        and existing.domain_id == domain_id
                        and existing.user_id == user_id
                        and existing.starts_at == _db_time(start)
                        and existing.ends_at == _db_time(end)
                        and reservation_compute.without(existing.instance_request) == existing_request
                    ):
                        return _dto(existing, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now)
                    raise HTTPException(409, "gpu_reservation_idempotency_conflict")
                if await domain_mode(session, domain_id) != "on_demand":
                    raise HTTPException(409, "gpu_reservation_mode_resident")
                await gpu_booking_quota.require_available(session, domain_id, user_id, _clock())
                require_lead(start, _clock())
                await _require_room(session, operator, claim, project_id, domain_id, start, end)
                row = GpuReservation(
                    reservation_id=reservation_id,
                    domain_id=domain_id,
                    project_id=project_id,
                    user_id=user_id,
                    gpu_profile=claim.profile,
                    resource_class=claim.resource_class,
                    profile_fingerprint=claim.fingerprint,
                    gpu_count=claim.gpu_count,
                    starts_at=_db_time(start),
                    ends_at=_db_time(end),
                    status="scheduled",
                    instance_id=None,
                    instance_request=claim.recorded_in(existing_request),
                    last_error_code=None,
                    resource_released_at=None,
                    mode="on_demand",
                    access_user=access_user,
                    ssh_public_key=public_key,
                    revision=secrets.token_hex(16),
                    created_at=_db_time(now),
                    updated_at=_db_time(now),
                )
                session.add(row)
                await session.flush()
                await lease.assert_owned()
                result = _dto(row, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now)
                _log_booking_change(session, token_info, row, "create")
                await session.commit()
                return result
    except compute_pools.ComputePoolUnavailable as exc:
        raise HTTPException(503, "gpu_reservation_policy_unavailable") from exc


async def list_reservations(
    conn,
    token_info: dict,
    *,
    starts_at: datetime,
    ends_at: datetime,
    cursor: str | None = None,
    include_session_end_reports: bool = False,
    resident_id: str | None = None,
) -> dict[str, Any]:
    project_id = token_info.get("project_id")
    domain_id = token_info.get("domain_id")
    user_id = token_info.get("user_id")
    if not all(isinstance(value, str) and value for value in (project_id, domain_id, user_id)):
        raise HTTPException(403, "gpu_reservation_project_scope_required")
    start, end = _clock(starts_at), _clock(ends_at)
    if end <= start or end - start > timedelta(days=31):
        raise HTTPException(422, "gpu_reservation_window_invalid")
    cursor_time = None
    cursor_id = None
    if cursor is not None:
        raw_time, separator, raw_id = cursor.partition("|")
        try:
            cursor_time = _clock(datetime.fromisoformat(raw_time.replace("Z", "+00:00")))
            cursor_id = str(UUID(raw_id))
        except (ValueError, TypeError):
            raise HTTPException(422, "gpu_reservation_cursor_invalid") from None
        if not separator or cursor_id != raw_id or cursor_time >= end:
            raise HTTPException(422, "gpu_reservation_cursor_invalid")
    await _verify_project_domain(project_id, domain_id)
    window = and_(GpuReservation.starts_at < _db_time(end), GpuReservation.ends_at > _db_time(start))
    if include_session_end_reports:
        from app.services.domain_scope import principal_is_domain_manager

        if not await principal_is_domain_manager(token_info):
            raise HTTPException(403, "domain_manager_required")
        if resident_id is not None:
            # An old unresolved cleanup must not disappear when its booking leaves the display window.
            window = or_(
                window,
                and_(
                    GpuReservation.status.in_(_ENDED),
                    GpuReservation.instance_id.is_not(None),
                    GpuReservation.resource_released_at.is_(None),
                ),
            )
    statement = select(GpuReservation).where(GpuReservation.domain_id == domain_id, window)
    if resident_id is not None:
        statement = statement.where(GpuReservation.resident_id == resident_id)
    if cursor_time is not None:
        statement = statement.where(
            or_(
                GpuReservation.starts_at > _db_time(cursor_time),
                and_(
                    GpuReservation.starts_at == _db_time(cursor_time),
                    GpuReservation.reservation_id > cursor_id,
                ),
            )
        )
    async with _storage() as session:
        rows = (
            (
                await session.execute(
                    statement.order_by(GpuReservation.starts_at, GpuReservation.reservation_id).limit(_PAGE_LIMIT + 1)
                )
            )
            .scalars()
            .all()
        )
        times = await cancel_times(session, rows)
    has_more = len(rows) > _PAGE_LIMIT
    rows = rows[:_PAGE_LIMIT]
    next_cursor = f"{_iso(rows[-1].starts_at)}|{rows[-1].reservation_id}" if has_more and rows else None
    now = _clock()
    items, listed = [], []
    for row in rows:
        ends = shown_end(row, times)
        # An earlier release did not shorten a cancelled booking, so it may really have ended before this window.
        if ends is None or ends <= _db_time(start) < row.ends_at:
            continue
        items.append(_dto(row, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now, ends_at=ends))
        listed.append(row)
    if include_session_end_reports:
        for item, row in zip(items, listed, strict=True):
            item["session_end_status"] = _session_end_status(row)
            item["session_end_report"] = row.session_end_report
    return {"items": items, "next_cursor": next_cursor}


async def capacity_snapshot(conn, token_info: dict) -> dict[str, Any]:
    project_id, domain_id = token_info.get("project_id"), token_info.get("domain_id")
    if not isinstance(project_id, str) or not isinstance(domain_id, str):
        raise HTTPException(403, "gpu_reservation_project_scope_required")
    snapshot = await _pool_snapshot(conn, project_id, domain_id)
    profiles = []
    seen = set()
    for profile in snapshot.get("gpu_profiles", []):
        resource_class = profile.get("resource_class")
        profile_name = profile.get("name")
        profile_key = (profile_name, resource_class)
        if (
            profile.get("enabled") is not True
            or not isinstance(resource_class, str)
            or not isinstance(profile_name, str)
            or profile_key in seen
        ):
            continue
        seen.add(profile_key)
        project_limit = snapshot.get("project_limits", {}).get(
            resource_class, snapshot.get("limits", {}).get(resource_class, 0)
        )
        domain_limit = snapshot.get("limits", {}).get(resource_class, 0)
        profiles.append(
            {
                "name": profile_name,
                "resource_class": resource_class,
                "domain_limit": domain_limit,
                "project_limit": project_limit,
                "domain_in_use": snapshot.get("usage", {}).get(resource_class),
                "domain_available": snapshot.get("available", {}).get(resource_class),
                "project_in_use": snapshot.get("project_usage", {}).get(resource_class),
                "project_available": snapshot.get("project_available", {}).get(resource_class),
                "policy_ready": snapshot.get("policy_ready") is True,
            }
        )
    return {
        "domain_id": domain_id,
        "control_scope": "afterglow",
        "state": snapshot.get("state"),
        "policy_ready": snapshot.get("policy_ready") is True,
        "profiles": profiles,
        # Shared by every booking; -1 is no limit, and null is not known.
        "compute": {
            name: {
                "domain_limit": snapshot.get("limits", {}).get(resource, -1),
                "domain_in_use": snapshot.get("usage", {}).get(resource),
                "domain_available": snapshot.get("available", {}).get(resource),
                "project_available": snapshot.get("project_available", {}).get(resource),
            }
            for name, resource in (("vcpus", "CPU"), ("ram_mb", "MEMORY_MB"))
        }
        if snapshot.get("state") == "active"
        else None,
    }


async def high_performance_rule(principal: dict, vcpus: int | None, ram_mb: int | None) -> dict[str, Any]:
    """What counts as high-performance, how this domain books it and, if a size is given, whether it is one."""
    from app.services.domain_scope import principal_is_domain_manager

    domain_id = principal.get("domain_id")
    if not isinstance(domain_id, str) or not domain_id:
        raise HTTPException(403, "gpu_reservation_project_scope_required")
    policy = await high_performance.load_policy()
    async with _storage() as session:
        mode = await domain_mode(session, domain_id)
    result = {**policy.public(), "mode": mode, "can_manage": await principal_is_domain_manager(principal)}
    if vcpus is not None and ram_mb is not None:
        result["qualifies"] = high_performance.qualifies({"vcpus": vcpus, "ram": ram_mb}, policy)
    return result


@identity_roles._complete_mutation
async def update_reservation(
    conn,
    token_info: dict,
    reservation_id: str,
    request: UpdateGpuReservationRequest,
) -> dict[str, Any]:
    project_id, domain_id, user_id = (
        token_info.get("project_id"),
        token_info.get("domain_id"),
        token_info.get("user_id"),
    )
    if not all(isinstance(value, str) and value for value in (project_id, domain_id, user_id)):
        raise HTTPException(403, "gpu_reservation_project_scope_required")
    now = _clock()
    start, end = request.starts_at.astimezone(UTC), request.ends_at.astimezone(UTC)
    if start < now - timedelta(minutes=1) or start > now + MAX_RESERVATION_HORIZON:
        raise HTTPException(422, "gpu_reservation_window_invalid")
    await _verify_project_writer(project_id, user_id)
    try:
        async with compute_pools._operator() as operator, identity_roles._graph_lock(operator) as lease:
            claim = await _claim(conn, operator, project_id, request.instance.flavor_id, domain_id)
            access_user = gpu_access.linux_username(token_info.get("username"), user_id)
            public_key = (
                await gpu_access.resolve_public_key(conn, request.instance.key_name)
                if request.instance.key_name
                else None
            )
            async with _storage() as session:
                # The locks come before the row, in the order in which every other booking takes them.
                await _lock_profiles(session, domain_id, _promise_locks(claim.resource_class))
                row = (
                    await session.execute(
                        select(GpuReservation)
                        .where(
                            GpuReservation.reservation_id == reservation_id,
                            GpuReservation.mode == "on_demand",
                            GpuReservation.domain_id == domain_id,
                            GpuReservation.project_id == project_id,
                        )
                        .with_for_update()
                    )
                ).scalar_one_or_none()
                if row is None:
                    raise HTTPException(404, "gpu_reservation_not_found")
                if row.user_id != user_id:
                    raise HTTPException(404, "gpu_reservation_not_found")
                if row.revision != request.revision:
                    raise HTTPException(409, "gpu_reservation_changed")
                if row.status not in _EDITABLE or row.instance_id is not None:
                    raise HTTPException(409, "gpu_reservation_not_editable")
                require_step(start, end, row)
                if row.starts_at != _db_time(start):
                    require_lead(start, _clock())
                await _require_room(
                    session, operator, claim, project_id, domain_id, start, end, exclude_id=reservation_id
                )
                row.starts_at = _db_time(start)
                row.ends_at = _db_time(end)
                row.gpu_profile = claim.profile
                row.resource_class = claim.resource_class
                row.profile_fingerprint = claim.fingerprint
                row.gpu_count = claim.gpu_count
                row.instance_request = claim.recorded_in(request.instance.model_dump(mode="json"))
                row.access_user = access_user
                row.ssh_public_key = public_key
                row.revision = secrets.token_hex(16)
                row.updated_at = _db_time(now)
                await lease.assert_owned()
                result = _dto(row, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now)
                _log_booking_change(session, token_info, row, "edit")
                await session.commit()
                return result
    except compute_pools.ComputePoolUnavailable as exc:
        raise HTTPException(503, "gpu_reservation_policy_unavailable") from exc


def can_end(row: GpuReservation) -> bool:
    """Whether a booking that has started can end now. One that still waits for its login or instance can as well."""
    if row.status in _EDITABLE:
        return row.mode == "resident" or row.instance_id is None
    return row.status in {"active", "starting"} and row.instance_id is not None


def _release_unopened(row: GpuReservation, now: datetime) -> None:
    if row.instance_id is None:
        # Access was never issued, so the worker has nothing to revoke.
        row.resource_released_at = _db_time(now)


async def cancel_reservation(conn, token_info: dict, reservation_id: str) -> dict[str, Any]:
    project_id, domain_id, user_id = (
        token_info.get("project_id"),
        token_info.get("domain_id"),
        token_info.get("user_id"),
    )
    if not all(isinstance(value, str) and value for value in (project_id, domain_id, user_id)):
        raise HTTPException(403, "gpu_reservation_project_scope_required")
    await _verify_project_writer(project_id, user_id)
    async with _storage() as session:
        row = (
            await session.execute(
                select(GpuReservation)
                .where(
                    GpuReservation.reservation_id == reservation_id,
                    _owned_scope(project_id, domain_id, user_id),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if not _owned_by(row, project_id, domain_id, user_id):
            raise HTTPException(404, "gpu_reservation_not_found")
        now = _clock()  # Read after the wait for the row: whether the booking has started is decided once, here.
        if row.status in _TERMINAL:
            return _dto(row, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now)
        started = row.starts_at <= _db_time(now)
        pre_grant = not started and access_window.held_pre(row)
        if started:
            if not can_end(row):
                raise HTTPException(409, "gpu_reservation_not_active")
            _release_unopened(row, now)
            row.last_error_code = None
        elif row.status not in _EDITABLE or (row.instance_id is not None and not pre_grant):
            raise HTTPException(409, "gpu_reservation_already_started")
        end_now(row, "cancelled", now)
        row.revision = secrets.token_hex(16)
        row.updated_at = _db_time(now)
        result = _dto(row, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now)
        _log_booking_change(session, token_info, row, "cancel")
        await session.commit()
    if pre_grant:
        from app.services.gpu_resident import _revoke

        await _revoke(row, now)
    return result


async def finish_reservation(conn, token_info: dict, reservation_id: str) -> dict[str, Any]:
    project_id, domain_id, user_id = (
        token_info.get("project_id"),
        token_info.get("domain_id"),
        token_info.get("user_id"),
    )
    if not all(isinstance(value, str) and value for value in (project_id, domain_id, user_id)):
        raise HTTPException(403, "gpu_reservation_project_scope_required")
    await _verify_project_writer(project_id, user_id)
    async with _storage() as session:
        row = (
            await session.execute(
                select(GpuReservation)
                .where(
                    GpuReservation.reservation_id == reservation_id,
                    _owned_scope(project_id, domain_id, user_id),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if not _owned_by(row, project_id, domain_id, user_id):
            raise HTTPException(404, "gpu_reservation_not_found")
        now = _clock()
        if row.status == "completed":
            return _dto(row, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now)
        if not can_end(row):
            raise HTTPException(409, "gpu_reservation_not_active")
        if now < row.starts_at.replace(tzinfo=UTC):
            raise HTTPException(409, "gpu_reservation_not_started")
        end_now(row, "completed", now)
        _release_unopened(row, now)
        row.last_error_code = None
        row.revision = secrets.token_hex(16)
        row.updated_at = _db_time(now)
        result = _dto(row, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now)
        _log_booking_change(session, token_info, row, "finish")
        await session.commit()
        return result


def _native_field(resource, key, default=None):
    if isinstance(resource, dict):
        return resource.get(key, default)
    return getattr(resource, key, default)


@asynccontextmanager
async def _reservation_connection(project_id: str):
    from app.services import keystone

    conn = await open_connection(keystone.get_admin_connection_for_project, project_id)
    conn._afterglow_project_id = project_id
    conn._afterglow_authenticated_project_id = project_id
    try:
        yield conn
    finally:
        # Unfenced: a fenced close fails once the lease is revoked, and that error would replace the
        # CancelledError that stops this role, leaving the loop running on a revoked lease forever.
        await close_connection(conn)


async def _read_reservation(reservation_id: str) -> GpuReservation | None:
    async with _storage() as session:
        return await session.get(GpuReservation, reservation_id)


async def _transition(
    reservation_id: str,
    expected: set[str],
    status: str,
    *,
    now: datetime,
    error_code: str | None = None,
    instance_id: str | None = None,
    released: bool = False,
    ends_at: datetime | None = None,
    floating_ip: str | None = None,
    fixed_ip: str | None = None,
    session_end_report: dict | None = None,
    guest_opened_at: datetime | None = None,
) -> GpuReservation | None:
    async with _storage() as session:
        row = (
            await session.execute(
                select(GpuReservation).where(GpuReservation.reservation_id == reservation_id).with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.status not in expected:
            return row
        row.status = status
        row.last_error_code = error_code
        if guest_opened_at is not None:
            row.instance_request = access_window.with_state(
                row, phase="compute", compute_opened_at=_iso(guest_opened_at)
            )
        if instance_id is not None:
            row.instance_id = instance_id
        if floating_ip is not None:
            row.floating_ip = floating_ip
            row.fixed_ip = fixed_ip
        if session_end_report is not None and row.resource_released_at is None:
            row.session_end_report = {**session_end_report, "observed_at": _iso(_db_time(now))}
        if released:
            row.resource_released_at = _db_time(now)
        if ends_at is not None:
            row.ends_at = _db_time(ends_at)
        row.revision = secrets.token_hex(16)
        row.updated_at = _db_time(now)
        await session.commit()
        return row


async def _claim_end(row: GpuReservation, now: datetime, error_code: str | None = None) -> GpuReservation | None:
    """Make a passed end final before anything is withdrawn; None when the booking was extended just before it.

    An extension holds the same row, so exactly one of the two happens.
    """
    async with _storage() as session:
        stored = await session.get(GpuReservation, row.reservation_id, with_for_update=True)
        if stored is None or stored.ends_at > _db_time(now):
            return None
        if stored.status == "active":
            stored.status = "completed"
            stored.last_error_code = error_code
            stored.revision = secrets.token_hex(16)
            stored.updated_at = _db_time(now)
            await session.commit()
        return stored


async def _reservation_actor(row: GpuReservation) -> dict[str, Any]:
    access = await _verify_project_writer(row.project_id, row.user_id)
    return {
        "user_id": row.user_id,
        "project_id": row.project_id,
        "domain_id": row.domain_id,
        "roles": access["roles"],
        "is_system_admin": False,
    }


def _capacity_blockers(eligibility) -> bool:
    codes = {item.code for item in eligibility.blockers}
    if not codes:
        return False
    return all(
        code.endswith("_insufficient") or code in {"domain_pool_exhausted", "project_pool_ceiling_exhausted"}
        for code in codes
    )


async def _mark_waiting(row: GpuReservation, now: datetime, code: str) -> None:
    await _transition(
        row.reservation_id,
        {row.status},
        "waiting_capacity",
        now=now,
        error_code=code,
    )


async def _create_reserved_instance(row: GpuReservation, conn, actor: dict[str, Any], now: datetime) -> None:
    from app.api.compute.instances import create_instance_for_gpu_reservation
    from app.models.compute import CreateInstanceRequest
    from app.models.instance_usage import UsageScheduleRequest
    from app.services import reservation_guest_tools

    schedule = UsageScheduleRequest.model_construct(
        expires_at=row.ends_at.replace(tzinfo=UTC),
        expiry_action="warn",
        delete_volumes=False,
        reason="Reservation ended; instance remains running until reclaimed or manually stopped.",
    )
    try:
        # Re-validate the stored manifest; only the worker-owned warning schedule and account bootstrap are added.
        request = CreateInstanceRequest.model_validate(reservation_compute.without(row.instance_request)).model_copy(
            update={
                "usage_schedule": schedule,
                "userdata": reservation_guest_tools.on_demand_userdata(
                    gpu_access.on_demand_userdata(
                        row.access_user,
                        public_key=row.ssh_public_key,
                        github_username=row.instance_request.get("github_username"),
                    )
                    if row.access_user and (row.ssh_public_key or row.instance_request.get("github_username"))
                    else None
                ),
            }
        )
    except (ValidationError, HTTPException):
        await _transition(
            row.reservation_id,
            {"provisioning"},
            "failed",
            now=now,
            error_code="gpu_reservation_manifest_invalid",
        )
        return
    try:
        response = await create_instance_for_gpu_reservation(
            request,
            conn,
            actor,
            row.reservation_id,
        )
    except Exception:
        await _transition(
            row.reservation_id,
            {"provisioning"},
            "unknown",
            now=now,
            error_code="gpu_reservation_creation_outcome_unknown",
        )
        raise
    server_id = _native_field(response, "id")
    if not isinstance(server_id, str) or not server_id:
        await _transition(
            row.reservation_id,
            {"provisioning"},
            "unknown",
            now=now,
            error_code="gpu_reservation_creation_outcome_unknown",
        )
        return
    await _transition(
        row.reservation_id,
        {"provisioning"},
        "starting",
        now=now,
        instance_id=server_id,
    )


# These limits are of one project, so an instance of another one is not in the way.
_PROJECT_BLOCKERS = frozenset(
    {"instances_insufficient", "cores_insufficient", "ram_insufficient", "project_pool_ceiling_exhausted"}
)


async def _preempt_previous_reservation(row: GpuReservation, now: datetime, blockers=()) -> bool | None:
    """Take back one instance whose booking has ended.

    One with other GPUs, or with none, is taken only when CPU or memory is short.
    """
    computing = {"cores", "ram_mb", *reservation_compute.RESOURCES}
    any_class = row.gpu_count == 0 or any(item.resource in computing for item in blockers)
    own_project = bool(blockers) and all(item.code in _PROJECT_BLOCKERS for item in blockers)
    from app.services.instance_usage_scheduler import reclaim_gpu_reservation_instance

    async with _storage() as session:
        candidates = (
            (
                await session.execute(
                    select(GpuReservation)
                    .where(
                        GpuReservation.domain_id == row.domain_id,
                        GpuReservation.mode == "on_demand",
                        true() if any_class else GpuReservation.resource_class == row.resource_class,
                        GpuReservation.project_id == row.project_id if own_project else true(),
                        GpuReservation.reservation_id != row.reservation_id,
                        GpuReservation.instance_id.is_not(None),
                        GpuReservation.resource_released_at.is_(None),
                        GpuReservation.status.in_(("active", "starting", *_TERMINAL, "unknown")),
                        GpuReservation.ends_at <= _db_time(now),
                    )
                    .order_by(
                        GpuReservation.resource_class != row.resource_class,
                        GpuReservation.ends_at,
                        GpuReservation.reservation_id,
                    )
                    .limit(16)
                )
            )
            .scalars()
            .all()
        )
    if not candidates:
        return None
    for candidate in candidates:
        previous = await _claim_end(candidate, now, "gpu_reservation_ended_instance_left_running")
        if previous is None:
            continue
        try:
            async with _reservation_connection(previous.project_id) as conn:
                state = await reclaim_gpu_reservation_instance(
                    conn,
                    previous.reservation_id,
                    previous.project_id,
                    previous.instance_id,
                    now=now,
                )
            if state == "SHELVED_OFFLOADED":
                await _transition(
                    previous.reservation_id,
                    {previous.status},
                    previous.status,
                    now=now,
                    released=True,
                )
                return True
            return False
        except Exception:
            _logger.warning(
                "GPU reservation reclamation remains unresolved (reservation=%s)",
                previous.reservation_id,
                exc_info=True,
            )
            return False
    return False


async def _find_reserved_servers(conn, reservation_id: str) -> list[Any]:
    servers = await run_native(lambda: list(conn.compute.servers(details=True)))
    matches = []
    for server in servers:
        metadata = _native_field(server, "metadata", {})
        if (
            _native_field(server, "project_id") == conn._afterglow_project_id
            and isinstance(metadata, dict)
            and metadata.get("afterglow_gpu_reservation_id") == reservation_id
        ):
            matches.append(server)
    return matches


async def _reconcile_instance(row: GpuReservation, now: datetime) -> None:
    if row.status == "provisioning" and row.updated_at > _db_time(now - timedelta(minutes=2)):
        return
    try:
        async with _reservation_connection(row.project_id) as conn:
            if row.instance_id:
                server = await run_native(nova.get_server, conn, row.instance_id)
                metadata = _native_field(server, "metadata", {})
                if (
                    _native_field(server, "project_id") != row.project_id
                    or not isinstance(metadata, dict)
                    or metadata.get("afterglow_gpu_reservation_id") != row.reservation_id
                ):
                    await _transition(
                        row.reservation_id,
                        {row.status},
                        "unknown",
                        now=now,
                        error_code="gpu_reservation_instance_identity_unverified",
                    )
                    return
                native_status = str(_native_field(server, "status", "")).upper()
                if native_status == "ERROR":
                    await _transition(
                        row.reservation_id,
                        {row.status},
                        "failed",
                        now=now,
                        error_code="gpu_reservation_instance_build_failed",
                    )
                elif native_status == "SHELVED_OFFLOADED":
                    await _transition(
                        row.reservation_id,
                        {row.status},
                        "completed" if row.ends_at <= _db_time(now) else "active",
                        now=now,
                        released=True,
                    )
                elif row.ends_at <= _db_time(now):
                    await _transition(
                        row.reservation_id,
                        {row.status},
                        "completed",
                        now=now,
                        error_code="gpu_reservation_ended_instance_left_running",
                    )
                else:
                    stable = {"ACTIVE", "SHUTOFF", "SHELVED"}
                    floating_ip = row.floating_ip
                    fixed_ip = row.fixed_ip
                    if native_status == "ACTIVE" and not floating_ip:
                        try:
                            floating_ip = await gpu_access.ensure_floating_ip(conn, row.instance_id)
                        except Exception:
                            _logger.warning(
                                "GPU reservation floating IP unavailable (reservation=%s)",
                                row.reservation_id,
                                exc_info=True,
                            )
                            await _transition(
                                row.reservation_id,
                                {row.status},
                                "starting",
                                now=now,
                                error_code="gpu_reservation_floating_ip_unavailable",
                            )
                            return
                    if native_status == "ACTIVE" and fixed_ip is None:
                        fixed_ip = await gpu_access.fixed_ipv4(conn, row.instance_id)
                    await _transition(
                        row.reservation_id,
                        {row.status},
                        "active" if native_status in stable else "starting",
                        now=now,
                        floating_ip=floating_ip,
                        fixed_ip=fixed_ip,
                    )
                return
            matches = await _find_reserved_servers(conn, row.reservation_id)
            if len(matches) == 1:
                server = matches[0]
                server_id = _native_field(server, "id")
                state = str(_native_field(server, "status", "")).upper()
                # Adopted servers re-enter the identity-verified path so the floating IP is attached before "active".
                status = "completed" if row.ends_at <= _db_time(now) else "starting"
                if state == "ERROR":
                    status = "failed"
                await _transition(
                    row.reservation_id,
                    {row.status},
                    status,
                    now=now,
                    instance_id=server_id,
                    error_code="gpu_reservation_instance_build_failed" if state == "ERROR" else None,
                    released=state == "SHELVED_OFFLOADED",
                )
            elif len(matches) > 1:
                await _transition(
                    row.reservation_id,
                    {row.status},
                    "unknown",
                    now=now,
                    error_code="gpu_reservation_duplicate_instances",
                )
    except Exception:
        _logger.warning(
            "GPU reservation instance reconciliation failed (reservation=%s)",
            row.reservation_id,
            exc_info=True,
        )


async def _launch_or_wait(row: GpuReservation, now: datetime) -> None:
    if row.ends_at <= _db_time(now):
        await _transition(
            row.reservation_id,
            {row.status},
            "failed",
            now=now,
            error_code="gpu_reservation_window_elapsed",
        )
        return
    try:
        async with _reservation_connection(row.project_id) as conn:
            actor = await _reservation_actor(row)
            _, flavor, profile, resource_class, amount, fingerprint, _, _ = await _profile_for_flavor(
                conn,
                row.project_id,
                row.instance_request["flavor_id"],
                row.domain_id,
                promised=True,
            )
            if (
                resource_class != row.resource_class
                or profile["name"] != row.gpu_profile
                or fingerprint != row.profile_fingerprint
                or amount != row.gpu_count
            ):
                await _transition(
                    row.reservation_id,
                    {row.status},
                    "failed",
                    now=now,
                    error_code="gpu_reservation_profile_changed",
                )
                return
            from app.services.flavor_eligibility import (
                FlavorEligibilityDenied,
                FlavorEligibilityUnavailable,
                require_flavor_eligible,
            )
            from app.services.instance_orchestration import resolve_availability_zones

            availability_zone, _ = await resolve_availability_zones(
                conn,
                row.instance_request.get("availability_zone"),
            )
            try:
                await require_flavor_eligible(
                    conn,
                    row.project_id,
                    flavor,
                    check_capacity=True,
                    availability_zone=availability_zone,
                    exclude_gpu_reservation_id=row.reservation_id,
                )
            except FlavorEligibilityDenied as exc:
                if not _capacity_blockers(exc.eligibility):
                    await _transition(
                        row.reservation_id,
                        {row.status},
                        "failed",
                        now=now,
                        error_code="gpu_reservation_flavor_ineligible",
                    )
                    return
                if now < row.starts_at.replace(tzinfo=UTC):
                    await _mark_waiting(row, now, "gpu_reservation_waiting_for_capacity")
                    return
                await _transition(
                    row.reservation_id,
                    {row.status},
                    "preempting",
                    now=now,
                    error_code="gpu_reservation_preemption_pending",
                )
                outcome = await _preempt_previous_reservation(row, now, exc.eligibility.blockers)
                if outcome is not False:
                    refreshed = await _read_reservation(row.reservation_id)
                    if refreshed is not None:
                        await _mark_waiting(
                            refreshed,
                            now,
                            "gpu_reservation_reclaimed_rechecking_capacity"
                            if outcome
                            else "gpu_reservation_capacity_in_use",
                        )
                return
            except FlavorEligibilityUnavailable:
                await _mark_waiting(row, now, "gpu_reservation_authority_unavailable")
                return
            await _transition(
                row.reservation_id,
                {row.status},
                "provisioning",
                now=now,
                error_code=None,
            )
            refreshed = await _read_reservation(row.reservation_id)
            if refreshed is None or refreshed.status != "provisioning":
                return
            await _create_reserved_instance(refreshed, conn, actor, now)
    except HTTPException as exc:
        state = "failed" if exc.status_code in {403, 404, 409, 422} else "waiting_capacity"
        await _transition(
            row.reservation_id,
            {row.status, "preempting"},
            state,
            now=now,
            error_code="gpu_reservation_authority_revoked"
            if exc.status_code in {403, 404}
            else "gpu_reservation_policy_unavailable",
        )
    except Exception:
        _logger.warning("GPU reservation launch preflight failed (reservation=%s)", row.reservation_id, exc_info=True)
        await _transition(
            row.reservation_id,
            {row.status, "preempting"},
            "waiting_capacity",
            now=now,
            error_code="gpu_reservation_authority_unavailable",
        )


async def _advance_reservation(row: GpuReservation, now: datetime) -> None:
    if row.status in {*_EDITABLE, "checking", "preempting"} and row.ends_at <= _db_time(now):
        await _transition(
            row.reservation_id,
            {row.status},
            "failed",
            now=now,
            error_code="gpu_reservation_window_elapsed",
        )
        return
    if row.status == "active" and row.ends_at <= _db_time(now):
        await _claim_end(row, now, "gpu_reservation_ended_instance_left_running")
        return
    if row.status in {
        "provisioning",
        "starting",
        "unknown",
        "preempting",
    } and not await space_policy.allows_deferred_work(row.domain_id):
        return
    if row.status in {"provisioning", "starting", "unknown"}:
        await _reconcile_instance(row, now)
        return
    if row.status == "checking":
        if row.updated_at <= _db_time(now - timedelta(minutes=2)):
            await _transition(
                row.reservation_id,
                {"checking"},
                "scheduled" if row.starts_at > _db_time(now) else "waiting_capacity",
                now=now,
                error_code="gpu_reservation_recovered_after_worker_restart",
            )
        return
    if row.status == "preempting":
        outcome = await _preempt_previous_reservation(row, now)
        if outcome is not False:
            await _mark_waiting(
                row,
                now,
                "gpu_reservation_reclaimed_rechecking_capacity" if outcome else "gpu_reservation_capacity_in_use",
            )
        return
    if row.status not in {"scheduled", "waiting_capacity"}:
        return
    if row.ends_at <= _db_time(now):
        await _transition(
            row.reservation_id,
            {row.status},
            "failed",
            now=now,
            error_code="gpu_reservation_window_elapsed",
        )
        return
    if row.starts_at > _db_time(now + timedelta(minutes=10)):
        return
    # A booking left in a system space stays as data but never starts a server. An unreadable
    # space is left untouched and retried on the next pass.
    if not await space_policy.allows_deferred_work(row.domain_id):
        return
    claimed = await _transition(
        row.reservation_id,
        {row.status},
        "checking",
        now=now,
        error_code=None,
    )
    if claimed is not None and claimed.status == "checking":
        await _launch_or_wait(claimed, now)


async def scheduler_tick(*, now: datetime | None = None) -> int:
    """Advance due reservations once; provisioning ambiguity is reconciled, never replayed."""
    clock = _clock(now)
    processed = 0
    cursor = ""
    statuses = (*_EDITABLE, "checking", "preempting", "provisioning", "starting", "active", "unknown")
    while True:
        async with _storage() as session:
            rows = (
                (
                    await session.execute(
                        select(GpuReservation)
                        .where(
                            GpuReservation.status.in_(statuses),
                            GpuReservation.mode == "on_demand",
                            GpuReservation.reservation_id > cursor,
                            or_(
                                and_(
                                    GpuReservation.status.in_((*_EDITABLE, "checking", "preempting")),
                                    GpuReservation.starts_at <= _db_time(clock + timedelta(minutes=10)),
                                ),
                                and_(
                                    GpuReservation.status == "starting",
                                    GpuReservation.starts_at <= _db_time(clock + timedelta(minutes=10)),
                                ),
                                and_(
                                    GpuReservation.status.in_(("provisioning", "unknown")),
                                    GpuReservation.updated_at <= _db_time(clock - timedelta(minutes=2)),
                                ),
                                and_(GpuReservation.status == "active", GpuReservation.ends_at <= _db_time(clock)),
                            ),
                        )
                        .order_by(GpuReservation.reservation_id)
                        .limit(_PAGE_LIMIT)
                    )
                )
                .scalars()
                .all()
            )
        if not rows:
            break
        for row in rows:
            cursor = row.reservation_id
            try:
                await _advance_reservation(row, clock)
            except DispatcherUnavailable:
                raise
            except Exception:
                _logger.warning("GPU reservation worker failed (reservation=%s)", row.reservation_id, exc_info=True)
            processed += 1
        if len(rows) < _PAGE_LIMIT:
            break
    return processed


class WorkerStalled(RuntimeError):
    """One step of the worker does not end."""


class _Watch:
    """The renewed role lease proves that the process is alive; this notices that the worker loop makes no progress."""

    def __init__(self):
        self.stage: str | None = None
        self.since = 0.0

    @contextmanager
    def step(self, stage: str):
        self.stage, self.since = stage, time.monotonic()
        try:
            with worker_phases.phase(stage):
                yield
        finally:
            self.stage = None

    async def run(self) -> None:
        while True:
            await asyncio.sleep(_WATCH_SECONDS)
            waited = time.monotonic() - self.since
            if self.stage is None or waited < _STALL_WARNING_SECONDS:
                continue
            WORKER_STALLS.labels(stage=self.stage).inc()
            _logger.error("GPU worker makes no progress (stage=%s, seconds=%.0f)", self.stage, waited)
            if waited >= _STALL_END_SECONDS:
                raise WorkerStalled(self.stage)


async def _between_passes(watch: _Watch | None = None) -> None:
    """Wait for the next full pass. Volume and package work has many short steps and goes on meanwhile.

    It stays in this one task: a full pass and these steps never run at the same time.
    """
    from app.services import gpu_resident

    watch = watch or _Watch()
    clock = asyncio.get_running_loop().time
    deadline = clock() + _PASS_SECONDS * random.uniform(1 - _PASS_JITTER, 1 + _PASS_JITTER)
    while (left := deadline - clock()) > 0:
        await asyncio.sleep(min(_STEP_SECONDS, left))
        if clock() >= deadline:
            return
        try:
            with watch.step("resident_work"):
                await gpu_resident.resident_work_tick()
        except (asyncio.CancelledError, DispatcherUnavailable):
            raise
        except Exception:
            _logger.warning("GPU resident volume and package steps failed", exc_info=True)


async def scheduler_loop() -> None:
    from app.services import gpu_external_dcgm, gpu_resident

    watch = _Watch()
    # All tasks inherit the same role lease. Slow provisioning and guest work cannot stall booking deadlines.
    try:
        async with asyncio.TaskGroup() as group:
            group.create_task(watch.run())
            group.create_task(gpu_external_dcgm.worker_loop())
            group.create_task(_scheduler_loop(watch))
            group.create_task(gpu_resident.access_loop())
            group.create_task(gpu_resident.vpn_loop())
    except* DispatcherUnavailable as lost:
        raise DispatcherUnavailable("GPU scheduler lease lost") from lost


async def _scheduler_loop(watch: _Watch) -> None:
    """Run from the distributed background-role coordinator; never mutate unrelated Nova servers."""
    while True:
        try:
            with watch.step("reservations"):
                await scheduler_tick()
        except (asyncio.CancelledError, DispatcherUnavailable):
            # A lost lease ends this role so the dispatcher can hand it to a live owner.
            raise
        except Exception:
            _logger.warning("GPU reservation scheduler tick failed", exc_info=True)
        try:
            from app.services import gpu_resident

            with watch.step("residents"):
                await gpu_resident.resident_tick()
        except (asyncio.CancelledError, DispatcherUnavailable):
            raise
        except Exception:
            _logger.warning("GPU resident tick failed", exc_info=True)
        await _between_passes(watch)


async def reserve_unlaunched_gpu_capacity(
    snapshot: dict[str, Any],
    requested: dict[str, int],
    *,
    exclude_reservation_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Subtract only unlaunched reservation claims from live pool availability.

    ``requested`` names what is asked for. While the bookings cannot be read a GPU is refused. CPU and memory are not:
    every instance needs them, and a booking is checked against the live pool again when it starts.
    A booking that starts itself (``exclude_reservation_id``) does not give way to one that begins after its end.
    """
    gpus = {resource for resource in requested if snapshot.get("_resource_kinds", {}).get(resource) == "gpu"}
    resources = gpus | (requested.keys() & set(reservation_compute.RESOURCES))
    if not resources or not is_db_configured():
        return snapshot
    clock = _clock(now)
    try:
        if not is_db_available():
            raise HTTPException(503, "gpu_reservation_storage_unavailable")
        async with _storage() as session:
            own = await session.get(GpuReservation, exclude_reservation_id) if exclude_reservation_id else None
            rows = (
                (
                    await session.execute(
                        select(GpuReservation).where(
                            GpuReservation.domain_id == snapshot["domain_id"],
                            GpuReservation.mode == "on_demand",
                            GpuReservation.status.in_(_HELD),
                            or_(
                                GpuReservation.instance_id.is_(None),
                                GpuReservation.status.in_(("starting", "unknown")),
                            ),
                            GpuReservation.resource_released_at.is_(None),
                            GpuReservation.starts_at <= _db_time(clock + timedelta(minutes=10)),
                            GpuReservation.ends_at > _db_time(clock),
                            GpuReservation.reservation_id != (exclude_reservation_id or ""),
                            GpuReservation.starts_at < own.ends_at if own is not None else true(),
                        )
                    )
                )
                .scalars()
                .all()
            )
    except HTTPException as exc:
        if gpus:
            raise compute_pools.ComputePoolUnavailable("gpu_reservation_storage_unavailable") from exc
        _logger.warning("Bookings that start soon could not be read; CPU and memory are not kept for them")
        return snapshot
    domain_reserved: dict[str, int] = {}
    project_reserved: dict[str, int] = {}
    for row in rows:
        taken = reservation_compute.recorded(getattr(row, "instance_request", None)) or {}
        for resource, amount in {row.resource_class: row.gpu_count, **taken}.items():
            if resource not in resources:
                continue
            domain_reserved[resource] = domain_reserved.get(resource, 0) + amount
            if row.project_id == snapshot.get("project_id"):
                project_reserved[resource] = project_reserved.get(resource, 0) + amount
    adjusted = dict(snapshot)
    adjusted["available"] = dict(snapshot.get("available", {}))
    adjusted["project_available"] = dict(snapshot.get("project_available", {}))
    for resource, amount in domain_reserved.items():
        available = adjusted["available"].get(resource)
        if type(available) is int and available >= 0:
            adjusted["available"][resource] = max(0, available - amount)
    for resource, amount in project_reserved.items():
        available = adjusted["project_available"].get(resource)
        if type(available) is int and available >= 0:
            adjusted["project_available"][resource] = max(0, available - amount)
    return adjusted
