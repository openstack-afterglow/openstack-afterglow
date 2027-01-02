"""Install and observe optional tools without joining any reservation-access critical path."""

import asyncio
import hashlib
import json
import logging
import re
import shlex
import time
from pathlib import Path

from sqlalchemy import select

from app.models.db import GpuReservation, GpuResidentInstance
from app.services import cache, gpu_resident_ssh, nova
from app.services import gpu_reservations as base
from app.services.work_dispatcher import DispatcherUnavailable, checkpoint

_SOURCE = Path(__file__).resolve().parents[1] / "data" / "reservation-guest-tools.sh"
_ROOTLESS = _SOURCE.with_name("reservation-rootless-docker.sh")
_ACCOUNT = _SOURCE.with_name("reservation-rootless-account.sh")
_USERS = _SOURCE.with_name("reservation-rootless-users.sh")
_DIR = "/var/lib/afterglow-management/guest-tools"
_UNIT = "afterglow-reservation-tools"
# Changes with any guest script, so servers that already finished are sent the new installer and checked again.
_SCRIPTS = (_SOURCE, _ROOTLESS, _ACCOUNT, _USERS)
_REVISION = hashlib.sha256(b"".join(path.read_bytes() for path in _SCRIPTS)).hexdigest()[:16]
_TERMINAL = frozenset({"ready", "preserved", "unsupported"})
_REASONS = _TERMINAL | {"interrupted", "packages", "download", "checksum", "install"}
_RECORD = re.compile(r"([a-z_]+) ([1-9]|1[0-6]) ([0-9]{1,12})")
_CONSOLE_PREFIX = "AFTERGLOW-GUEST-TOOLS/1 "
_DOCKER_TERMINAL = {"docker_ready", "docker_preserved", "docker_unsupported", "docker_gpu_configured"}
_DOCKER_REASONS = _DOCKER_TERMINAL | {
    "docker_interrupted",
    "docker_repo",
    "docker_packages",
    "docker_config",
    "docker_gpu",
    "docker_gpu_driver",
    "docker_toolkit_repo",
    "docker_toolkit_packages",
}
_DOCKER_CONSOLE_PREFIX = "AFTERGLOW-ROOTLESS-DOCKER/1 "
_LOG = logging.getLogger(__name__)


