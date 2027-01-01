"""Domain-scoped resident VM SSH credentials and key-only access changes."""

from __future__ import annotations

import asyncio
import hashlib
import re
import shlex
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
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
from app.services import gpu_access, k3s_crypto, worker_phases
from app.services import gpu_external_policy as external_policy
from app.services import gpu_reservations as base
from app.services.gpu_resident_access_guest import ACCESS_SCRIPT
from app.services.gpu_resident_capabilities import gpu_device_limit_enabled, is_external, resource_limits
from app.services.gpu_resident_end_report import parse as parse_end
from app.services.gpu_resident_limit_guest import parse
from app.services.gpu_resident_resource_guest import parse as parse_resources

UNAVAILABLE = "gpu_resident_management_ssh_unavailable"
HOST_KEY_MISMATCH = "gpu_resident_host_key_mismatch"

CONFIG_UNSUPPORTED = "gpu_resident_ssh_config_unsupported"
CONFIG_INVALID = "gpu_resident_ssh_config_invalid"
PROCESSES_REMAIN = "gpu_resident_processes_remain"
PRE_ACCESS_UNVERIFIED = "gpu_booking_pre_access_unverified"
POST_ACCESS_UNVERIFIED = "gpu_booking_post_access_unverified"
ACCOUNT_REFUSED = "gpu_resident_account_refused"
GPU_UUID_UNAVAILABLE = "gpu_resident_gpu_uuid_unavailable"
GPU_MIG_UNSUPPORTED = "gpu_resident_gpu_mig_unsupported"
# These concern one booking and say nothing about the instance itself.
PREVIOUS_BOOKING_CLEANUP = "gpu_resident_previous_booking_cleanup"
SELECTION_FAILURES = frozenset({GPU_UUID_UNAVAILABLE, GPU_MIG_UNSUPPORTED})
BOOKING_FAILURES = (
    frozenset(
        {PROCESSES_REMAIN, ACCOUNT_REFUSED, PREVIOUS_BOOKING_CLEANUP, PRE_ACCESS_UNVERIFIED, POST_ACCESS_UNVERIFIED}
    )
    | SELECTION_FAILURES
)
# Only for a server outside of OpenStack, whose manager set the login up by hand.
UNREACHABLE = "gpu_external_unreachable"
LOGIN_FAILED = "gpu_external_login_failed"
SUDO_REFUSED = "gpu_external_sudo"
_ACCESS_FAILURES = {
    64: CONFIG_UNSUPPORTED,
    66: CONFIG_INVALID,
    67: ACCOUNT_REFUSED,
    68: PREVIOUS_BOOKING_CLEANUP,
    69: GPU_MIG_UNSUPPORTED,
    70: GPU_UUID_UNAVAILABLE,
    71: PRE_ACCESS_UNVERIFIED,
    72: POST_ACCESS_UNVERIFIED,
    75: PROCESSES_REMAIN,
}
_GRANT_AGAIN = 65
# Ending a booking gives its programs five seconds and may wait for another change of accounts on the same guest.
_ACCESS_TIMEOUT = 75


class ManagementSshError(Exception):
    """A safe status code; never carry credentials or guest command output."""

    end_report: dict | None = None
    limit_observation: dict | None = None
    denied = False  # The expected server answered and refused our key.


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


def _host_key_algorithms(host_key: str) -> list[str]:
    """Ask for the pinned key, so that another key type that the server gains later is not taken for a change."""
    kind = host_key.split(" ", 1)[0]
    return ["rsa-sha2-512", "rsa-sha2-256"] if kind == "ssh-rsa" else [kind]


async def _external_target(resident: GpuResidentInstance, address: str) -> tuple[str, int]:
    """The one way to an external server. The policy is asked before every connection, also of registered servers."""
    if not resident.ssh_host_key or resident.last_error_code == HOST_KEY_MISMATCH:
        # Nobody may have confirmed the key that this server presents.
        raise ManagementSshError(HOST_KEY_MISMATCH)
    try:
        host = await external_policy.require(address)
    except external_policy.Refused as exc:
        raise ManagementSshError(str(exc)) from None
    return host, int(resident.instance_request["ssh_port"])


# A server has one key per type. People are usually given the ED25519 one, and asyncssh would ask for RSA first.
_NEW_SERVER_ALGORITHMS = "^ssh-ed25519"


