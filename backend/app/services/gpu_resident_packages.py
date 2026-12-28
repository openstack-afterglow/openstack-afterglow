"""Admission, view and guards for package updates and installations in resident guests.

A run repeats exactly what a finished check of the same instance showed: the caller names the check, the bookings and the
packages that may be removed, and nothing else. The guest is only contacted by ``gpu_resident_package_worker``.
"""

import hashlib
import json
from datetime import timedelta
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import defer

from app.models.activity import ActivityLog
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_package_request import (
    GpuPackageRepositoryAnalysis,
    GpuPackageRequest,
    GpuResidentPackageInventory,
)
from app.models.gpu_resident_package import GpuResidentPackageOperation as Operation
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan
from app.services import (
    gpu_apt_templates,
    gpu_package_repositories,
    gpu_resident,
    gpu_resident_capabilities,
    gpu_resident_package_guest,
    gpu_resident_resize,
    gpu_resident_ssh,
    identity_roles,
)
from app.services import gpu_reservations as base

PREFIX = "gpu_resident_packages_"
BOOKING_NOTICE = PREFIX + "running"
REBOOT_NOTICE = PREFIX + "rebooting"
UNREACHABLE = PREFIX + "unreachable"
REBOOT_DENIED = "reboot_not_allowed"
GPU_DENIED = "gpu_not_allowed"
MAX_PACKAGES = 32
# A check older than this says too little about the guest.
CHECK_VALID = timedelta(hours=2)
# Without contact for this long, a dead instance may still be removed.
ABANDONED = timedelta(hours=1)
KEEP = 20
# Neither packages nor services change, so bookings are not told and volumes do not wait.
QUIET = ("check", "source")
# Loan steps in which nothing in the guest or in Nova is changing.
RESTING_LOANS = ("mounted",)


def error(code: str, status: int = 409) -> HTTPException:
    return HTTPException(status, PREFIX + code)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RepositoryChoice(_Strict):
    """An analysed repository. ``low`` never replaces what is installed; ``normal`` treats it like the distribution."""

    analysis_id: UUID
    priority: Literal["low", "normal"] = "low"


class CheckRequest(_Strict):
    resident_ids: list[UUID] = Field(min_length=1, max_length=gpu_resident.MAX_RESIDENT_INSTANCES)
    update: Literal["none", "all", "security"] = "none"
    packages: list[str] = Field(default_factory=list, max_length=MAX_PACKAGES)
    include_gpu: bool = False
    repository: RepositoryChoice | None = None
    template: gpu_apt_templates.Choice | None = None

    @field_validator("resident_ids")
    @classmethod
    def _distinct(cls, value):
        return list(dict.fromkeys(value))

    _specs = field_validator("packages")(gpu_package_repositories.package_specs)

    @model_validator(mode="after")
    def _gpu_is_a_separate_choice(self):
        if not self.include_gpu and any(map(gpu_resident_package_guest.protected, self.packages)):
            raise ValueError("GPU and kernel packages must be included explicitly")
        if self.template and (self.packages or self.repository or self.update != "none"):
            raise ValueError("a template supplies the repository and packages")
        if (self.repository or self.template) and len(self.resident_ids) != 1:
            raise ValueError("a repository is analysed for one instance")
        return self


class RunItem(_Strict):
    resident_id: UUID
    check_id: UUID
    affected_ids: set[UUID] = Field(max_length=64)
    removals: list[str] = Field(default_factory=list, max_length=gpu_resident_package_guest.MAX_ROWS)
    # What the page showed, see ``digest``. A client that sends it is told when that is no longer the same.
    digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class RunRequest(_Strict):
    instances: list[RunItem] = Field(min_length=1, max_length=gpu_resident.MAX_RESIDENT_INSTANCES)

    @field_validator("instances")
    @classmethod
    def _distinct(cls, value):
        if len({item.resident_id for item in value}) != len(value):
            raise ValueError("an instance is named twice")
        return value


