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

UNAVAILABLE = "gpu_resident_management_ssh_unavailable"
HOST_KEY_MISMATCH = "gpu_resident_host_key_mismatch"

# Run all home-directory operations with the booking user's privileges, never as root.
# The root-owned state binds an account to its UID and a grant to its reservation.
ACCESS_SCRIPT = r"""set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
action=$1
user=$2
reservation=$3
expires=$4
devices=${5-}
state=/var/lib/afterglow-resident-access
install -d -m 0700 -- "$state"
exec 9>"$state/lock"
flock -x 9
managed="$state/$user.uid"
active="$state/$user.reservation"
config_dir=/etc/ssh/sshd_config.d
env_file="$config_dir/90-afterglow-resident-$user.conf"
removed_env="$state/$user.env-removed"
reload_sshd() {
    sshd -t && { systemctl reload ssh.service || systemctl reload sshd.service; }
}
clear_environment() {
    if [ -f "$env_file" ]; then mv -fT -- "$env_file" "$removed_env"; fi
    # Retain the removal marker if reload fails, so the next revoke retries it.
    if [ -f "$removed_env" ]; then
        reload_sshd
        rm -f -- "$removed_env"
    fi
}
if [ "$action" = revoke ]; then
    [ -f "$active" ] && [ "$(cat -- "$active")" = "$reservation" ] || exit 0
elif [ -f "$active" ]; then
    [ "$(cat -- "$active")" = "$reservation" ] || exit 1
fi
if ! entry=$(getent passwd "$user"); then
    if [ "$action" = revoke ]; then
        clear_environment
        rm -f -- "$active"
        exit 0
    fi
    useradd --create-home --shell /bin/bash -- "$user"
    uid=$(id -u -- "$user")
    [ "$uid" -ge 1000 ]
    printf '%s\n' "$uid" > "$managed"
    entry=$(getent passwd "$user")
fi
[[ $entry =~ ^([^:]+):[^:]*:([0-9]+):[0-9]+:[^:]*:(/[^:]*):[^:]*$ ]]
uid=${BASH_REMATCH[2]}
home=${BASH_REMATCH[3]}
[ "${BASH_REMATCH[1]}" = "$user" ] && [ "$uid" -ge 1000 ] || exit 1
[ -f "$managed" ] && [ "$(cat -- "$managed")" = "$uid" ] || exit 1
line=''
if [ "$action" = grant ]; then
    line=$(while IFS= read -r key; do printf 'expiry-time="%s" %s\n' "$expires" "$key"; done)
    [ -n "$line" ]
    usermod --lock -- "$user"
    printf '%s\n' "$reservation" > "$active.new"
    mv -fT -- "$active.new" "$active"
    if [ -n "$devices" ]; then
        [[ $devices =~ ^[0-9]+(,[0-9]+)*$ ]]
        # SetEnv applies to all SSH session types, without a user-writable shell profile.
        tmp_env=$(mktemp -- "$config_dir/.afterglow-resident.XXXXXXXX")
        trap 'rm -f -- "$tmp_env"' EXIT
        printf 'Match User %s\n    SetEnv CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=%s NVIDIA_VISIBLE_DEVICES=%s\n' \
            "$user" "$devices" "$devices" > "$tmp_env"
        mv -fT -- "$tmp_env" "$env_file"
        if ! effective=$(sshd -T -C "user=$user,host=localhost,addr=127.0.0.1") || ! printf '%s\n' "$effective" | awk \
            -v devices="$devices" 'tolower($1) == "setenv" { for (i = 2; i <= NF; i++) { seen[$i] = 1 } }
            END { exit !(seen["CUDA_DEVICE_ORDER=PCI_BUS_ID"] && seen["CUDA_VISIBLE_DEVICES=" devices] && seen["NVIDIA_VISIBLE_DEVICES=" devices]) }'; then
            rm -f -- "$env_file"
            exit 1
        fi
        reload_sshd
    fi
fi
printf '%s' "$line" | runuser -u "$user" -- /bin/bash -c '
    set -eu
    umask 077
    cd -- "$1"
    if [ "$2" = revoke ] && [ ! -d .ssh ]; then exit 0; fi
    [ ! -L .ssh ]
    mkdir -p -- .ssh
    cd -- .ssh
    chmod 0700 .
    tmp=$(mktemp -- .afterglow-key.XXXXXXXX)
    trap '\''rm -f -- "$tmp"'\'' EXIT
    cat > "$tmp"
    if [ -s "$tmp" ]; then printf "\n" >> "$tmp"; fi
    mv -fT -- "$tmp" authorized_keys
' bash "$home" "$action"
if [ "$action" = revoke ]; then
    clear_environment
    rm -f -- "$active"
fi
"""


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
    capture: int = 0,
) -> str | int | tuple[int, bytes]:
    policy = _HostKeyPolicy(resident.ssh_host_key)
    try:
        host = str(ip_address(address))
        async with asyncio.timeout(12):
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


def _access_command(
    resident: GpuResidentInstance, action: str, user: str, reservation_id: str, expires: str, devices: str = ""
) -> str:
    if (
        not resident.ssh_host_key
        or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user)
        or user == resident.ssh_user
        or gpu_access.is_protected_linux_username(user)
    ):
        raise ManagementSshError(UNAVAILABLE)
    return shlex.join(
        [
            "sudo",
            "-n",
            "/bin/bash",
            "-c",
            ACCESS_SCRIPT,
            "bash",
            action,
            user,
            str(UUID(reservation_id)),
            expires,
        ]
        + ([devices] if devices else [])
    )


async def grant(
    resident: GpuResidentInstance,
    address: str,
    reservation_id: str,
    user: str,
    public_keys: str,
    expires_at: datetime,
    gpu_indices: list[int] | None = None,
) -> None:
    """``public_keys`` has one key per line; all of them open the account."""
    expires = (expires_at.astimezone(UTC) if expires_at.tzinfo else expires_at).strftime("%Y%m%d%H%M%SZ")
    command = _access_command(resident, "grant", user, reservation_id, expires, ",".join(map(str, gpu_indices or [])))
    await _run(resident, address, command, stdin=normalize_ssh_public_keys(public_keys))


async def revoke(resident: GpuResidentInstance, address: str, reservation_id: str, user: str) -> None:
    await _run(resident, address, _access_command(resident, "revoke", user, reservation_id, ""))