async def read_host_key(address: str, port: int, algorithms: str = _NEW_SERVER_ALGORITHMS) -> str:
    """The key an external server presents, for its manager to confirm. Nothing is sent that could identify us."""
    try:
        host = await external_policy.require(address, registering=True)
    except external_policy.Refused as exc:
        raise ManagementSshError(str(exc)) from None
    try:
        async with asyncio.timeout(12):
            key = await asyncssh.get_server_host_key(host, port, config=None, server_host_key_algs=algorithms)
        presented = key.export_public_key().decode().strip() if key is not None else ""
    except (asyncssh.Error, ValueError, OSError):
        presented = ""
    if not presented or len(presented) > 1024:
        raise ManagementSshError(UNREACHABLE)
    return " ".join(presented.split(" ")[:2])


async def _run(
    resident: GpuResidentInstance,
    address: str,
    command: str,
    *,
    stdin: str = "",
    return_status: bool = False,
    limit: int = 12,
    capture: int = 0,
    before: Callable[[], Awaitable[None]] | None = None,
) -> str | int | tuple[int, bytes]:
    policy = _HostKeyPolicy(resident.ssh_host_key)
    external = is_external(resident)
    port, algorithms = 22, "default"
    if external:
        address, port = await _external_target(resident, address)
        algorithms = _host_key_algorithms(resident.ssh_host_key)
    failure = UNREACHABLE if external else UNAVAILABLE
    denied = False
    try:
        host = str(ip_address(address))
        async with asyncio.timeout(12) as deadline:
            key = await _private_key(resident.domain_id)
            started = time.monotonic()
            async with asyncssh.connect(
                host,
                port=port,
                username=resident.ssh_user,
                client_keys=[key],
                client_factory=lambda: policy,
                known_hosts=([], [], []),
                server_host_key_algs=algorithms,
                preferred_auth="publickey",
                agent_path=None,
                config=None,
            ) as connection:
                worker_phases.observe("ssh_connect", time.monotonic() - started)
                if external and str(ip_address(connection.get_extra_info("peername")[0])) != host:
                    raise ValueError("another address answered")
                if before is not None:
                    await before()  # The last word before anything is sent; it refuses by raising.
                # An unreachable guest fails early; only the command itself may take longer.
                deadline.reschedule(asyncio.get_running_loop().time() + limit)
                if capture:
                    with worker_phases.phase("ssh_command"):
                        captured = await _capture(connection, command, stdin, capture)
                    return captured if policy.accepted is not None else (-1, b"")
                # Do not buffer guest-controlled output or log any command payload.
                with worker_phases.phase("ssh_command"):
                    result = await connection.run(
                        command, input=stdin, stdout=asyncssh.DEVNULL, stderr=asyncssh.DEVNULL, check=not return_status
                    )
        if policy.accepted is not None:
            if return_status and result.exit_status is not None and result.exit_status >= 0:
                return result.exit_status
            if not return_status:
                return policy.accepted
    except asyncssh.PermissionDenied:
        denied = policy.accepted is not None
        failure = LOGIN_FAILED if external else UNAVAILABLE
    except asyncssh.ProcessError:
        # The login worked. Only ``probe`` checks its exit status, and it asks for nothing but sudo.
        failure = SUDO_REFUSED if external else UNAVAILABLE
    except asyncssh.KeyExchangeFailed:
        # The pinned key type is the only one we ask an external server for: without it, this is another server.
        failure = HOST_KEY_MISMATCH if external else UNAVAILABLE
    except (asyncssh.Error, ValueError, OSError, HTTPException):
        pass
    error = ManagementSshError(HOST_KEY_MISMATCH if policy.mismatch else failure)
    error.denied = denied
    raise error


async def _capture(connection, command: str, stdin: str, limit: int) -> tuple[int, bytes]:
    """Read at most ``limit`` bytes; a guest that prints more is refused instead of filling our memory."""
    # Not as a context manager: leaving that waits until the guest confirms the end of the channel. After our time limit
    # was spent nothing ends that wait when the guest or the path to it is gone. The caller drops the whole connection.
    process = await connection.create_process(command, encoding=None, stderr=asyncssh.DEVNULL)
    with suppress(BrokenPipeError):  # A command that needs no input may be done before it is sent.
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


def root_script(script: str, *arguments: str) -> str:
    return shlex.join(["sudo", "-n", "/bin/bash", "-c", script, "bash", *arguments])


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
    resident: GpuResidentInstance,
    address: str,
    command: str,
    *,
    stdin: str,
    limit: int,
    before: Callable[[], Awaitable[None]] | None = None,
    timeout: int = 12,
) -> tuple[int, bytes]:
    """Exit status and bounded standard output. The output is untrusted: never log it, and parse it strictly."""
    if not resident.ssh_host_key:
        raise ManagementSshError(UNAVAILABLE)
    result = await _run(resident, address, command, stdin=stdin, capture=limit, before=before, limit=timeout)
    assert isinstance(result, tuple)
    return result


