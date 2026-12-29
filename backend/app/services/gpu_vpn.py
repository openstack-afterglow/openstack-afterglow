"""Reservation VPN requests: what a user sees and chooses, and gateway steps made with the caller's own token."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime
from ipaddress import ip_network
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from app.config import get_settings
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_vpn import GpuResidentVpn, GpuVpnGateway, GpuVpnProfile
from app.services import domain_scope, gpu_access, gpu_management, gpu_resident_capabilities
from app.services import gpu_booking_access_window as access_window
from app.services import gpu_reservations as base
from app.services import gpu_vpn_reconcile as reconcile
from app.services.gpu_vpn_waygate import Rejected, Unknown, Waygate, supports_policy
from app.services.work_dispatcher import run_native

LOG = logging.getLogger(__name__)
MAX_EXTRA_PORTS = 10
# A new gateway boots for minutes and only a person's own token may then connect it to the network.
PREPARE_INTERVAL = 15.0
PREPARE_LIMIT = 900.0
_UNFINISHED = {"create_pending", "provisioning", "attach", "attach_pending"}
_REFUSED = {"gpu_vpn_gateway_forbidden", "gpu_vpn_gateway_rejected"}
_preparing: dict[tuple[str, str], asyncio.Task] = {}


def error(status: int, code: str) -> HTTPException:
    return HTTPException(status, f"gpu_vpn_{code}")


def _principal(principal: dict) -> tuple[str, str]:
    domain, user = principal.get("domain_id"), principal.get("user_id")
    if not isinstance(domain, str) or not domain or not isinstance(user, str) or not user:
        raise HTTPException(403, "gpu_reservation_project_scope_required")
    return domain, user


def enabled() -> bool:
    return get_settings().service_waygate_enabled


async def usable() -> bool:
    """Whether private-only instances can be offered: Waygate is on and can enforce destinations."""
    return enabled() and await supports_policy() is True


async def require_usable() -> None:
    _require_waygate()
    supported = await supports_policy()
    if supported is not True:
        raise error(503, "waygate_unavailable") if supported is None else error(409, "waygate_too_old")


def _require_waygate() -> None:
    if not enabled():
        raise error(409, "waygate_disabled")


async def _own_waygate(principal: dict, project_id: str) -> Waygate:
    """Act with the caller's own project token. Waygate checks this person, never Afterglow's service account."""
    from app.services import keystone

    if principal.get("connection_project_id", principal.get("project_id")) == project_id:
        return Waygate(principal["token"], project_id)
    try:
        scoped = await run_native(keystone.validate_session, principal["token"], project_id, prove_manager=False)
    except HTTPException as exc:
        if exc.status_code == 403:
            raise error(403, "project_membership_required") from None
        raise
    return Waygate(scoped["token"], project_id)


# ---------------------------------------------------------------------------
# Resident settings, also written by the resident worker
# ---------------------------------------------------------------------------


async def resident_settings(resident_id: str) -> GpuResidentVpn | None:
    async with base._storage() as session:
        return await session.get(GpuResidentVpn, resident_id)


def new_settings(resident: GpuResidentInstance, now: datetime, **values) -> GpuResidentVpn:
    return GpuResidentVpn(
        **{
            "resident_id": resident.resident_id,
            "domain_id": resident.domain_id,
            "project_id": resident.project_id,
            "private_only": False,
            "manager_enabled": False,
            "ports": [],
            "updated_at": base._db_time(now),
            **values,
        }
    )


async def record_address(
    resident: GpuResidentInstance, port: tuple[str, str, str | None] | None, *, private_only: bool, now: datetime
) -> None:
    """Store the observed private port. A row appears only when the instance needs VPN or a manager enabled it."""
    async with base._storage() as session:
        row = await session.get(GpuResidentVpn, resident.resident_id, with_for_update=True)
        if row is None:
            if not private_only:
                return
            row = new_settings(resident, now)
            session.add(row)
        values = {"private_only": private_only}
        if port is not None:
            values.update(zip(("address", "network_id", "subnet_id"), port, strict=True))
        if any(getattr(row, key) != value for key, value in values.items()):
            for key, value in values.items():
                setattr(row, key, value)
            row.updated_at = base._db_time(now)
        if session.new or session.dirty:
            await session.commit()


async def withdrawn(resident: GpuResidentInstance) -> bool:
    """Whether no profile can still reach this instance, so its address may be reused by someone else.

    Any open address that no other instance has now counts too: it can be an earlier address of this one, and the
    delegation that closes it may disappear with the last instance.
    Turning Waygate off in the configuration does not close a tunnel, so it is no reason to answer yes.
    """
    async with base._storage() as session:
        vpn = await session.get(GpuResidentVpn, resident.resident_id)
        if vpn is None or not vpn.network_id:
            return True
        others = await session.scalars(
            select(GpuResidentVpn.address).where(
                GpuResidentVpn.project_id == vpn.project_id,
                GpuResidentVpn.network_id == vpn.network_id,
                GpuResidentVpn.resident_id != vpn.resident_id,
                GpuResidentVpn.address.is_not(None),
            )
        )
        kept = {f"{address}/32" for address in others} - {f"{vpn.address}/32"}
        applied = await session.scalars(
            select(GpuVpnProfile.applied)
            .join(GpuVpnGateway, GpuVpnGateway.id == GpuVpnProfile.gateway_id)
            .where(GpuVpnGateway.project_id == vpn.project_id, GpuVpnGateway.network_id == vpn.network_id)
        )
        return all(item.get("cidr") in kept for items in applied for item in items)


async def update_resident(principal: dict, resident_id: str, enabled: bool, ports: list[int]) -> dict:
    """Manager settings: offer VPN for a directly reachable instance, and open a few more TCP ports."""
    domain, _ = _principal(principal)
    now = base._clock()
    async with base._storage() as session:
        resident = await session.get(GpuResidentInstance, resident_id, with_for_update=True)
        if resident is None or resident.domain_id != domain or resident.status in gpu_resident_capabilities.LEAVING:
            raise HTTPException(404, "gpu_resident_not_found")
        gpu_resident_capabilities.require(resident, "vpn")
        row = await session.get(GpuResidentVpn, resident_id, with_for_update=True)
        if row is None:
            row = new_settings(resident, now)
            session.add(row)
        row.manager_enabled = enabled
        row.ports = sorted(set(ports) - {reconcile.SSH_PORT})
        row.updated_at = base._db_time(now)
        await session.commit()
    return await overview(principal)


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------


def _gateway_state(row: GpuVpnGateway) -> str:
    if row.step in reconcile.DELETE_STEPS:
        return "deleting"
    if row.step == "failed":
        return "failed"
    if row.step in {"create", "attach"}:
        return "action"
    if row.last_error_code == reconcile.ENFORCEMENT_UNCONFIRMED:
        return "unsupported"
    if row.step == "ready" and row.policy_supported is not None:
        return "ready" if row.policy_supported else "unsupported"
    return "working"


def _profile_dto(row: GpuVpnProfile, gateway: GpuVpnGateway, vpns: dict[str, GpuResidentVpn], needed: bool) -> dict:
    chosen = {vpns[key].address for key in row.resident_ids if key in vpns and vpns[key].address}
    ready = row.step == "ready" and _gateway_state(gateway) == "ready"
    return {
        "state": "blocked" if row.step == "blocked" else "ready" if row.step == "ready" else "working",
        "last_error_code": row.last_error_code,
        "resident_ids": [key for key in row.resident_ids if key in vpns],
        "active": ready and bool(row.applied),
        "can_download": ready and needed and bool(chosen) and row.issued_addresses is None,
        "downloaded": row.issued_addresses is not None,
        # A new file is needed only when the last one has no route to an instance the user chose.
        "file_outdated": row.issued_addresses is not None and not chosen <= set(row.issued_addresses),
    }


async def _bookings(session, domain: str, user: str, now: datetime) -> dict[str, tuple[str, str | None]]:
    """Own open reservations by instance: (active or scheduled, Linux account)."""
    rows = await session.scalars(
        select(GpuReservation)
        .where(
            GpuReservation.mode == "resident",
            GpuReservation.domain_id == domain,
            GpuReservation.user_id == user,
            access_window.may_log_in(base._db_time(now)),
        )
        .order_by(GpuReservation.starts_at.desc())
    )
    found: dict[str, tuple[str, str | None]] = {}
    for row in rows:
        resident_id = row.resident_id
        if resident_id and found.get(resident_id, ("",))[0] != "active":
            stamp = base._db_time(now)
            lingering = access_window.open_post(row, stamp)
            if row.status in base._ENDED and not lingering:
                continue
            ready = row.status == "active" or lingering or access_window.open_pre(row, stamp)
            found[resident_id] = ("active", row.access_user) if ready else ("scheduled", None)
    return found


async def _available(gateways: list[GpuVpnGateway]) -> bool:
    """Hide the feature when Waygate is off or its API predates destination policies."""
    if not get_settings().service_waygate_enabled:
        return False
    return any(row.policy_supported for row in gateways) or await supports_policy() is True


async def overview(principal: dict) -> dict:
    """Own profiles and bookings only. Addresses are shown to people who booked the instance and to managers."""
    domain, user = _principal(principal)
    manager = await domain_scope.principal_is_domain_manager(principal)
    now = base._clock()
    async with base._storage() as session:
        residents = (
            await session.scalars(
                select(GpuResidentInstance)
                .where(
                    GpuResidentInstance.domain_id == domain,
                    GpuResidentInstance.status.not_in(gpu_resident_capabilities.LEAVING),
                    GpuResidentInstance.management != gpu_resident_capabilities.EXTERNAL,
                )
                .order_by(GpuResidentInstance.name)
            )
        ).all()
        all_vpns = (await session.scalars(select(GpuResidentVpn).where(GpuResidentVpn.domain_id == domain))).all()
        gateways = (await session.scalars(select(GpuVpnGateway).where(GpuVpnGateway.domain_id == domain))).all()
        profiles = {
            row.gateway_id: row
            for row in await session.scalars(
                select(GpuVpnProfile).where(
                    GpuVpnProfile.user_id == user, GpuVpnProfile.gateway_id.in_([g.id for g in gateways] or [""])
                )
            )
        }
        bookings = await _bookings(session, domain, user, now)
    settings = {row.resident_id: row for row in all_vpns}
    vpns = {row.resident_id: settings[row.resident_id] for row in residents if row.resident_id in settings}
    vpns = {key: row for key, row in vpns.items() if row.enabled}
    by_network = {(row.project_id, row.network_id): row for row in gateways}
    used = {(row.project_id, row.network_id) for row in vpns.values()}
    unconfirmed = set()
    if manager and gateways:
        async with base._storage() as session:
            unconfirmed = set(
                await session.scalars(
                    select(GpuVpnProfile.gateway_id).where(
                        GpuVpnProfile.gateway_id.in_([row.id for row in gateways]),
                        GpuVpnProfile.last_error_code == reconcile.WITHDRAWAL_UNCONFIRMED,
                    )
                )
            )

    items = []
    for resident in residents:
        vpn = settings.get(resident.resident_id)
        effective = vpn is not None and vpn.enabled
        access, account = bookings.get(resident.resident_id, (None, None))
        # A booked instance with a public address is listed too, so the page can say that it needs no VPN.
        if not effective and not manager and access is None:
            continue
        gateway = by_network.get((vpn.project_id, vpn.network_id)) if effective else None
        visible = effective and (manager or access is not None)
        address = vpn.address if visible else None
        items.append(
            {
                "resident_id": resident.resident_id,
                "name": resident.name,
                "ready": resident.status == "ready",
                "enabled": effective,
                "required": effective and vpn.private_only,
                "manager_enabled": bool(vpn and vpn.manager_enabled),
                "ports": sorted({reconcile.SSH_PORT, *(vpn.ports if vpn else [])}),
                "gateway_id": gateway.id if gateway else None,
                "network_known": bool(vpn and vpn.network_id),
                "access": access,
                "address": address,
                "ssh_command": gpu_access.ssh_command(account, address) if account and address else None,
            }
        )
    visible_gateways = [
        row
        for row in gateways
        if manager or any(item["gateway_id"] == row.id and (item["access"] or row.id in profiles) for item in items)
    ]
    return {
        "available": await _available(gateways),
        "private_only_available": gpu_management.configured(),
        "can_manage": manager,
        "residents": items,
        "gateways": [
            {
                "gateway_id": row.id,
                "state": _gateway_state(row),
                "last_error_code": reconcile.WITHDRAWAL_UNCONFIRMED
                if row.id in unconfirmed and row.last_error_code in {None, reconcile.ENFORCEMENT_UNCONFIRMED}
                else row.last_error_code,
                "unused": manager and (row.project_id, row.network_id) not in used,
                "profile": _profile_dto(
                    profiles[row.id],
                    row,
                    {k: v for k, v in vpns.items() if (v.project_id, v.network_id) == (row.project_id, row.network_id)},
                    any(key in bookings for key in profiles[row.id].resident_ids),
                )
                if row.id in profiles
                else None,
            }
            for row in visible_gateways
        ],
    }


# ---------------------------------------------------------------------------
# Gateway
# ---------------------------------------------------------------------------


async def ensure_gateway(principal: dict, resident_id: str) -> dict:
    """Create, continue or retry the shared gateway of this instance's network with the caller's own token.

    A manager may do this at any time and someone with a booking for the instance when it needs the VPN. Waygate itself
    decides whether the caller may write in the gateway's project.
    """
    domain, user = _principal(principal)
    _require_waygate()
    manager = await domain_scope.principal_is_domain_manager(principal)
    async with base._storage() as session:
        vpn = await session.get(GpuResidentVpn, resident_id)
        resident = await session.get(GpuResidentInstance, resident_id)
        booked = manager or resident_id in await _bookings(session, domain, user, base._clock())
    if (
        vpn is None
        or resident is None
        or vpn.domain_id != domain
        or resident.status in gpu_resident_capabilities.LEAVING
    ):
        raise HTTPException(404, "gpu_resident_not_found")
    if not booked:
        raise error(409, "reservation_required")
    if not vpn.enabled:
        raise error(409, "not_enabled")
    if not vpn.network_id:
        raise error(409, "network_pending")
    await require_usable()  # Never create a gateway that could not limit who reaches what.
    wg = await _own_waygate(principal, vpn.project_id)
    now = base._clock()
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {f"vpn:{vpn.project_id[:32]}"})
        row = await session.scalar(
            select(GpuVpnGateway)
            .where(GpuVpnGateway.project_id == vpn.project_id, GpuVpnGateway.network_id == vpn.network_id)
            .with_for_update()
        )
        if row is None:
            stamp = base._db_time(now)
            row = GpuVpnGateway(
                id=str(uuid4()),
                domain_id=domain,
                project_id=vpn.project_id,
                network_id=vpn.network_id,
                subnet_id=vpn.subnet_id,
                generation=1,
                step="create",
                revision=1,
                created_by=user,
                created_at=stamp,
                updated_at=stamp,
                step_at=stamp,
            )
            session.add(row)
            await session.commit()
    if row.step in reconcile.DELETE_STEPS:
        raise error(409, "gateway_deleting")
    if row.step == "failed" and not manager:
        # A retry replaces the gateway and everyone's files, so it is not left to one user.
        raise error(409, "gateway_failed")
    await reconcile.advance_gateway(wg, row, now, own_token=True)
    return await overview(principal)


async def prepare(principal: dict, resident_id: str) -> None:
    """Start the gateway for a new booking. Best effort: a booking never depends on the VPN."""
    if not enabled() or not await _prepare_once(principal, resident_id):
        return
    # Not part of the request: its background tasks would hold up a shutdown. A restart leaves the committed step,
    # which the page offers to continue.
    key = (str(principal.get("user_id")), resident_id)
    if key not in _preparing:
        task = _preparing[key] = asyncio.create_task(_prepare_rest(principal, resident_id))
        task.add_done_callback(lambda _: _preparing.pop(key, None))


async def _prepare_rest(principal: dict, resident_id: str) -> None:
    deadline = time.monotonic() + PREPARE_LIMIT
    while time.monotonic() < deadline:
        await asyncio.sleep(PREPARE_INTERVAL)
        if not await _prepare_once(principal, resident_id):
            return


async def _prepare_once(principal: dict, resident_id: str) -> bool:
    """One pass with the caller's token, which checks the booking and membership again. True: look again later."""
    try:
        vpn = await resident_settings(resident_id)
        if vpn is None or not vpn.private_only or not vpn.network_id:
            return False
        before = await _network_gateway(vpn)
        if before is not None and before.step not in _UNFINISHED | {"create"}:
            return False  # Ready, being deleted, or failed: replacing a failed gateway is a person's decision.
        await ensure_gateway(principal, resident_id)
        after = await _network_gateway(vpn)
        return after is not None and after.step in _UNFINISHED and after.last_error_code not in _REFUSED
    except HTTPException as exc:
        LOG.info("GPU VPN gateway not prepared (resident=%s, reason=%s)", resident_id, exc.detail)
    except Exception as exc:
        # The exception may hold a request with a token; its type is enough to investigate.
        LOG.warning("GPU VPN gateway preparation failed (resident=%s, error=%s)", resident_id, type(exc).__name__)
    return False


