"""Registered high-performance instances that bookings take turns using.

A domain manager creates or links instances with or without GPUs. The worker grants
and revokes booking keys over SSH. Managed non-resident instances start for bookings.
Withdrawing a booking closes its account and ends everything that still runs as its user; files are kept.
"""

from __future__ import annotations

import asyncio
import logging
import math
import random
import secrets
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from weakref import WeakValueDictionary

from fastapi import HTTPException
from openstack.exceptions import ResourceNotFound
from pydantic import ValidationError
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.exc import IntegrityError

from app.models.activity import ActivityLog
from app.models.db import GpuReservation, GpuReservationDomainSettings, GpuResidentInstance
from app.models.gpu_reservations import (
    MAX_RESERVATION_HORIZON,
    CreateResidentReservationRequest,
    GpuReservationMode,
    GpuResidentInstanceRequest,
    UpdateResidentReservationRequest,
    ssh_key_identity,
)
from app.models.gpu_vpn import GpuResidentVpn
from app.services import (
    compute_pools,
    gpu_access,
    gpu_booking_quota,
    gpu_external_guest,
    gpu_external_policy,
    gpu_github_keys,
    gpu_keys,
    gpu_management,
    gpu_resident_capabilities,
    gpu_resident_cpu,
    gpu_resident_expiry,
    gpu_resident_power,
    gpu_resident_ssh,
    gpu_vpn,
    gpu_vpn_reconcile,
    identity_roles,
    instance_resize,
    nova,
    reservation_compute,
    space_policy,
    worker_phases,
)
from app.services import (
    gpu_booking_access_window as access_window,
)
from app.services import gpu_reservations as base
from app.services.work_dispatcher import (
    DispatcherUnavailable,
    close_connection,
    open_connection,
    run_native,
    run_within,
)

_logger = logging.getLogger(__name__)
MAX_RESIDENT_INSTANCES = 32
MAX_TIMELINE_WINDOW = timedelta(days=14)
_TIMELINE_METRICS = ("gpu_util", "gpu_mem", "cpu", "memory")
_TIMELINE_CONCURRENCY = 8
_PAGE_LIMIT = 128
_ACCESS_RESCAN = 2.0
_PREPARE_AHEAD = timedelta(seconds=60)
# Servers outside of OpenStack share nothing, so one that answers slowly does not delay the others.
# A few at a time: the checks run in the process that also answers API requests, mostly on a busy controller.
_EXTERNAL_PARALLEL = 3
_EXTERNAL_SPREAD_SECONDS = 0.5  # Random wait before each check, so that they do not connect in step.
# Above the sum of the limits of the single commands and calls: only something without a limit of its own gets here.
_EXTERNAL_CHECK_SECONDS = 300.0
_CHECK_SECONDS = 900.0  # Creation and removal, in OpenStack or of accounts, have many steps.
_OVERDUE_RETRY_SECONDS = 300.0
_overdue_until: dict[str, float] = {}
_account_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def _account_lock(resident_id: str) -> asyncio.Lock:
    return _account_locks.setdefault(resident_id, asyncio.Lock())


def _resident_lock(resident_id: str) -> str:
    return f"resident:{resident_id}"


def _scope(token_info: dict) -> tuple[str, str, str]:
    project_id, domain_id, user_id = (
        token_info.get("project_id"),
        token_info.get("domain_id"),
        token_info.get("user_id"),
    )
    if not all(isinstance(value, str) and value for value in (project_id, domain_id, user_id)):
        raise HTTPException(403, "gpu_reservation_project_scope_required")
    return project_id, domain_id, user_id


def _external_hardware(row: GpuResidentInstance) -> dict:
    if not gpu_resident_capabilities.is_external(row):
        return {}
    return {key: row.instance_request.get(key) for key in gpu_external_guest.HARDWARE_FIELDS}


def _resident_dto(row: GpuResidentInstance, *, manager: bool, vpn: GpuResidentVpn | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "resident_id": row.resident_id,
        "name": row.name,
        "gpu_profile": row.gpu_profile,
        "gpu_count": row.gpu_count,
        # Of a server without a GPU in OpenStack; its size is what it is booked for.
        "compute": reservation_compute.size(row.instance_request),
        "cpu": gpu_resident_cpu.dto(row),
        "status": row.status,
        "ready": row.status == "ready",
        "gpu_device_limit_enabled": gpu_resident_capabilities.gpu_device_limit_enabled(row),
        "capabilities": gpu_resident_capabilities.capabilities(row),
        # What an external server reported about itself. It is not an approved profile.
        "gpus": row.instance_request.get("gpus") if gpu_resident_capabilities.is_external(row) else None,
        **_external_hardware(row),
        "hardware": row.instance_request.get("hardware") if gpu_resident_capabilities.is_external(row) else None,
        "power": gpu_resident_power.dto(row),
    }
    if manager:
        data.update(
            {
                "project_id": row.project_id,
                "instance_id": row.instance_id,
                "management": row.management,
                "ssh_user": row.ssh_user,
                "instance_name": row.instance_request.get("instance_name"),
                # The address people connect to, never the one kept for Afterglow's own SSH.
                "floating_ip": gpu_management.user_address(row, vpn),
                "private_only": vpn is not None and vpn.private_only,
                "flavor_id": row.instance_request.get("flavor_id"),
                "image_id": row.instance_request.get("image_id"),
                "network_id": row.instance_request.get("network_id"),
                "boot_volume_size_gb": row.instance_request.get("boot_volume_size_gb"),
                "last_error_code": row.last_error_code,
            }
        )
        if gpu_resident_capabilities.is_external(row):
            from app.services import gpu_external_dcgm

            data["instance_id"] = None  # There is no Nova server behind it.
            data["external"] = {
                "address": row.floating_ip,
                "ssh_port": row.instance_request["ssh_port"],
                "os": row.instance_request.get("os"),
                "reboot_allowed": gpu_resident_capabilities.reboot_allowed(row),
                "monitoring": gpu_external_dcgm.dto(row),
                "host_key_fingerprint": ssh_key_identity(row.ssh_host_key)[2] if row.ssh_host_key else None,
            }
        from app.services import gpu_resident_disconnect, gpu_resident_removal

        data["removal"] = gpu_resident_removal.dto(row)
        data["disconnect"] = gpu_resident_disconnect.dto(row)
    return data


# ---------------------------------------------------------------------------
# Delegation: the worker acts in the tenant project through a Keystone trust
# ---------------------------------------------------------------------------


def _delegated_roles(token_info: dict) -> list[str]:
    roles = [role for role in token_info.get("roles", []) if isinstance(role, str) and role]
    # Delegate the least that can run a VM when the caller has it; otherwise exactly what they hold.
    return ["member"] if "member" in roles else sorted(set(roles))


def _create_trust_sync(conn, trustor_id: str, trustee_id: str, project_id: str, roles: list[str]) -> str:
    trust = conn.identity.create_trust(
        trustor_user_id=trustor_id,
        trustee_user_id=trustee_id,
        project_id=project_id,
        roles=[{"name": role} for role in roles],
        impersonation=True,
        allow_redelegation=False,
    )
    trust_id = base._native_field(trust, "id")
    if not isinstance(trust_id, str) or not trust_id:
        raise RuntimeError("trust has no id")
    return trust_id


async def _create_trust(conn, token_info: dict, project_id: str, user_id: str) -> str:
    from app.services import keystone

    roles = _delegated_roles(token_info)
    if not roles:
        raise HTTPException(409, "gpu_resident_delegation_unavailable")
    try:
        trustee_id = await run_native(keystone.service_user_id)
        return await run_native(_create_trust_sync, conn, user_id, trustee_id, project_id, roles)
    except HTTPException:
        raise
    except Exception:
        _logger.warning("GPU resident delegation could not be created (project=%s)", project_id, exc_info=True)
        raise HTTPException(409, "gpu_resident_delegation_unavailable") from None


def _delete_trust_sync(trust_id: str) -> None:
    from app.services import keystone

    keystone._get_admin_ks_client().trusts.delete(trust_id)


async def _delete_trust(trust_id: str | None) -> None:
    if not trust_id:
        return
    try:
        await run_native(_delete_trust_sync, trust_id)
    except Exception:
        # The trust only lets the service account act as the creator in one project; a leftover is inert once the
        # resident row is gone, so removal never blocks on it.
        _logger.warning("GPU resident delegation cleanup failed", exc_info=True)


class ResidentDelegationMissing(Exception):
    """A resident row created before delegation existed has no trust to act through."""


@asynccontextmanager
async def _resident_connection(row: GpuResidentInstance):
    from app.services import keystone

    if not row.trust_id:
        raise ResidentDelegationMissing
    conn = await open_connection(keystone.get_trust_connection, row.trust_id)
    conn._afterglow_project_id = row.project_id
    conn._afterglow_authenticated_project_id = row.project_id
    try:
        yield conn
    finally:
        # Unfenced: after a lease loss a fenced close raised DispatcherUnavailable over the role's CancelledError,
        # the tick swallowed it, and the loop kept running on the revoked lease until the process restarted.
        await close_connection(conn)


# ---------------------------------------------------------------------------
# Settings and resident VM registry
# ---------------------------------------------------------------------------


async def get_settings(token_info: dict, *, booking_only: bool = False) -> dict[str, Any]:
    project_id, domain_id, _ = _scope(token_info)
    await base._verify_project_domain(project_id, domain_id)
    from app.services.domain_scope import principal_is_domain_manager

    manager = not booking_only and await principal_is_domain_manager(token_info)
    async with base._storage() as session:
        mode = await base.domain_mode(session, domain_id)
        rows = (
            (
                await session.execute(
                    select(GpuResidentInstance)
                    .where(GpuResidentInstance.domain_id == domain_id)
                    .order_by(GpuResidentInstance.name)
                )
            )
            .scalars()
            .all()
        )
        if booking_only:
            return {
                "mode": mode,
                "on_demand_lead_minutes": base.on_demand_lead_minutes(),
                "resident_instances": [_resident_dto(row, manager=False) for row in rows],
            }
        vpns = {
            vpn.resident_id: vpn
            for vpn in await session.scalars(select(GpuResidentVpn).where(GpuResidentVpn.domain_id == domain_id))
        }
    from app.services import reservation_guest_tools

    tool_statuses = await asyncio.gather(*(reservation_guest_tools.detail("resident", row.resident_id) for row in rows))
    from app.services import gpu_external_usage

    residents = []
    for row, tools in zip(rows, tool_statuses, strict=True):
        item = {**_resident_dto(row, manager=manager, vpn=vpns.get(row.resident_id)), "guest_tools": tools}
        if gpu_resident_capabilities.is_external(row):
            item["hardware"] = await gpu_external_usage.hardware(row.resident_id, item["hardware"])
        residents.append(item)
    result = {
        "domain_id": domain_id,
        "mode": mode,
        "can_manage": manager,
        "on_demand_lead_minutes": base.on_demand_lead_minutes(),
        "resident_instances": residents,
    }
    if manager:
        result["management_account"] = gpu_resident_ssh.management_account(domain_id)
        result["management_public_key"] = await gpu_resident_ssh.ensure_management_key(domain_id)
        from app.services import gpu_external_servers, gpu_server_script

        # False without a public HTTPS address: the wizard then shows the whole commands and says why.
        result["server_setup_available"] = gpu_server_script.available()
        result["external_servers_enabled"] = gpu_external_policy.enabled()
        result["external_setup_command"] = gpu_external_servers.setup_command(
            result["management_account"], result["management_public_key"]
        )
    return result


