"""Reconcile reservation VPN gateways and profiles with Waygate.

Every create is preceded by a committed ``*_pending`` step and uses a name derived from our own row ID, so a crash or
an ambiguous reply is resolved by looking for that name. Waygate refuses gateway and network writes made through a
trust, so the worker only observes gateways; requests carrying a project member's own token (``own_token=True``) advance
them. Profiles are changed with the resident delegation.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_vpn import GpuResidentVpn, GpuVpnGateway, GpuVpnProfile
from app.services import gpu_booking_access_window as access_window
from app.services import gpu_reservations as base
from app.services import gpu_resident_capabilities, space_policy
from app.services.gpu_vpn_waygate import Rejected, Unknown, Waygate
from app.services.work_dispatcher import DispatcherUnavailable, checkpoint, run_native

LOG = logging.getLogger(__name__)
SETTLE = timedelta(minutes=2)
SSH_PORT = 22
DELETE_STEPS = ("delete_pending", "deleting")
WITHDRAWAL_UNCONFIRMED = "gpu_vpn_withdrawal_unconfirmed"
ENFORCEMENT_UNCONFIRMED = "gpu_vpn_enforcement_unconfirmed"
_CLOCK_MARGIN = timedelta(seconds=5)


def gateway_prefix(row: GpuVpnGateway) -> str:
    return f"afterglow-gpu-{row.id.replace('-', '')}-g"


def profile_prefix(row: GpuVpnProfile) -> str:
    return f"afterglow-vpn-{row.id.replace('-', '')}-g"


async def save(row, now: datetime, **changes) -> bool:
    """Compare-and-swap one row. A concurrent change wins and stops this pass."""
    await checkpoint()
    stamp = base._db_time(now)
    async with base._storage() as session:
        current = await session.get(type(row), row.id, with_for_update=True)
        if current is None or current.revision != row.revision:
            return False
        if "step" in changes:
            changes["step_at"] = stamp
        if any(getattr(current, key) != value for key, value in changes.items()):
            changes.update(revision=row.revision + 1, updated_at=stamp)
            model = type(row)
            # The revision in the condition makes this atomic by itself: a one-time download depends on it.
            written = await session.execute(
                update(model).where(model.id == row.id, model.revision == row.revision).values(**changes)
            )
            if written.rowcount != 1:
                return False
            await session.commit()
            for key, value in changes.items():
                setattr(row, key, value)
    return True


def settled(row, now: datetime) -> bool:
    return base._db_time(now) - row.step_at >= SETTLE


# ---------------------------------------------------------------------------
# Gateways
# ---------------------------------------------------------------------------


def _refusal(exc: Rejected) -> str:
    return "gpu_vpn_gateway_forbidden" if exc.status in {401, 403} else "gpu_vpn_gateway_rejected"


async def advance_gateway(wg: Waygate, row: GpuVpnGateway, now: datetime, *, own_token: bool) -> None:
    try:
        # Bounded: one pass walks at most from a failed gateway to a new attachment.
        for _ in range(8):
            if not await _gateway_step(wg, row, now, own_token):
                return
    except Unknown:
        return  # The committed step says what to observe next time.
    except Rejected as exc:
        # A definite refusal changed nothing: return to the retryable step and show why.
        if row.step.endswith("_pending"):
            await save(row, now, step=row.step.removesuffix("_pending"), last_error_code=_refusal(exc))
        else:
            await save(row, now, last_error_code=_refusal(exc))


async def _gateway_step(wg: Waygate, row: GpuVpnGateway, now: datetime, own_token: bool) -> bool:
    """Do one step; return whether to look at the next one now."""
    if row.step in DELETE_STEPS or (row.step in {"create", "failed"} and not own_token):
        return False

    if row.step in {"create", "create_pending"}:
        name = f"{gateway_prefix(row)}{row.generation}"
        server = next((item for item in await wg.servers() if item.get("name") == name), None)
        if server is None:
            if row.step == "create_pending" and not settled(row, now):
                return False
            if not own_token:
                await save(row, now, step="create", last_error_code="gpu_vpn_gateway_unconfirmed")
                return False
            if not await save(row, now, step="create_pending", last_error_code=None):
                return False
            server = await wg.create_server(name)
        return await save(row, now, step="provisioning", server_id=str(server["id"]), last_error_code=None)

    if row.step == "failed":
        server = await wg.server(row.server_id) if row.server_id else None
        if server is not None:
            if not str(server.get("name", "")).startswith(gateway_prefix(row)):
                await save(row, now, last_error_code="gpu_vpn_gateway_identity_unverified")
                return False
            if server.get("status") != "DELETING":
                await wg.delete_server(row.server_id)
            if await wg.server(row.server_id) is not None:
                # Its VM may still pass traffic. Forgetting it now would leave access that nobody closes.
                await save(row, now, last_error_code="gpu_vpn_gateway_removing")
                return False
        return await _restart_gateway(row, now)

    server = await wg.server(row.server_id) if row.server_id else None
    if server is None:
        await save(row, now, step="failed", policy_supported=None, last_error_code="gpu_vpn_gateway_missing")
        return False
    status = server.get("status")
    if status in {"ERROR", "DELETING", "DELETED"}:
        await save(row, now, step="failed", policy_supported=None, last_error_code="gpu_vpn_gateway_failed")
        return False
    if status != "ACTIVE":
        return False
    # An API without the field cannot enforce anything; null means its agent has not answered yet.
    supported = server.get("supports_destination_policy", False)
    if not await save(row, now, policy_supported=supported if isinstance(supported, bool) else None):
        return False
    if row.step == "provisioning":
        return await save(row, now, step="attach", last_error_code=None)

    networks = await wg.networks(row.server_id)
    network = next((item for item in networks if item.get("network_id") == row.network_id), None)
    state = network.get("status") if network else None
    if state == "ACTIVE":
        if row.step != "ready":
            await save(row, now, step="ready", last_error_code=None)
        else:
            # An agent without destination policies never says so: Waygate just keeps answering null. An agent that
            # stopped or cannot apply its rules leaves the last answer standing, so its own reports decide.
            silent = row.policy_supported is not False and settled(row, now)
            if silent and row.policy_supported:
                silent = not enforcing(await wg.diagnostics(row.server_id))
            await save(row, now, last_error_code=ENFORCEMENT_UNCONFIRMED if silent else None)
        return False
    if row.step == "ready":
        return await save(row, now, step="attach", last_error_code="gpu_vpn_network_detached")
    if state in {"CREATING", "DELETING"} or (row.step == "attach_pending" and not settled(row, now)):
        return False
    if not own_token:
        if row.step == "attach_pending":
            await save(row, now, step="attach", last_error_code="gpu_vpn_network_unconfirmed")
        return False
    if network is not None:
        await wg.detach(row.server_id, network["id"])
    if not await save(row, now, step="attach_pending", last_error_code=None):
        return False
    await wg.attach(row.server_id, row.network_id, row.subnet_id)
    return True


async def _restart_gateway(row: GpuVpnGateway, now: datetime) -> bool:
    """Start a new server generation. Clients died with the old one, so every profile needs a new file."""
    async with base._storage() as session:
        profiles = (await session.scalars(select(GpuVpnProfile).where(GpuVpnProfile.gateway_id == row.id))).all()
    for profile in profiles:
        # Reset profiles first: a crash here repeats the whole step from the still failed gateway.
        await save(
            profile,
            now,
            step="create",
            client_id=None,
            generation=profile.generation + 1,
            applied=[],
            issued_addresses=None,
            last_error_code=None,
        )
    return await save(
        row,
        now,
        step="create",
        server_id=None,
        generation=row.generation + 1,
        policy_supported=None,
        last_error_code=None,
    )


async def _own_servers(wg: Waygate, row: GpuVpnGateway) -> list[dict]:
    """Only servers named after this row."""
    return [item for item in await wg.servers() if str(item.get("name", "")).startswith(gateway_prefix(row))]


async def delete_gateway(wg: Waygate, row: GpuVpnGateway, now: datetime) -> None:
    """Delete our servers with a manager's own token. The wish is stored first, so a lost reply is not forgotten."""
    before = row.step
    if before not in DELETE_STEPS:
        # Only an unconfirmed create can still produce a server that is not listed yet.
        step = "delete_pending" if before == "create_pending" else "deleting"
        if not await save(row, now, step=step, last_error_code=None):
            return
    try:
        servers = await _own_servers(wg, row)
        for server in servers:
            if server.get("status") != "DELETING":
                await wg.delete_server(str(server["id"]))
        if servers:
            await save(row, now, step="deleting", last_error_code=None)
        else:
            await _forget_gateway(row, now)
    except Unknown:
        return  # The worker watches the result.
    except Rejected as exc:
        # Refused for good, so the gateway keeps serving; an unconfirmed create stays marked for deletion.
        back = before if before not in {*DELETE_STEPS, "create_pending"} else row.step
        await save(row, now, step=back, last_error_code=_refusal(exc))