async def _network_gateway(vpn: GpuResidentVpn) -> GpuVpnGateway | None:
    async with base._storage() as session:
        return await session.scalar(
            select(GpuVpnGateway).where(
                GpuVpnGateway.project_id == vpn.project_id, GpuVpnGateway.network_id == vpn.network_id
            )
        )


async def _gateway(session, domain: str, gateway_id: str) -> GpuVpnGateway:
    row = await session.get(GpuVpnGateway, gateway_id)
    if row is None or row.domain_id != domain:
        raise error(404, "gateway_not_found")
    return row


async def remove_gateway(principal: dict, gateway_id: str) -> dict:
    """Remove a managed gateway that no instance uses, or one whose agent cannot enforce destinations.

    The worker finishes the deletion. Repeating the call asks Waygate again.
    """
    domain, _ = _principal(principal)
    _require_waygate()
    now = base._clock()
    async with base._storage() as session:
        row = await _gateway(session, domain, gateway_id)
        await base._lock_profiles(session, domain, {f"vpn:{row.project_id[:32]}"})
        users = await session.scalars(
            select(GpuResidentVpn)
            .join(GpuResidentInstance, GpuResidentInstance.resident_id == GpuResidentVpn.resident_id)
            .where(
                GpuResidentVpn.project_id == row.project_id,
                GpuResidentVpn.network_id == row.network_id,
                GpuResidentInstance.status.not_in(gpu_resident_capabilities.LEAVING),
            )
        )
        if any(item.enabled for item in users) and _gateway_state(row) not in {"unsupported", "deleting"}:
            raise error(409, "gateway_in_use")
    wg = await _own_waygate(principal, row.project_id)
    await reconcile.delete_gateway(wg, row, now)
    return await overview(principal)


