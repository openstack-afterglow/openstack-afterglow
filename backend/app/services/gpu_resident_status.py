"""What is really happening to each resident GPU instance, for managers and for the progress card.

The worker writes a resident row only when something changes, so the row alone cannot tell a healthy instance from one
that nobody has looked at for an hour. The worker therefore notes every completed check in the cache. A missing or old
note is reported as such and never as healthy.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select

from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_resident_resize import GpuResidentResize
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan
from app.models.gpu_vpn import GpuResidentVpn, GpuVpnGateway
from app.services import (
    cache,
    gpu_external_policy,
    gpu_management,
    gpu_resident_capabilities,
    gpu_resident_power,
    gpu_resident_ssh,
    gpu_vpn,
    reservation_compute,
)
from app.services import gpu_booking_access_window as access_window
from app.services import gpu_reservations as base

_logger = logging.getLogger(__name__)

# The worker looks at every instance about twice a minute; unreachable guests can make one pass much slower.
STALE_AFTER = timedelta(minutes=5)
_CHECK_TTL_SECONDS = 7 * 24 * 3600
_SSH_ERRORS = frozenset(
    {
        gpu_resident_ssh.UNAVAILABLE,
        gpu_resident_ssh.HOST_KEY_MISMATCH,
        gpu_resident_ssh.CONFIG_UNSUPPORTED,
        gpu_resident_ssh.CONFIG_INVALID,
        gpu_management.ADDRESS_UNREACHABLE,
        gpu_management.UNCONFIGURED,
        "gpu_resident_private_address_unreachable",
        "gpu_resident_ssh_port_closed",
        gpu_resident_ssh.UNREACHABLE,
        gpu_resident_ssh.LOGIN_FAILED,
        gpu_resident_ssh.SUDO_REFUSED,
        *gpu_external_policy.CODES,
    }
)
_ADDRESS_ERRORS = frozenset(
    {
        gpu_management.ADDRESS_UNAVAILABLE,
        gpu_management.GROUP_OPEN,
        gpu_management.UNROUTED,
        "gpu_resident_no_reachable_address",
    }
)
_LOAN_DONE = frozenset({"returned", "refused"})


def _check_key(resident_id: str) -> str:
    return f"afterglow:gpu-resident:check:{resident_id}"


async def record_check(resident_id: str, *, completed: bool) -> None:
    """Note that the worker just looked at an instance. A cache failure must never stop the worker."""
    try:
        backend = cache.get_backend()
        note = await _read_check(resident_id)
        now = datetime.now(UTC).isoformat()
        note["attempted_at"] = now
        if completed:
            note["checked_at"] = now
        await backend.set(_check_key(resident_id), json.dumps(note), _CHECK_TTL_SECONDS)
    except Exception:
        _logger.warning("GPU resident check time could not be stored (resident=%s)", resident_id, exc_info=True)


async def _read_check(resident_id: str) -> dict[str, str]:
    try:
        stored = await cache.get_backend().get(_check_key(resident_id))
        note = json.loads(stored) if stored else {}
        return {key: note[key] for key in ("attempted_at", "checked_at") if isinstance(note.get(key), str)}
    except Exception:
        return {}


def _check_dto(row: GpuResidentInstance, note: dict[str, str], now: datetime) -> dict[str, Any]:
    try:
        checked = datetime.fromisoformat(note["checked_at"])
        stale = now - checked > STALE_AFTER
    except (KeyError, ValueError, TypeError):
        return {"checked_at": None, "state": "stopped" if row.status == "error" else "unknown"}
    # The worker leaves an instance in "error" alone, so its last check is history rather than the current state.
    state = "stopped" if row.status == "error" else "stale" if stale else "current"
    return {"checked_at": base._iso(checked), "state": state}


def phase(row: GpuResidentInstance) -> str:
    """The step this instance is at, derived from the stored state only."""
    if row.status in {"ready", "resizing", *gpu_resident_power.SWITCHED, *gpu_resident_capabilities.LEAVING}:
        return row.status
    if not row.instance_id:
        return "queued" if row.status == "pending" else "creating"
    if row.last_error_code in _SSH_ERRORS:
        return "ssh"
    if row.last_error_code in _ADDRESS_ERRORS:
        return "address"
    return "booting"


def _ssh_state(row: GpuResidentInstance, check: dict[str, Any]) -> str:
    if row.status in gpu_resident_power.SWITCHED:
        return "off"
    if row.instance_id and row.last_error_code in _SSH_ERRORS:
        return "failed"
    if row.status == "ready":
        # Readiness always follows a successful login, but only a recent check says it still works.
        return "ok" if check["state"] == "current" else "unknown"
    if row.status in {"pending", "provisioning", "starting"}:
        return "waiting"
    return "unknown"


def _booking_dto(row: GpuReservation) -> dict[str, Any]:
    return {
        "reservation_id": row.reservation_id,
        "user": row.access_user,
        "status": row.status,
        "gpu_indices": row.gpu_indices,
        "starts_at": base._iso(row.starts_at),
        "ends_at": base._iso(row.ends_at),
    }


async def _by_resident(session, model, ids: list[str]) -> dict[str, list]:
    grouped: dict[str, list] = {}
    for row in await session.scalars(select(model).where(model.resident_id.in_(ids or [""]))):
        grouped.setdefault(row.resident_id, []).append(row)
    return grouped


async def manager_status(principal: dict) -> dict[str, Any]:
    """Every resident instance of the domain. Callers must already be proven domain managers."""
    from app.services import gpu_resident

    _, domain_id, _ = gpu_resident._scope(principal)
    now = base._clock()
    stamp = base._db_time(now)
    async with base._storage() as session:
        rows = (
            await session.scalars(
                select(GpuResidentInstance)
                .where(GpuResidentInstance.domain_id == domain_id)
                .order_by(GpuResidentInstance.name)
            )
        ).all()
        ids = [row.resident_id for row in rows]
        bookings: dict[str, list[GpuReservation]] = {}
        for booking in await session.scalars(
            select(GpuReservation)
            .where(
                GpuReservation.resident_id.in_(ids or [""]),
                GpuReservation.status.in_(base._HELD),
                GpuReservation.ends_at > stamp,
            )
            .order_by(GpuReservation.starts_at, GpuReservation.reservation_id)
        ):
            bookings.setdefault(booking.resident_id, []).append(booking)
        resizes = await _by_resident(session, GpuResidentResize, ids)
        volumes = await _by_resident(session, GpuResidentVolume, ids)
        loans = await _by_resident(session, GpuResidentVolumeLoan, ids)
        vpns = await _by_resident(session, GpuResidentVpn, ids)
        gateways = {
            (gateway.project_id, gateway.network_id): gateway
            for gateway in await session.scalars(select(GpuVpnGateway).where(GpuVpnGateway.domain_id == domain_id))
        }

    async def dto(row: GpuResidentInstance) -> dict[str, Any]:
        check = _check_dto(row, await _read_check(row.resident_id), now)
        held = bookings.get(row.resident_id, [])
        resize = next(iter(resizes.get(row.resident_id, [])), None)
        owned = volumes.get(row.resident_id, [])
        borrowed = [loan for loan in loans.get(row.resident_id, []) if loan.step not in _LOAN_DONE]
        vpn = next(iter(vpns.get(row.resident_id, [])), None)
        gateway = gateways.get((vpn.project_id, vpn.network_id)) if vpn is not None and vpn.enabled else None
        return {
            **gpu_resident._resident_dto(row, manager=True, vpn=vpn),
            "phase": phase(row),
            "created_at": base._iso(row.created_at),
            "changed_at": base._iso(row.updated_at),
            "check": check,
            "ssh": _ssh_state(row, check),
            "fixed_ip": row.fixed_ip,
            "access_mode": "private" if vpn is not None and vpn.private_only else "public",
            "bookings": {
                "current": [_booking_dto(item) for item in held if item.starts_at <= stamp],
                "next": next((_booking_dto(item) for item in held if item.starts_at > stamp), None),
                "count": len(held),
            },
            "resize": {"step": resize.step, "result": resize.result, "error_code": resize.error_code}
            if resize is not None
            else None,
            "volumes": {
                "total": len(owned) + len(borrowed),
                "working": sum(item.status == "working" for item in owned)
                + sum(loan.step != "mounted" and loan.last_error_code is None for loan in borrowed),
                "failed": sum(bool(item.last_error_code) for item in [*owned, *borrowed]),
            },
            "vpn": {
                "enabled": vpn is not None and vpn.enabled,
                "gateway": gpu_vpn._gateway_state(gateway) if gateway is not None else None,
                "last_error_code": gateway.last_error_code if gateway is not None else None,
            },
        }

    return {"observed_at": base._iso(now), "residents": [await dto(row) for row in rows]}


async def own_reservation(principal: dict, reservation_id: str) -> dict[str, Any]:
    """One booking of the caller, so the progress card does not read every booking of the domain."""
    from app.services import gpu_resident

    project_id, domain_id, user_id = gpu_resident._scope(principal)
    now = base._clock()
    async with base._storage() as session:
        row = await session.get(GpuReservation, reservation_id)
        if not base._owned_by(row, project_id, domain_id, user_id):
            raise HTTPException(404, "gpu_reservation_not_found")
        ends_at = base.shown_end(row, await base.cancel_times(session, [row]))
        if ends_at is None:
            raise HTTPException(404, "gpu_reservation_not_found")
        vpn = await session.get(GpuResidentVpn, row.resident_id) if row.resident_id else None
        return {
            **base._dto(row, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now, ends_at=ends_at),
            "vpn_required": vpn is not None and vpn.private_only,
        }


_BOOKING_NOTICE_LIMIT = 16  # Above the normal limit of six open bookings per user.
_BOOKING_NOTICE_WINDOW = timedelta(hours=1)


async def my_current_and_upcoming(principal: dict, *, include_future: bool = False) -> dict[str, Any]:
    """Read owned bookings in the current scope; the console notice has a one-hour window."""
    from app.services import gpu_resident

    project_id, domain_id, user_id = gpu_resident._scope(principal)
    now = base._clock()
    window = () if include_future else (GpuReservation.starts_at <= base._db_time(now + _BOOKING_NOTICE_WINDOW),)

    stamp = base._db_time(now)
    async with base._storage() as session:
        rows = await session.execute(
            select(GpuReservation, GpuResidentVpn.private_only, GpuResidentInstance.name)
            .outerjoin(GpuResidentInstance, GpuResidentInstance.resident_id == GpuReservation.resident_id)
            .outerjoin(GpuResidentVpn, GpuResidentVpn.resident_id == GpuReservation.resident_id)
            .where(
                base._owned_scope(project_id, domain_id, user_id),
                access_window.may_log_in(stamp),
                *window,
            )
            .order_by(GpuReservation.starts_at, GpuReservation.reservation_id)
            .limit(_BOOKING_NOTICE_LIMIT)
        )
        items = []
        for row, private_only, instance_name in rows:
            if row.status in base._ENDED and not access_window.open_post(row, stamp):
                continue
            # Do not suggest that access is ready before the worker opens it.
            window = access_window.login_window(row, now)
            ready = (row.status == "active" and row.starts_at <= stamp) or window["phase"] in {"pre", "post"}
            access = base._access_dto(row, now) if ready else None
            items.append(
                {
                    "reservation_id": row.reservation_id,
                    "instance_name": instance_name,
                    "starts_at": base._iso(row.starts_at),
                    "ends_at": base._iso(row.ends_at),
                    "gpu_profile": row.gpu_profile,
                    "gpu_count": row.gpu_count,
                    **({"status": row.status} if include_future else {}),
                    "compute": reservation_compute.size(row.instance_request),
                    "ssh_command": access["command"] if access else None,
                    "access": {k: access[k] for k in ("user", "host", "command")} if access else None,
                    "vpn_required": bool(private_only),
                    **({"login_window": window} if window else {}),
                }
            )
    return {"items": items}