async def observe_deletion(wg: Waygate, row: GpuVpnGateway, now: datetime) -> bool:
    """Finish a requested deletion once Waygate no longer lists the server; return whether the row is gone."""
    try:
        servers = await _own_servers(wg, row)
    except (Unknown, Rejected):
        return False
    if not servers:
        return await _forget_gateway(row, now)
    if settled(row, now) and any(server.get("status") != "DELETING" for server in servers):
        # A delegation may not delete a gateway, so a manager has to ask again.
        await save(row, now, last_error_code="gpu_vpn_gateway_delete_unconfirmed")
    return False


async def _forget_gateway(row: GpuVpnGateway, now: datetime) -> bool:
    if row.step == "delete_pending" and not settled(row, now):
        return False  # An unconfirmed create may still appear.
    async with base._storage() as session:
        current = await session.get(GpuVpnGateway, row.id, with_for_update=True)
        if current is None or current.revision != row.revision:
            return False
        for profile in await session.scalars(select(GpuVpnProfile).where(GpuVpnProfile.gateway_id == row.id)):
            await session.delete(profile)
        await session.flush()
        await session.delete(current)
        await session.commit()
    return True


# ---------------------------------------------------------------------------
# Profiles
# ---------------------------------------------------------------------------


@dataclass
class Plan:
    """What one profile may reach now, and whether any booking still needs it."""

    destinations: list[dict] = field(default_factory=list)
    needed: bool = False