# ---------------------------------------------------------------------------
# User: profile
# ---------------------------------------------------------------------------


async def choose(principal: dict, gateway_id: str, resident_ids: list[str]) -> dict:
    """Store the wanted instances. The worker creates the profile and opens only those with an active booking."""
    domain, user = _principal(principal)
    _require_waygate()
    now = base._clock()
    stamp = base._db_time(now)
    wanted = sorted(set(resident_ids))
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {reconcile.user_lock(user)})
        gateway = await _gateway(session, domain, gateway_id)
        if gateway.step in reconcile.DELETE_STEPS:
            raise error(409, "gateway_deleting")
        row = await session.scalar(
            select(GpuVpnProfile)
            .where(GpuVpnProfile.gateway_id == gateway_id, GpuVpnProfile.user_id == user)
            .with_for_update()
        )
        bookings = await _bookings(session, domain, user, now)
        kept = set(row.resident_ids) if row is not None else set()
        for resident_id in wanted:
            vpn = await session.get(GpuResidentVpn, resident_id)
            if (
                vpn is None
                or not vpn.enabled
                or (vpn.domain_id, vpn.project_id, vpn.network_id) != (domain, gateway.project_id, gateway.network_id)
            ):
                raise HTTPException(404, "gpu_resident_not_found")
            # A choice made during an earlier booking stays, so the same file works for the next one.
            if resident_id not in bookings and resident_id not in kept:
                raise error(409, "reservation_required")
        if row is None:
            session.add(reconcile.new_profile(gateway_id, user, wanted, stamp))
        else:
            row.resident_ids = wanted
            if row.last_error_code == "gpu_vpn_owner_not_eligible":
                row.step, row.step_at, row.last_error_code = "create", stamp, None
            row.revision += 1
            row.updated_at = stamp
        await session.commit()
    return await overview(principal)