class SourceRequest(_Strict):
    """Only a repository that Afterglow added; the guest refuses every other one."""

    resident_id: UUID
    source: str = Field(pattern=rf"^{gpu_resident_package_guest.SOURCE_NAME}$")
    action: Literal["disable", "remove"]


class RebootItem(_Strict):
    resident_id: UUID
    affected_ids: set[UUID] = Field(max_length=64)


class RebootRequest(_Strict):
    instances: list[RebootItem] = Field(min_length=1, max_length=gpu_resident.MAX_RESIDENT_INSTANCES)

    @field_validator("instances")
    @classmethod
    def _distinct(cls, value):
        if len({item.resident_id for item in value}) != len(value):
            raise ValueError("an instance is named twice")
        return value


def _iso(value) -> str | None:
    return base._iso(value) if value else None


def digest(row: Operation) -> str:
    """Names everything that an approval of this check agrees to: any other value of any of it gives another digest."""
    request, report = row.request, row.report or {}
    repository = request.get("repository") or {}
    shown = {
        "resident": row.resident_id,
        "update": request.get("update", "none"),
        "packages": sorted(request.get("packages", [])),
        "include_gpu": bool(request.get("include_gpu")),
        "repository": {
            key: repository.get(key)
            for key in (
                "name",
                "uri",
                "suite",
                "parts",
                "priority",
                "pin",
                "fingerprints",
                "key_sha256",
                "template_id",
                "template_version",
                "architectures",
                "release",
                "codename",
                "architecture",
            )
        },
        "plan": sorted([item["action"], item["name"], item["old"], item["new"]] for item in report.get("plan", [])),
        "removals": sorted({item["name"] for item in report.get("removals", [])}),
    }
    return hashlib.sha256(json.dumps(shown, sort_keys=True).encode()).hexdigest()


def dto(row: Operation) -> dict:
    """Without the package lists and the log, which only the detail returns."""
    report = row.report or {}
    return {
        "id": row.id,
        "resident_id": row.resident_id,
        "kind": row.kind,
        "status": row.outcome or "working",
        "step": row.step,
        "phase": row.phase,
        "error_code": row.error_code,
        "cancel_requested": row.cancel_requested,
        "request": {
            "update": row.request.get("update", "none"),
            "packages": row.request.get("packages", []),
            "include_gpu": bool(row.request.get("include_gpu")),
            "removals": row.request.get("removals", []),
            "repository": gpu_package_repositories.public(row.request.get("repository")),
            "request_id": row.request.get("request_id"),
            "source": row.request.get("source"),
            "action": row.request.get("action"),
        },
        "actor": row.request.get("actor") or row.actor_id,
        "created_at": _iso(row.created_at),
        "started_at": _iso(row.started_at),
        "finished_at": _iso(row.finished_at),
        "report": {
            key: report.get(key)
            for key in (
                "os",
                "kernel",
                "totals",
                "steps",
                "warnings",
                "gpu",
                "gpu_before",
                "reboot_required",
                "repository",
            )
        }
        if report
        else None,
    }


def detail(row: Operation) -> dict:
    report = row.report or {}
    keys = (
        "pending",
        "changed",
        "plan",
        "removals",
        "blocked",
        "unknown",
        "space_kib",
        "affects_now",
        "affects_normal",
    )
    return {
        **dto(row),
        **{key: report.get(key) for key in keys},
        "log": row.log or "",
        "digest": digest(row) if row.kind == "check" and row.outcome in {"succeeded", "partial"} else None,
    }


# ---------------------------------------------------------------------------
# Guards
# ---------------------------------------------------------------------------


async def active(session, resident_id: str) -> Operation | None:
    return await session.scalar(select(Operation).where(Operation.active_resident_id == resident_id))


async def assert_idle(session, resident_id: str) -> None:
    if await active(session, resident_id) is not None:
        raise error("in_progress")


async def release_for_removal(session, resident_id: str, now) -> None:
    """Removal waits for the guest, unless nobody has reached it for a while: then nothing can be waited for."""
    row = await active(session, resident_id)
    if row is None:
        return
    if row.error_code != UNREACHABLE or (row.contact_at or row.created_at) > now - ABANDONED:
        raise error("in_progress")