def destination(vpn: GpuResidentVpn) -> dict:
    return {"cidr": f"{vpn.address}/32", "protocol": "tcp", "ports": sorted({SSH_PORT, *(vpn.ports or [])})}


def _normal(items: list[dict] | None) -> list | None:
    if items is None:
        return None
    return sorted((i.get("cidr"), i.get("protocol"), sorted(i.get("ports") or [])) for i in items)


async def plan_profiles(session, gateway: GpuVpnGateway, now: datetime) -> dict[str, Plan]:
    """Selected instances with the owner's own active, unexpired reservation; nothing else is ever reachable."""
    stamp = base._db_time(now)
    profiles = (await session.scalars(select(GpuVpnProfile).where(GpuVpnProfile.gateway_id == gateway.id))).all()
    rows = await session.execute(
        select(GpuResidentVpn, GpuResidentInstance.status)
        .join(GpuResidentInstance, GpuResidentInstance.resident_id == GpuResidentVpn.resident_id)
        .where(
            GpuResidentVpn.domain_id == gateway.domain_id,
            GpuResidentVpn.project_id == gateway.project_id,
            GpuResidentVpn.network_id == gateway.network_id,
        )
    )
    # After an error the VM may be gone and its address may already belong to another one.
    residents = {
        vpn.resident_id: vpn
        for vpn, status in rows
        if vpn.enabled and status not in {*gpu_resident_capabilities.LEAVING, "error"}
    }
    bookings = (
        await session.scalars(
            select(GpuReservation).where(
                GpuReservation.mode == "resident",
                GpuReservation.domain_id == gateway.domain_id,
                GpuReservation.resident_id.in_(list(residents) or [""]),
                GpuReservation.user_id.in_([row.user_id for row in profiles] or [""]),
                access_window.may_log_in(stamp),
            )
        )
    ).all()
    plans = {}
    for profile in profiles:
        plan, active = Plan(), set()
        for booking in bookings:
            resident_id = booking.resident_id
            if booking.user_id != profile.user_id or resident_id not in profile.resident_ids:
                continue
            plan.needed = True
            if residents[resident_id].address and (
                (booking.status == "active" and booking.starts_at <= stamp)
                or access_window.open_pre(booking, stamp)
                or access_window.open_post(booking, stamp)
            ):
                active.add(resident_id)
        plan.destinations = [destination(residents[key]) for key in sorted(active)]
        plans[profile.id] = plan
    return plans