async def include_booking(session, booking: GpuReservation, now: datetime) -> None:
    """Add a newly booked private instance to its owner's existing profile, inside the booking's transaction.

    Without a profile nothing is needed: the worker creates one that covers every open booking.
    """
    if not get_settings().service_waygate_enabled:
        return
    vpn = await session.get(GpuResidentVpn, booking.resident_id)
    if vpn is None or not vpn.private_only or not vpn.network_id:
        return
    await base._lock_profiles(session, booking.domain_id, {reconcile.user_lock(booking.user_id)})
    row = await session.scalar(
        select(GpuVpnProfile)
        .where(
            GpuVpnProfile.user_id == booking.user_id,
            GpuVpnProfile.gateway_id.in_(
                select(GpuVpnGateway.id).where(
                    GpuVpnGateway.domain_id == booking.domain_id,
                    GpuVpnGateway.project_id == vpn.project_id,
                    GpuVpnGateway.network_id == vpn.network_id,
                )
            ),
        )
        .with_for_update()
    )
    if row is not None and booking.resident_id not in row.resident_ids:
        row.resident_ids = sorted({*row.resident_ids, booking.resident_id})
        row.revision += 1
        row.updated_at = base._db_time(now)


async def _own_profile(session, domain: str, user: str, gateway_id: str, *, lock: bool = False):
    gateway = await _gateway(session, domain, gateway_id)
    query = select(GpuVpnProfile).where(GpuVpnProfile.gateway_id == gateway_id, GpuVpnProfile.user_id == user)
    row = await session.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise error(404, "profile_not_found")
    return gateway, row


