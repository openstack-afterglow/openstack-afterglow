"""One setup command for one server that joins: prepare it, check it, register it and look at its packages.

The manager says which server it is and agrees to root access first. The script prepares the server and reports its
public host keys back once, over HTTPS and with the code of this command. From then on everything happens here, with the
rights of that manager as they are at that moment, through the same functions that the wizard uses by hand.

The address is the one that the manager typed. A report cannot change it, and the address policy applies to every
connection. A reported host key only says which key the server at that address must present.

``linked`` prepares an instance of this cloud. Linking it needs the session of the manager, so the report only tells the
wizard that the script came to its end.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import timedelta
from typing import Annotated, Literal

import asyncssh
from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import func, select

from app.models.activity import ActivityLog
from app.models.db import GpuResidentInstance
from app.models.gpu_external_server import GpuExternalServer
from app.models.gpu_resident_package import GpuResidentPackageOperation
from app.services import (
    domain_scope,
    gpu_external_policy,
    gpu_resident,
    gpu_resident_packages,
    gpu_resident_ssh,
    identity_roles,
    space_policy,
)
from app.services import gpu_external_servers as servers
from app.services import gpu_reservations as base
from app.services import gpu_server_script as scripts

LOG = logging.getLogger(__name__)
PREFIX = "gpu_external_setup_"
ACTION = "gpu.server_setup"
# The activity log is what is counted, so every controller agrees.
CREATE_LIMITS = ((timedelta(minutes=1), 6), (timedelta(hours=1), 60))
STAGES = {"external": ("setup", "host_key", "check", "register", "packages"), "linked": ("setup",)}
MAX_REPORT = 8 * 1024
LEASE_SECONDS = 60
POLL_SECONDS = 2.0
READY_SECONDS = 150
PACKAGES_SECONDS = 240
_HOST_KEYS = re.compile(r"ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)")
_CODE = re.compile(r"gpu_[a-z0-9_]{1,80}")
_running: set[asyncio.Task] = set()


def error(code: str, status: int = 409) -> HTTPException:
    return HTTPException(status, PREFIX + code)


class ExternalSetup(servers.Registration):
    kind: Literal["external"]


class LinkedSetup(servers._Strict):
    kind: Literal["linked"]
    instance_id: str = Field(pattern=r"^[A-Za-z0-9-]{1,64}$")
    ssh_user: str | None = Field(default=None, pattern=r"^[a-z_][a-z0-9_-]{0,31}$")

    _no_direct_root = servers.LoginRequest._no_direct_root


SetupRequest = Annotated[ExternalSetup | LinkedSetup, Field(discriminator="kind")]


# ---------------------------------------------------------------------------
# The manager
# ---------------------------------------------------------------------------


async def _precheck(domain: str, request: ExternalSetup) -> None:
    """Refuse now what would be refused after the manager has run the command. Nothing contacts the server."""
    if not gpu_external_policy.enabled():
        raise servers.error("disabled")
    try:
        address = await gpu_external_policy.require(request.address, registering=True)
    except gpu_external_policy.Refused as exc:
        raise servers._refusal(str(exc)) from None
    async with base._storage() as session:
        if await base.domain_mode(session, domain) != "resident":
            raise HTTPException(409, "gpu_resident_mode_required")
        if await session.scalar(
            select(GpuResidentInstance.resident_id)
            .where(GpuResidentInstance.domain_id == domain, GpuResidentInstance.name == request.name)
            .limit(1)
        ):
            raise HTTPException(409, "gpu_resident_name_taken")
        if await session.scalar(
            select(GpuExternalServer.resident_id)
            .where(GpuExternalServer.address == address, GpuExternalServer.ssh_port == request.ssh_port)
            .limit(1)
        ):
            raise servers.error("already_registered")


async def _record(principal: dict, kind: str, account: str, address: str | None) -> None:
    """Count and record this command before it exists. The entry never has the code.

    It belongs to no project, because the members of a project read its activity but must not see the address.
    """
    _, domain, user = gpu_resident._scope(principal)
    now = base._db_time(base._clock())
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {f"setup:{user}"[:64]})
        for window, limit in CREATE_LIMITS:
            count = await session.scalar(
                select(func.count())
                .select_from(ActivityLog)
                .where(ActivityLog.user_id == user, ActivityLog.action == ACTION, ActivityLog.created_at > now - window)
            )
            if (count or 0) >= limit:
                raise error("too_many", 429)
        session.add(
            ActivityLog(
                created_at=now,
                project_id="",
                user_id=user,
                username=str(principal.get("username") or user)[:255],
                resource_type="instance",
                action=ACTION,
                status="success",
                service="afterglow",
                source="afterglow",
                extra={"domain_id": domain, "kind": kind, "account": account, "address": address},
            )
        )
        await session.commit()


@identity_roles._complete_mutation
async def create(principal: dict, request: ExternalSetup | LinkedSetup) -> dict:
    project, domain, user = gpu_resident._scope(principal)
    if not scripts.available():
        raise error("no_address")
    await base._verify_project_domain(project, domain)
    external = isinstance(request, ExternalSetup)
    account = request.ssh_user or gpu_resident_ssh.management_account(domain)
    if external:
        await _precheck(domain, request)
    await _record(principal, request.kind, account, request.address if external else None)
    public_key = " ".join((await gpu_resident_ssh.ensure_management_key(domain)).split(" ")[:2])
    data = {
        # The domain comes from the session of the manager and from nowhere else.
        "principal": {
            "project_id": project,
            "domain_id": domain,
            "user_id": user,
            "username": str(principal.get("username") or user)[:255],
        },
        "account": account,
        "public_key": public_key,
        "request": request.model_dump(mode="json", exclude={"kind"}),
    }
    task, url = await scripts.issue(request.kind, data)
    return {**await _view(task), **scripts.commands(url)}


async def _owned(principal: dict, setup_id: str) -> scripts.Task:
    _, domain, _ = gpu_resident._scope(principal)
    task = await scripts.read(setup_id)
    if task is None or task.kind not in STAGES or task.data["principal"]["domain_id"] != domain:
        raise error("not_found", 404)
    return task


async def view(principal: dict, setup_id: str) -> dict:
    return await _view(await _owned(principal, setup_id))


async def cancel(principal: dict, setup_id: str) -> dict:
    """The code stops working. A registration that has begun is not interrupted; the server is removed like any other."""
    task = await _owned(principal, setup_id)
    if await _state(task) not in {"done", "cancelled"}:
        if not await scripts.decide(setup_id, "cancel"):
            raise error("busy")
        await scripts.write(setup_id, state="cancelled")
    return await view(principal, setup_id)


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------


def _json(task: scripts.Task, field: str, default):
    return json.loads(task.fields[field]) if field in task.fields else default


async def _state(task: scripts.Task) -> str:
    """waiting, checking, failed (the same command may run again), done, cancelled or expired."""
    state = task.fields.get("state", "waiting")
    if task.fields.get("decision") == "cancel":
        return "cancelled"
    if state == "checking" and not await scripts.leased(task.id):
        # The process that followed this report has ended. A registration that happened stays.
        task = await scripts.read(task.id) or task
        state = task.fields.get("state", "waiting")
        if state == "checking":
            state = "done" if "resident_id" in task.fields else "failed"
    return "expired" if state in {"waiting", "failed"} and task.expired else state


async def _view(task: scripts.Task) -> dict:
    state = await _state(task)
    found = _json(task, "stages", {})
    code = task.fields.get("error_code") or None
    stages = []
    for name in STAGES[task.kind]:
        stage = {"name": name, "status": "pending", "error_code": None, **found.get(name, {})}
        if name == "setup" and stage["status"] == "pending" and "fetched" in task.fields and state == "waiting":
            stage["status"] = "running"
        elif stage["status"] == "running" and state not in {"checking", "waiting"}:  # Interrupted.
            stage["status"] = "skipped" if state in {"done", "cancelled", "expired"} else "failed"
            stage["error_code"] = PREFIX + ("packages_later" if state == "done" else "interrupted")
        stages.append(stage)
    if state == "failed" and code is None:
        code = PREFIX + "interrupted"
    return {
        "id": task.id,
        "kind": task.kind,
        "state": state,
        "expires_at": task.expires_at,
        "account": task.data["account"],
        # Only that it was downloaded. Whether it worked is what the stages say.
        "fetched": "fetched" in task.fields,
        "stages": stages,
        "error_code": code if state == "failed" else None,
        "ports": _json(task, "ports", []),
        "host_keys": _json(task, "host_keys", []),
        "host_key_fingerprint": task.fields.get("host_key_fingerprint"),
        "facts": _json(task, "facts", None),
        "packages": _json(task, "packages", None),
        "resident_id": task.fields.get("resident_id"),
    }


# ---------------------------------------------------------------------------
# The script
# ---------------------------------------------------------------------------


async def _open(code: str) -> scripts.Task | None:
    """The task of a code that may still be used. Every reason against it looks the same."""
    task = await scripts.find(code)
    if task is None or task.expired:
        return None
    if task.kind in STAGES and not await space_policy.allows_deferred_work(task.data["principal"].get("domain_id")):
        return None
    if task.kind in STAGES and (
        "resident_id" in task.fields or await _state(task) not in {"waiting", "failed", "checking"}
    ):
        return None
    return task


async def script(code: str) -> str | None:
    task = await _open(code)
    if task is None:
        return None
    text = scripts.SCRIPTS[task.kind](task.kind, task.data, f"{scripts.base_url()}{scripts.PATH}/{code}")
    await scripts.write(task.id, fetched="1")
    return text


def parse_report(body: bytes) -> tuple[list[int], list[dict]]:
    """Ports and public host keys from untrusted lines. Anything unknown is an error, never something to guess at."""
    ports: list[int] = []
    keys: dict[str, dict] = {}
    try:
        lines = body.decode("ascii").splitlines()
    except UnicodeDecodeError:
        raise error("report_invalid", 400) from None
    if len(lines) > 32:
        raise error("report_invalid", 400)
    for line in lines:
        match line.split(" "):
            case ["port", number] if re.fullmatch(r"[1-9][0-9]{0,4}", number) and int(number) <= 65535:
                ports.append(int(number))
            case ["key", kind, blob] if len(blob) <= 4096 and re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", blob):
                if not _HOST_KEYS.fullmatch(kind):
                    continue  # A type that Afterglow does not use.
                try:
                    key = asyncssh.import_public_key(f"{kind} {blob}").export_public_key().decode().strip()
                except (asyncssh.Error, ValueError):
                    raise error("report_invalid", 400) from None
                keys[kind] = {"key_type": kind, "fingerprint": servers.fingerprint(" ".join(key.split(" ")[:2]))}
            case _:
                raise error("report_invalid", 400)
    if not keys:
        raise error("report_invalid", 400)
    return sorted(set(ports))[:8], list(keys.values())[:8]


async def report(code: str, body: bytes) -> bool:
    """Take the report of a script. False when the code does not work (any more)."""
    task = await _open(code)
    if task is None or task.kind not in scripts.REPORTS:
        return False
    await scripts.REPORTS[task.kind](task, body)
    return True


async def _report_linked(task: scripts.Task, body: bytes) -> None:
    ports, keys = parse_report(body)
    await scripts.write(
        task.id,
        fetched="1",
        state="done",
        ports=json.dumps(ports),
        host_keys=json.dumps(keys),
        stages=json.dumps({"setup": {"status": "done"}}),
    )


async def _report_external(task: scripts.Task, body: bytes) -> None:
    ports, keys = parse_report(body)
    if not await scripts.lease(task.id, LEASE_SECONDS):
        return  # Another run of the same command is being followed.
    try:
        current = await scripts.read(task.id)
        if current is None or "resident_id" in current.fields or current.fields.get("decision") == "cancel":
            await scripts.release(task.id)
            return
        await scripts.write(
            task.id,
            fetched="1",
            state="checking",
            error_code="",
            ports=json.dumps(ports),
            host_keys=json.dumps(keys),
            stages=json.dumps({"setup": {"status": "done"}}),
        )
    except BaseException:
        await scripts.release(task.id)
        raise
    job = asyncio.create_task(_follow(task, ports, {key["fingerprint"] for key in keys}))
    _running.add(job)
    job.add_done_callback(_running.discard)


scripts.REPORTS.update(external=_report_external, linked=_report_linked)


# ---------------------------------------------------------------------------
# After the report
# ---------------------------------------------------------------------------


class _Stopped(Exception):
    """A stable code that the wizard and the script can explain."""


class _Progress:
    def __init__(self, task_id: str):
        self.task_id = task_id
        self.stages: dict[str, dict] = {"setup": {"status": "done"}}
        self.current = "host_key"

    async def set(self, name: str, status: str, code: str | None = None, **fields: str) -> None:
        self.current = name
        self.stages[name] = {"status": status, "error_code": code}
        await scripts.write(self.task_id, stages=json.dumps(self.stages), **fields)


def _code(exc: Exception) -> str:
    detail = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
    return detail if _CODE.fullmatch(detail) else PREFIX + "failed"


async def _keep_lease(task_id: str) -> None:
    while True:
        await asyncio.sleep(LEASE_SECONDS / 4)
        try:
            await scripts.lease(task_id, LEASE_SECONDS, renew=True)
        except HTTPException:
            continue


async def _follow(task: scripts.Task, ports: list[int], fingerprints: set[str]) -> None:
    progress = _Progress(task.id)
    keeper = asyncio.create_task(_keep_lease(task.id))
    try:
        try:
            await _join(task, ports, fingerprints, progress)
            await scripts.write(task.id, state="done")
        except (HTTPException, _Stopped) as exc:
            code = _code(exc)
            await progress.set(progress.current, "failed", code, state="failed", error_code=code)
        except Exception as exc:
            LOG.error("Setup of a server failed (task=%s, stage=%s, %s)", task.id, progress.current, type(exc).__name__)
            code = PREFIX + "failed"
            await progress.set(progress.current, "failed", code, state="failed", error_code=code)
    except HTTPException:
        LOG.warning("The result of a server setup could not be stored (task=%s)", task.id)
    finally:
        keeper.cancel()
        try:
            await scripts.release(task.id)
        except HTTPException:
            pass  # It runs out by itself.


async def _still_manager(principal: dict) -> bool:
    if not await space_policy.allows_deferred_work(principal.get("domain_id")):
        return False
    try:
        return await domain_scope.principal_is_domain_manager(principal)
    except HTTPException as exc:
        if exc.status_code in {401, 403}:  # Disabled, deleted or no longer in this domain.
            return False
        raise


async def _join(task: scripts.Task, ports: list[int], fingerprints: set[str], progress: _Progress) -> None:
    principal, request = task.data["principal"], servers.Registration(**task.data["request"])
    await progress.set("host_key", "running")
    # The command may be half an hour old. What counts is what this person may do now.
    if not await _still_manager(principal):
        raise _Stopped(PREFIX + "not_manager")
    async with base._storage() as session:
        # An earlier run of this command was interrupted right after the registration; ``add`` then answers again.
        registered = await session.get(GpuResidentInstance, str(request.resident_id)) is not None
    target = {"address": request.address, "ssh_port": request.ssh_port}
    try:
        seen = await servers.read_host_key(principal, servers.HostKeyRequest(**target))
    except HTTPException as exc:
        if exc.detail == gpu_resident_ssh.UNREACHABLE and ports and request.ssh_port not in ports:
            raise _Stopped(PREFIX + "port") from None
        raise
    if seen["fingerprint"] not in fingerprints:
        raise _Stopped(gpu_resident_ssh.HOST_KEY_MISMATCH)
    login = {**target, "ssh_user": task.data["account"], "host_key_fingerprint": seen["fingerprint"]}
    await progress.set("host_key", "done", host_key_fingerprint=seen["fingerprint"])

    if registered:
        await progress.set("check", "done")
    else:
        await progress.set("check", "running")
        facts = await servers.check(principal, servers.CheckRequest(**login))
        if facts["problems"]:
            raise _Stopped(servers.PREFIX + facts["problems"][0])
        shown = {key: facts[key] for key in ("os", "gpus", "gpu_count", "problems", "warnings")}
        await progress.set("check", "done", facts=json.dumps(shown))

    await progress.set("register", "running")
    if not await scripts.decide(task.id, "register"):
        raise _Stopped(PREFIX + "cancelled")
    try:
        # ``add`` proves everything once more, also that the same host key answers.
        row = await servers.add(principal, servers.AddRequest(**{**task.data["request"], **login}))
    except BaseException:
        await scripts.undecide(task.id)
        raise
    await progress.set("register", "done", resident_id=row["resident_id"])
    # Registered: nothing after this makes the command fail.
    await progress.set("packages", "running")
    try:
        status, code, totals = await _check_packages(principal, row["resident_id"])
    except HTTPException as exc:
        status, code, totals = "failed", _code(exc), None
    await progress.set("packages", status, code, **({"packages": json.dumps(totals)} if totals else {}))


async def _poll(seconds: float, look):
    """The first answer of ``look`` that is not None, or None when the time is over."""
    deadline = time.monotonic() + seconds
    while (answer := await look()) is None and time.monotonic() < deadline:
        await asyncio.sleep(POLL_SECONDS)
    return answer


async def _check_packages(principal: dict, resident_id: str) -> tuple[str, str | None, dict | None]:
    """The check of the package screen: it reads new package lists and installs nothing."""
    later = ("skipped", PREFIX + "packages_later", None)

    async def usable():
        async with base._storage() as session:
            row = await session.get(GpuResidentInstance, resident_id)
        if row is None or row.status == "removing":
            return "gone"
        blocker = gpu_resident_packages.resident_blocker(row)
        # The scheduler looks at a new server first.
        return None if blocker == "not_ready" else blocker or "ready"

    state = await _poll(READY_SECONDS, usable)
    if state in {None, "gone"}:
        return later
    if state != "ready":
        return "skipped", gpu_resident_packages.PREFIX + state, None
    request = gpu_resident_packages.CheckRequest(resident_ids=[resident_id])
    item = (await gpu_resident_packages.check(principal, request))["items"][0]
    if item["error_code"]:
        return "failed", item["error_code"], None

    async def finished():
        async with base._storage() as session:
            operation = await session.get(GpuResidentPackageOperation, item["operation"]["id"])
            if operation is None:
                return "gone", None, None
            totals = (operation.report or {}).get("totals") or {}
            return (operation.outcome, operation.error_code, totals) if operation.outcome else None

    outcome, code, totals = await _poll(PACKAGES_SECONDS, finished) or ("gone", None, None)
    if outcome == "gone":
        return later
    if outcome not in {"succeeded", "partial"}:
        return "failed", code or PREFIX + "packages_failed", None
    return "done", None, {key: int(totals.get(key) or 0) for key in ("pending", "security")}


# ---------------------------------------------------------------------------
# What the script prints about it
# ---------------------------------------------------------------------------

_STAGE_TEXT = {
    "setup": ("서버 준비", "Server prepared"),
    "host_key": ("호스트 키 확인", "Host key"),
    "check": ("로그인, sudo, 시스템, GPU 점검", "Login, sudo, system and GPU"),
    "register": ("Afterglow에 등록", "Registration"),
    "packages": ("패키지 정보 확인 (설치하지 않음)", "Package information (nothing is installed)"),
}
_REASONS = {
    gpu_resident_ssh.HOST_KEY_MISMATCH: (
        "마법사에 입력한 주소의 서버가 이 서버와 다른 호스트 키를 보냈습니다. 주소가 이 서버의 것인지 확인하세요.",
        "The server at the address in the wizard has another host key than this one. Check the address.",
    ),
    gpu_resident_ssh.UNREACHABLE: (
        "Afterglow가 마법사에 입력한 주소와 포트로 접속하지 못했습니다. 주소와 방화벽을 확인하세요.",
        "Afterglow cannot reach the address and port from the wizard. Check them and the firewall.",
    ),
    PREFIX + "port": (
        "마법사에 입력한 포트로 접속하지 못했습니다. 이 서버의 SSH는 다른 포트를 사용합니다.",
        "The port from the wizard does not answer. SSH uses another port on this server.",
    ),
    gpu_resident_ssh.LOGIN_FAILED: (
        "관리 계정으로 로그인하지 못했습니다. SSH 설정이 공개 키 로그인을 막는지 확인하세요.",
        "The management account cannot log in. Check whether the SSH settings refuse public keys.",
    ),
    gpu_resident_ssh.SUDO_REFUSED: (
        "관리 계정이 비밀번호 없이 sudo를 쓸 수 없습니다.",
        "The management account cannot use sudo without a password.",
    ),
    servers.PREFIX + "sshd_layout": (
        "SSH 설정에 예약 계정용 규칙을 안전하게 추가할 수 없습니다.",
        "Rules for booking accounts cannot be added to the SSH settings safely.",
    ),
    servers.PREFIX + "sshd_allow_list": (
        "SSH 설정의 AllowUsers 또는 AllowGroups가 예약 계정을 막습니다.",
        "AllowUsers or AllowGroups in the SSH settings would refuse booking accounts.",
    ),
    servers.PREFIX + "already_registered": (
        "이 서버는 이미 Afterglow에 등록되어 있습니다.",
        "This server is already in Afterglow.",
    ),
    servers.PREFIX + "too_many_checks": (
        "접속 점검이 너무 많습니다. 잠시 뒤 다시 실행하세요.",
        "Too many connection checks. Run it again in a moment.",
    ),
    gpu_external_policy.REFUSED: ("정책이 이 주소를 허용하지 않습니다.", "The policy does not allow this address."),
    PREFIX + "not_manager": (
        "이 명령을 만든 사람에게 더 이상 권한이 없습니다.",
        "The person who made this command is no longer allowed to do this.",
    ),
    gpu_resident_packages.PREFIX + "unsupported": (
        "Ubuntu와 Debian에서만 지원합니다.",
        "Only for Ubuntu and Debian.",
    ),
    gpu_resident_packages.PREFIX + "account": (
        "Afterglow 전용 관리 계정에서만 지원합니다.",
        "Only with Afterglow's own management account.",
    ),
    PREFIX + "packages_later": (
        "아직 끝나지 않았습니다. 패키지 화면에서 볼 수 있습니다.",
        "Not finished yet. See the package screen.",
    ),
}
_OTHER = ("자세한 이유는 마법사에서 확인하세요.", "The wizard shows the reason.")


async def status_text(code: str) -> str | None:
    """Lines for the script. It holds the code, so it learns how far its own setup is and nothing more."""
    task = await scripts.find(code)
    if task is None or task.kind not in STAGES:
        return None
    shown = await _view(task)
    lines = ["afterglow-join 1"]
    for number, stage in enumerate(shown["stages"], 1):
        korean, english = _STAGE_TEXT[stage["name"]]
        if stage["error_code"]:
            why = _REASONS.get(stage["error_code"], _OTHER)
            korean, english = f"{korean}: {why[0]}", f"{english}: {why[1]}"
        lines.append(f"stage {number} {stage['status']} {korean} / {english}")
    lines.append(f"state {shown['state']}")
    return "\n".join(lines) + "\n"