async def advance_profile(
    wg: Waygate, gateway: GpuVpnGateway, row: GpuVpnProfile, clients: list[dict], plan: Plan, now: datetime
) -> None:
    prefix, server_id = profile_prefix(row), gateway.server_id
    name = f"{prefix}{row.generation}"
    mine = [item for item in clients if str(item.get("name", "")).startswith(prefix)]
    client = next((item for item in mine if item["name"] == name), None)
    try:
        if any(item.get("owner_user_id") != row.user_id for item in mine):
            # Not the client this feature created. Leave it alone and never hand it out.
            if row.step != "blocked" or row.applied:
                await save(row, now, step="blocked", applied=[], last_error_code="gpu_vpn_profile_identity_unverified")
            return
        # A reissued file replaces the key: remove every earlier client before making the next one.
        for stale in mine:
            if stale is not client:
                await wg.delete_client(server_id, str(stale["id"]))
        # A pass can take long. Stamp a removal with the time after it, or an agent poll made between the start of the
        # pass and the removal would count as proof that the old key is gone.
        now = max(now, base._clock())
        if row.step == "replace" and not await save(row, now, step="create", client_id=None, last_error_code=None):
            return
        if row.step in {"create", "create_pending"}:
            if client is None:
                if row.step == "create_pending" and not settled(row, now):
                    return
                if not plan.needed or gateway.policy_supported is not True:
                    await _narrow(wg, gateway, row, [], row.step_at, now)
                    return
                if not await save(row, now, step="create_pending", last_error_code=None):
                    return
                client = await _create_client(wg, server_id, name, row, now)
                if client is None:
                    return
            if not await save(row, now, step="ready", client_id=str(client["id"]), last_error_code=None):
                return
        if client is None:
            # Someone removed it in Waygate. Its key is gone, so only the user may ask for a new file.
            if row.step == "ready" and not await save(
                row, now, step="blocked", client_id=None, last_error_code="gpu_vpn_profile_missing"
            ):
                return
            await _narrow(wg, gateway, row, [], row.step_at, now)
            return
        ready = row.step == "ready"
        await _push(wg, gateway, row, client, plan.destinations if ready else [], ready and plan.needed, now)
    except Unknown:
        return
    except Rejected:
        await save(row, now, last_error_code="gpu_vpn_profile_rejected")


async def _create_client(wg: Waygate, server_id: str, name: str, row: GpuVpnProfile, now: datetime) -> dict | None:
    try:
        return await wg.create_client(server_id, name, row.user_id)
    except Rejected as exc:
        if exc.status == 409:
            return None  # The name or tunnel address raced, or policy support changed; observe before trying again.
        # Waygate requires the owner to be an enabled member of the gateway's project.
        code = "gpu_vpn_owner_not_eligible" if exc.status == 422 else "gpu_vpn_profile_rejected"
        await save(row, now, step="blocked", last_error_code=code)
        return None


async def _push(
    wg: Waygate, gateway: GpuVpnGateway, row: GpuVpnProfile, client: dict, wanted: list, enabled: bool, now: datetime
) -> None:
    server_id, client_id = gateway.server_id, str(client["id"])
    if gateway.policy_supported is not True:
        # Without enforcement on the gateway a profile must not work at all.
        if client.get("enabled"):
            client = await wg.update_client(server_id, client_id, {"enabled": False})
        await _narrow(wg, gateway, row, [], client.get("updated_at"), now)
        return
    body: dict = {}
    if _normal(client.get("allowed_destinations")) != _normal(wanted):
        body["allowed_destinations"] = wanted
    if bool(client.get("enabled")) != enabled:
        body["enabled"] = enabled
    error = None
    if body:
        # Record the widest set this write can leave behind before sending it.
        if not await save(row, now, applied=[*wanted, *(item for item in row.applied if item not in wanted)]):
            return
        try:
            client = _stored(await wg.update_client(server_id, client_id, body), wanted, enabled)
        except Rejected as exc:
            if exc.policy_unsupported:
                client = await wg.update_client(server_id, client_id, {"enabled": False})
                wanted = []
            else:
                # The refusal kept everything as it was, including access that has ended. Close that part anyway.
                error, current = "gpu_vpn_destination_refused", _normal(client.get("allowed_destinations")) or []
                wanted = [item for item in wanted if _normal([item])[0] in current]
                if client.get("allowed_destinations") is None or len(wanted) != len(current) or "enabled" in body:
                    body = {"allowed_destinations": wanted, "enabled": enabled}
                    client = _stored(await wg.update_client(server_id, client_id, body), wanted, enabled)
    await _narrow(wg, gateway, row, wanted, client.get("updated_at"), now, error)