async def reissue(principal: dict, gateway_id: str) -> dict:
    """Replace the user's key. The worker deletes the old client first, so the old file stops working."""
    domain, user = _principal(principal)
    _require_waygate()
    stamp = base._db_time(base._clock())
    async with base._storage() as session:
        _, row = await _own_profile(session, domain, user, gateway_id, lock=True)
        if row.step != "replace":
            row.step, row.step_at = "replace", stamp
            row.generation += 1
        row.client_id = row.last_error_code = None
        row.issued_addresses = None
        row.revision += 1
        row.updated_at = stamp
        await session.commit()
    return await overview(principal)


_ALLOWED_IPS = re.compile(r"^AllowedIPs[ \t]*=[ \t]*(.*)$", re.MULTILINE)


def _route_file(config: str, tunnel_cidr: str, addresses: list[str]) -> str:
    """Route only the gateway itself and the chosen instances, including ones whose booking starts later.

    AllowedIPs in the file is convenience: the gateway's own policy decides what is reachable.
    """
    lines = _ALLOWED_IPS.findall(config)
    if len(lines) != 1:
        raise error(502, "configuration_invalid")
    tunnel = ip_network(tunnel_cidr, strict=False)
    keep = []
    for raw in filter(None, (part.strip() for part in lines[0].split(","))):
        network = ip_network(raw, strict=False)
        if network.version == tunnel.version and network.prefixlen == 32 and network.subnet_of(tunnel):
            keep.append(str(network))
    routes = [*keep, *(f"{address}/32" for address in sorted(addresses))]
    return _ALLOWED_IPS.sub(f"AllowedIPs = {', '.join(routes)}", config)


