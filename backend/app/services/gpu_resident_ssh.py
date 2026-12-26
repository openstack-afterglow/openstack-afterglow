"""Domain-scoped resident VM SSH credentials and key-only access changes."""

from __future__ import annotations

import asyncio
import hashlib
import re
import shlex
from datetime import UTC, datetime
from ipaddress import ip_address
from uuid import UUID

import asyncssh
from afterglow_crypto import aesgcm
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.db import GpuResidentInstance, GpuResidentManagementKey
from app.models.gpu_reservations import normalize_ssh_public_keys
from app.services import gpu_access, k3s_crypto
from app.services import gpu_reservations as base
from app.services.gpu_resident_access_guest import ACCESS_SCRIPT

UNAVAILABLE = "gpu_resident_management_ssh_unavailable"
HOST_KEY_MISMATCH = "gpu_resident_host_key_mismatch"

CONFIG_UNSUPPORTED = "gpu_resident_ssh_config_unsupported"
CONFIG_INVALID = "gpu_resident_ssh_config_invalid"
PROCESSES_REMAIN = "gpu_resident_processes_remain"
_ACCESS_FAILURES = {64: CONFIG_UNSUPPORTED, 66: CONFIG_INVALID, 75: PROCESSES_REMAIN}
_GRANT_AGAIN = 65
# Ending a booking gives its programs five seconds and may wait for another change of accounts on the same guest.
_ACCESS_TIMEOUT = 75


class ManagementSshError(Exception):
    """A safe status code; never carry credentials or guest command output."""


def management_account(domain_id: str) -> str:
    return "agm_" + hashlib.sha256(domain_id.encode()).hexdigest()[:10]


def _encryption_domain(domain_id: str) -> bytes:
    return b"gpu_resident_management_ssh:" + domain_id.encode()


async def ensure_management_key(domain_id: str) -> str:
    async with base._storage() as session:
        public_key = await ensure_management_key_in_transaction(session, domain_id)
        await session.commit()
        return public_key


async def ensure_management_key_in_transaction(session, domain_id: str) -> str:
    """Create the key on first use; on a concurrent insert keep the stored winner."""
    row = await session.get(GpuResidentManagementKey, domain_id)
    if row is not None:
        return row.public_key
    try:
        key = asyncssh.generate_private_key("ssh-ed25519")
        public_key = key.export_public_key().decode().strip()
        encrypted = aesgcm.encrypt(
            k3s_crypto._get_key(), _encryption_domain(domain_id), key.export_private_key().decode()
        )
    except (ValueError, asyncssh.Error):
        raise HTTPException(503, UNAVAILABLE) from None
    try:
        async with session.begin_nested():
            session.add(
                GpuResidentManagementKey(domain_id=domain_id, public_key=public_key, encrypted_private_key=encrypted)
            )
    except IntegrityError:
        # In MySQL REPEATABLE READ, a locking read sees a later committed winner.
        winner = await session.scalar(
            select(GpuResidentManagementKey.public_key)
            .where(GpuResidentManagementKey.domain_id == domain_id)
            .with_for_update()
        )
        if winner is None:
            raise
        return winner
    return public_key


async def _private_key(domain_id: str):
    async with base._storage() as session:
        row = await session.get(GpuResidentManagementKey, domain_id)
        if row is None or not row.encrypted_private_key.startswith(k3s_crypto._V3_PREFIX):
            raise ManagementSshError(UNAVAILABLE)
        plaintext = aesgcm.decrypt(k3s_crypto._get_key(), _encryption_domain(domain_id), row.encrypted_private_key)
        key = asyncssh.import_private_key(plaintext)
        if key.export_public_key().decode().strip() != row.public_key:
            raise ManagementSshError(UNAVAILABLE)
        return key


class _HostKeyPolicy(asyncssh.SSHClient):
    def __init__(self, expected: str | None):
        self.expected = expected
        self.accepted: str | None = None
        self.mismatch = False

    def validate_host_public_key(self, host, addr, port, key):
        presented = key.export_public_key().decode().strip()
        self.mismatch = self.expected is not None and self.expected != presented
        if self.mismatch or len(presented) > 1024:
            return False
        self.accepted = presented
        return True


async def _run(
    resident: GpuResidentInstance,
    address: str,
    command: str,
    *,
    stdin: str = "",
    return_status: bool = False,
    limit: int = 12,
    capture: int = 0,
) -> str | int | tuple[int, bytes]:
    policy = _HostKeyPolicy(resident.ssh_host_key)
    try:
        host = str(ip_address(address))
        async with asyncio.timeout(12) as deadline:
            key = await _private_key(resident.domain_id)
            async with asyncssh.connect(
                host,
                username=resident.ssh_user,
                client_keys=[key],
                client_factory=lambda: policy,
                known_hosts=([], [], []),
                server_host_key_algs="default",
                preferred_auth="publickey",
                agent_path=None,
                config=None,
            ) as connection:
                # An unreachable guest fails early; only the command itself may take longer.
                deadline.reschedule(asyncio.get_running_loop().time() + limit)
                if capture:
                    captured = await _capture(connection, command, stdin, capture)
                    return captured if policy.accepted is not None else (-1, b"")
                # Do not buffer guest-controlled output or log any command payload.
                result = await connection.run(
                    command, input=stdin, stdout=asyncssh.DEVNULL, stderr=asyncssh.DEVNULL, check=not return_status
                )
        if policy.accepted is not None:
            if return_status and result.exit_status is not None and result.exit_status >= 0:
                return result.exit_status
            if not return_status:
                return policy.accepted
    except (asyncssh.Error, ValueError, OSError, HTTPException):
        pass
    raise ManagementSshError(HOST_KEY_MISMATCH if policy.mismatch else UNAVAILABLE)