def _stored(client: dict, wanted: list, enabled: bool) -> dict:
    """A success that does not show the requested limits confirms nothing; the next pass tries again."""
    if _normal(client.get("allowed_destinations")) != _normal(wanted) or bool(client.get("enabled")) != enabled:
        raise Unknown
    return client


def _time(value) -> datetime | None:
    """Waygate and our own rows both keep UTC; either may leave the offset out."""
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def enforcing(seen: dict) -> bool:
    """Whether the gateway VM keeps polling and reporting, and could apply the state it fetched last."""
    outcome = (seen.get("last_status") or {}).get("diagnostics") or {}
    # A peer mismatch is normal for a moment after every change; the other verdicts mean that nobody knows.
    return seen.get("verdict") in {"ok", "peer_mismatch"} and outcome.get("reconcile_ok") is True


async def _gateway_applied(wg: Waygate, server_id: str, changed_at: datetime | None) -> bool:
    """Whether the agent fetched its state after this change and then reported that it applied it."""
    seen = await wg.diagnostics(server_id)
    fetched, reported = _time(seen.get("last_desired_state_at")), _time(seen.get("last_status_at"))
    outcome = (seen.get("last_status") or {}).get("diagnostics") or {}
    return bool(
        changed_at
        and fetched
        and reported
        and reported >= fetched > changed_at + _CLOCK_MARGIN
        and outcome.get("reconcile_ok") is True
    )


async def _narrow(
    wg: Waygate,
    gateway: GpuVpnGateway,
    row: GpuVpnProfile,
    wanted: list,
    changed_at,
    now: datetime,
    error: str | None = None,
) -> None:
    """Forget destinations that Waygate closed only when the gateway VM itself confirmed it.

    Waygate stores a change at once, but its agent applies it with the next poll. An agent that stopped would keep the
    old rules, so until then the destinations count as open and every pass looks again.
    """
    error = error or (None if row.step == "ready" else row.last_error_code)
    changed_at = _time(changed_at)
    if not {str(item) for item in _normal(row.applied)} <= {str(item) for item in _normal(wanted)}:
        try:
            confirmed = await _gateway_applied(wg, gateway.server_id, changed_at)
        except (Unknown, Rejected):
            confirmed = False
        if not confirmed:
            late = changed_at is None or now - changed_at >= SETTLE
            await save(row, now, last_error_code=WITHDRAWAL_UNCONFIRMED if late else error)
            return
    if error == WITHDRAWAL_UNCONFIRMED:
        error = None
    await save(row, now, applied=wanted, last_error_code=error)


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


async def _delegated(gateway: GpuVpnGateway) -> Waygate | None:
    """A Waygate client acting through any resident delegation in the gateway's project."""
    from app.services import gpu_resident

    async with base._storage() as session:
        residents = (
            await session.scalars(
                select(GpuResidentInstance)
                .where(
                    GpuResidentInstance.project_id == gateway.project_id,
                    GpuResidentInstance.domain_id == gateway.domain_id,
                    GpuResidentInstance.trust_id.is_not(None),
                )
                .order_by(GpuResidentInstance.resident_id)
            )
        ).all()
    for resident in residents:
        try:
            async with gpu_resident._resident_connection(resident) as conn:
                token = await run_native(conn.session.get_token)
        except DispatcherUnavailable:
            raise
        except Exception:
            LOG.warning("GPU VPN delegation unavailable (resident=%s)", resident.resident_id)
            continue
        if token:
            return Waygate(token, gateway.project_id)
    return None


def user_lock(user_id: str) -> str:
    """Serializes the changes of one user's chosen instances."""
    return f"vpn-user:{user_id[:48]}"