async def _access(
    resident: GpuResidentInstance, address: str, *arguments: str, stdin: str = "", reports: bool = False
) -> tuple[int, dict]:
    """Run the account script; a failure has a stable code and never carries guest output."""
    if not resident.ssh_host_key:
        raise ManagementSshError(UNAVAILABLE)
    command = root_script(ACCESS_SCRIPT, *arguments)
    result = await _run(
        resident,
        address,
        command,
        stdin=stdin,
        return_status=True,
        limit=_ACCESS_TIMEOUT,
        capture=128 * 1024 if reports else 0,
    )
    status, output = result if isinstance(result, tuple) else (result, b"")
    if status != 0 and (status != _GRANT_AGAIN or arguments[0] not in {"sync", "extend"}):
        error = ManagementSshError(_ACCESS_FAILURES.get(status, CONFIG_INVALID if status > 0 else UNAVAILABLE))
        if status in (71, 72):
            error.limit_observation = next(iter(parse(output).values()), None)
        raise error
    results = parse(output)
    for key, observed in parse_resources(output).items():
        if key in results:
            # With the setting it belongs to: a manager may change that while the guest answers.
            results[key]["resources"] = {**observed, "setting": resource_limits(resident)}
    return status, results


def _booking_account(resident: GpuResidentInstance, user: str) -> str:
    if (
        not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user)
        or user == resident.ssh_user
        or gpu_access.is_protected_linux_username(user)
    ):
        raise ManagementSshError(UNAVAILABLE)
    return user


async def resolve_account(
    resident: GpuResidentInstance, address: str, preferred: str, user_id: str, *, legacy: bool = False
) -> str:
    """Resolve and bind a closed booking account; never use unvalidated guest output as a username."""
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", preferred) or gpu_access.is_protected_linux_username(preferred):
        raise ManagementSshError(ACCOUNT_REFUSED)
    fallback = gpu_access.suffixed_linux_username(preferred, user_id)
    identity = hashlib.sha256(user_id.encode()).hexdigest()
    if not resident.ssh_host_key:
        raise ManagementSshError(UNAVAILABLE)
    command = root_script(
        ACCESS_SCRIPT, "resolve", preferred, fallback, identity, preferred if legacy else "", resident.ssh_user
    )
    result = await _run(resident, address, command, limit=_ACCESS_TIMEOUT, capture=256)
    assert isinstance(result, tuple)
    status, output = result
    if status:
        raise ManagementSshError(_ACCESS_FAILURES.get(status, UNAVAILABLE))
    match = re.fullmatch(rb"account ([a-z_][a-z0-9_-]{0,31})\n", output)
    if not match:
        raise ManagementSshError(UNAVAILABLE)
    return _booking_account(resident, match[1].decode("ascii"))


def _expiry(value: datetime) -> str:
    return (value.astimezone(UTC) if value.tzinfo else value).strftime("%Y%m%d%H%M%SZ")


def _limit_argument(resident: GpuResidentInstance, indices: list[int] | None) -> str:
    if not gpu_device_limit_enabled(resident):
        return "off"
    return ",".join(map(str, indices or range(resident.gpu_count)))


def _resource_argument(resident: GpuResidentInstance, indices: list[int] | None) -> str:
    setting = resource_limits(resident)
    if not setting["enabled"]:
        return "off"
    total = resident.gpu_count or 1  # A server without GPUs is booked as a whole.
    share = len(indices) if indices else total
    return "/".join(
        map(str, (share, total, setting["cpu_percent"], setting["memory_percent"], setting["tasks_per_gpu"]))
    )


async def grant(
    resident: GpuResidentInstance,
    address: str,
    reservation_id: str,
    user: str,
    public_keys: str,
    expires_at: datetime,
    gpu_indices: list[int] | None = None,
) -> dict | None:
    """Open the account for this booking. ``public_keys`` has one key per line; all of them work.

    Repeating it for the same booking ends nothing that runs.
    """
    arguments = ["grant", _booking_account(resident, user), str(UUID(reservation_id)), _expiry(expires_at)]
    arguments.extend([",".join(map(str, gpu_indices or [])), _limit_argument(resident, gpu_indices)])
    arguments.append(_resource_argument(resident, gpu_indices))
    _, results = await _access(
        resident, address, *arguments, stdin=normalize_ssh_public_keys(public_keys), reports=True
    )
    return results.get((user, str(UUID(reservation_id))))