async def forget(session, resident_id: str) -> None:
    for model in (Operation, GpuPackageRequest, GpuPackageRepositoryAnalysis, GpuResidentPackageInventory):
        await session.execute(delete(model).where(model.resident_id == resident_id))


def changing(resident_id):
    """SQL condition: an accepted operation may be changing this guest, so volume steps wait."""
    return (
        select(Operation.id)
        .where(
            Operation.active_resident_id == resident_id,
            Operation.kind.not_in(QUIET),
            Operation.step != "queued",
            or_(Operation.error_code.is_(None), Operation.error_code != UNREACHABLE),
        )
        .exists()
    )


async def volumes_blocker(session, resident_id: str, *, reboot: bool) -> str | None:
    if await session.scalar(
        select(GpuResidentVolume.id)
        .where(GpuResidentVolume.resident_id == resident_id, GpuResidentVolume.status == "working")
        .limit(1)
    ):
        return "volume_busy"
    loans = select(GpuResidentVolumeLoan.id).where(
        GpuResidentVolumeLoan.resident_id == resident_id, GpuResidentVolumeLoan.active_volume_id.is_not(None)
    )
    if await session.scalar(loans.where(GpuResidentVolumeLoan.step.not_in(RESTING_LOANS)).limit(1)):
        return "volume_busy"
    # A borrowed volume is not mounted again after a boot.
    if reboot and await session.scalar(loans.limit(1)):
        return "volumes_borrowed"
    from app.services.gpu_shared_volumes import busy

    # An instance that stops without an orderly unmount holds up the other members for up to 30 minutes.
    return "volumes_shared" if await busy(session, resident_id) else None


def resident_blocker(resident: GpuResidentInstance) -> str | None:
    if not gpu_resident_capabilities.capabilities(resident)["packages"]:
        return "unsupported"
    if resident.ssh_user != gpu_resident_ssh.management_account(resident.domain_id):
        return "account"
    if resident.status != "ready" or not resident.instance_id or not resident.floating_ip or not resident.ssh_host_key:
        return "not_ready"
    return None


def needs_permission(resident, kind: str, request: dict) -> bool:
    """Whether this may only happen while the manager of an external server allows restarts."""
    return gpu_resident_capabilities.is_external(resident) and (kind == "reboot" or bool(request.get("include_gpu")))


def denied(resident: GpuResidentInstance, kind: str, request: dict) -> str | None:
    """Why the setting of an external server forbids this. A new kernel or GPU driver works only after a restart."""
    if not needs_permission(resident, kind, request) or gpu_resident_capabilities.capabilities(resident)["reboot"]:
        return None
    return REBOOT_DENIED if kind == "reboot" else GPU_DENIED


async def permission_withdrawn(session, resident_id: str, now) -> None:
    """Let the worker look at an unfinished operation right away; a pass that is under way records nothing."""
    await session.execute(
        update(Operation)
        .where(Operation.active_resident_id == resident_id)
        .values(due_at=now, revision=Operation.revision + 1)
    )


async def _admit(session, resident, now, *, kind: str) -> list[GpuReservation]:
    """Evaluated under the resident lock."""
    await gpu_resident_resize.assert_idle(session, resident.resident_id)
    await assert_idle(session, resident.resident_id)
    blocker = resident_blocker(resident)
    if blocker is None and kind not in QUIET:
        blocker = await volumes_blocker(session, resident.resident_id, reboot=kind == "reboot")
    if blocker:
        raise error(blocker)
    return await gpu_resident_resize.affected_reservations(session, resident.resident_id, now)


async def _latest(session, resident_id: str, *, finished: bool = True) -> Operation | None:
    query = select(Operation).where(Operation.resident_id == resident_id)
    if finished:
        query = query.where(Operation.outcome.is_not(None), Operation.report.is_not(None))
    return await session.scalar(query.order_by(Operation.created_at.desc(), Operation.id.desc()).limit(1))


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


