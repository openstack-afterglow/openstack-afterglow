"""SSH keys that the owner of a resident booking adds after it was made.

Whoever cannot get into the server cannot add a key there either, so Afterglow's management account does it. The keys
are stored with the booking first. If its account is not open yet, the grant that opens it writes them. Otherwise the
worker that also applies extensions writes them, and tries again until that worked or the booking ends. Every grant
writes the whole key file, so added keys expire and are withdrawn like the ones the booking was made with.

Several workers may write the file at the same time, and one of them may have read the booking before a key was added.
``writing`` surrounds each of these writes: the keys count as installed only when no older set can be in the file.
"""

from __future__ import annotations

import base64
from contextlib import asynccontextmanager
from typing import Any

from fastapi import HTTPException

from app.models.db import GpuReservation
from app.models.gpu_reservations import ResidentAccessKey, ssh_key_identity
from app.services import gpu_booking_access_window as access_window
from app.services import gpu_github_keys, identity_roles
from app.services import gpu_reservations as base

MAX_KEYS = 40  # One GitHub account alone may have 30.
FIELD = gpu_github_keys.ADDED


def waiting(row: GpuReservation) -> bool:
    """The account is open on the server, but not known to accept every key of the booking."""
    added = gpu_github_keys.added(row)
    return added is not None and added["state"] != "applied" and gpu_github_keys.account_open(row)


def _require_open(row: GpuReservation) -> None:
    if row.mode != "resident":
        raise HTTPException(409, "gpu_booking_keys_resident_only")
    if row.status not in {*base._EDITABLE, "active"} or row.ends_at <= base._db_time(base._clock()):
        raise HTTPException(409, "gpu_booking_keys_ended")


def _is_key(line: str) -> bool:
    """Whether the data of a key is of the type it names. sshd would ignore any other line without a word."""
    kind, data = line.split()[:2]
    try:
        blob = base64.b64decode(data, validate=True)
    except ValueError:
        return False
    return blob.startswith(len(kind).to_bytes(4, "big") + kind.encode())


async def _resolve(conn, principal: dict, request: ResidentAccessKey) -> tuple[list[str], dict[str, Any]]:
    from app.services import gpu_resident

    if request.github_username:
        found = await gpu_github_keys.at_booking(principal, request.github_username, None)
        return found["keys"], {"source": "github", "github_login": found["login"]}
    source = "pasted" if request.ssh_public_key else "saved"
    key = await gpu_resident._resolve_key(conn, principal, request)
    if not _is_key(key):
        raise HTTPException(422, "gpu_reservation_key_invalid")
    return [key], {"source": source}


@identity_roles._complete_mutation
async def add(conn, principal: dict, reservation_id: str, request: ResidentAccessKey) -> dict[str, Any]:
    """Add keys to the caller's own booking. ``ssh_access.update`` of the reply says whether they already work."""
    from app.services import gpu_resident

    project_id, domain_id, user_id = gpu_resident._scope(principal)
    row = await base._read_reservation(reservation_id)
    if not base._owned_by(row, project_id, domain_id, user_id):
        raise HTTPException(404, "gpu_reservation_not_found")
    await base._verify_project_writer(project_id, user_id)
    _require_open(row)
    keys, origin = await _resolve(conn, principal, request)
    async with base._storage() as session:
        row = await session.get(GpuReservation, reservation_id, with_for_update=True, populate_existing=True)
        if not base._owned_by(row, project_id, domain_id, user_id):
            raise HTTPException(404, "gpu_reservation_not_found")
        _require_open(row)
        now = base._clock()
        known = {line.split()[1] for line in gpu_github_keys.granted_keys(row).splitlines()}
        fresh = {line.split()[1]: line for line in keys}
        fresh = {data: line for data, line in fresh.items() if data not in known}
        if fresh:  # Otherwise a repeated request, and what it asked for is on its way or done.
            if len(known) + len(fresh) > MAX_KEYS:
                raise HTTPException(409, "gpu_booking_key_limit")
            before = gpu_github_keys.added(row) or {"keys": [], "stale": 0}
            entries = [{"public_key": line, **origin, "added_at": base._iso(now)} for line in fresh.values()]
            row.instance_request = {
                **row.instance_request,
                FIELD: {**before, "keys": [*before["keys"], *entries], "state": "pending", "error_code": None},
            }
            # The revision stays: an edit keeps the added keys, and a grant that did not see them is noticed.
            fingerprints = [ssh_key_identity(line)[2] for line in fresh.values()]
            base._log_booking_change(session, principal, row, "add_key", {**origin, "fingerprints": fingerprints})
            await session.commit()
        return base._dto(row, project_id=project_id, domain_id=domain_id, user_id=user_id, now=now)


async def _settle(reservation_id: str, ticket: int | None, keys: str, *, written: bool) -> None:
    async with base._storage() as session:
        row = await session.get(GpuReservation, reservation_id, with_for_update=True, populate_existing=True)
        value = gpu_github_keys.added(row) if row is not None else None
        if value is None:
            return
        if keys != gpu_github_keys.granted_keys(row):
            # Older keys may be in the file now, whatever another worker is about to report.
            changed = {**value, "state": "pending", "stale": value["stale"] + 1}
        elif written and value["stale"] == ticket:
            changed = {**value, "state": "applied", "error_code": None}
        else:
            return
        if changed != value:
            row.instance_request = {**row.instance_request, FIELD: changed}
            await session.commit()


@asynccontextmanager
async def writing(reservation_id: str, keys: str):
    """Surrounds a write of ``keys`` to the server and records whether the added ones are in place after it."""
    row = await base._read_reservation(reservation_id)
    value = gpu_github_keys.added(row) if row is not None else None
    ticket = value["stale"] if value else None
    try:
        yield
    except Exception:
        await _settle(reservation_id, ticket, keys, written=False)
        raise
    await _settle(reservation_id, ticket, keys, written=True)


async def record_failure(reservation_id: str, error_code: str) -> bool:
    """Note why the last attempt failed; return whether that is new."""
    async with base._storage() as session:
        row = await session.get(GpuReservation, reservation_id, with_for_update=True, populate_existing=True)
        if row is None or not waiting(row):
            return False
        value = gpu_github_keys.added(row)
        if value["error_code"] == error_code:
            return False
        row.instance_request = {**row.instance_request, FIELD: {**value, "error_code": error_code}}
        await session.commit()
        return True


def open_early(row: GpuReservation) -> bool:
    return row.status in base._EDITABLE and access_window.held_pre(row)


async def install_early(resident, row: GpuReservation) -> str | None:
    """Write the keys of an account that is open before its booking starts."""
    from app.services import gpu_resident, gpu_resident_ssh

    keys = gpu_github_keys.granted_keys(row)
    try:
        async with writing(row.reservation_id, keys):
            await gpu_resident_ssh.grant_pre_access(
                resident,
                resident.floating_ip,
                row.reservation_id,
                row.access_user,
                keys,
                row.starts_at,
                gpu_indices=gpu_resident._chosen_gpus(row, resident),
            )
    except gpu_resident_ssh.ManagementSshError as exc:
        if str(exc) == gpu_resident_ssh.PRE_ACCESS_UNVERIFIED:
            # The server closed the early login instead; the booking itself is not concerned.
            await gpu_resident._record_pre(row, base._clock(), str(exc), exc.limit_observation)
        return str(exc)
    return None