@identity_roles._complete_mutation
async def set_mode(token_info: dict, mode: GpuReservationMode) -> dict[str, Any]:
    domain_id, user_id = token_info.get("domain_id"), token_info.get("user_id")
    if not isinstance(domain_id, str) or not domain_id or not isinstance(user_id, str):
        raise HTTPException(403, "gpu_reservation_project_scope_required")
    now = base._clock()
    async with base._storage() as session:
        await base._lock_profiles(session, domain_id, {base._MODE_LOCK})
        settings = (
            await session.execute(
                select(GpuReservationDomainSettings)
                .where(GpuReservationDomainSettings.domain_id == domain_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        current = settings.mode if settings is not None else "on_demand"
        if current != mode.value:
            open_other = await session.scalar(
                select(GpuReservation.reservation_id)
                .where(
                    GpuReservation.domain_id == domain_id,
                    GpuReservation.mode == current,
                    GpuReservation.status.in_(base._HELD),
                )
                .limit(1)
            )
            if open_other is not None:
                raise HTTPException(409, "gpu_reservation_mode_has_open_reservations")
            if current == "resident":
                remaining = await session.scalar(
                    select(GpuResidentInstance.resident_id).where(GpuResidentInstance.domain_id == domain_id).limit(1)
                )
                if remaining is not None:
                    raise HTTPException(409, "gpu_reservation_mode_has_resident_instances")
            if settings is None:
                settings = GpuReservationDomainSettings(domain_id=domain_id, mode=mode.value, updated_by=user_id)
                session.add(settings)
            else:
                settings.mode = mode.value
                settings.updated_by = user_id
                settings.updated_at = base._db_time(now)
            await session.commit()
    return {"domain_id": domain_id, "mode": mode.value}


async def _linked_server(conn, row: GpuResidentInstance):
    try:
        server = await run_native(nova.get_server, conn, row.instance_id)
    except ResourceNotFound:
        raise HTTPException(422, "gpu_resident_instance_not_found") from None
    if base._native_field(server, "project_id") != row.project_id:
        raise HTTPException(422, "gpu_resident_instance_not_found")
    return server


async def _linked_profile(conn, row: GpuResidentInstance):
    server = await _linked_server(conn, row)
    try:
        # Nova 2.47+ embeds an immutable allocation snapshot instead of the catalog flavor ID.
        if server._flavor_snapshot is not None:
            flavor = instance_resize.current_flavor(server, [])
        else:
            flavors = await run_native(nova.list_flavors, conn)
            flavor = instance_resize.current_flavor(server, flavors)
    except HTTPException:
        raise HTTPException(422, "gpu_resident_instance_not_gpu") from None
    try:
        profile = await base._profile_for_flavor(conn, row.project_id, flavor.id, row.domain_id, native_flavor=flavor)
    except HTTPException as exc:
        if exc.detail == "gpu_reservation_requires_one_approved_gpu_profile":
            raise HTTPException(422, "gpu_resident_instance_not_gpu") from None
        raise
    return server, profile


def _requested_manifest(row: GpuResidentInstance) -> dict[str, Any]:
    """What was requested, without what Afterglow recorded about the instance afterwards."""
    from app.services import gpu_resident_disconnect, gpu_resident_protection, gpu_resident_removal

    recorded = {
        gpu_resident_cpu.KEY,
        gpu_resident_power.KEY,
        gpu_resident_power.MODE_KEY,
        gpu_resident_protection.KEY,
        gpu_resident_removal.BOOT,
        gpu_resident_removal.KEY,
        gpu_resident_disconnect.KEY,
        reservation_compute.KEY,
    }
    return {key: value for key, value in row.instance_request.items() if key not in recorded}


@identity_roles._complete_mutation
async def add_resident(conn, token_info: dict, request: GpuResidentInstanceRequest) -> dict[str, Any]:
    project_id, domain_id, user_id = _scope(token_info)
    now = base._clock()
    await base._verify_project_writer(project_id, user_id)
    default_ssh_user = gpu_resident_ssh.management_account(domain_id)
    ssh_user = request.ssh_user or default_ssh_user
    linked = request.management == "linked"
    if request.vpn_only:
        await gpu_vpn.require_usable()
        await gpu_management.check_request(conn, project_id, request.network_id, request.security_groups)
    if not linked and ssh_user != default_ssh_user:
        raise HTTPException(422, "gpu_resident_management_account_invalid")
    from app.services import gpu_resident_protection

    async with base._storage() as session:
        replayed = await session.get(GpuResidentInstance, str(request.resident_id)) is not None
    if not replayed:
        await gpu_resident_protection.require_creation_fits(conn, project_id, request)
    try:
        async with compute_pools._operator() as operator, identity_roles._graph_lock(operator) as lease:
            resident_id = str(request.resident_id)
            manifest = request.model_dump(
                mode="json", exclude={"resident_id", "management", "ssh_user", "instance_id", "vpn_only", "power_mode"}
            )
            protection = manifest.pop("protection")
            if linked:
                manifest = {}
            async with base._storage() as session:
                await base._lock_profiles(session, domain_id, {base._MODE_LOCK})
                if await base.domain_mode(session, domain_id) != "resident":
                    raise HTTPException(409, "gpu_resident_mode_required")
                existing = await session.get(GpuResidentInstance, resident_id)
                if existing is not None:
                    if (
                        existing.domain_id == domain_id
                        and existing.project_id == project_id
                        and existing.management == request.management
                        and existing.ssh_user == ssh_user
                        and (
                            (linked and existing.instance_id == request.instance_id and existing.name == request.name)
                            or (not linked and _requested_manifest(existing) == manifest)
                        )
                    ):
                        return _resident_dto(existing, manager=True, vpn=await session.get(GpuResidentVpn, resident_id))
                    raise HTTPException(409, "gpu_resident_idempotency_conflict")
                count = await session.scalar(
                    select(func.count())
                    .select_from(GpuResidentInstance)
                    .where(GpuResidentInstance.domain_id == domain_id)
                )
                if (count or 0) >= MAX_RESIDENT_INSTANCES:
                    raise HTTPException(409, "gpu_resident_limit_reached")
                if linked:
                    registered = await session.scalar(
                        select(GpuResidentInstance.resident_id)
                        .where(
                            GpuResidentInstance.instance_id == request.instance_id,
                            GpuResidentInstance.project_id == project_id,
                            GpuResidentInstance.domain_id == domain_id,
                        )
                        .limit(1)
                    )
                    if registered is not None:
                        raise HTTPException(409, "gpu_resident_instance_already_linked")
                trust_id = await _create_trust(conn, token_info, project_id, user_id)
                row = GpuResidentInstance(
                    resident_id=resident_id,
                    domain_id=domain_id,
                    project_id=project_id,
                    created_by=user_id,
                    name=request.name,
                    management=request.management,
                    ssh_user=ssh_user,
                    instance_id=request.instance_id,
                    status="starting" if linked else "pending",
                    trust_id=trust_id,
                    created_at=base._db_time(now),
                    updated_at=base._db_time(now),
                )
                try:
                    if linked:
                        async with _resident_connection(row) as trusted:
                            server, flavor_profile = await _linked_profile(trusted, row)
                        manifest = {
                            "instance_name": server.name,
                            "flavor_id": server.flavor_id,
                        }
                    else:
                        flavor_profile = await base._profile_for_flavor(conn, project_id, request.flavor_id, domain_id)
                    snapshot, flavor, profile, resource_class, amount, fingerprint, _, _ = flavor_profile
                    if not amount:
                        manifest = reservation_compute.with_size(
                            manifest, await reservation_compute.requirements(conn, flavor, snapshot)
                        )
                    row.gpu_profile = profile["name"]
                    row.resource_class = resource_class
                    row.gpu_count = amount
                    row.profile_fingerprint = fingerprint
                    if protection:
                        protection = {**protection, "state": "pending"}
                        manifest = {**manifest, gpu_resident_protection.KEY: protection}
                    if request.power_mode == GpuReservationMode.ON_DEMAND:
                        manifest[gpu_resident_power.MODE_KEY] = request.power_mode.value
                    row.instance_request = manifest
                    await gpu_resident_ssh.ensure_management_key_in_transaction(session, domain_id)
                except BaseException:
                    await _delete_trust(trust_id)
                    raise
                session.add(row)
                try:
                    await session.flush()
                    vpn = None
                    if request.vpn_only:
                        vpn = gpu_vpn.new_settings(row, now, private_only=True, network_id=request.network_id)
                        session.add(vpn)
                        await session.flush()
                    await lease.assert_owned()
                    result = _resident_dto(row, manager=True, vpn=vpn)
                    await session.commit()
                except IntegrityError:
                    await _delete_trust(trust_id)
                    raise HTTPException(409, "gpu_resident_name_taken") from None
                except BaseException:
                    await _delete_trust(trust_id)
                    raise
                return result
    except compute_pools.ComputePoolUnavailable as exc:
        raise HTTPException(503, "gpu_reservation_policy_unavailable") from exc


@identity_roles._complete_mutation
async def remove_resident(token_info: dict, resident_id: str, request=None, *, linked=None) -> dict[str, Any]:
    """``request`` is a ``RemoveResidentRequest``; without one, as from older clients, the boot disk is kept.

    This is also what clients from before the two separate actions call. For a linked instance or an external server it
    ends the management as it always did and deletes nothing. Only ``gpu_resident_removal.delete`` passes ``linked``,
    a proven ``LinkedDeletion``, to delete a linked instance.
    """
    _, domain_id, user_id = _scope(token_info)
    now = base._clock()
    from app.services import gpu_resident_removal

    disk = await gpu_resident_removal.confirm(token_info, resident_id, request)
    async with base._storage() as session:
        await base._lock_profiles(session, domain_id, {_resident_lock(resident_id)})
        row = (
            await session.execute(
                select(GpuResidentInstance)
                .where(GpuResidentInstance.resident_id == resident_id, GpuResidentInstance.domain_id == domain_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None:
            raise HTTPException(404, "gpu_resident_not_found")
        if row.status == gpu_resident_capabilities.DISCONNECTING:
            raise HTTPException(409, "gpu_resident_disconnect_running")
        from app.services import gpu_resident_packages
        from app.services.gpu_resident_resize import assert_idle
        from app.services.gpu_resident_volumes import assert_empty

        await assert_idle(session, resident_id)
        await gpu_resident_packages.release_for_removal(session, resident_id, base._db_time(now))
        await assert_empty(session, resident_id)
        held_status = GpuReservation.status.in_(base._HELD)
        if row.management != "managed" and linked is None:
            # Unlinking leaves the guest intact, so do not abandon an unconfirmed revoke.
            held_status = or_(
                held_status,
                and_(
                    GpuReservation.status == "completed",
                    GpuReservation.instance_id.is_not(None),
                    GpuReservation.resource_released_at.is_(None),
                ),
            )
        held = await session.scalar(
            select(GpuReservation.reservation_id).where(GpuReservation.resident_id == resident_id, held_status).limit(1)
        )
        if held is not None:
            raise HTTPException(409, "gpu_resident_has_open_reservations")
        if linked is None:
            gpu_resident_removal.accept(row, user_id, disk, now)
        else:
            gpu_resident_removal.accept_linked(row, user_id, linked, now)
        row.status = "removing"
        row.last_error_code = None
        row.updated_at = base._db_time(now)
        result = _resident_dto(row, manager=True, vpn=await session.get(GpuResidentVpn, resident_id))
        await session.commit()
        return result


# ---------------------------------------------------------------------------
# Resident reservations
# ---------------------------------------------------------------------------


async def _resolve_access(conn, token_info: dict, request, reservation_id: str) -> tuple[str, dict[str, Any] | None]:
    """The public key of a booking and, for a GitHub account, all its verified keys."""
    if request.github_username:
        booking = await base._read_reservation(reservation_id)
        github = await gpu_github_keys.at_booking(token_info, request.github_username, booking)
        return github["keys"][0], github
    return await _resolve_key(conn, token_info, request), None


async def _resolve_key(conn, token_info: dict, request) -> str:
    if request.key_id:
        return await gpu_keys.resolve_key(token_info, request.key_id)
    if request.ssh_public_key:
        return request.ssh_public_key
    return await gpu_access.resolve_public_key(conn, request.key_name)


def _window(request, now: datetime) -> tuple[datetime, datetime]:
    start, end = request.starts_at.astimezone(UTC), request.ends_at.astimezone(UTC)
    if start < now - timedelta(minutes=1):
        raise HTTPException(422, "gpu_reservation_start_must_be_future")
    if start > now + MAX_RESERVATION_HORIZON:
        raise HTTPException(422, "gpu_reservation_start_too_far")
    return start, end


def _gpu_set(indices: list[int] | None, count: int) -> set[int]:
    return set(range(count)) if indices is None else set(indices)


def _validate_gpu_indices(indices: list[int] | None, count: int) -> list[int] | None:
    if indices is None:
        return None
    if not indices or any(index < 0 or index >= count for index in indices):
        raise HTTPException(422, "gpu_resident_gpu_indices_invalid")
    return sorted(set(indices))


def _same_account(candidate: GpuReservation, user_id: str) -> bool:
    return candidate.user_id == user_id


def _shares_gpu(candidate: GpuReservation, indices: list[int] | None) -> bool:
    return candidate.gpu_indices is None or indices is None or not set(candidate.gpu_indices).isdisjoint(indices)


async def _check_lane_overlap(
    session,
    resident_id: str,
    start: datetime,
    end: datetime,
    *,
    user_id: str,
    indices: list[int] | None,
    exclude: str | None = None,
) -> None:
    statement = select(GpuReservation).where(
        GpuReservation.resident_id == resident_id,
        GpuReservation.status.in_(base._HELD),
        GpuReservation.starts_at < base._db_time(end),
        GpuReservation.ends_at > base._db_time(start),
    )
    if exclude is not None:
        statement = statement.where(GpuReservation.reservation_id != exclude)
    # A locking read sees fresh rows even if update already opened a REPEATABLE READ snapshot.
    rows = (await session.scalars(statement.with_for_update())).all()
    if any(_same_account(row, user_id) for row in rows):
        raise HTTPException(409, "gpu_resident_user_window_taken")
    if any(_shares_gpu(row, indices) for row in rows):
        raise HTTPException(409, "gpu_resident_window_taken")


def _booked_on(resident: GpuResidentInstance) -> dict[str, Any]:
    target: dict[str, Any] = {"resident_id": resident.resident_id}
    if gpu_resident_capabilities.is_external(resident):
        target["ssh_port"] = resident.instance_request["ssh_port"]
    size = reservation_compute.recorded(resident.instance_request)
    if size:
        target = reservation_compute.with_size(target, size)
    return target


@identity_roles._complete_mutation
async def create_resident_reservation(
    conn, token_info: dict, request: CreateResidentReservationRequest
) -> dict[str, Any]:
    project_id, domain_id, user_id = _scope(token_info)
    now = base._clock()
    start, end = _window(request, now)
    base.require_step(start, end)
    await base._verify_project_writer(project_id, user_id)
    await base._verify_project_domain(project_id, domain_id)
    public_key, github = await _resolve_access(conn, token_info, request, str(request.reservation_id))
    access_user = gpu_access.linux_username(token_info.get("username"), user_id)
    reservation_id, resident_id = str(request.reservation_id), str(request.resident_id)
    async with base._storage() as session:
        await base._lock_profiles(session, domain_id, {base._MODE_LOCK, _resident_lock(resident_id)})
        if await base.domain_mode(session, domain_id) != "resident":
            raise HTTPException(409, "gpu_reservation_mode_on_demand")
        resident = await session.get(GpuResidentInstance, resident_id)
        if resident is None or resident.domain_id != domain_id or resident.status in gpu_resident_capabilities.LEAVING:
            raise HTTPException(404, "gpu_resident_not_found")
        indices = _validate_gpu_indices(request.gpu_indices, resident.gpu_count)
        if len(_gpu_set(indices, resident.gpu_count)) < resident.gpu_count:
            gpu_resident_capabilities.require(resident, "gpu_selection")
        existing = await session.get(GpuReservation, reservation_id)
        if existing is not None:
            if (
                existing.mode == "resident"
                and base._owned_by(existing, project_id, domain_id, user_id)
                and existing.resident_id == resident_id
                and existing.starts_at == base._db_time(start)
                and existing.ends_at == base._db_time(end)
                and gpu_github_keys.same_access(existing, public_key, github)
                and existing.note == request.note
                and _gpu_set(existing.gpu_indices, resident.gpu_count) == _gpu_set(indices, resident.gpu_count)
            ):
                return base._dto(existing, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now)
            raise HTTPException(409, "gpu_reservation_idempotency_conflict")
        await gpu_booking_quota.require_available(session, domain_id, user_id, base._clock())
        if gpu_resident_power.switched(resident):
            base.require_lead(start, base._clock())
        await _check_lane_overlap(session, resident_id, start, end, user_id=user_id, indices=indices)
        row = GpuReservation(
            reservation_id=reservation_id,
            domain_id=domain_id,
            project_id=project_id,
            user_id=user_id,
            gpu_profile=resident.gpu_profile,
            resource_class=resident.resource_class,
            profile_fingerprint=resident.profile_fingerprint,
            gpu_count=resident.gpu_count,
            starts_at=base._db_time(start),
            ends_at=base._db_time(end),
            status="scheduled",
            instance_id=None,
            instance_request=await access_window.snapshot(
                session, domain_id, gpu_github_keys.request_with(_booked_on(resident), github)
            ),
            last_error_code=None,
            resource_released_at=None,
            mode="resident",
            resident_id=resident_id,
            access_user=access_user,
            gpu_indices=indices,
            ssh_public_key=public_key,
            note=request.note,
            floating_ip=gpu_management.user_address(resident, await session.get(GpuResidentVpn, resident_id)),
            fixed_ip=resident.fixed_ip,
            revision=secrets.token_hex(16),
            created_at=base._db_time(now),
            updated_at=base._db_time(now),
        )
        session.add(row)
        await session.flush()
        await gpu_vpn.include_booking(session, row, now)
        base._log_booking_change(session, token_info, row, "create")
        result = base._dto(row, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now)
        await session.commit()
        return result


@identity_roles._complete_mutation
async def update_resident_reservation(
    conn, token_info: dict, reservation_id: str, request: UpdateResidentReservationRequest
) -> dict[str, Any]:
    project_id, domain_id, user_id = _scope(token_info)
    now = base._clock()
    start, end = _window(request, now)
    await base._verify_project_writer(project_id, user_id)
    async with base._storage() as session:
        preview = await session.get(GpuReservation, reservation_id)
        if (
            preview is None
            or preview.mode != "resident"
            or not base._owned_by(preview, project_id, domain_id, user_id)
            or not preview.resident_id
        ):
            raise HTTPException(404, "gpu_reservation_not_found")
    public_key, github = await _resolve_access(conn, token_info, request, reservation_id)
    async with base._storage() as session:
        await base._lock_profiles(session, domain_id, {_resident_lock(preview.resident_id)})
        row = await session.get(GpuReservation, reservation_id, with_for_update=True, populate_existing=True)
        if (
            row is None
            or row.mode != "resident"
            or row.resident_id != preview.resident_id
            or not base._owned_by(row, project_id, domain_id, user_id)
        ):
            raise HTTPException(404, "gpu_reservation_not_found")
        if row.revision != request.revision:
            raise HTTPException(409, "gpu_reservation_changed")
        if row.status not in base._EDITABLE or row.instance_id is not None:
            raise HTTPException(409, "gpu_reservation_not_editable")
        resident = await session.get(GpuResidentInstance, row.resident_id, with_for_update=True)
        if resident is None or resident.domain_id != domain_id or resident.status in gpu_resident_capabilities.LEAVING:
            raise HTTPException(404, "gpu_resident_not_found")
        base.require_step(start, end, row)
        if row.starts_at != base._db_time(start) and gpu_resident_power.switched(resident):
            base.require_lead(start, base._clock())
        indices = _validate_gpu_indices(request.gpu_indices, resident.gpu_count)
        if len(_gpu_set(indices, resident.gpu_count)) < resident.gpu_count:
            gpu_resident_capabilities.require(resident, "gpu_selection")
        access_user = gpu_access.linux_username(token_info.get("username"), user_id)
        await _check_lane_overlap(
            session,
            row.resident_id,
            start,
            end,
            user_id=user_id,
            indices=indices,
            exclude=reservation_id,
        )
        row.gpu_indices = indices
        row.starts_at = base._db_time(start)
        row.ends_at = base._db_time(end)
        row.ssh_public_key = public_key
        row.instance_request = await access_window.snapshot(
            session, domain_id, gpu_github_keys.request_with(row.instance_request, github)
        )
        row.last_error_code = None  # It may be about the access that is replaced here.
        row.note = request.note
        row.access_user = access_user
        row.revision = secrets.token_hex(16)
        row.updated_at = base._db_time(now)
        result = base._dto(row, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now)
        base._log_booking_change(session, token_info, row, "edit")
        await session.commit()
        return result


# ---------------------------------------------------------------------------
# Time series for the resident timeline
# ---------------------------------------------------------------------------


def _lane(row: GpuResidentInstance, metrics: dict, per_gpu: dict) -> dict[str, Any]:
    return {
        "resident_id": row.resident_id,
        "name": row.name,
        "gpu_profile": row.gpu_profile,
        "gpu_count": row.gpu_count,
        "compute": reservation_compute.size(row.instance_request),
        "gpus": row.instance_request.get("gpus") if gpu_resident_capabilities.is_external(row) else None,
        **_external_hardware(row),
        "status": row.status,
        "metrics": metrics,
        "gpu_metrics": per_gpu,
    }


async def timeline_rows(token_info: dict) -> tuple[list[GpuResidentInstance], dict[str, str]]:
    """Instances of the caller's domain by name, and the server that each one is measured by."""
    project_id, domain_id, _ = _scope(token_info)
    await base._verify_project_domain(project_id, domain_id)
    async with base._storage() as session:
        rows = list(
            (
                await session.execute(
                    select(GpuResidentInstance)
                    .where(GpuResidentInstance.domain_id == domain_id, GpuResidentInstance.instance_id.is_not(None))
                    .order_by(GpuResidentInstance.name)
                )
            )
            .scalars()
            .all()
        )
        from app.models.gpu_resident_resize import GpuResidentResize

        # A resident without a server while its size changes stays on the timeline, with the old server's series.
        resizing = await session.execute(
            select(GpuResidentInstance, GpuResidentResize.facts)
            .join(GpuResidentResize, GpuResidentResize.resident_id == GpuResidentInstance.resident_id)
            .where(GpuResidentInstance.domain_id == domain_id, GpuResidentInstance.instance_id.is_(None))
        )
        servers = {row.resident_id: row.instance_id for row in rows}
        for resident, facts in resizing.all():
            rows.append(resident)
            servers[resident.resident_id] = facts.get("new_server") or facts["old_server"]
    rows.sort(key=lambda row: row.name)
    return rows, servers


async def resident_metrics(token_info: dict, starts_at: datetime, ends_at: datetime) -> dict[str, Any]:
    start, end = base._clock(starts_at), base._clock(ends_at)
    if end <= start or end - start > MAX_TIMELINE_WINDOW:
        raise HTTPException(422, "gpu_reservation_window_invalid")
    rows, servers = await timeline_rows(token_info)
    step_s = max(60, math.ceil((end - start).total_seconds() / 360 / 60) * 60)
    gate = asyncio.Semaphore(_TIMELINE_CONCURRENCY)

    async def collect(row: GpuResidentInstance) -> dict[str, Any]:
        from app.api.compute.instance_metrics import _UNITS, _metric_series, resident_gpu_series

        if gpu_resident_capabilities.is_external(row):
            from app.services import gpu_external_usage

            return _lane(
                row, *await gpu_external_usage.series(row, int(start.timestamp()), int(end.timestamp()), step_s)
            )

        async def one(metric: str) -> tuple[str, dict[str, Any]]:
            if metric.startswith("gpu_") and not row.gpu_count:
                return metric, {"series": [], "unit": _UNITS[metric], "status": "not_collected"}
            async with gate:
                result = await _metric_series(
                    metric,
                    servers[row.resident_id],
                    None,
                    start_ts=int(start.timestamp()),
                    end_ts=int(end.timestamp()),
                    step_s=step_s,
                )
            return metric, {
                "series": result.get("series", []),
                "unit": _UNITS[metric],
                "status": result.get("status", "unavailable"),
            }

        async def per_gpu(metric: str) -> dict[int, dict]:
            async with gate:
                return await resident_gpu_series(
                    metric,
                    servers[row.resident_id],
                    row.gpu_count,
                    start_ts=int(start.timestamp()),
                    end_ts=int(end.timestamp()),
                    step_s=step_s,
                )

        async def gpu_metrics() -> dict[int, dict]:
            if row.gpu_count <= 1:
                return {}
            util, mem = await asyncio.gather(per_gpu("gpu_util"), per_gpu("gpu_mem"))
            return {index: {"gpu_util": util[index], "gpu_mem": mem[index]} for index in util}

        aggregate, per_device = await asyncio.gather(
            asyncio.gather(*(one(metric) for metric in _TIMELINE_METRICS)),
            gpu_metrics(),
        )
        return _lane(row, dict(aggregate), per_device)

    lanes = await asyncio.gather(*(collect(row) for row in rows))
    return {
        "from": base._iso(start),
        "to": base._iso(end),
        "step_s": step_s,
        "lanes": list(lanes),
    }


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


async def _resource_limit_status(session, resident_id: str) -> dict[str, Any]:
    """What the guest last said about the bookings that run now. Names nobody."""
    now = base._clock()
    rows = await session.scalars(
        select(GpuReservation).where(
            GpuReservation.resident_id == resident_id,
            GpuReservation.status == "active",
            GpuReservation.ends_at > base._db_time(now),
        )
    )
    observed = [base._resource_limit_dto(row, now) for row in rows]
    return {
        "active": len(observed),
        "enforced": sum(item["state"] == "enforced" for item in observed),
        "unknown": sum(item["state"] == "unknown" for item in observed),
        "reasons": sorted({item["reason"] for item in observed if item["reason"]}),
    }


async def get_resident_settings(principal: dict, resident_id: str) -> dict[str, Any]:
    from app.services import reservation_guest_tools

    project_id, domain_id, _ = _scope(principal)
    await base._verify_project_domain(project_id, domain_id)
    async with base._storage() as session:
        row = await session.scalar(
            select(GpuResidentInstance).where(
                GpuResidentInstance.resident_id == resident_id,
                GpuResidentInstance.domain_id == domain_id,
                GpuResidentInstance.status != "removing",
            )
        )
        if row is None:
            raise HTTPException(404, "gpu_resident_not_found")
        result = {
            "resident_id": row.resident_id,
            "name": row.name,
            "management": row.management,
            "status": row.status,
            "capabilities": gpu_resident_capabilities.capabilities(row),
            "power": gpu_resident_power.dto(row),
            "gpu_device_limit_enabled": gpu_resident_capabilities.gpu_device_limit_enabled(row),
            "resource_limits": gpu_resident_capabilities.resource_limits(row),
            "resource_limit_status": await _resource_limit_status(session, resident_id),
            "reboot_allowed": (
                gpu_resident_capabilities.reboot_allowed(row) if gpu_resident_capabilities.is_external(row) else None
            ),
        }
    return {**result, "guest_tools": await reservation_guest_tools.detail("resident", resident_id)}


async def rename_resident(principal: dict, resident_id: str, name: str) -> dict[str, str]:
    _, domain_id, user_id = _scope(principal)
    async with base._storage() as session:
        row = await session.scalar(
            select(GpuResidentInstance)
            .where(GpuResidentInstance.resident_id == resident_id, GpuResidentInstance.domain_id == domain_id)
            .with_for_update()
        )
        if row is None or row.status == "removing":
            raise HTTPException(404, "gpu_resident_not_found")
        if row.name != name:
            previous = row.name
            row.name = name
            try:
                await session.flush()
            except IntegrityError as exc:
                raise HTTPException(409, "gpu_resident_name_taken") from exc
            session.add(
                ActivityLog(
                    project_id=row.project_id,
                    user_id=user_id,
                    username=str(principal.get("username") or user_id)[:255],
                    resource_type="instance",
                    resource_id=resident_id,
                    resource_name=name,
                    action="gpu.resident_rename",
                    status="success",
                    service="afterglow",
                    source="afterglow",
                    extra={"previous_name": previous},
                )
            )
            await session.commit()
    return {"resident_id": resident_id, "name": name}


async def _open_bookings(session, resident_id: str) -> list[GpuReservation]:
    bookings = await session.scalars(
        select(GpuReservation)
        .where(
            GpuReservation.resident_id == resident_id,
            (GpuReservation.status == "active")
            # A claimed grant can already have opened SSH even though its DB status is not active yet.
            | (
                GpuReservation.status.in_(base._EDITABLE)
                & GpuReservation.instance_id.is_not(None)
                & GpuReservation.resource_released_at.is_(None)
            ),
        )
        .with_for_update()
    )
    return list(bookings.all())


async def set_resource_limits(
    principal: dict, resident_id: str, setting: dict[str, Any], *, confirm_active_bookings: bool = False
) -> dict:
    """The guest follows at the next check. Nothing is ended for it, but running programs get less from then on."""
    _, domain_id, _ = _scope(principal)
    async with base._storage() as session:
        row = await session.get(GpuResidentInstance, resident_id, with_for_update=True)
        if row is None or row.domain_id != domain_id or row.status == "removing":
            raise HTTPException(404, "gpu_resident_not_found")
        before = gpu_resident_capabilities.resource_limits(row)
        if before == setting:
            return {"resource_limits": setting}
        access = await _open_bookings(session, resident_id)
        if setting["enabled"] and access and confirm_active_bookings is not True:
            raise HTTPException(409, "gpu_resident_resource_limit_confirmation_required")
        request = row.instance_request if isinstance(row.instance_request, dict) else {}
        row.instance_request = {**request, gpu_resident_capabilities.RESOURCE_LIMITS: setting}
        for booking in access:
            booking.instance_request = {
                key: value for key, value in booking.instance_request.items() if key != base._RESOURCE_LIMIT
            }
        await session.commit()
    return {"resource_limits": setting}


async def set_gpu_device_limit(
    principal: dict, resident_id: str, enabled: bool, *, confirm_active_bookings: bool = False
) -> dict:
    _, domain_id, _ = _scope(principal)
    async with base._storage() as session:
        row = await session.get(GpuResidentInstance, resident_id, with_for_update=True)
        if row is None or row.domain_id != domain_id or row.status == "removing":
            raise HTTPException(404, "gpu_resident_not_found")
        if gpu_resident_capabilities.gpu_device_limit_enabled(row) == enabled:
            return {"gpu_device_limit_enabled": enabled}
        access = await _open_bookings(session, resident_id)
        if enabled and access and confirm_active_bookings is not True:
            raise HTTPException(409, "gpu_resident_gpu_limit_confirmation_required")
        request = row.instance_request if isinstance(row.instance_request, dict) else {}
        row.instance_request = {**request, gpu_resident_capabilities.GPU_DEVICE_LIMIT: enabled}
        for booking in access:
            booking.instance_request = {
                key: value for key, value in booking.instance_request.items() if key != base._GPU_DEVICE_LIMIT
            }
        await session.commit()
    return {"gpu_device_limit_enabled": enabled}


async def _read_resident(resident_id: str) -> GpuResidentInstance | None:
    async with base._storage() as session:
        return await session.get(GpuResidentInstance, resident_id)


async def _set_resident(
    resident_id: str,
    expected: set[str],
    status: str,
    *,
    now: datetime,
    error_code: str | None = None,
    instance_id: str | None = None,
    floating_ip: str | None = None,
    fixed_ip: str | None = None,
    clear_address: bool = False,
    ssh_host_key: str | None = None,
) -> GpuResidentInstance | None:
    async with base._storage() as session:
        row = (
            await session.execute(
                select(GpuResidentInstance).where(GpuResidentInstance.resident_id == resident_id).with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.status not in expected:
            return row
        if (
            error_code == gpu_resident_ssh.HOST_KEY_MISMATCH
            and status not in gpu_resident_capabilities.LEAVING
            and gpu_resident_capabilities.is_external(row)
        ):
            status = "error"  # It may be another server now, so nothing is done with it until the manager acts.
        if ssh_host_key is not None and row.ssh_host_key not in (None, ssh_host_key):
            status, error_code = "starting", gpu_resident_ssh.HOST_KEY_MISMATCH
            ssh_host_key = None
        if (
            row.status == status
            and row.last_error_code == error_code
            and instance_id in (None, row.instance_id)
            and (
                (row.floating_ip, row.fixed_ip) == (None, None)
                if clear_address
                else floating_ip is None or (floating_ip, fixed_ip) == (row.floating_ip, row.fixed_ip)
            )
            and ssh_host_key in (None, row.ssh_host_key)
        ):
            return row  # Steady state: do not rewrite the row every worker tick.
        row.status = status
        row.last_error_code = error_code
        if instance_id is not None:
            row.instance_id = instance_id
        if clear_address:
            row.floating_ip = row.fixed_ip = None
        elif floating_ip is not None:
            row.floating_ip = floating_ip
            row.fixed_ip = fixed_ip
        if ssh_host_key is not None:
            row.ssh_host_key = ssh_host_key
        row.updated_at = base._db_time(now)
        await session.commit()
        return row


async def _find_resident_servers(conn, resident_id: str) -> list[Any]:
    servers = await run_native(lambda: list(conn.compute.servers(details=True)))
    return [
        server
        for server in servers
        if base._native_field(server, "project_id") == conn._afterglow_project_id
        and isinstance(base._native_field(server, "metadata", {}), dict)
        and base._native_field(server, "metadata", {}).get("afterglow_gpu_resident_id") == resident_id
    ]


RESIDENT_USAGE_REASON = gpu_resident_expiry.REASON


def _resident_usage_schedule():
    """Native usage schedule without expiry for an always-on resident VM.

    ``model_construct`` skips validation because ``warn`` is reserved for worker-created GPU VMs, so every field must
    already be a valid native metadata value: Nova stores what it is given and ``parse_schedule`` rejects anything
    else (a ``None`` reason made instance creation roll the VM back).
    """
    from app.models.instance_usage import UsageScheduleRequest

    return UsageScheduleRequest.model_construct(
        expires_at=None,
        expiry_action="warn",
        delete_volumes=False,
        reason=RESIDENT_USAGE_REASON,
    )


async def _management_group(conn, row: GpuResidentInstance, vpn: GpuResidentVpn) -> str:
    try:
        return await gpu_management.prepare_group(conn, row, vpn)
    except (gpu_management.Unusable, DispatcherUnavailable):
        raise
    except Exception:
        _logger.warning("GPU resident security group unavailable (resident=%s)", row.resident_id, exc_info=True)
        raise gpu_management.Unusable("gpu_resident_policy_unavailable") from None


async def _provision_resident(row: GpuResidentInstance, now: datetime) -> None:
    from app.api.compute.instances import create_instance_for_gpu_reservation
    from app.models.compute import CreateInstanceRequest
    from app.services.flavor_eligibility import (
        FlavorEligibilityDenied,
        FlavorEligibilityUnavailable,
        require_flavor_eligible,
    )
    from app.services.instance_orchestration import resolve_availability_zones

    claimed = await _set_resident(row.resident_id, {"pending"}, "provisioning", now=now)
    if claimed is None or claimed.status != "provisioning":
        return
    try:
        access = await base._verify_project_writer(row.project_id, row.created_by)
        actor = {
            "user_id": row.created_by,
            "project_id": row.project_id,
            "domain_id": row.domain_id,
            "roles": access["roles"],
            "is_system_admin": False,
        }
        async with _resident_connection(row) as conn:
            _, flavor, profile, resource_class, amount, fingerprint, _, _ = await base._profile_for_flavor(
                conn, row.project_id, row.instance_request["flavor_id"], row.domain_id, promised=True
            )
            if (
                resource_class != row.resource_class
                or profile["name"] != row.gpu_profile
                or amount != row.gpu_count
                or fingerprint != row.profile_fingerprint
            ):
                await _set_resident(
                    row.resident_id, {"provisioning"}, "error", now=now, error_code="gpu_resident_profile_changed"
                )
                return
            availability_zone, _ = await resolve_availability_zones(conn, row.instance_request.get("availability_zone"))
            try:
                await require_flavor_eligible(
                    conn, row.project_id, flavor, check_capacity=True, availability_zone=availability_zone
                )
            except FlavorEligibilityDenied as exc:
                capacity = base._capacity_blockers(exc.eligibility)
                await _set_resident(
                    row.resident_id,
                    {"provisioning"},
                    "pending" if capacity else "error",
                    now=now,
                    error_code="gpu_resident_waiting_for_capacity" if capacity else "gpu_resident_flavor_ineligible",
                )
                return
            except FlavorEligibilityUnavailable:
                await _set_resident(
                    row.resident_id,
                    {"provisioning"},
                    "pending",
                    now=now,
                    error_code="gpu_resident_authority_unavailable",
                )
                return
            try:
                schedule = _resident_usage_schedule()
                public_key = await gpu_resident_ssh.ensure_management_key(row.domain_id)
                request = CreateInstanceRequest.model_validate({**row.instance_request, "usage_schedule": None})
                request = request.model_copy(
                    update={
                        "usage_schedule": schedule,
                        "userdata": gpu_access.resident_management_userdata(row.ssh_user, public_key),
                    }
                )
            except ValidationError:
                await _set_resident(
                    row.resident_id, {"provisioning"}, "error", now=now, error_code="gpu_resident_manifest_invalid"
                )
                return
            vpn = await gpu_vpn.resident_settings(row.resident_id)
            private = {}
            if vpn is not None and vpn.private_only:
                private["management_group"] = await _management_group(conn, row, vpn)
            try:
                response = await create_instance_for_gpu_reservation(
                    request, conn, actor, None, resident_id=row.resident_id, **private
                )
            except Exception:
                await _set_resident(
                    row.resident_id,
                    {"provisioning"},
                    "unknown",
                    now=now,
                    error_code="gpu_resident_creation_outcome_unknown",
                )
                raise
            server_id = base._native_field(response, "id")
            if not isinstance(server_id, str) or not server_id:
                await _set_resident(
                    row.resident_id,
                    {"provisioning"},
                    "unknown",
                    now=now,
                    error_code="gpu_resident_creation_outcome_unknown",
                )
                return
            await _set_resident(row.resident_id, {"provisioning"}, "starting", now=now, instance_id=server_id)
    except ResidentDelegationMissing:
        await _set_resident(
            row.resident_id, {"provisioning"}, "error", now=now, error_code="gpu_resident_delegation_missing"
        )
    except gpu_management.Unusable as exc:
        # Nothing was created yet, and the manager or an administrator can put it right.
        await _set_resident(row.resident_id, {"provisioning"}, "pending", now=now, error_code=str(exc))
    except HTTPException as exc:
        await _set_resident(
            row.resident_id,
            {"provisioning"},
            "error" if exc.status_code in {403, 404, 409, 422} else "pending",
            now=now,
            error_code="gpu_resident_authority_revoked"
            if exc.status_code in {403, 404}
            else "gpu_resident_policy_unavailable",
        )
    except Exception:
        _logger.warning("GPU resident provisioning failed (resident=%s)", row.resident_id, exc_info=True)


async def _reconcile_unknown(row: GpuResidentInstance, now: datetime) -> None:
    if row.updated_at > base._db_time(now - timedelta(minutes=2)):
        return
    async with _resident_connection(row) as conn:
        matches = await _find_resident_servers(conn, row.resident_id)
    if len(matches) == 1:
        await _set_resident(
            row.resident_id,
            {row.status},
            "starting",
            now=now,
            instance_id=base._native_field(matches[0], "id"),
        )
    elif len(matches) > 1:
        await _set_resident(
            row.resident_id, {row.status}, "error", now=now, error_code="gpu_resident_duplicate_instances"
        )
    elif row.updated_at <= base._db_time(now - timedelta(minutes=10)):
        await _set_resident(
            row.resident_id, {row.status}, "pending", now=now, error_code="gpu_resident_retrying_after_unknown"
        )


def _server_matches(row: GpuResidentInstance, server: Any) -> bool:
    if base._native_field(server, "project_id") != row.project_id:
        return False
    if row.management == "linked":
        return True
    metadata = base._native_field(server, "metadata", {})
    return isinstance(metadata, dict) and metadata.get("afterglow_gpu_resident_id") == row.resident_id


def _chosen_gpus(row: GpuReservation, resident: GpuResidentInstance) -> list[int] | None:
    # A whole-VM booking needs no device hint, so it must not depend on the guest's sshd supporting one.
    chosen = _gpu_set(row.gpu_indices, resident.gpu_count)
    return sorted(chosen) if len(chosen) < resident.gpu_count else None


async def _sync_accounts(row: GpuResidentInstance, address: str, host_key: str, now: datetime) -> None:
    """Bring every booking account on the guest in line with the bookings.

    Moves accounts of earlier releases to root-owned keys, and closes any account that has no booking any more.
    """
    lock = _account_lock(row.resident_id)
    async with lock:
        await _sync_booking_accounts(row, address, host_key, now)


async def _sync_booking_accounts(row: GpuResidentInstance, address: str, host_key: str, now: datetime) -> None:
    row.ssh_host_key = row.ssh_host_key or host_key  # Pinned by this probe; stored together with the result.
    async with base._storage() as session:
        bookings = (
            await session.scalars(
                select(GpuReservation).where(
                    GpuReservation.resident_id == row.resident_id,
                    GpuReservation.instance_id.is_not(None),
                    GpuReservation.resource_released_at.is_(None),
                    GpuReservation.status.in_((*base._EDITABLE, "active", *base._ENDED)),
                    GpuReservation.access_user.is_not(None),
                )
            )
        ).all()
    current = [item for item in bookings if item.status == "active" and item.ends_at > base._db_time(now)]
    lingering = [item for item in bookings if access_window.open_post(item, base._db_time(now))]

    def state(item: GpuReservation) -> str:
        return "active" if item in current else "post" if item in lingering else "held"

    try:
        again, results = await gpu_resident_ssh.sync(
            row,
            address,
            [(item.access_user, item.reservation_id, state(item), _chosen_gpus(item, row)) for item in bookings],
        )
    except gpu_resident_ssh.ManagementSshError as exc:
        if str(exc) != gpu_resident_ssh.PROCESSES_REMAIN:
            raise
        # The account is closed; only its last processes do not end. That must not take the instance from others.
        _logger.warning("Processes of an ended GPU booking remain (resident=%s)", row.resident_id)
        return
    for item in lingering:
        if (results.get((item.access_user, item.reservation_id)) or {}).get("state") != "enforced":
            # The guest closed the account. The full cleanup in this same pass confirms it.
            await _record_post(item, now, "post", phase="closing", post_error=gpu_resident_ssh.POST_ACCESS_UNVERIFIED)
    for item in current:
        result = results.get((item.access_user, item.reservation_id))
        in_place = result is not None
        if again and result is None:
            from app.services import gpu_booking_keys, gpu_reservation_extension

            try:
                keys = gpu_github_keys.granted_keys(item)
                async with gpu_booking_keys.writing(item.reservation_id, keys):
                    result = await gpu_resident_ssh.grant(
                        row,
                        address,
                        item.reservation_id,
                        item.access_user,
                        keys,
                        item.ends_at,
                        _chosen_gpus(item, row),
                    )
            except gpu_resident_ssh.ManagementSshError as exc:
                if str(exc) not in gpu_resident_ssh.SELECTION_FAILURES:
                    raise
                # The booking keeps the access it has. The other bookings and the instance are not concerned.
                if item.last_error_code != str(exc):
                    await base._transition(item.reservation_id, {"active"}, "active", now=now, error_code=str(exc))
                continue
            await gpu_reservation_extension.confirm(item.reservation_id, item.ends_at)
            in_place = True
        # The check may succeed again without a new grant, for example when the driver answers again.
        if in_place and item.last_error_code in gpu_resident_ssh.SELECTION_FAILURES:
            await base._transition(item.reservation_id, {"active"}, "active", now=now)
        await base._record_gpu_limit(
            item.reservation_id,
            row.resident_id,
            item.access_user,
            gpu_resident_capabilities.gpu_device_limit_enabled(row),
            result,
            now,
        )


async def _unreachable_code(conn, row: GpuResidentInstance, address: str, private: bool, managed_path: bool) -> str:
    """Why management SSH may have failed, as far as it can be told from outside the guest."""
    if managed_path:
        return gpu_management.ADDRESS_UNREACHABLE
    if private:
        return "gpu_resident_private_address_unreachable" if row.management == "linked" else gpu_management.UNCONFIGURED
    if row.management != "linked":
        try:
            if await run_native(gpu_management.ssh_closed, conn, row.instance_id, address):
                return "gpu_resident_ssh_port_closed"
        except DispatcherUnavailable:
            raise
        except Exception:
            _logger.warning("Security groups could not be read (resident=%s)", row.resident_id, exc_info=True)
    return gpu_resident_ssh.UNAVAILABLE


async def _maintain_resident(row: GpuResidentInstance, now: datetime) -> None:
    """Keep the registered VM running and reachable; never replace it silently."""
    async with _resident_connection(row) as conn:
        try:
            server = await run_native(nova.get_server, conn, row.instance_id)
        except ResourceNotFound:
            code = "gpu_resident_instance_not_found" if row.management == "linked" else "gpu_resident_instance_missing"
            await _set_resident(row.resident_id, {row.status}, "error", now=now, error_code=code, clear_address=True)
            return
        if not _server_matches(row, server):
            await _set_resident(
                row.resident_id, {row.status}, "error", now=now, error_code="gpu_resident_instance_identity_unverified"
            )
            return
        await gpu_resident_expiry.remove_default(conn, row, server)
        if await gpu_resident_power.advance(conn, row, server, now):
            return
        state = str(base._native_field(server, "status", "")).upper()
        if row.management == "linked" and state != "ACTIVE":
            await _set_resident(
                row.resident_id, {row.status}, "starting", now=now, error_code="gpu_resident_instance_not_active"
            )
        elif state == "ERROR":
            await _set_resident(
                row.resident_id, {row.status}, "error", now=now, error_code="gpu_resident_instance_build_failed"
            )
        elif state == "SHUTOFF":
            # Only the resident policy gets here; ``advance`` has handled every switched instance.
            await run_native(nova.start_server, conn, row.instance_id)
            await _set_resident(row.resident_id, {row.status}, "starting", now=now)
        elif state in {"SHELVED", "SHELVED_OFFLOADED"}:
            await run_native(nova.unshelve_server, conn, row.instance_id)
            await _set_resident(row.resident_id, {row.status}, "starting", now=now)
        elif state == "ACTIVE":
            address = row.floating_ip
            vpn = await gpu_vpn.resident_settings(row.resident_id)
            private, port, managed_path = False, None, False
            try:
                if row.management == "linked":
                    address = await gpu_access.linked_ssh_address(conn, row.instance_id)
                    # Without the VPN nobody could reach a private address, so it stays unreachable as before.
                    private = address is None and ((vpn is not None and vpn.private_only) or await gpu_vpn.usable())
                else:
                    private = vpn is not None and vpn.private_only
                if private or (vpn is not None and vpn.enabled):
                    port = await gpu_access.private_port(conn, row.instance_id)
                managed_path = private and row.management != "linked" and gpu_management.configured()
                if private and not managed_path:
                    # Without a management network only a controller that is routed to the tenant network gets in.
                    address = port[0] if port else None
                elif not private and not address and row.management != "linked":
                    address = await gpu_access.ensure_floating_ip(conn, row.instance_id)
                if port is not None or (vpn is not None and not private):
                    await gpu_vpn.record_address(row, port, private_only=private, now=now)
                if managed_path:
                    address = await gpu_management.ensure(conn, row, vpn) if port else None
            except gpu_management.Unusable as exc:
                # Keep an address that worked before: ended bookings are still revoked through it.
                await _set_resident(row.resident_id, {row.status}, "starting", now=now, error_code=str(exc))
                return
            except Exception:
                address = None
            if not address:
                code = (
                    "gpu_resident_no_reachable_address"
                    if row.management == "linked" or private
                    else "gpu_resident_floating_ip_unavailable"
                )
                await _set_resident(
                    row.resident_id, {row.status}, "starting", now=now, error_code=code, clear_address=True
                )
                return
            fixed_ip = row.fixed_ip if address == row.floating_ip else None
            if fixed_ip is None:
                fixed_ip = await gpu_access.fixed_ipv4(conn, row.instance_id)
            try:
                host_key = await gpu_resident_ssh.probe(row, address)
                if not await gpu_resident_power.booted(row, address):
                    if not gpu_resident_power.booting(row, now):
                        await gpu_resident_power.mark_failed(row, now)
                    else:
                        await _set_resident(row.resident_id, {row.status}, "starting", now=now)
                    return
                await _sync_accounts(row, address, host_key, now)
            except gpu_resident_ssh.ManagementSshError as exc:
                code: str | None = str(exc)
                if gpu_resident_power.booting(row, now):
                    code = row.last_error_code  # It was switched on a moment ago.
                elif gpu_resident_power.record(row).get("state") == gpu_resident_power.STARTING:
                    await gpu_resident_power.mark_failed(row, now)
                    return
                elif code == gpu_resident_ssh.UNAVAILABLE:
                    code = await _unreachable_code(conn, row, address, private, managed_path)
                await _set_resident(
                    row.resident_id,
                    {row.status},
                    "starting",
                    now=now,
                    floating_ip=address,
                    fixed_ip=fixed_ip,
                    error_code=code,
                )
                return
            ready = await _set_resident(
                row.resident_id,
                {row.status},
                "ready",
                now=now,
                floating_ip=address,
                fixed_ip=fixed_ip,
                ssh_host_key=host_key,
            )
            if ready is not None and ready.status == "ready":
                await gpu_resident_power.came_up(ready, now)
                await gpu_resident_cpu.observe(ready, now)
        else:
            await _set_resident(row.resident_id, {row.status}, "starting", now=now)


async def _remove_resident_resources(row: GpuResidentInstance, now: datetime) -> None:
    if not await gpu_vpn.withdrawn(row):
        # Its address may be reused after removal, so wait until no VPN profile can reach it.
        await _set_resident(
            row.resident_id, {"removing"}, "removing", now=now, error_code="gpu_resident_vpn_release_pending"
        )
        return
    from app.services import gpu_resident_removal

    # The row stays until the server, and the boot disk if it was to be deleted, are proven gone.
    if not await gpu_resident_removal.advance(row, now):
        return
    async with base._storage() as session:
        stored = await session.get(GpuResidentInstance, row.resident_id, with_for_update=True)
        if (
            stored is not None
            and stored.status == "removing"
            # Not when the manager changed the choice about the boot disk just now.
            and stored.instance_request.get(gpu_resident_removal.KEY)
            == row.instance_request.get(gpu_resident_removal.KEY)
        ):
            from app.models.gpu_resident_resize import GpuResidentResize
            from app.services import gpu_resident_packages

            await gpu_resident_packages.forget(session, row.resident_id)
            await session.execute(delete(GpuResidentResize).where(GpuResidentResize.resident_id == row.resident_id))
            await session.execute(delete(GpuResidentVpn).where(GpuResidentVpn.resident_id == row.resident_id))
            await session.delete(stored)
            await session.commit()
            await _delete_trust(row.trust_id)


async def _advance_resident(row: GpuResidentInstance, now: datetime) -> None:
    try:
        await _advance_resident_state(row, now)
    except ResidentDelegationMissing:
        await _set_resident(
            row.resident_id, {row.status}, "error", now=now, error_code="gpu_resident_delegation_missing"
        )


_MAINTAINED = frozenset({"starting", "ready", "unknown", "provisioning", *gpu_resident_power.SWITCHED})


async def _advance_resident_state(row: GpuResidentInstance, now: datetime) -> None:
    from app.services import gpu_resident_disconnect

    if row.status == gpu_resident_capabilities.DISCONNECTING:
        await gpu_resident_disconnect.advance(row, now)
    elif gpu_resident_capabilities.is_external(row):
        from app.services import gpu_external_servers

        await gpu_external_servers.advance(row, now)
    elif row.status == "removing":
        await _remove_resident_resources(row, now)
    elif row.status == "pending" and row.management == "managed":
        await _provision_resident(row, now)
    elif row.status in {"provisioning", "unknown"} and not row.instance_id and row.management == "managed":
        await _reconcile_unknown(row, now)
    elif row.instance_id and row.status in _MAINTAINED:
        await _maintain_resident(row, now)


async def _mark_revocation_pending(row: GpuReservation, now: datetime, code: str, report: dict | None = None) -> None:
    # Remove an ended booking from active use, but retain cleanup ownership and rotate retry order.
    await base._transition(
        row.reservation_id,
        {row.status, "completed"},
        "cancelled" if row.status == "cancelled" else "completed",
        now=now,
        error_code=code,
        session_end_report=report,
    )


async def _revoke_grant_on_guest(row: GpuReservation, resident: GpuResidentInstance) -> dict:
    args = resident, resident.floating_ip, row.reservation_id, row.access_user, _chosen_gpus(row, resident)
    if access_window.held_pre(row):
        return await gpu_resident_ssh.revoke(*args, pre_only=True)
    if access_window.gpus_released(row):
        return await gpu_resident_ssh.revoke(*args, gpus_released=True)
    return await gpu_resident_ssh.revoke(*args)


async def _revoke_external(row: GpuReservation, resident: GpuResidentInstance) -> dict:
    from app.services import gpu_external_servers

    if gpu_external_servers.backing_off(resident.resident_id):
        raise gpu_resident_ssh.ManagementSshError(resident.last_error_code or gpu_resident_ssh.UNREACHABLE)
    try:
        return await _revoke_grant_on_guest(row, resident)
    except gpu_resident_ssh.ManagementSshError as exc:
        gpu_external_servers.note_failure(resident.resident_id, str(exc))
        raise


async def _revoke(row: GpuReservation, now: datetime) -> None:
    resident = await _read_resident(row.resident_id) if row.resident_id else None
    if resident is not None and resident.instance_id is None:
        from app.services import gpu_resident_resize

        async with base._storage() as session:
            resizing = await session.get(gpu_resident_resize.Resize, resident.resident_id)
        if resizing is not None and gpu_resident_resize.unresolved(resizing):
            # The key is still on the boot disk; withdraw it once the server is back. sshd refuses it after its expiry.
            await _mark_revocation_pending(row, now, gpu_resident_resize.BOOKING_NOTICE)
            return
    if resident is not None and resident.status in gpu_resident_power.SWITCHED:
        # Nobody can log in to it. The account is closed when the instance is on again, before the next booking.
        await _mark_revocation_pending(row, now, "gpu_resident_not_ready")
        return
    report = None
    try:
        granted = resident is not None and resident.domain_id == row.domain_id and row.access_user
        if granted and gpu_resident_capabilities.is_external(resident):
            report = await _revoke_external(row, resident)
        elif granted and resident.instance_id:
            async with _resident_connection(resident) as conn:
                try:
                    server = await run_native(nova.get_server, conn, resident.instance_id)
                except ResourceNotFound:
                    server = None
                if server is not None:
                    if not _server_matches(resident, server):
                        await _mark_revocation_pending(row, now, "gpu_resident_instance_identity_unverified")
                        return
                    if not resident.floating_ip:
                        raise gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
                    report = await _revoke_grant_on_guest(row, resident)
        await base._transition(
            row.reservation_id,
            {row.status, "completed"},
            "cancelled" if row.status == "cancelled" else "completed",
            now=now,
            released=True,
            session_end_report=report,
        )
    except gpu_resident_ssh.ManagementSshError as exc:
        await _mark_revocation_pending(row, now, str(exc), exc.end_report)
        demote = str(exc) not in gpu_resident_ssh.BOOKING_FAILURES
        if demote and resident is not None and resident.status not in {*gpu_resident_capabilities.LEAVING, "error"}:
            await _set_resident(resident.resident_id, {resident.status}, "starting", now=now, error_code=str(exc))
    except DispatcherUnavailable:
        raise
    except Exception:
        _logger.warning(
            "GPU resident access revocation remains unresolved (reservation=%s)", row.reservation_id, exc_info=True
        )
        await _mark_revocation_pending(row, now, "gpu_resident_access_unavailable")


async def _record_post(row: GpuReservation, now: datetime, expected: str, **changes) -> GpuReservation | None:
    """Move the end of a booking one phase on; None when something else decided about it meanwhile."""
    async with base._storage() as session:
        stored = await session.get(GpuReservation, row.reservation_id, with_for_update=True, populate_existing=True)
        if (
            stored is None
            or stored.status not in base._ENDED
            or stored.resource_released_at is not None
            or access_window.journal(stored).get("phase") != expected
        ):
            return None
        stored.instance_request = access_window.with_state(stored, **changes)
        stored.updated_at = base._db_time(now)
        await session.commit()
        return stored


async def _ask_post_access(row: GpuReservation, until: datetime) -> str | None:
    """Ask the guest to end the GPU use and to keep login; the reason when that is not confirmed."""
    if not await space_policy.allows_deferred_work(row.domain_id):
        return space_policy.UNAVAILABLE
    from app.services import gpu_external_servers

    resident = await _read_resident(row.resident_id) if row.resident_id else None
    if (
        resident is None
        or resident.domain_id != row.domain_id
        or (resident.status, resident.instance_id) != ("ready", row.instance_id)
        or not (resident.floating_ip and row.access_user and row.ssh_public_key)
    ):
        return "gpu_resident_not_ready"
    try:
        await base._verify_booking_owner(row)
        if gpu_resident_capabilities.is_external(resident):
            if gpu_external_servers.backing_off(resident.resident_id):
                return gpu_resident_ssh.UNREACHABLE
        elif blocker := await _server_blocker(resident):
            return blocker
        await gpu_resident_ssh.grant_post_access(
            resident,
            resident.floating_ip,
            row.reservation_id,
            row.access_user,
            gpu_github_keys.granted_keys(row),
            until,
            _chosen_gpus(row, resident),
        )
    except DispatcherUnavailable:
        raise
    except gpu_resident_ssh.ManagementSshError as exc:
        return str(exc)
    except HTTPException:
        return "gpu_booking_post_access_refused"
    except Exception:
        _logger.warning("Login after a booking could not be opened (reservation=%s)", row.reservation_id, exc_info=True)
        return "gpu_resident_access_unavailable"
    return None


async def _end_booking(row: GpuReservation, now: datetime) -> None:
    """At the end of a booking take back its GPUs; its account follows now, or later when login may go on.

    Only an answer of the guest that nothing of the account holds a GPU hands the GPUs on. Without it the full cleanup
    follows at once, and the GPUs stay reserved until that is confirmed, as they were before there was a window.
    """
    phase = access_window.journal(row).get("phase")
    if row.status in base._ENDED and phase in {"compute", "posting", "post"}:
        stamp = base._db_time(now)
        async with base._storage() as session:
            if phase == "post":
                if not await access_window.post_due(session, row, stamp):
                    return
                until = None
            else:
                until = await access_window.post_end(session, row, stamp) if phase == "compute" else None
        error = None
        if until is not None:
            claimed = await _record_post(row, now, phase, phase="posting", post_until=until.isoformat())
            if claimed is None:
                return
            row, phase = claimed, "posting"
            error = await _ask_post_access(row, until)
            if error is None:
                opened = base._iso(max(now, base._clock()))
                if await _record_post(row, now, phase, phase="post", gpus_released_at=opened) is not None:
                    return
        # An interrupted request is never sent again: what the guest did with it is not known.
        row = await _record_post(row, now, phase, phase="closing", **({"post_error": error} if error else {}))
        if row is None:
            return
    await _revoke(row, now)


async def _legacy_account_owner(row: GpuReservation) -> bool:
    """Pre-upgrade guest UID files have no owner; never infer one from a new booking alone."""
    async with base._storage() as session:
        history = (
            await session.execute(
                select(GpuReservation.user_id, GpuReservation.floating_ip)
                .distinct()
                .where(
                    GpuReservation.resident_id == row.resident_id,
                    GpuReservation.access_user == row.access_user,
                    GpuReservation.instance_id.is_not(None),
                )
            )
        ).all()
    return {user_id for user_id, _ in history} == {row.user_id} and any(address for _, address in history)


async def _claim_grant(
    row: GpuReservation,
    resident: GpuResidentInstance,
    now: datetime,
    github: dict[str, Any] | None = None,
    *,
    resolved_user: str | None = None,
    pre: bool = False,
) -> bool:
    """Freeze the key/window before SSH so an ambiguous reply can still be revoked."""
    async with base._storage() as session:
        await base._lock_profiles(session, row.domain_id, {_resident_lock(resident.resident_id)})
        # A resize may have been accepted, or finished on another server, since the resident was read.
        current = await session.get(GpuResidentInstance, resident.resident_id, with_for_update=True)
        if (
            current is None
            or (current.status, current.instance_id) != ("ready", resident.instance_id)
            # Re-read next tick if the setting changed before the grant was claimed.
            or gpu_resident_capabilities.gpu_device_limit_enabled(current)
            != gpu_resident_capabilities.gpu_device_limit_enabled(resident)
            or gpu_resident_capabilities.resource_limits(current) != gpu_resident_capabilities.resource_limits(resident)
        ):
            return False
        stored = await session.get(GpuReservation, row.reservation_id, with_for_update=True)
        if (
            stored is None
            or stored.revision != row.revision
            or stored.status not in base._EDITABLE
            or (stored.instance_id is not None and (pre or not access_window.can_promote(stored)))
            or (stored.instance_id is not None and stored.instance_id != resident.instance_id)
            or stored.ends_at <= base._db_time(now)
        ):
            return False
        if pre:
            minutes = access_window.journal(stored).get("pre_minutes", 0)
            if (
                not minutes
                or not stored.starts_at - timedelta(minutes=minutes) <= base._db_time(now) < stored.starts_at
            ):
                return False
            # Don't take the persistent Linux identity ahead of an earlier booking whose actual grant is still pending.
            earlier = await session.scalar(
                select(GpuReservation.reservation_id)
                .where(
                    GpuReservation.resident_id == resident.resident_id,
                    GpuReservation.user_id == stored.user_id,
                    GpuReservation.status.in_(base._HELD),
                    GpuReservation.starts_at < stored.starts_at,
                    GpuReservation.ends_at > base._db_time(now),
                )
                .limit(1)
            )
            if earlier is not None:
                return False
        pending = (
            await session.scalars(
                select(GpuReservation)
                .where(
                    GpuReservation.resident_id == resident.resident_id,
                    GpuReservation.reservation_id != row.reservation_id,
                    GpuReservation.instance_id.is_not(None),
                    GpuReservation.resource_released_at.is_(None),
                    GpuReservation.status.in_((*base._EDITABLE, "active", "completed", "cancelled")),
                )
                .with_for_update()
            )
        ).all()
        access_user = resolved_user or stored.access_user
        if any(
            _same_account(other, stored.user_id)
            or other.access_user == access_user
            or (
                not pre
                and not access_window.held_pre(other)
                and not access_window.gpus_released(other)
                and _shares_gpu(other, stored.gpu_indices)
            )
            for other in pending
        ):
            if pre:
                # An early login waits silently; the booking itself has not started.
                return False
            stored.status = "waiting_capacity"
            stored.last_error_code = gpu_resident_ssh.PREVIOUS_BOOKING_CLEANUP
            if row.last_error_code != stored.last_error_code:
                stored.revision = secrets.token_hex(16)
                stored.updated_at = base._db_time(now)
            await session.commit()
            return False
        stored.access_user = access_user
        stored.instance_id = resident.instance_id
        if github:
            stored.ssh_public_key = github["keys"][0]
            stored.instance_request = gpu_github_keys.request_with(stored.instance_request, github)
        if pre:
            stored.instance_request = access_window.with_state(stored, phase="pre")
        elif access_window.held_pre(stored):
            stored.instance_request = access_window.with_state(stored, phase="promoting")
        stored.updated_at = base._db_time(now)
        await session.commit()
        return True


async def _server_blocker(resident: GpuResidentInstance) -> str | None:
    async with _resident_connection(resident) as conn:
        server = await run_native(nova.get_server, conn, resident.instance_id)
    if not _server_matches(resident, server):
        return "gpu_resident_instance_identity_unverified"
    active = str(base._native_field(server, "status", "")).upper() == "ACTIVE"
    return None if active else "gpu_resident_not_ready"


async def _record_pre(row: GpuReservation, now: datetime, error: str | None, observation: dict | None) -> None:
    async with base._storage() as session:
        stored = await session.get(GpuReservation, row.reservation_id, with_for_update=True)
        if stored is None or not access_window.held_pre(stored) or stored.status not in base._EDITABLE:
            return
        stored.last_error_code = error
        stored.instance_request = access_window.with_state(
            stored, opened_at=None if error else base._iso(now), limit=observation
        )
        await session.commit()


async def _yield_later_pre(row: GpuReservation, resident: GpuResidentInstance, now: datetime) -> None:
    # A booking added or moved earlier after a later grace began takes priority at its compute start.
    async with base._storage() as session:
        others = (
            await session.scalars(
                select(GpuReservation).where(
                    GpuReservation.resident_id == resident.resident_id,
                    GpuReservation.user_id == row.user_id,
                    GpuReservation.starts_at > row.starts_at,
                    GpuReservation.instance_id == resident.instance_id,
                    GpuReservation.status.in_(base._EDITABLE),
                )
            )
        ).all()
    for other in others:
        if not access_window.held_pre(other):
            continue
        await _revoke_grant_on_guest(other, resident)
        async with base._storage() as session:
            stored = await session.get(GpuReservation, other.reservation_id, with_for_update=True)
            if stored is not None and access_window.held_pre(stored) and stored.status in base._EDITABLE:
                stored.instance_id = None
                stored.last_error_code = access_window.PRE_ACCESS_REPLACED
                stored.instance_request = access_window.with_state(stored, phase="yielded", opened_at=None)
                stored.updated_at = base._db_time(now)
                await session.commit()


async def _grant(row: GpuReservation, now: datetime, *, pre: bool = False) -> None:
    from app.services import gpu_booking_keys

    if row.ends_at <= base._db_time(now):
        if row.instance_id is not None:
            await _revoke(row, now)
            return
        # A booking that was lost because its instance did not go on keeps saying so.
        lost = row.last_error_code == gpu_resident_power.FAILED
        code = gpu_resident_power.FAILED if lost else "gpu_reservation_window_elapsed"
        await base._transition(row.reservation_id, {row.status}, "failed", now=now, error_code=code)
        return
    if not row.access_user or not row.ssh_public_key:
        await base._transition(
            row.reservation_id, {row.status}, "failed", now=now, error_code="gpu_reservation_key_invalid"
        )
        return
    if not await space_policy.allows_deferred_work(row.domain_id):
        return
    if gpu_github_keys.checked_recently(row, base._db_time(now)):
        return
    resident = await _read_resident(row.resident_id) if row.resident_id else None
    if resident is None or resident.domain_id != row.domain_id or resident.status in gpu_resident_capabilities.LEAVING:
        await base._transition(
            row.reservation_id, {row.status}, "failed", now=now, error_code="gpu_resident_unavailable"
        )
        return
    if resident.status != "ready" or not resident.instance_id or not resident.floating_ip:
        if pre:
            return
        code = "gpu_resident_resizing" if resident.status == "resizing" else gpu_resident_power.waiting_code(resident)
        if resident.status == "error" and resident.last_error_code == "gpu_resident_resize_attention":
            code = resident.last_error_code
        await base._transition(row.reservation_id, {row.status}, "waiting_capacity", now=now, error_code=code)
        return
    try:
        await base._verify_booking_owner(row)
    except HTTPException:
        if row.instance_id is not None:
            await _revoke(row, now)
            return
        await base._transition(
            row.reservation_id, {row.status}, "failed", now=now, error_code="gpu_reservation_authority_revoked"
        )
        return
    try:
        blocker = None if gpu_resident_capabilities.is_external(resident) else await _server_blocker(resident)
        if blocker == "gpu_resident_not_ready":
            await base._transition(row.reservation_id, {row.status}, "waiting_capacity", now=now, error_code=blocker)
            return
        if blocker:
            await _set_resident(resident.resident_id, {resident.status}, "error", now=now, error_code=blocker)
            return
        github = gpu_github_keys.stored(row)
        if github and (row.instance_id is None or access_window.held_pre(row)):
            github, refused = await gpu_github_keys.at_start(github)
            if refused:
                await base._transition(
                    row.reservation_id, {row.status}, "waiting_capacity", now=now, error_code=refused
                )
                return
        if row.instance_id is not None and not access_window.can_promote(row):
            # A previous compute grant may have opened the account. Never resolve a different account or
            # refresh its keys when replaying a claim; it is tied to the same server as well.
            if row.instance_id != resident.instance_id:
                await base._transition(
                    row.reservation_id,
                    {row.status},
                    "waiting_capacity",
                    now=now,
                    error_code=gpu_resident_ssh.PREVIOUS_BOOKING_CLEANUP,
                )
                return
            access_user = row.access_user
        else:
            if not pre:
                await _yield_later_pre(row, resident, now)
            access_user = (
                row.access_user
                if access_window.can_promote(row)
                else await gpu_resident_ssh.resolve_account(
                    resident,
                    resident.floating_ip,
                    row.access_user,
                    row.user_id,
                    legacy=await _legacy_account_owner(row),
                )
            )
            if not await _claim_grant(row, resident, now, github, resolved_user=access_user, pre=pre):
                return
        keys = gpu_github_keys.granted_keys(row, github)
        if pre:
            try:
                async with gpu_booking_keys.writing(row.reservation_id, keys):
                    await gpu_resident_ssh.grant_pre_access(
                        resident,
                        resident.floating_ip,
                        row.reservation_id,
                        access_user,
                        keys,
                        row.starts_at,
                        gpu_indices=_chosen_gpus(row, resident),
                    )
            except gpu_resident_ssh.ManagementSshError as exc:
                await _record_pre(row, now, str(exc), exc.limit_observation)
            else:
                await _record_pre(row, max(now, base._clock()), None, None)
            return
        async with gpu_booking_keys.writing(row.reservation_id, keys):
            limit_observation = await gpu_resident_ssh.grant(
                resident,
                resident.floating_ip,
                row.reservation_id,
                access_user,
                keys,
                row.ends_at,
                _chosen_gpus(row, resident),
            )
    except gpu_resident_ssh.ManagementSshError as exc:
        if pre:
            await _record_pre(row, now, str(exc), exc.limit_observation)
            return
        if str(exc) not in gpu_resident_ssh.BOOKING_FAILURES:
            await _set_resident(resident.resident_id, {resident.status}, "starting", now=now, error_code=str(exc))
        await base._transition(row.reservation_id, {row.status}, "waiting_capacity", now=now, error_code=str(exc))
        return
    except DispatcherUnavailable:
        raise
    except Exception:
        _logger.warning("GPU resident access grant failed (reservation=%s)", row.reservation_id, exc_info=True)
        await base._transition(
            row.reservation_id,
            {row.status},
            "waiting_capacity",
            now=now,
            error_code="gpu_resident_access_unavailable",
        )
        return
    await base._transition(
        row.reservation_id,
        {"scheduled", "waiting_capacity"},
        "active",
        now=now,
        instance_id=resident.instance_id,
        floating_ip=gpu_management.user_address(resident, await gpu_vpn.resident_settings(resident.resident_id)),
        fixed_ip=resident.fixed_ip,
        guest_opened_at=max(now, base._clock()),
    )
    await base._record_gpu_limit(
        row.reservation_id,
        resident.resident_id,
        access_user,
        gpu_resident_capabilities.gpu_device_limit_enabled(resident),
        limit_observation,
        now,
    )


async def resident_tick(*, now: datetime | None = None) -> int:
    """Reconcile resident health and provisioning without blocking the booking scheduler."""
    started = time.monotonic()
    with worker_phases.collect() as phases:
        processed = await _resident_pass(now)
    if processed:
        _logger.info(
            "GPU resident pass: %d checks in %.1f seconds (sum of parts: %s)",
            processed,
            time.monotonic() - started,
            worker_phases.summary(phases),
        )
    return processed


async def _resident_pass(now: datetime | None) -> int:
    clock = base._clock(now)
    from app.services import gpu_resident_protection, gpu_resident_status
    from app.services.gpu_resident_resize_worker import tick as resize_tick

    # First, so that bookings waiting for a resized server can start in the same pass.
    with worker_phases.phase("resize"):
        processed = await resize_tick(now=now)
    async with base._storage() as session:
        resident_domains = (
            (
                await session.execute(
                    select(GpuReservationDomainSettings.domain_id).where(
                        GpuReservationDomainSettings.mode == "resident"
                    )
                )
            )
            .scalars()
            .all()
        )
        residents = (
            (
                await session.execute(
                    select(GpuResidentInstance)
                    .where(
                        or_(
                            GpuResidentInstance.status.in_(gpu_resident_capabilities.LEAVING),
                            and_(
                                GpuResidentInstance.domain_id.in_(resident_domains or [""]),
                                or_(
                                    GpuResidentInstance.status != "error",
                                    # An earlier release gives up on an external server; this one looks at it again.
                                    GpuResidentInstance.management == gpu_resident_capabilities.EXTERNAL,
                                ),
                            ),
                        )
                    )
                    .order_by(GpuResidentInstance.resident_id)
                    .limit(_PAGE_LIMIT)
                )
            )
            .scalars()
            .all()
        )

    async def check(resident: GpuResidentInstance) -> None:
        nonlocal processed
        resident_id = resident.resident_id
        if _overdue_until.get(resident_id, 0) > time.monotonic():
            return  # Without a note: its last check grows old and managers see that.
        _overdue_until.pop(resident_id, None)
        skipped = completed = False

        async def work() -> None:
            nonlocal skipped, completed
            if resident.status not in gpu_resident_capabilities.LEAVING and not await space_policy.allows_deferred_work(
                resident.domain_id
            ):
                skipped = True
                return
            await _advance_resident(resident, clock)
            # The instance was looked at; a problem with its schedule below does not change that.
            completed = True
            if resident.status == "ready":
                await gpu_resident_protection.settle(resident, clock)

        short = gpu_resident_capabilities.is_external(resident) and (
            resident.status not in gpu_resident_capabilities.LEAVING
        )
        limit = _EXTERNAL_CHECK_SECONDS if short else _CHECK_SECONDS
        started = time.monotonic()
        try:
            with worker_phases.phase("check_external" if short else "check_cloud"):
                await run_within(limit, work())
        except DispatcherUnavailable:
            raise
        except Exception as exc:
            if isinstance(exc, TimeoutError) and time.monotonic() - started >= limit:
                _overdue_until[resident_id] = time.monotonic() + _OVERDUE_RETRY_SECONDS
                base.WORKER_STALLS.labels(stage="resident_check").inc()
                _logger.error(
                    "GPU resident check was stopped after %.0f seconds (resident=%s, status=%s)",
                    time.monotonic() - started,
                    resident_id,
                    resident.status,
                )
            else:
                _logger.warning("GPU resident worker failed (resident=%s)", resident_id, exc_info=True)
        if skipped:
            return
        await gpu_resident_status.record_check(resident_id, completed=completed)
        processed += 1

    slots = asyncio.Semaphore(_EXTERNAL_PARALLEL)

    async def check_external(resident: GpuResidentInstance) -> None:
        async with slots:
            await asyncio.sleep(random.uniform(0, _EXTERNAL_SPREAD_SECONDS))
            await check(resident)

    async def check_cloud(rows: list[GpuResidentInstance]) -> None:
        # One after the other: their steps choose from the same addresses, ports and capacity of a project.
        for resident in rows:
            await check(resident)

    external = [row for row in residents if gpu_resident_capabilities.is_external(row)]
    try:
        # The pass ends only after every check has ended, so that package and volume steps never meet one.
        async with asyncio.TaskGroup() as group:
            group.create_task(check_cloud([row for row in residents if not gpu_resident_capabilities.is_external(row)]))
            for row in external:
                group.create_task(check_external(row))
    except BaseExceptionGroup as group:
        if group.subgroup(DispatcherUnavailable) is not None:
            raise DispatcherUnavailable("GPU resident lease lost") from group
        raise group.exceptions[0] from group
    return processed


async def _access_batches(clock: datetime, busy: set[str | None]) -> tuple[dict, dict, dict, float]:
    stamp = base._db_time(clock)
    # Preserve orphan cleanup (NULL resident_id) with the same per-lane ordering.
    lane = GpuReservation.resident_id
    available = and_(
        or_(lane.is_(None), lane.not_in(busy - {None})),
        lane.is_not(None) if None in busy else True,
    )
    horizon = stamp + _PREPARE_AHEAD
    async with base._storage() as session:
        revokes = (
            (
                await session.execute(
                    select(GpuReservation)
                    .where(
                        GpuReservation.mode == "resident",
                        available,
                        or_(
                            and_(
                                GpuReservation.status.in_(("active", *base._EDITABLE)),
                                GpuReservation.instance_id.is_not(None),
                                GpuReservation.ends_at <= base._db_time(clock),
                            ),
                            and_(
                                GpuReservation.status.in_(("completed", "cancelled")),
                                GpuReservation.resource_released_at.is_(None),
                                GpuReservation.instance_id.is_not(None),
                            ),
                        ),
                    )
                    .order_by(GpuReservation.updated_at, GpuReservation.reservation_id)
                    .limit(_PAGE_LIMIT)
                )
            )
            .scalars()
            .all()
        )
        grants = (
            (
                await session.execute(
                    select(GpuReservation)
                    .where(
                        GpuReservation.mode == "resident",
                        available,
                        GpuReservation.status.in_(base._EDITABLE),
                        GpuReservation.starts_at <= stamp,
                        or_(GpuReservation.instance_id.is_(None), GpuReservation.ends_at > base._db_time(clock)),
                    )
                    .order_by(GpuReservation.starts_at, GpuReservation.reservation_id)
                    .limit(_PAGE_LIMIT)
                )
            )
            .scalars()
            .all()
        )
        upcoming = (
            await session.scalars(
                select(GpuReservation)
                .where(
                    GpuReservation.mode == "resident",
                    available,
                    GpuReservation.status.in_(base._EDITABLE),
                    GpuReservation.instance_id.is_(None),
                    GpuReservation.resident_id.is_not(None),
                    GpuReservation.starts_at > stamp,
                    GpuReservation.starts_at <= horizon,
                )
                .order_by(GpuReservation.starts_at)
                .limit(_PAGE_LIMIT)
            )
        ).all()
        early = (
            await session.scalars(
                select(GpuReservation)
                .where(
                    GpuReservation.mode == "resident",
                    available,
                    GpuReservation.status.in_(base._EDITABLE),
                    GpuReservation.instance_id.is_(None),
                    GpuReservation.starts_at > stamp,
                    GpuReservation.starts_at <= stamp + timedelta(minutes=120),
                    GpuReservation.instance_request[access_window.KEY]["pre_minutes"].as_integer() > 0,
                    GpuReservation.last_error_code.is_distinct_from(access_window.PRE_ACCESS_REPLACED),
                )
                .order_by(GpuReservation.starts_at, GpuReservation.reservation_id)
                .limit(_PAGE_LIMIT)
            )
        ).all()
        next_start = await session.scalar(
            select(func.min(GpuReservation.starts_at)).where(
                GpuReservation.mode == "resident",
                available,
                GpuReservation.status.in_(base._EDITABLE),
                GpuReservation.starts_at > stamp,
            )
        )
        next_end = await session.scalar(
            select(func.min(GpuReservation.ends_at)).where(
                GpuReservation.mode == "resident",
                available,
                GpuReservation.status.in_(("active", *base._EDITABLE)),
                GpuReservation.instance_id.is_not(None),
                GpuReservation.ends_at > stamp,
            )
        )
        next_prepare = await session.scalar(
            select(func.min(GpuReservation.starts_at)).where(
                GpuReservation.mode == "resident",
                available,
                GpuReservation.status.in_(base._EDITABLE),
                GpuReservation.starts_at > horizon,
            )
        )

    def by_lane(rows):
        batches = defaultdict(list)
        for row in rows:
            batches[row.resident_id].append(row)
        return batches

    opens = [(row, row.starts_at - timedelta(minutes=access_window.journal(row)["pre_minutes"])) for row in early]
    grants = [*grants, *(row for row, opening in opens if opening <= stamp)]
    next_open = min((opening for _, opening in opens if opening > stamp), default=None)
    deadlines = (next_start, next_end, next_prepare - _PREPARE_AHEAD if next_prepare else None, next_open)
    delay = min([_ACCESS_RESCAN, *((item - stamp).total_seconds() for item in deadlines if item)])
    return by_lane(revokes), by_lane(grants), by_lane(upcoming), delay


def _access_clock(now: datetime | None = None) -> datetime:
    return now if now is not None else datetime.now(UTC)


async def _access_lane(resident_id: str | None, revokes: list, grants: list, *, now: datetime | None) -> None:
    async with _account_lock(resident_id or ""):
        for row in revokes:
            clock = _access_clock(now)
            claimed = (
                row
                if row.status in {"completed", "cancelled"}
                else await base._claim_end(row, clock, row.last_error_code)
            )
            if claimed is not None:
                await _end_booking(claimed, clock)
        for row in grants:
            try:
                clock = _access_clock(now)
                if row.starts_at > base._db_time(clock):
                    await _grant(row, clock, pre=True)
                else:
                    await _grant(row, clock)
            except DispatcherUnavailable:
                raise
            except Exception:
                _logger.warning("GPU resident grant failed (reservation=%s)", row.reservation_id, exc_info=True)


async def _prepare_booking(row: GpuReservation) -> None:
    if not row.access_user or not row.ssh_public_key:
        return
    resident = await _read_resident(row.resident_id)
    if not resident or resident.domain_id != row.domain_id or resident.status != "ready" or not resident.floating_ip:
        return
    await base._verify_booking_owner(row)
    if not gpu_resident_capabilities.is_external(resident) and await _server_blocker(resident):
        return
    # Root-owned sshd files and the UID can be prepared, but no key or booking ownership is installed.
    # The due grant rechecks authorization, the revision and the same guest UID before opening it.
    await gpu_resident_ssh.resolve_account(
        resident, resident.floating_ip, row.access_user, row.user_id, legacy=await _legacy_account_owner(row)
    )


async def access_tick(*, now: datetime) -> None:
    """One deterministic due pass (also useful for a controlled run with an injected clock)."""
    revokes, grants, _, _ = await _access_batches(now, set())
    async with asyncio.TaskGroup() as group:
        for lane in revokes.keys() | grants.keys():
            group.create_task(_access_lane(lane, revokes[lane], grants[lane], now=now))


async def _wait_for_access_deadline(delay: float) -> None:
    await asyncio.sleep(delay)


async def access_loop() -> None:
    """Dispatch each lane independently under the scheduler's distributed role lease."""
    due: set[str | None] = set()
    preparing: dict[str, asyncio.Task] = {}
    prepared: dict[tuple[str, str], datetime] = {}
    retry_at: dict[str | None, float] = {}
    monotonic = asyncio.get_running_loop().time

    async def service(lane, revokes, grants):
        try:
            if task := preparing.get(lane):
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await _access_lane(lane, revokes, grants, now=None)
        except DispatcherUnavailable:
            raise
        except Exception:
            _logger.warning("GPU resident access pass failed (resident=%s)", lane, exc_info=True)
        finally:
            due.discard(lane)
            retry_at[lane] = monotonic() + _ACCESS_RESCAN

    async def prepare(lane, row):
        try:
            async with _account_lock(lane):
                await _prepare_booking(row)
        except DispatcherUnavailable:
            raise
        except Exception:
            # A failed warm-up never changes the booking; grant follows the normal checks.
            _logger.debug("GPU resident preparation deferred (resident=%s)", lane, exc_info=True)
        finally:
            preparing.pop(lane, None)

    async with asyncio.TaskGroup() as group:
        while True:
            clock = _access_clock()
            # A retry cooldown applies only to work already attempted, not future boundaries.
            retry_at = {lane: time for lane, time in retry_at.items() if time > monotonic()}
            prepared = {key: start for key, start in prepared.items() if start > base._db_time(clock)}
            try:
                revokes, grants, upcoming, delay = await _access_batches(clock, due)
                for lane in revokes.keys() | grants.keys():
                    # An early login is not due work: after a failed try it waits for the cooldown like a retry.
                    fresh = any(
                        row.status in ("active", "scheduled") and row.starts_at <= base._db_time(clock)
                        for row in revokes[lane] + grants[lane]
                    )
                    if fresh or lane not in retry_at:
                        due.add(lane)
                        group.create_task(service(lane, revokes[lane], grants[lane]))
                for lane, rows in upcoming.items():
                    if lane in due or lane in preparing:
                        continue
                    for row in rows:
                        key = (row.reservation_id, row.revision)
                        if key not in prepared:
                            prepared[key] = row.starts_at
                            preparing[lane] = group.create_task(prepare(lane, row))
                            break
                delay -= (_access_clock() - clock).total_seconds()
            except DispatcherUnavailable:
                raise
            except Exception:
                _logger.warning("GPU resident deadline lookup failed", exc_info=True)
                delay = _ACCESS_RESCAN
            await _wait_for_access_deadline(max(0, delay))


async def vpn_loop() -> None:
    while True:
        await _vpn_tick(None)
        await asyncio.sleep(_ACCESS_RESCAN)


async def resident_work_tick(*, now: datetime | None = None) -> int:
    """Take the next step of package and volume work. Each step is stored, so this may run again right away."""
    processed = 0
    clock = base._clock(now)
    from app.services.gpu_resident_package_worker import tick as package_tick
    from app.services.gpu_resident_volume_loan_worker import tick as loan_tick
    from app.services.gpu_resident_volume_worker import tick as volume_tick
    from app.services.gpu_shared_volume_worker import tick as shared_tick

    processed += await package_tick(now=clock)
    processed += await volume_tick(now=clock)
    processed += await loan_tick(now=clock)
    processed += await shared_tick(now=clock)
    return processed


async def _vpn_tick(now: datetime | None) -> int:
    try:
        return await gpu_vpn_reconcile.tick(now=now)
    except DispatcherUnavailable:
        raise
    except Exception:
        _logger.warning("GPU VPN tick failed", exc_info=True)
        return 0