async def grant_pre_access(
    resident: GpuResidentInstance,
    address: str,
    reservation_id: str,
    user: str,
    public_keys: str,
    starts_at: datetime,
    gpu_indices: list[int] | None = None,
) -> None:
    """Login without GPUs. ``gpu_indices`` are those of the booking: its share of CPU and memory holds already."""
    booking, account = str(UUID(reservation_id)), _booking_account(resident, user)
    status, results = await _access(
        resident,
        address,
        "grant",
        account,
        booking,
        _expiry(starts_at),
        "",
        "none",
        _resource_argument(resident, gpu_indices),
        stdin=normalize_ssh_public_keys(public_keys),
        reports=True,
    )
    if status != 0 or results.get((account, booking), {}).get("state") != "enforced":
        raise ManagementSshError(PRE_ACCESS_UNVERIFIED)


def _gpu_argument(resident: GpuResidentInstance, indices: list[int] | None) -> str:
    return (",".join(map(str, indices)) if indices else "all") if resident.gpu_count else ""


async def grant_post_access(
    resident: GpuResidentInstance,
    address: str,
    reservation_id: str,
    user: str,
    public_keys: str,
    until: datetime,
    indices: list[int] | None = None,
) -> None:
    """End the GPU use of an ended booking and keep login. It returns only when nothing of the account holds a GPU."""
    booking, account = str(UUID(reservation_id)), _booking_account(resident, user)
    status, results = await _access(
        resident,
        address,
        "post",
        account,
        booking,
        _expiry(until),
        _gpu_argument(resident, indices),
        stdin=normalize_ssh_public_keys(public_keys),
        reports=True,
    )
    if status != 0 or (results.get((account, booking)) or {}).get("state") != "enforced":
        raise ManagementSshError(POST_ACCESS_UNVERIFIED)


async def extend(
    resident: GpuResidentInstance,
    address: str,
    reservation_id: str,
    user: str,
    public_keys: str,
    expires_at: datetime,
    gpu_indices: list[int] | None = None,
) -> bool:
    """Move the end of the keys of an open account. False when the account is not open for this booking."""
    status, results = await _access(
        resident,
        address,
        "extend",
        _booking_account(resident, user),
        str(UUID(reservation_id)),
        _expiry(expires_at),
        _limit_argument(resident, gpu_indices),
        stdin=normalize_ssh_public_keys(public_keys),
        reports=True,
    )
    if status == 0:
        await base._record_gpu_limit(
            reservation_id,
            resident.resident_id,
            user,
            gpu_device_limit_enabled(resident),
            results.get((user, str(UUID(reservation_id)))),
            datetime.now(UTC),
        )
    return status != _GRANT_AGAIN


async def revoke(
    resident: GpuResidentInstance,
    address: str,
    reservation_id: str,
    user: str,
    indices: list[int] | None = None,
    *,
    pre_only: bool = False,
    gpus_released: bool = False,
) -> dict:
    """Only a successful, validated audit permits release of the allocation.

    ``gpus_released``: the GPUs were verified as free before, and may belong to another booking now.
    """
    account = _booking_account(resident, user)
    if not resident.ssh_host_key:
        raise ManagementSshError(UNAVAILABLE)
    gpus = "" if gpus_released else _gpu_argument(resident, indices)
    args = ["revoke", account, str(UUID(reservation_id)), gpus]
    if pre_only:
        args[-1] = ""  # Other users' allocations are not part of an early SSH-only grant.
        args.append("pre")
    command = root_script(ACCESS_SCRIPT, *args)
    result = await _run(resident, address, command, return_status=True, limit=_ACCESS_TIMEOUT, capture=12_288)
    status, output = result if isinstance(result, tuple) else (result, b"")
    report = parse_end(output)
    if status == 0 and report is not None and (report["clean"] or report["issues"] == ["booked_gpu_busy"]):
        return report
    failure = ManagementSshError(_ACCESS_FAILURES.get(status, PROCESSES_REMAIN if status == 0 else UNAVAILABLE))
    if report is not None and not report["clean"]:
        failure.end_report = report
    raise failure


async def sync(
    resident: GpuResidentInstance, address: str, bookings: list[tuple[str, str, str, list[int] | None]]
) -> tuple[bool, dict]:
    """Close every account without a booking; ``bookings`` are (user, reservation, state) not withdrawn yet.

    The state is ``active``, ``post`` (login without GPUs after the booking) or ``held``.

    Returns True when the access of an active booking is not in place as root-owned files and must be granted again.
    """
    entries = [
        f"{state}:{_booking_account(resident, user)}:{UUID(reservation_id)}"
        + (
            f":{_limit_argument(resident, indices)}:{','.join(map(str, indices or [])) or 'all'}"
            f":{_resource_argument(resident, indices)}"
            if state == "active"
            else ""
        )
        for user, reservation_id, state, indices in bookings
    ]
    status, results = await _access(resident, address, "sync", *entries, reports=bool(entries))
    return status == _GRANT_AGAIN, results