def _actor(principal: dict) -> str:
    # Shown to managers and stored as JSON, which escapes anything outside of ASCII.
    return str(principal.get("username") or principal["user_id"])[:255]


def activity(row: Operation, resident, *, status: str, server_id=None, result=None) -> ActivityLog:
    """Who ran what. Only the validated request and stable codes, never guest output."""
    return ActivityLog(
        project_id=resident.project_id,
        user_id=row.actor_id,
        username=row.actor_id,
        resource_type="instance",
        resource_id=server_id or resident.instance_id or row.resident_id,
        resource_name=gpu_resident_resize.display_name(resident)[:255],
        action="instance.resident_packages",
        status=status,
        error_message=row.error_code,
        service="nova",
        source="afterglow",
        extra={
            "operation_id": row.id,
            "resident_id": row.resident_id,
            "kind": row.kind,
            "update": row.request.get("update", "none"),
            "packages": row.request.get("packages", []),
            "include_gpu": bool(row.request.get("include_gpu")),
            "removals": row.request.get("removals", []),
            **{key: row.request[key] for key in ("request_id", "source", "action") if row.request.get(key)},
            **(
                {"repository": gpu_package_repositories.public(row.request["repository"])}
                if row.request.get("repository")
                else {}
            ),
            **({"result": result, "changed": (row.report or {}).get("totals", {}).get("changed")} if result else {}),
        },
    )


async def _accept(principal, resident_id: str, kind: str, prepare, accepted=None) -> dict:
    """One instance in its own transaction. ``prepare`` returns the request after checking its preconditions.

    ``accepted`` can record more in the same transaction.
    """
    _, domain, user = gpu_resident._scope(principal)
    now = base._db_time(base._clock())
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {gpu_resident._resident_lock(resident_id)})
        resident = await gpu_resident_resize._resident(session, domain, resident_id, lock=True)
        affected = await _admit(session, resident, now, kind=kind)
        if code := denied(resident, kind, {}):
            raise error(code)
        request = await prepare(session, now, {item.reservation_id for item in affected})
        if code := denied(resident, kind, request):
            raise error(code)
        row = Operation(
            id=str(uuid4()),
            resident_id=resident_id,
            active_resident_id=resident_id,
            domain_id=domain,
            actor_id=user,
            kind=kind,
            step="queued",
            phase=None,
            outcome=None,
            error_code=None,
            cancel_requested=False,
            revision=1,
            request={**request, "actor": _actor(principal)},
            affected=[
                {"reservation": item.reservation_id, "user": item.user_id, "project": item.project_id}
                for item in affected
            ]
            if kind not in QUIET
            else [],
            created_at=now,
            due_at=now,
        )
        session.add(row)
        session.add(activity(row, resident, status="started"))
        if accepted is not None:
            await accepted(session, resident, row)
        old = (
            await session.scalars(
                select(Operation.id)
                .where(Operation.resident_id == resident_id, Operation.outcome.is_not(None))
                .order_by(Operation.created_at.desc(), Operation.id.desc())
                .offset(KEEP - 1)
            )
        ).all()
        if old:
            await session.execute(delete(Operation).where(Operation.id.in_(old)))
        result = dto(row)
        await session.commit()
        return result


async def _each(resident_ids, accept) -> dict:
    """Every instance gets its own answer; one that is refused does not stop or hide the others."""
    items = []
    for resident_id in resident_ids:
        operation = code = None
        try:
            operation = await accept(resident_id)
        except HTTPException as exc:
            code = exc.detail if isinstance(exc.detail, str) else PREFIX + "failed"
        items.append({"resident_id": resident_id, "operation": operation, "error_code": code})
    return {"items": items}


async def check_values(session, domain: str, resident_id: str, request: CheckRequest, now) -> dict:
    if request.repository:
        raise error("template_required", 403)
    specs, repository = request.packages, None
    if choice := request.template:
        specs, repository = await gpu_apt_templates.for_guest(session, resident_id, str(choice.id), choice.version)
    return {
        "update": request.update,
        "packages": specs,
        "include_gpu": request.include_gpu,
        "repository": repository,
        **({"strict": True} if repository else {}),
    }