def bootstrap(*, console: bool = False, cloud_user: str | None = None) -> str:
    """Write only root-owned files and enqueue a systemd timer, never wait for its job."""
    installer = _SOURCE.read_text(encoding="utf-8")
    marker = f'touch "{_DIR}/console"' if console else ":"
    cloud = f"printf '%s\\n' {shlex.quote(cloud_user)} > {_DIR}/rootless-cloud-user" if cloud_user else ":"
    return f"""(
set -eu
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
install -d -m 0700 {_DIR}
exec 8>>{_DIR}/bootstrap.lock
flock -n 8 || exit 0
{marker}
{cloud}
if [[ ! -d /run/systemd/system ]] || ! command -v systemctl >/dev/null; then
    if [[ ! -f {_DIR}/status ]]; then
        printf '%s\\n' 'unsupported 1 0' > {_DIR}/.bootstrap-status
        mv -fT {_DIR}/.bootstrap-status {_DIR}/status
        if [[ -f {_DIR}/console && -c /dev/console ]]; then
            timeout 2 bash -c 'echo "AFTERGLOW-GUEST-TOOLS/1 unsupported 1 0" > /dev/console' || :
        fi
    fi
    printf '%s\\n' 'docker_unsupported 1 0' > {_DIR}/docker-status
    printf 'revision=%s\\n' {_REVISION} > {_DIR}/revision
    printf 'docker-revision=%s\\n' {_REVISION} > {_DIR}/docker-revision
    if [[ -f {_DIR}/console && -c /dev/console ]]; then
        timeout 2 bash -c 'echo "AFTERGLOW-ROOTLESS-DOCKER/1 docker_unsupported 1 0" > /dev/console' || :
    fi
    exit 0
fi
if [[ -f {_DIR}/rootless-disabled ]]; then exit 0; fi
tmp=$(mktemp {_DIR}/script.XXXXXXXX)
trap 'rm -f -- "$tmp"' EXIT
cat > "$tmp" <<'AFTERGLOW_GUEST_TOOLS_SCRIPT'
{installer.rstrip()}
AFTERGLOW_GUEST_TOOLS_SCRIPT
chmod 0700 "$tmp"
cat > {_DIR}/.rootless-account.sh <<'AFTERGLOW_ROOTLESS_ACCOUNT'
{_ACCOUNT.read_text(encoding="utf-8").rstrip()}
AFTERGLOW_ROOTLESS_ACCOUNT
mv -fT {_DIR}/.rootless-account.sh {_DIR}/rootless-account.sh
cat > {_DIR}/.rootless-users.sh <<'AFTERGLOW_ROOTLESS_USERS'
{_USERS.read_text(encoding="utf-8").rstrip()}
AFTERGLOW_ROOTLESS_USERS
mv -fT {_DIR}/.rootless-users.sh {_DIR}/rootless-users.sh
cat > {_DIR}/.rootless-install.sh <<'AFTERGLOW_ROOTLESS_INSTALL'
{_ROOTLESS.read_text(encoding="utf-8").rstrip()}
AFTERGLOW_ROOTLESS_INSTALL
mv -fT {_DIR}/.rootless-install.sh {_DIR}/rootless-install.sh
mv -fT "$tmp" {_DIR}/install.sh
printf 'revision=%s\\n' {_REVISION} > {_DIR}/.revision
mv -fT {_DIR}/.revision {_DIR}/revision
if systemctl is-active --quiet {_UNIT}.timer; then exit 0; fi
write_unit() {{
    local unit=/etc/systemd/system/$1 candidate result=0
    candidate=$(mktemp /etc/systemd/system/.{_UNIT}.XXXXXXXX)
    if ! cat > "$candidate" || ! chmod 0644 "$candidate"; then
        result=1
    elif [[ -e $unit || -L $unit ]]; then
        # Respect a deliberately masked unit or a conflicting administrator-owned file.
        if [[ -L $unit ]] || ! cmp -s "$candidate" "$unit"; then result=1; fi
    elif ! ln -T -- "$candidate" "$unit"; then
        result=1
    fi
    rm -f -- "$candidate"
    return "$result"
}}
write_unit {_UNIT}.service <<'AFTERGLOW_GUEST_TOOLS_SERVICE'
[Unit]
Description=Afterglow reservation guest tools
After=cloud-final.service network-online.target

[Service]
Type=oneshot
ExecStart=/bin/bash {_DIR}/install.sh
TimeoutStartSec=7min
AFTERGLOW_GUEST_TOOLS_SERVICE
write_unit {_UNIT}.timer <<'AFTERGLOW_GUEST_TOOLS_TIMER'
[Unit]
Description=Retry Afterglow reservation guest tools

[Timer]
OnActiveSec=15s
OnUnitInactiveSec=60s

[Install]
WantedBy=timers.target
AFTERGLOW_GUEST_TOOLS_TIMER
systemctl enable --now --no-block {_UNIT}.timer
)
"""


def withdraw_command() -> str:
    program = _SOURCE.with_name("reservation-rootless-withdraw.sh").read_text(encoding="utf-8")
    return gpu_resident_ssh.root_script(program)


async def withdraw_rootless(row: GpuResidentInstance) -> None:
    status = await gpu_resident_ssh.run_status(row, row.floating_ip, withdraw_command())
    if status != 0:
        raise gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)


def on_demand_userdata(account_yaml: str | None) -> str:
    config = json.loads(account_yaml.split("\n", 1)[1]) if account_yaml else {}
    booking = [entry["name"] for entry in config.get("users", []) if isinstance(entry, dict)]
    config["runcmd"] = [["/bin/bash", "-c", bootstrap(console=True, cloud_user=booking[0] if booking else None)]]
    return "#cloud-config\n" + json.dumps(config, ensure_ascii=False) + "\n"