async def _add_booked_profiles(gateway: GpuVpnGateway, now: datetime) -> None:
    """Give everyone who booked a private instance on this network a profile without asking them to request it.

    An existing profile is left alone: its owner may have deselected an instance.
    """
    stamp = base._db_time(now)
    booked = (
        select(GpuReservation.user_id, GpuReservation.resident_id)
        .join(GpuResidentVpn, GpuResidentVpn.resident_id == GpuReservation.resident_id)
        .where(
            GpuReservation.mode == "resident",
            GpuReservation.domain_id == gateway.domain_id,
            GpuReservation.status.in_(base._HELD),
            GpuReservation.ends_at > stamp,
            GpuResidentVpn.domain_id == gateway.domain_id,
            GpuResidentVpn.project_id == gateway.project_id,
            GpuResidentVpn.network_id == gateway.network_id,
            GpuResidentVpn.private_only.is_(True),
        )
    )
    known = select(GpuVpnProfile.user_id).where(GpuVpnProfile.gateway_id == gateway.id)
    async with base._storage() as session:
        users = sorted(set(await session.scalars(booked.with_only_columns(GpuReservation.user_id))))
        users = [user for user in users if user not in set(await session.scalars(known))] if users else []
    for user in users:
        await checkpoint()
        async with base._storage() as session:
            # The same lock is held while a booking or a choice adds instances, so none of them is missed.
            await base._lock_profiles(session, gateway.domain_id, {user_lock(user)})
            rows = await session.execute(booked.where(GpuReservation.user_id == user))
            session.add(new_profile(gateway.id, user, sorted({resident_id for _, resident_id in rows}), stamp))
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()  # The user chose instances at the same moment; their choice stays.


def new_profile(gateway_id: str, user_id: str, resident_ids: list[str], stamp: datetime) -> GpuVpnProfile:
    return GpuVpnProfile(
        id=str(uuid4()),
        gateway_id=gateway_id,
        user_id=user_id,
        resident_ids=resident_ids,
        generation=1,
        step="create",
        applied=[],
        revision=1,
        created_at=stamp,
        updated_at=stamp,
        step_at=stamp,
    )


async def _one(gateway: GpuVpnGateway, now: datetime, closing: bool) -> None:
    closing = closing or not await space_policy.allows_deferred_work(gateway.domain_id)
    wg = await _delegated(gateway)
    if wg is None:
        await save(gateway, now, last_error_code="gpu_vpn_delegation_unavailable")
        return
    deleting = gateway.step in DELETE_STEPS
    if deleting:
        if await observe_deletion(wg, gateway, now):
            return
    elif not closing:
        await advance_gateway(wg, gateway, now, own_token=False)
        if gateway.step == "ready" and gateway.policy_supported is True:
            await _add_booked_profiles(gateway, now)
    async with base._storage() as session:
        profiles = (await session.scalars(select(GpuVpnProfile).where(GpuVpnProfile.gateway_id == gateway.id))).all()
        plans = {} if closing or deleting else await plan_profiles(session, gateway, now)
    if not profiles or not gateway.server_id:
        return
    clients: list[dict] | None = None
    try:
        clients = await wg.clients(gateway.server_id)
    except Unknown:
        return
    except Rejected as exc:
        if exc.status != 404:
            return
    for profile in profiles:
        if clients is None:
            await save(profile, now, applied=[])  # The gateway is gone, so nothing is reachable through it.
        else:
            await advance_profile(wg, gateway, profile, clients, plans.get(profile.id, Plan()), now)


async def tick(*, now: datetime | None = None) -> int:
    # With Waygate switched off nothing new is opened, but access opened earlier is still withdrawn.
    closing = not get_settings().service_waygate_enabled
    clock = base._clock(now)
    async with base._storage() as session:
        gateways = (await session.scalars(select(GpuVpnGateway).order_by(GpuVpnGateway.id))).all()
        if closing and gateways:
            rows = await session.execute(select(GpuVpnProfile.gateway_id, GpuVpnProfile.applied))
            still_open = {gateway_id for gateway_id, applied in rows if applied}
            gateways = [gateway for gateway in gateways if gateway.id in still_open]
    for offset in range(0, len(gateways), 4):
        batch = gateways[offset : offset + 4]
        results = await asyncio.gather(*(_one(gateway, clock, closing) for gateway in batch), return_exceptions=True)
        for gateway, result in zip(batch, results, strict=True):
            if isinstance(result, (DispatcherUnavailable, asyncio.CancelledError)):
                raise result
            if isinstance(result, BaseException):
                # The exception may hold a request; its type is enough to investigate.
                LOG.warning("GPU VPN step failed (gateway=%s, error=%s)", gateway.id, type(result).__name__)
    return len(gateways)