async def run_values(session, resident_id: str, item: RunItem, affected: set[str], now, *, request_id=None) -> dict:
    """The request of a finished check, bound to exactly what it showed."""
    if {str(value) for value in item.affected_ids} != affected:
        raise error("confirmation")
    checked = await _latest(session, resident_id)
    if (
        checked is None
        or checked.id != str(item.check_id)
        or checked.kind != "check"
        or checked.outcome not in {"succeeded", "partial"}
        or checked.finished_at <= now - CHECK_VALID
    ):
        raise error("check_required")
    if checked.request.get("request_id") != request_id:
        # A request is decided as a request, so that the person who asked learns about it.
        raise error("request_decision_required")
    if item.digest is not None and item.digest != digest(checked):
        raise error("plan_changed")
    planned = {key: checked.request.get(key) for key in ("update", "packages", "include_gpu", "repository", "strict")}
    if repo := planned["repository"]:
        if not repo.get("template_id"):
            raise error("template_required", 403)
        await gpu_apt_templates.approved(session, repo["template_id"], repo["template_version"])
        if item.digest != digest(checked):
            raise error("plan_changed")
    if planned["update"] == "none" and not planned["packages"] and not planned["repository"]:
        raise error("nothing_requested")
    removals = sorted(set(item.removals))
    # A template or somebody's request never removes a package. A manager's own run may, with the exact list.
    if removals and (planned["repository"] or request_id):
        raise error("removal_required")
    steps = checked.report["steps"]
    if not removals and any(step["code"] == "removal_required" for step in steps.values()):
        raise error("removal_required")
    if removals and removals != sorted({row["name"] for row in checked.report["removals"]}):
        raise error("removals_changed")
    expected = []
    # With an update of everything in front, the plan of the installation is only known after that update.
    if planned["packages"] and planned["update"] == "none" and not removals:
        if (step := steps.get("install")) and step["state"] == "failed":
            raise error("check_required")
        expected = [
            {key: row[key] for key in ("action", "name", "old", "new")}
            for row in checked.report["plan"]
            if row["step"] == "install"
        ]
        if len(expected) >= gpu_resident_package_guest.MAX_ROWS:
            raise error("too_many_changes")
    return {**planned, "removals": removals, "expected": expected, **({"request_id": request_id} if request_id else {})}


@identity_roles._complete_mutation
async def check(principal, request: CheckRequest) -> dict:
    _, domain, _ = gpu_resident._scope(principal)

    async def accept(resident_id):
        async def prepare(session, now, affected):
            return await check_values(session, domain, resident_id, request, now)

        return await _accept(principal, resident_id, "check", prepare)

    return await _each([str(item) for item in request.resident_ids], accept)


@identity_roles._complete_mutation
async def run(principal, request: RunRequest) -> dict:
    items = {str(item.resident_id): item for item in request.instances}

    async def accept(resident_id):
        item = items[resident_id]

        async def prepare(session, now, affected):
            return await run_values(session, resident_id, item, affected, now)

        return await _accept(principal, resident_id, "run", prepare)

    return await _each(items, accept)


@identity_roles._complete_mutation
async def reboot(principal, request: RebootRequest) -> dict:
    items = {str(item.resident_id): item for item in request.instances}

    async def accept(resident_id):
        async def prepare(session, now, affected):
            if {str(value) for value in items[resident_id].affected_ids} != affected:
                raise error("confirmation")
            latest = await _latest(session, resident_id)
            if latest is None or not latest.report.get("reboot_required"):
                raise error("reboot_not_required")
            return {}

        return await _accept(principal, resident_id, "reboot", prepare)

    return await _each(items, accept)


@identity_roles._complete_mutation
async def change_source(principal, request: SourceRequest) -> dict:
    """Switch off or remove a repository that Afterglow added. Installed packages stay as they are."""

    async def prepare(session, now, affected):
        if request.source.startswith("tpl-") and request.action != "remove":
            raise error("template_required", 403)
        return {"source": request.source, "action": request.action}

    return await _accept(principal, str(request.resident_id), "source", prepare)


