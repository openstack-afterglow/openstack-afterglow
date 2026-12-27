"""Servers that OpenStack does not know as resident instances: another cloud's VM or bare metal.

Such a resident has ``management="external"``, no trust and no Nova server. Its row carries the address in
``floating_ip``, the SSH port and the facts of the last check in ``instance_request``, and its own resident ID as
``instance_id``, so that bookings are claimed and withdrawn like everywhere else. ``gpu_external_servers`` only makes
the address and the host key unique across all domains.

Every connection goes through ``gpu_resident_ssh``, which asks ``gpu_external_policy`` first and accepts nothing but the
host key that the manager confirmed. Afterglow never powers off or deletes such a server, and restarts it only while
its manager allows that (``gpu_resident_capabilities.REBOOT_ALLOWED``).
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError

from app.models.activity import ActivityLog
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_external_server import GpuExternalServer
from app.models.gpu_reservations import ssh_key_identity
from app.services import (
    gpu_external_dcgm,
    gpu_external_guest,
    gpu_external_policy,
    gpu_external_usage,
    gpu_resident,
    gpu_resident_cpu,
    gpu_resident_ssh,
    identity_roles,
)
from app.services import gpu_reservations as base
from app.services.gpu_resident_capabilities import EXTERNAL, REBOOT_ALLOWED, is_external, reboot_allowed
from app.services.instance_names import normalize_requested_instance_name
from app.services.work_dispatcher import checkpoint

LOG = logging.getLogger(__name__)
PREFIX = "gpu_external_"
CHECK_ACTION = "gpu.external_check"
# A manager may contact an address this often. The activity log is what is counted, so every controller agrees.
CHECK_LIMITS = ((timedelta(minutes=1), 6), (timedelta(hours=1), 40))
# A server that does not answer holds up the others for up to twelve seconds, so it is not tried on every pass.
RETRY_SECONDS = 120
_retry_at: dict[str, float] = {}


def error(code: str, status: int = 409) -> HTTPException:
    return HTTPException(status, PREFIX + code)


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class HostKeyRequest(_Strict):
    address: str = Field(min_length=2, max_length=64)
    ssh_port: int = Field(default=22, ge=1, le=65535, strict=True)


class LoginRequest(HostKeyRequest):
    ssh_user: str | None = Field(default=None, pattern=r"^[a-z_][a-z0-9_-]{0,31}$")

    @field_validator("ssh_user")
    @classmethod
    def _no_direct_root(cls, value):
        if value == "root":
            raise ValueError("use an account with sudo instead of root")
        return value


class CheckRequest(LoginRequest):
    # What the manager compared with the server itself, as ``ssh-keygen -l`` prints it.
    host_key_fingerprint: str = Field(pattern=r"^SHA256:[A-Za-z0-9+/]{43}$")


class Registration(LoginRequest):
    """What the manager decides about a server. The setup command knows it before the host key is known."""

    resident_id: UUID = Field(default_factory=uuid4)
    name: str
    # The manager read that Afterglow gets root on this server.
    accept_root: bool = Field(strict=True)
    # Off unless the manager chose otherwise and typed the name of the server.
    reboot_allowed: bool = Field(default=False, strict=True)
    reboot_confirmation: str = Field(default="", max_length=255)

    @field_validator("name")
    @classmethod
    def _name(cls, value):
        if not (name := normalize_requested_instance_name(value)):
            raise ValueError("name is required")
        return name

    @field_validator("accept_root")
    @classmethod
    def _accepted(cls, value):
        if not value:
            raise ValueError("management needs root on the server")
        return value

    @model_validator(mode="after")
    def _confirmed_reboot(self):
        if self.reboot_allowed and self.reboot_confirmation != self.name:
            raise ValueError("allowing restarts needs the name of the server")
        return self


class AddRequest(CheckRequest, Registration):
    pass


class RebootSettingRequest(_Strict):
    allowed: bool = Field(strict=True)
    # The name of the server, only needed to allow restarts.
    confirmation: str = Field(default="", max_length=255)


class AbandonRequest(_Strict):
    confirmation: str = Field(max_length=255)
    # Bookings that end with it, as the manager saw them.
    booking_ids: set[UUID] = Field(default_factory=set, max_length=256)


# ---------------------------------------------------------------------------
# What the manager runs on the server
# ---------------------------------------------------------------------------


def _sudoers(account: str) -> str:
    return f"/etc/sudoers.d/afterglow-{account}"


def setup_command(account: str, public_key: str) -> str:
    """Create the management account if it is missing, and give it this domain's key and sudo.

    The manager may name an account that already exists, so its other keys stay. Running it again changes nothing.
    """
    return "\n".join(
        (
            f"id -u {account} >/dev/null 2>&1 || sudo useradd --create-home --shell /bin/bash {account}",
            f"home=$(getent passwd {account} | cut -d: -f6); group=$(id -gn {account})",
            f'sudo install -d -m 700 -o {account} -g "$group" "$home/.ssh"',
            f"sudo grep -qsF '{public_key}' \"$home/.ssh/authorized_keys\" || "
            f"echo '{public_key}' | sudo tee -a \"$home/.ssh/authorized_keys\" >/dev/null",
            f'sudo chown {account}:"$group" "$home/.ssh/authorized_keys" && sudo chmod 600 "$home/.ssh/authorized_keys"',
            f"echo '{account} ALL=(ALL) NOPASSWD:ALL' | sudo tee {_sudoers(account)} >/dev/null",
            f"sudo chmod 440 {_sudoers(account)} && sudo visudo -cf {_sudoers(account)}",
        )
    )


def cleanup_command(domain_id: str, account: str, public_key: str) -> str:
    """Take Afterglow's own access away after the management ended.

    Only the account that belongs to this domain is deleted. Any other one may be somebody's, so it loses just the key.
    """
    if account == gpu_resident_ssh.management_account(domain_id):
        return f"sudo rm -f {_sudoers(account)} && sudo userdel --remove {account}"
    blob = public_key.split(" ")[1]
    return "\n".join(
        (
            f"sudo rm -f {_sudoers(account)}",
            f"home=$(getent passwd {account} | cut -d: -f6)",
            f"sudo sed -i '\\#{blob}#d' \"$home/.ssh/authorized_keys\"",
        )
    )


# ---------------------------------------------------------------------------
# Connection check
# ---------------------------------------------------------------------------


def fingerprint(host_key: str) -> str:
    return ssh_key_identity(host_key)[2]


def _stored_fingerprint(host_key: str) -> str:
    return ssh_key_identity(host_key)[0]


async def _admit_check(principal: dict, address: str, port: int, step: str) -> int:
    """Count and record this attempt before anything is contacted.

    The entry belongs to no project: its members read the activity of a project, but the address is for managers and
    administrators only.
    """
    _, domain, user = gpu_resident._scope(principal)
    if not gpu_external_policy.enabled():
        raise error("disabled")
    now = base._db_time(base._clock())
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {f"external:{user}"[:64]})
        for window, limit in CHECK_LIMITS:
            count = await session.scalar(
                select(func.count())
                .select_from(ActivityLog)
                .where(
                    ActivityLog.user_id == user,
                    ActivityLog.action == CHECK_ACTION,
                    ActivityLog.created_at > now - window,
                )
            )
            if (count or 0) >= limit:
                raise error("too_many_checks", 429)
        row = ActivityLog(
            created_at=now,
            project_id="",
            user_id=user,
            username=str(principal.get("username") or user)[:255],
            resource_type="instance",
            action=CHECK_ACTION,
            status="started",
            service="afterglow",
            source="afterglow",
            extra={"domain_id": domain, "address": address[:64], "ssh_port": port, "step": step},
        )
        session.add(row)
        await session.commit()
        return row.id


async def _record_result(entry: int, code: str | None) -> None:
    async with base._storage() as session:
        row = await session.get(ActivityLog, entry)
        if row is not None:
            row.status, row.error_message = "failed" if code else "success", code
            await session.commit()


_STATUS = {gpu_external_policy.DISABLED: 409, gpu_external_policy.UNVERIFIED: 503}


def _refusal(code: str) -> HTTPException:
    if code in gpu_external_policy.CODES:
        return HTTPException(_STATUS.get(code, 422), code)
    return HTTPException(409, code)


async def _recorded(principal: dict, address: str, port: int, step: str, work) -> Any:
    entry = await _admit_check(principal, address, port, step)
    code: str | None = PREFIX + "check_failed"
    try:
        result = await work()
        code = None
        return result
    except gpu_resident_ssh.ManagementSshError as exc:
        code = str(exc)
        raise _refusal(code) from None
    except HTTPException as exc:
        code = str(exc.detail)
        raise
    finally:
        await _record_result(entry, code)


@identity_roles._complete_mutation
async def read_host_key(principal: dict, request: HostKeyRequest) -> dict:
    async def work():
        host_key = await gpu_resident_ssh.read_host_key(request.address, request.ssh_port)
        return {
            "address": str(gpu_external_policy.canonical(request.address)),
            "ssh_port": request.ssh_port,
            "key_type": host_key.split(" ", 1)[0],
            "fingerprint": fingerprint(host_key),
        }

    return await _recorded(principal, request.address, request.ssh_port, "host_key", work)


def _candidate(domain: str, address: str, port: int, ssh_user: str, host_key: str) -> GpuResidentInstance:
    """Not stored: only what a connection needs."""
    return GpuResidentInstance(
        resident_id=str(uuid4()),
        domain_id=domain,
        management=EXTERNAL,
        ssh_user=ssh_user,
        ssh_host_key=host_key,
        floating_ip=address,
        gpu_count=0,
        instance_request={"ssh_port": port},
    )


async def _inspect(candidate: GpuResidentInstance) -> dict:
    """Log in, prove sudo and read the facts. Nothing on the server changes."""
    if await gpu_resident_ssh.run_status(candidate, candidate.floating_ip, "sudo -n true") != 0:
        return {**gpu_external_guest.parse_inspection(b"external 1\n"), "problems": ["sudo"], "warnings": []}
    command = gpu_resident_ssh.root_script(gpu_external_guest.INSPECT)
    status, output = await gpu_resident_ssh.run_output(
        candidate, candidate.floating_ip, command, stdin="", limit=gpu_external_guest.MAX_OUTPUT
    )
    try:
        if status != 0:
            raise gpu_external_guest.ReplyInvalid
        return gpu_external_guest.parse_inspection(output)
    except gpu_external_guest.ReplyInvalid:
        raise error("reply_invalid") from None


async def _confirmed(principal: dict, request: CheckRequest) -> tuple[GpuResidentInstance, dict, set[str]]:
    """Read the host key again, and go on only when it is the one that the manager confirmed.

    Also returns every key that this server may be registered with.
    """
    _, domain, _ = gpu_resident._scope(principal)
    account = request.ssh_user or gpu_resident_ssh.management_account(domain)
    await gpu_resident_ssh.ensure_management_key(domain)
    host_key = await gpu_resident_ssh.read_host_key(request.address, request.ssh_port)
    if fingerprint(host_key) != request.host_key_fingerprint:
        raise gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.HOST_KEY_MISMATCH)
    # Servers added before ED25519 was preferred are pinned to the type that the library asks for first.
    keys = {host_key, await gpu_resident_ssh.read_host_key(request.address, request.ssh_port, "default")}
    address = str(gpu_external_policy.canonical(request.address))
    candidate = _candidate(domain, address, request.ssh_port, account, host_key)
    return candidate, await _inspect(candidate), keys


async def _registered(session, candidate: GpuResidentInstance, keys: set[str]) -> bool:
    """Whether any domain already manages this server. The answer never says which."""
    known = select(GpuExternalServer.resident_id).where(
        or_(
            (GpuExternalServer.address == candidate.floating_ip)
            & (GpuExternalServer.ssh_port == candidate.instance_request["ssh_port"]),
            GpuExternalServer.host_key_fingerprint.in_({_stored_fingerprint(key) for key in keys}),
        )
    )
    same_key = select(GpuResidentInstance.resident_id).where(GpuResidentInstance.ssh_host_key.in_(keys))
    return bool(await session.scalar(known.limit(1)) or await session.scalar(same_key.limit(1)))


@identity_roles._complete_mutation
async def check(principal: dict, request: CheckRequest) -> dict:
    """What the manager sees before adding the server. Nothing is stored."""

    async def work():
        candidate, facts, keys = await _confirmed(principal, request)
        async with base._storage() as session:
            if await _registered(session, candidate, keys):
                raise error("already_registered")
        return {**facts, "address": candidate.floating_ip, "ssh_port": request.ssh_port, "ssh_user": candidate.ssh_user}

    return await _recorded(principal, request.address, request.ssh_port, "login", work)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def _stored_facts(facts: dict) -> dict:
    return {
        key: facts[key]
        for key in ("os", "gpus", "gpu_source", "packages", "hardware", *gpu_external_guest.HARDWARE_FIELDS)
    }


def _same(row: GpuResidentInstance, domain: str, request: AddRequest) -> bool:
    return (
        row.domain_id == domain
        and is_external(row)
        and row.instance_request.get("instance_name", row.name) == request.name
        and row.floating_ip == str(gpu_external_policy.canonical(request.address))
        and row.instance_request["ssh_port"] == request.ssh_port
        and row.ssh_user == (request.ssh_user or gpu_resident_ssh.management_account(domain))
        and row.ssh_host_key is not None
        and fingerprint(row.ssh_host_key) == request.host_key_fingerprint
    )


async def _replayed(session, domain: str, request: AddRequest) -> dict | None:
    row = await session.get(GpuResidentInstance, str(request.resident_id))
    if row is None:
        return None
    try:
        same = _same(row, domain, request)
    except gpu_external_policy.Refused:
        same = False
    if not same:
        raise HTTPException(409, "gpu_resident_idempotency_conflict")
    return gpu_resident._resident_dto(row, manager=True)


@identity_roles._complete_mutation
async def add(principal: dict, request: AddRequest) -> dict:
    """Everything the check showed is proven again here; the browser only names the server and the confirmed key."""
    project, domain, user = gpu_resident._scope(principal)
    await base._verify_project_domain(project, domain)
    async with base._storage() as session:
        if (stored := await _replayed(session, domain, request)) is not None:
            return stored

    async def work():
        candidate, facts, keys = await _confirmed(principal, request)
        if facts["problems"]:
            raise error(facts["problems"][0])
        return await _store(candidate, facts, keys, project, user, request)

    return await _recorded(principal, request.address, request.ssh_port, "add", work)


async def _store(candidate, facts: dict, keys: set[str], project: str, user: str, request: AddRequest) -> dict:
    domain, resident_id, stamp = candidate.domain_id, str(request.resident_id), base._db_time(base._clock())
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {base._MODE_LOCK})
        count = await session.scalar(
            select(func.count()).select_from(GpuResidentInstance).where(GpuResidentInstance.domain_id == domain)
        )
        if (count or 0) >= gpu_resident.MAX_RESIDENT_INSTANCES:
            raise HTTPException(409, "gpu_resident_limit_reached")
        if await session.scalar(
            select(GpuResidentInstance.resident_id)
            .where(GpuResidentInstance.domain_id == domain, GpuResidentInstance.name == request.name)
            .limit(1)
        ):
            raise HTTPException(409, "gpu_resident_name_taken")
        if await _registered(session, candidate, keys):
            raise error("already_registered")
        row = GpuResidentInstance(
            resident_id=resident_id,
            domain_id=domain,
            project_id=project,
            created_by=user,
            name=request.name,
            # No approved profile and no Placement class: such a server is never part of OpenStack capacity or quota.
            gpu_profile="",
            resource_class="",
            gpu_count=facts["gpu_count"],
            profile_fingerprint="",
            instance_request={
                "instance_name": request.name,
                "ssh_port": request.ssh_port,
                REBOOT_ALLOWED: request.reboot_allowed,
                gpu_external_dcgm.KEY: {"state": "queued", "reason": None},
                **_stored_facts(facts),
            },
            status="starting",
            # Marks bookings that were granted. Releases before this feature then keep an access that they cannot
            # withdraw as unresolved, instead of reporting it as closed.
            instance_id=resident_id,
            management=EXTERNAL,
            ssh_user=candidate.ssh_user,
            ssh_host_key=candidate.ssh_host_key,
            floating_ip=candidate.floating_ip,
            created_at=stamp,
            updated_at=stamp,
        )
        session.add(row)
        try:
            await session.flush()
            session.add(
                GpuExternalServer(
                    resident_id=resident_id,
                    domain_id=domain,
                    address=candidate.floating_ip,
                    ssh_port=request.ssh_port,
                    host_key_fingerprint=_stored_fingerprint(candidate.ssh_host_key),
                    created_at=stamp,
                )
            )
            session.add(_activity(row, user, "gpu.external_add", reboot_allowed=request.reboot_allowed))
            result = gpu_resident._resident_dto(row, manager=True)
            await session.commit()
        except IntegrityError as exc:
            # Another request won the race; the constraint tells which of the two answers is right.
            if "uq_gpu_resident_instances_name" in str(exc.orig):
                raise HTTPException(409, "gpu_resident_name_taken") from None
            raise error("already_registered") from None
        return result


def _activity(row: GpuResidentInstance, user: str, action: str, **extra) -> ActivityLog:
    """Read by the members of the project, so without the address."""
    return ActivityLog(
        project_id=row.project_id,
        user_id=user,
        username=user,
        resource_type="instance",
        resource_id=row.resident_id,
        resource_name=row.name,
        action=action,
        status="success",
        service="afterglow",
        source="afterglow",
        extra=extra or None,
    )


async def _owned(session, domain: str, resident_id: str, *, lock: bool = False) -> GpuResidentInstance:
    row = await session.get(GpuResidentInstance, resident_id, with_for_update=lock, populate_existing=lock)
    if row is None or row.domain_id != domain or not is_external(row):
        raise HTTPException(404, "gpu_resident_not_found")
    return row


@identity_roles._complete_mutation
async def recheck(principal: dict, resident_id: str) -> dict:
    """Look at a registered server again, and continue management that a problem stopped.

    The pinned host key is the only one accepted: a server that was installed again is removed and added as a new one.
    """
    _, domain, _ = gpu_resident._scope(principal)
    async with base._storage() as session:
        row = await _owned(session, domain, resident_id)
        if row.status == "removing":
            raise HTTPException(404, "gpu_resident_not_found")
    port = row.instance_request["ssh_port"]

    async def work():
        facts = await _inspect(_candidate(domain, row.floating_ip, port, row.ssh_user, row.ssh_host_key))
        if facts["problems"]:
            raise error(facts["problems"][0])
        async with base._storage() as session:
            await base._lock_profiles(session, domain, {gpu_resident._resident_lock(resident_id)})
            current = await _owned(session, domain, resident_id, lock=True)
            if current.status == "removing":
                raise HTTPException(404, "gpu_resident_not_found")
            booked = await session.scalar(_open_bookings(resident_id).limit(1))
            # Bookings name GPUs by number, so the number of GPUs changes only while nobody has booked.
            if facts["gpu_count"] == current.gpu_count or booked is None:
                current.gpu_count = facts["gpu_count"]
                current.instance_request = {**current.instance_request, **_stored_facts(facts)}
            if current.status != "ready":
                current.status, current.last_error_code = "starting", None
            current.updated_at = base._db_time(base._clock())
            result = gpu_resident._resident_dto(current, manager=True)
            await session.commit()
        _retry_at.pop(resident_id, None)
        return {**result, "warnings": facts["warnings"]}

    return await _recorded(principal, row.floating_ip, port, "recheck", work)


@identity_roles._complete_mutation
async def install_monitoring(principal: dict, resident_id: str) -> dict:
    """Queue an idempotent manager request; the worker is the only installer."""
    _, domain, user = gpu_resident._scope(principal)
    async with base._storage() as session:
        row = await _owned(session, domain, resident_id, lock=True)
        if row.status == "removing":
            raise HTTPException(404, "gpu_resident_not_found")
        if gpu_external_dcgm.dto(row)["state"] not in {"queued", "installed"}:
            gpu_external_dcgm.set_state(row, "queued")
            session.add(_activity(row, user, "gpu.external_dcgm_install"))
            await session.commit()
        return gpu_external_dcgm.dto(row)


async def set_reboot_allowed(principal: dict, resident_id: str, request: RebootSettingRequest) -> dict:
    """Allow or forbid restarts of one server. Forbidding needs no confirmation and also stops what is not done yet."""
    from app.services import gpu_resident_packages

    _, domain, user = gpu_resident._scope(principal)
    now = base._db_time(base._clock())
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {gpu_resident._resident_lock(resident_id)})
        row = await _owned(session, domain, resident_id, lock=True)
        if row.status == "removing":
            raise HTTPException(404, "gpu_resident_not_found")
        if request.allowed and request.confirmation != row.name:
            raise error("reboot_confirmation")
        if reboot_allowed(row) != request.allowed:
            row.instance_request = {**row.instance_request, REBOOT_ALLOWED: request.allowed}
            row.updated_at = now
            session.add(_activity(row, user, "gpu.external_reboot_setting", reboot_allowed=request.allowed))
            if not request.allowed:
                await gpu_resident_packages.permission_withdrawn(session, resident_id, now)
        result = gpu_resident._resident_dto(row, manager=True)
        await session.commit()
        return result


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


def backing_off(resident_id: str) -> bool:
    return _retry_at.get(resident_id, 0) > time.monotonic()


def note_failure(resident_id: str, code: str) -> None:
    if code not in gpu_resident_ssh.BOOKING_FAILURES:
        _retry_at[resident_id] = time.monotonic() + RETRY_SECONDS


async def advance(row: GpuResidentInstance, now: datetime) -> None:
    """One pass over a registered server: is it the same one, are its booking accounts right, and how busy is it."""
    if backing_off(row.resident_id):
        return
    if row.status == "removing":
        await _withdraw(row, now)
        return
    if row.last_error_code == gpu_resident_ssh.HOST_KEY_MISMATCH:
        return  # A changed host key stops management until the manager acts.
    try:
        host_key = await gpu_resident_ssh.probe(row, row.floating_ip)
        await gpu_resident._sync_accounts(row, row.floating_ip, host_key, now)
    except gpu_resident_ssh.ManagementSshError as exc:
        note_failure(row.resident_id, str(exc))
        await gpu_resident._set_resident(row.resident_id, {row.status}, "starting", now=now, error_code=str(exc))
        return
    ready = (
        row
        if row.status == "ready" and row.last_error_code is None
        else await gpu_resident._set_resident(row.resident_id, {row.status}, "ready", now=now)
    )
    if ready is not None and ready.status == "ready":
        await gpu_resident_cpu.observe(ready, now)
    await gpu_external_usage.sample(row)


async def _withdraw(row: GpuResidentInstance, now: datetime) -> None:
    """Close booking accounts and remove rootless integration and owned monitoring before forgetting the host."""
    from app.services import reservation_guest_tools

    try:
        await gpu_resident_ssh.sync(row, row.floating_ip, [])
        await checkpoint()
        await reservation_guest_tools.withdraw_rootless(row)
    except gpu_resident_ssh.ManagementSshError as exc:
        note_failure(row.resident_id, str(exc))
        await gpu_resident._set_resident(row.resident_id, {"removing"}, "removing", now=now, error_code=str(exc))
        return
    if gpu_external_dcgm.dto(row)["state"] != "not_installed":
        result = await gpu_external_dcgm.run(row, "remove")
        if result != "removed":
            await gpu_resident._set_resident(
                row.resident_id,
                {"removing"},
                "removing",
                now=now,
                error_code="gpu_external_dcgm_" + result,
            )
            _retry_at[row.resident_id] = time.monotonic() + RETRY_SECONDS
            return
    await checkpoint()
    async with base._storage() as session:
        stored = await session.get(GpuResidentInstance, row.resident_id, with_for_update=True)
        if stored is not None and stored.status == "removing":
            session.add(_activity(stored, stored.created_by, "gpu.external_remove", access_withdrawn=True))
            await _forget(session, stored)
            await session.commit()


async def _forget(session, row: GpuResidentInstance) -> None:
    from app.services import gpu_resident_packages

    await gpu_resident_packages.forget(session, row.resident_id)
    await session.execute(delete(GpuExternalServer).where(GpuExternalServer.resident_id == row.resident_id))
    await session.delete(row)


# ---------------------------------------------------------------------------
# Removal without contact
# ---------------------------------------------------------------------------


def _open_bookings(resident_id: str):
    return (
        select(GpuReservation)
        .where(
            GpuReservation.resident_id == resident_id,
            or_(
                GpuReservation.status.in_(base._HELD),
                GpuReservation.instance_id.is_not(None) & GpuReservation.resource_released_at.is_(None),
            ),
        )
        .order_by(GpuReservation.starts_at, GpuReservation.reservation_id)
    )


async def _contact(row: GpuResidentInstance) -> str | None:
    """Why the server cannot be managed now; None when it can."""
    try:
        await gpu_resident_ssh.probe(row, row.floating_ip)
    except gpu_resident_ssh.ManagementSshError as exc:
        return str(exc)
    return None


async def removal_preview(principal: dict, resident_id: str) -> dict:
    """Whether Afterglow can still withdraw its access, and what stays on the server in either case."""
    _, domain, _ = gpu_resident._scope(principal)
    async with base._storage() as session:
        row = await _owned(session, domain, resident_id)
        bookings = (await session.scalars(_open_bookings(resident_id))).all()
        accounts = (
            await session.scalars(
                select(GpuReservation.access_user)
                .where(
                    GpuReservation.resident_id == resident_id,
                    GpuReservation.instance_id.is_not(None),
                    GpuReservation.access_user.is_not(None),
                )
                .distinct()
                .order_by(GpuReservation.access_user)
                .limit(256)
            )
        ).all()
    code = await _contact(row)
    public_key = await gpu_resident_ssh.ensure_management_key(domain)
    return {
        "resident_id": resident_id,
        "confirmation_name": row.name,
        "reachable": code is None,
        "error_code": code,
        "management_account": row.ssh_user,
        "cleanup_command": cleanup_command(domain, row.ssh_user, public_key),
        "accounts": list(accounts),
        "bookings": [
            {
                "id": item.reservation_id,
                "user": item.access_user,
                "status": item.status,
                "starts_at": base._iso(item.starts_at),
                "ends_at": base._iso(item.ends_at),
                "access_open": item.instance_id is not None and item.resource_released_at is None,
            }
            for item in bookings
        ],
    }


@identity_roles._complete_mutation
async def abandon(principal: dict, resident_id: str, request: AbandonRequest) -> dict:
    """End management of a server that Afterglow cannot reach. Its bookings end; what is on the server stays there."""
    _, domain, user = gpu_resident._scope(principal)
    async with base._storage() as session:
        row = await _owned(session, domain, resident_id)
    if request.confirmation != row.name:
        raise error("removal_confirmation")
    if await _contact(row) is None:
        raise error("still_reachable")
    stamp = base._db_time(base._clock())
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {gpu_resident._resident_lock(resident_id)})
        row = await _owned(session, domain, resident_id, lock=True)
        bookings = (await session.scalars(_open_bookings(resident_id).with_for_update())).all()
        if {item.reservation_id for item in bookings} != {str(item) for item in request.booking_ids}:
            raise error("removal_changed")
        for item in bookings:
            if item.status in base._HELD:
                item.status = "completed" if item.instance_id else "cancelled"
            item.last_error_code = PREFIX + "server_removed"
            item.resource_released_at = item.resource_released_at or stamp
            item.updated_at = stamp
        accounts = sorted({item.access_user for item in bookings if item.instance_id and item.access_user})
        session.add(_activity(row, user, "gpu.external_remove", access_withdrawn=False, accounts=accounts))
        await _forget(session, row)
        await session.commit()
    _retry_at.pop(resident_id, None)
    LOG.warning("External server removed without contact (resident=%s, open accounts=%d)", resident_id, len(accounts))
    return {"resident_id": resident_id, "accounts": accounts}