async def _capture(connection, command: str, stdin: str, limit: int) -> tuple[int, bytes]:
    """Read at most ``limit`` bytes; a guest that prints more is refused instead of filling our memory."""
    async with connection.create_process(command, encoding=None, stderr=asyncssh.DEVNULL) as process:
        process.stdin.write(stdin.encode())
        process.stdin.write_eof()
        output = bytearray()
        while chunk := await process.stdout.read(65536):
            output += chunk
            if len(output) > limit:
                raise ValueError("guest output is too long")
        await process.wait_closed()
        if process.exit_status is None or process.exit_status < 0:
            raise ValueError("guest command has no exit status")
        return process.exit_status, bytes(output)


async def probe(resident: GpuResidentInstance, address: str) -> str:
    result = await _run(resident, address, "sudo -n true")
    assert isinstance(result, str)
    return result


async def run_status(resident: GpuResidentInstance, address: str, command: str) -> int:
    """Return the guest exit status only, with no captured stdout or stderr."""
    result = await _run(resident, address, command, return_status=True)
    assert isinstance(result, int)
    return result


async def run_output(
    resident: GpuResidentInstance, address: str, command: str, *, stdin: str, limit: int
) -> tuple[int, bytes]:
    """Exit status and bounded standard output. The output is untrusted: never log it, and parse it strictly."""
    if not resident.ssh_host_key:
        raise ManagementSshError(UNAVAILABLE)
    result = await _run(resident, address, command, stdin=stdin, capture=limit)
    assert isinstance(result, tuple)
    return result


async def _access(resident: GpuResidentInstance, address: str, *arguments: str, stdin: str = "") -> int:
    """Run the account script; a failure has a stable code and never carries guest output."""
    if not resident.ssh_host_key:
        raise ManagementSshError(UNAVAILABLE)
    command = shlex.join(["sudo", "-n", "/bin/bash", "-c", ACCESS_SCRIPT, "bash", *arguments])
    status = await _run(resident, address, command, stdin=stdin, return_status=True, limit=_ACCESS_TIMEOUT)
    if status not in (0, _GRANT_AGAIN):
        raise ManagementSshError(_ACCESS_FAILURES.get(status, UNAVAILABLE))
    return status


def _booking_account(resident: GpuResidentInstance, user: str) -> str:
    if (
        not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user)
        or user == resident.ssh_user
        or gpu_access.is_protected_linux_username(user)
    ):
        raise ManagementSshError(UNAVAILABLE)
    return user


def _expiry(value: datetime) -> str:
    return (value.astimezone(UTC) if value.tzinfo else value).strftime("%Y%m%d%H%M%SZ")


async def grant(
    resident: GpuResidentInstance,
    address: str,
    reservation_id: str,
    user: str,
    public_keys: str,
    expires_at: datetime,
    gpu_indices: list[int] | None = None,
) -> None:
    """Open the account for this booking. ``public_keys`` has one key per line; all of them work.

    Repeating it for the same booking ends nothing that runs.
    """
    arguments = ["grant", _booking_account(resident, user), str(UUID(reservation_id)), _expiry(expires_at)]
    if gpu_indices:
        arguments.append(",".join(map(str, gpu_indices)))
    await _access(resident, address, *arguments, stdin=normalize_ssh_public_keys(public_keys))


async def extend(
    resident: GpuResidentInstance,
    address: str,
    reservation_id: str,
    user: str,
    public_keys: str,
    expires_at: datetime,
) -> bool:
    """Move the end of the keys of an open account. False when the account is not open for this booking."""
    status = await _access(
        resident,
        address,
        "extend",
        _booking_account(resident, user),
        str(UUID(reservation_id)),
        _expiry(expires_at),
        stdin=normalize_ssh_public_keys(public_keys),
    )
    return status != _GRANT_AGAIN


async def revoke(resident: GpuResidentInstance, address: str, reservation_id: str, user: str) -> None:
    """Close the account and end everything that runs as its UID."""
    await _access(resident, address, "revoke", _booking_account(resident, user), str(UUID(reservation_id)))


async def sync(resident: GpuResidentInstance, address: str, bookings: list[tuple[str, str, bool]]) -> bool:
    """Close every account without a booking; ``bookings`` are (user, reservation, active) not withdrawn yet.

    Returns True when the access of an active booking is not in place as root-owned files and must be granted again.
    """
    entries = [
        f"{'active' if active else 'held'}:{_booking_account(resident, user)}:{UUID(reservation_id)}"
        for user, reservation_id, active in bookings
    ]
    return await _access(resident, address, "sync", *entries) == _GRANT_AGAIN