def parse_status(text: str, *, console: bool = False, docker: bool = False) -> tuple[str, int] | None:
    prefix = _DOCKER_CONSOLE_PREFIX if docker else _CONSOLE_PREFIX
    reasons = _DOCKER_REASONS if docker else _REASONS
    lines = reversed(text.splitlines()) if console else text.splitlines()
    for line in lines:
        if console and not line.startswith(prefix):
            continue
        match = _RECORD.fullmatch(line.removeprefix(prefix) if console else line.strip())
        if match and match[1] in reasons:
            return match[1], int(match[3])
    return None


def _key(kind: str, ident: str) -> str:
    return f"afterglow:reservation-guest-tools:{_REVISION}:{kind}:{ident}"


async def _read(kind: str, ident: str) -> dict:
    raw = await cache.get_backend().get(_key(kind, ident))
    return json.loads(raw) if raw else {}


def _docker_stages(state: str) -> dict:
    tool = gpu = "pending"
    engine = state
    if state == "docker_ready":
        tool = gpu = "skipped"
    elif state in {"docker_preserved", "docker_unsupported", "unreachable"}:
        tool = gpu = state
    elif state == "docker_gpu_driver":
        engine, tool, gpu = "docker_installed", "skipped", state
    elif state.startswith("docker_toolkit_"):
        engine, tool, gpu = "docker_installed", state, "pending"
    elif state in {"docker_gpu", "docker_gpu_configured"}:
        engine, tool, gpu = "docker_installed", "docker_installed", state
    return {"engine": engine, "toolkit": tool, "gpu": gpu}


async def detail(kind: str, ident: str, *, expected: bool = True) -> dict | None:
    if not expected:
        return None
    try:
        async with asyncio.timeout(0.5):
            entry = await _read(kind, ident)
    except Exception:
        return {"state": "unknown", "retry_at": None}
    state = entry.get("state", "pending")
    until = entry.get("after") if state not in _TERMINAL and state != "pending" else None
    result = {"state": state, "retry_at": until}
    if "docker" in entry:
        result["docker"] = {**entry["docker"], "stages": _docker_stages(entry["docker"]["state"])}
    return result


async def _resident(row: GpuResidentInstance) -> tuple[tuple[str, int] | None, tuple[str, int] | None]:
    status, output = await gpu_resident_ssh.run_output(
        row,
        row.floating_ip,
        f"sudo -n /bin/cat {_DIR}/revision {_DIR}/docker-revision {_DIR}/status {_DIR}/docker-status 2>/dev/null",
        stdin="",
        limit=512,
    )
    text = output.decode("ascii", errors="replace")
    tools = parse_status(text)
    lines = text.splitlines()
    if f"revision={_REVISION}" in lines:
        # A record from an older installer is not reported: the guest timer is about to replace it.
        docker = parse_status(text, docker=True) if f"docker-revision={_REVISION}" in lines else None
        if f"docker-revision={_REVISION}" not in lines or (status == 0 and docker):
            return tools, docker
    else:
        docker = None
    # Revalidate lifecycle and SSH identity immediately before sending any mutating command.
    from app.services.gpu_resident import _read_resident

    async def before() -> None:
        current = await _read_resident(row.resident_id)
        if (
            not current
            or current.status != "ready"
            or current.floating_ip != row.floating_ip
            or current.ssh_host_key != row.ssh_host_key
            or current.ssh_user != row.ssh_user
        ):
            raise ValueError("reservation guest identity or lifecycle changed")
        await checkpoint()

    command = gpu_resident_ssh.root_script(bootstrap())
    result, _ = await gpu_resident_ssh.run_output(row, row.floating_ip, command, stdin="", limit=128, before=before)
    if result != 0:
        raise ValueError("reservation tool timer could not be started")
    return tools, docker