async def _owned(session, domain: str, operation_id: str, *, lock: bool = False) -> Operation:
    row = await session.get(Operation, operation_id, with_for_update=lock, populate_existing=lock)
    if row is None or row.domain_id != domain:
        raise error("not_found", 404)
    return row


@identity_roles._complete_mutation
async def cancel(principal, operation_id: str) -> dict:
    """Nothing is interrupted: the guest stops before its next step, and dpkg always finishes."""
    _, domain, _ = gpu_resident._scope(principal)
    async with base._storage() as session:
        row = await _owned(session, domain, operation_id, lock=True)
        if row.outcome is None and not row.cancel_requested:
            row.cancel_requested = True
            row.revision += 1
            row.due_at = base._db_time(base._clock())
        result = dto(row)
        await session.commit()
        return result


async def read(principal, operation_id: str) -> dict:
    _, domain, _ = gpu_resident._scope(principal)
    async with base._storage() as session:
        return detail(await _owned(session, domain, operation_id))


async def view(principal) -> dict:
    """Database state only; the page polls it."""
    _, domain, _ = gpu_resident._scope(principal)
    now = base._db_time(base._clock())
    async with base._storage() as session:
        residents = (
            await session.scalars(
                select(GpuResidentInstance)
                .where(
                    GpuResidentInstance.domain_id == domain,
                    GpuResidentInstance.status.not_in(gpu_resident_capabilities.LEAVING),
                )
                .order_by(GpuResidentInstance.name)
            )
        ).all()
        # The newest operation, and the last one that reported the guest's state; the ones between ended in the queue.
        rank = (
            func.row_number()
            .over(partition_by=Operation.resident_id, order_by=(Operation.created_at.desc(), Operation.id.desc()))
            .label("rank")
        )
        ranked = select(Operation.id, rank).where(Operation.domain_id == domain).subquery()
        history: dict[str, list[Operation]] = {}
        for row in await session.scalars(
            select(Operation)
            .join(ranked, ranked.c.id == Operation.id)
            .where(ranked.c.rank <= 5)
            .options(defer(Operation.log))
            .order_by(Operation.created_at.desc(), Operation.id.desc())
        ):
            history.setdefault(row.resident_id, []).append(row)
        instances = []
        for resident in residents:
            rows = history.get(resident.resident_id, [])
            current = rows[0] if rows else None
            reported = next((row for row in rows if row.outcome and row.report), None)
            affected = await gpu_resident_resize.affected_reservations(session, resident.resident_id, now)
            blocker = resident_blocker(resident)
            if blocker is None and current is not None and current.outcome is None:
                blocker = "in_progress"
            usable = (
                reported is not None
                and reported is current
                and reported.kind == "check"
                and not reported.request.get("request_id")  # Decided on the page of the request.
                and reported.outcome in {"succeeded", "partial"}
                and reported.finished_at > now - CHECK_VALID
                and denied(resident, "run", reported.request) is None
            )
            instances.append(
                {
                    "resident_id": resident.resident_id,
                    "name": resident.name,
                    "gpu_count": resident.gpu_count,
                    "status": resident.status,
                    # False only for an external server whose manager has not allowed restarts.
                    "reboot_allowed": gpu_resident_capabilities.reboot_allowed(resident),
                    "blocker": PREFIX + blocker if blocker else None,
                    "operation": dto(current) if current else None,
                    "reported": dto(reported) if reported else None,
                    "check_id": reported.id if usable else None,
                    "digest": digest(reported) if usable else None,
                    "removals": [row["name"] for row in reported.report["removals"]] if usable else [],
                    "affected": [
                        {
                            "id": row.reservation_id,
                            "user": row.access_user,
                            "status": row.status,
                            "starts_at": base._iso(row.starts_at),
                            "ends_at": base._iso(row.ends_at),
                        }
                        for row in affected
                    ],
                }
            )
        return {"instances": instances, "max_packages": MAX_PACKAGES}