async def configuration(principal: dict, gateway_id: str) -> dict:
    """Read the file with the user's own token and return it once. It is never stored or logged.

    A second copy needs ``reissue``, which replaces the key and invalidates the first one.
    """
    domain, user = _principal(principal)
    _require_waygate()
    async with base._storage() as session:
        gateway, row = await _own_profile(session, domain, user, gateway_id)
        bookings = await _bookings(session, domain, user, base._clock())
        vpns = [await session.get(GpuResidentVpn, key) for key in row.resident_ids]
    addresses = sorted(
        {
            vpn.address
            for vpn in vpns
            if vpn is not None
            and vpn.enabled
            and vpn.address
            and (vpn.project_id, vpn.network_id) == (gateway.project_id, gateway.network_id)
        }
    )
    if row.issued_addresses is not None:
        raise error(409, "already_issued")
    if _gateway_state(gateway) == "unsupported":
        raise error(409, "destination_policy_unsupported")
    if (
        _gateway_state(gateway) != "ready"
        or row.step != "ready"
        or not row.client_id
        or not addresses
        or not any(key in bookings for key in row.resident_ids)
    ):
        raise error(409, "profile_not_ready")
    wg = await _own_waygate(principal, gateway.project_id)
    try:
        server = await wg.server(gateway.server_id)
        clients = await wg.clients(gateway.server_id)
        client = next((item for item in clients if str(item.get("id")) == row.client_id), None)
        if server is None or client is None or client.get("owner_user_id") != user:
            raise error(409, "profile_not_ready")
        if server.get("supports_destination_policy") is not True or client.get("allowed_destinations") is None:
            # Never hand out a profile whose reach is decided only by the file.
            raise error(409, "destination_policy_unsupported")
        if not reconcile.enforcing(await wg.diagnostics(gateway.server_id)):
            # The support flag outlives an agent that stopped or fails to apply its rules.
            raise error(409, "enforcement_unconfirmed")
        config = await wg.client_config(gateway.server_id, row.client_id)
        config = _route_file(config, str(server.get("tunnel_cidr")), addresses)
    except Rejected as exc:
        raise error(403 if exc.status == 403 else 409, "download_refused") from None
    except (Unknown, ValueError):
        raise error(503, "waygate_unavailable") from None
    if not await reconcile.save(row, base._clock(), issued_addresses=addresses):
        # Another request took the only copy, or a reissue or new selection won the race.
        raise error(409, "changed")
    # wg-quick on Linux allows at most 15 characters before ".conf".
    return {"filename": f"agvpn-{gateway.id[:8]}.conf", "config": config}