async def _on_demand(row: GpuReservation) -> tuple[tuple[str, int] | None, tuple[str, int] | None]:
    async with base._reservation_connection(row.project_id) as conn:
        server = await base.run_native(nova.get_server, conn, row.instance_id)
        metadata = base._native_field(server, "metadata", {}) or {}
        if (
            base._native_field(server, "project_id") != row.project_id
            or metadata.get("afterglow_gpu_reservation_id") != row.reservation_id
            or metadata.get("afterglow_reservation_guest_tools") != "1"
        ):
            return None, None
        output = await base.run_native(nova.get_console_output, conn, row.instance_id, 600)
    return parse_status(output or "", console=True), parse_status(output or "", console=True, docker=True)


async def _observe(kind: str, row: GpuResidentInstance | GpuReservation, ident: str) -> None:
    entry = await _read(kind, ident)
    now = int(time.time())
    if (
        entry.get("state") in _TERMINAL
        and entry.get("docker", {}).get("state") in _DOCKER_TERMINAL
        or entry.get("after", 0) > now
    ):
        return
    failures = min(entry.get("failures", 0) + 1, 10)
    docker = None
    try:
        result, docker = await (_resident(row) if kind == "resident" else _on_demand(row))
        state, guest_next = result or ("pending", 0)
    except DispatcherUnavailable:
        raise
    except Exception:
        state, guest_next = "unreachable", 0
    if state == "pending" and failures >= 4:
        state = "unreported"
    backoff = min(3600, 30 * 2 ** (failures - 1))
    next_check = max(now + 30, min(guest_next, now + 21600)) if state in _REASONS else now + backoff
    previous_docker = entry.get("docker", {})
    docker_state, docker_next = docker or (
        previous_docker.get("state", "unreachable" if state == "unreachable" else "pending"),
        previous_docker.get("retry_at") or 0,
    )
    docker_retry = max(now + 30, min(docker_next, now + 21600))
    if docker_state not in _DOCKER_TERMINAL:
        next_check = min(next_check, docker_retry)
    await cache.get_backend().set(
        _key(kind, ident),
        json.dumps(
            {
                "state": state,
                "failures": failures,
                "after": next_check,
                "docker": {
                    "state": docker_state,
                    "retry_at": docker_retry
                    if docker_state in _DOCKER_REASONS and docker_state not in _DOCKER_TERMINAL
                    else None,
                },
            }
        ).encode(),
        90 * 86400,
    )


async def _pass() -> None:
    for kind, model, ident, filters in (
        (
            "resident",
            GpuResidentInstance,
            GpuResidentInstance.resident_id,
            (
                GpuResidentInstance.status == "ready",
                GpuResidentInstance.floating_ip.is_not(None),
                GpuResidentInstance.ssh_host_key.is_not(None),
            ),
        ),
        (
            "on_demand",
            GpuReservation,
            GpuReservation.reservation_id,
            (
                GpuReservation.status.in_(("starting", "active")),
                GpuReservation.mode == "on_demand",
                GpuReservation.instance_id.is_not(None),
            ),
        ),
    ):
        cursor = ""
        while True:
            async with base._storage() as session:
                rows = (
                    await session.scalars(select(model).where(*filters, ident > cursor).order_by(ident).limit(32))
                ).all()
            for index in range(0, len(rows), 4):
                await asyncio.gather(
                    *(
                        _observe(kind, row, row.instance_id if kind == "on_demand" else getattr(row, ident.key))
                        for row in rows[index : index + 4]
                    )
                )
            if len(rows) < 32:
                break
            cursor = getattr(rows[-1], ident.key)


async def loop() -> None:
    while True:
        try:
            await _pass()
        except DispatcherUnavailable:
            raise
        except Exception:
            _LOG.warning("Reservation guest tools observation failed", exc_info=True)
        await asyncio.sleep(30)
