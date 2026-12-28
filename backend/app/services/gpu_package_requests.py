"""Package requests: ``requested`` -> ``approved`` -> ``installing`` -> ``installed`` or ``failed``.

From ``requested`` a request can also become ``rejected`` by a manager or ``cancelled`` by the person who made it. An
approval names one finished check of the instance and the digest of what that check showed; it starts exactly that run in
the same transaction. So two managers cannot approve twice, and a request is never approved without its installation.
"""

import logging
from datetime import timedelta
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select

from app.models.activity import ActivityLog
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_package_request import GpuPackageRequest as Request
from app.services import (
    apt_formats,
    domain_projects,
    gpu_apt_templates,
    gpu_package_repositories,
    gpu_resident,
    gpu_resident_capabilities,
    gpu_resident_package_inventory,
    gpu_resident_resize,
    identity_roles,
    mail_delivery,
)
from app.services import gpu_reservations as base
from app.services import gpu_resident_packages as operations
from app.services.work_dispatcher import DispatcherUnavailable, run_native

LOG = logging.getLogger(__name__)
OPEN = ("requested", "approved", "installing")
MAX_OPEN = 5
MAX_PER_DAY = 20
SHOWN = 100
error = operations.error


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _text(value: str) -> str:
    # Several lines are allowed; other control characters and characters that a utf8mb3 table cannot hold are not.
    return "\n".join(apt_formats.plain(line, 1000) for line in value.splitlines()).strip()


class CreateRequest(_Strict):
    resident_id: UUID
    packages: list[str] = Field(default_factory=list, max_length=operations.MAX_PACKAGES)
    repository: gpu_package_repositories.RepositoryAddress | None = None
    template: gpu_apt_templates.Choice | None = None
    reason: str = Field(max_length=1000)

    _specs = field_validator("packages")(gpu_package_repositories.package_specs)

    @model_validator(mode="after")
    def exactly_one_choice(self):
        if self.template and (self.packages or self.repository):
            raise ValueError("choose a template or plain packages")
        if not self.template and not self.packages:
            raise ValueError("choose at least one package")
        return self

    @field_validator("reason")
    @classmethod
    def _reason(cls, value):
        value = _text(value)
        if len(value) < 5:
            raise ValueError("say what the packages are for")
        return value


class RequestCheck(_Strict):
    """A manager may take a part of the packages, another version, or leave the repository out."""

    packages: list[str] = Field(default_factory=list, max_length=operations.MAX_PACKAGES)
    repository: operations.RepositoryChoice | None = None
    include_gpu: bool = False

    _specs = field_validator("packages")(gpu_package_repositories.package_specs)


class ApproveRequest(_Strict):
    check_id: UUID
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    affected_ids: set[UUID] = Field(max_length=64)
    removals: list[str] = Field(default_factory=list, max_length=1000)


class RejectRequest(_Strict):
    reason: str = Field(max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason(cls, value):
        value = _text(value)
        if not value:
            raise ValueError("a reason is required")
        return value


def _names(specs: list[str]) -> set[str]:
    return {item.partition("=")[0] for item in specs}


def _address(place: dict | None) -> dict | None:
    if not place or place.get("kind") == "template":
        return None
    return {
        "address": f"ppa:{place['value']}" if place["kind"] == "ppa" else place["value"],
        **{key: place[key] for key in ("kind", "suite", "parts", "key_url")},
    }


def dto(row: Request, name: str) -> dict:
    """For the person who asked. The manager who decided is only named in the activity log."""
    return {
        "id": row.id,
        "resident_id": row.resident_id,
        "name": name,
        "state": row.state,
        "packages": row.packages,
        "repository": _address(row.repository),
        "template": row.repository if (row.repository or {}).get("kind") == "template" else None,
        "reason": row.reason,
        "approved_packages": (row.approved or {}).get("packages"),
        "decision_note": row.decision_note,
        "error_code": row.error_code,
        "created_at": base._iso(row.created_at),
        "decided_at": base._iso(row.decided_at),
        "updated_at": base._iso(row.updated_at),
        "can_cancel": row.state == "requested",
    }


def _manager_dto(row: Request, name: str, booking: GpuReservation | None) -> dict:
    return {
        **dto(row, name),
        "user": row.user_name,
        "approved": {key: value for key, value in (row.approved or {}).items() if key != "digest"} or None,
        "decided_by": row.decided_name,
        "operation_id": row.operation_id,
        # Nothing when the booking has ended; then the request can only be rejected.
        "booking": {
            "status": booking.status,
            "starts_at": base._iso(booking.starts_at),
            "ends_at": base._iso(booking.ends_at),
        }
        if booking
        else None,
    }


def activity(row: Request, resident, *, actor: str, what: str, status: str = "success") -> ActivityLog:
    """Who asked for what, and who decided. The reason of a person is not repeated here."""
    approved = row.approved or {}
    return ActivityLog(
        project_id=resident.project_id,
        user_id=actor,
        username=actor,
        resource_type="instance",
        resource_id=resident.instance_id or row.resident_id,
        resource_name=gpu_resident_resize.display_name(resident)[:255],
        action="instance.package_request",
        status=status,
        error_message=row.error_code,
        service="nova",
        source="afterglow",
        extra={
            "request_id": row.id,
            "resident_id": row.resident_id,
            "event": what,
            "requested_by": row.user_id,
            "decided_by": row.decided_by,
            "packages": approved.get("packages") or row.packages,
            "repository": approved.get("repository") or _address(row.repository),
            "template": row.repository if (row.repository or {}).get("kind") == "template" else None,
            "operation_id": row.operation_id,
        },
    )


# --- people with a booking -----------------------------------------------------------


@identity_roles._complete_mutation
async def create(principal, body: CreateRequest) -> tuple[dict, bool]:
    """(the request, whether it is the first open one of the domain, which is when managers get a mail)"""
    project, domain, user = gpu_resident._scope(principal)
    resident_id = str(body.resident_id)
    if body.repository:
        raise error("template_required", 403)
    place = None
    specs = body.packages
    now = base._db_time(base._clock())
    async with base._storage() as session:
        await base._lock_profiles(session, domain, {gpu_package_repositories.person_lock(user)})
        resident = await session.get(GpuResidentInstance, resident_id)
        booking = (
            await gpu_resident_package_inventory.own_booking(session, domain, user, resident_id, now)
            if resident is not None and resident.domain_id == domain and resident.status != "removing"
            else None
        )
        if booking is None:  # The same answer for an instance that does not exist and one of somebody else.
            raise error("booking_required", 403)
        if not gpu_resident_capabilities.capabilities(resident)["packages"]:
            raise error("unsupported")
        if choice := body.template:
            template_id = str(choice.id)
            specs, recipe = await gpu_apt_templates.for_guest(session, resident_id, template_id, choice.version)
            place = {"kind": "template", "id": template_id, "version": choice.version, "name": recipe["title"]}
        mine = (
            await session.scalars(
                select(Request).where(
                    Request.user_id == user,
                    Request.domain_id == domain,
                    (Request.state.in_(OPEN)) | (Request.created_at > now - timedelta(days=1)),
                )
            )
        ).all()
        if sum(row.state in OPEN for row in mine) >= MAX_OPEN or len(mine) >= MAX_PER_DAY:
            raise error("request_limit", 429)
        if any(
            row.state in OPEN
            and row.resident_id == resident_id
            and sorted(row.packages) == sorted(specs)
            and row.repository == place
            for row in mine
        ):
            raise error("request_exists")
        waiting = await session.scalar(
            select(func.count()).select_from(Request).where(Request.domain_id == domain, Request.state == "requested")
        )
        row = Request(
            id=str(uuid4()),
            resident_id=resident_id,
            domain_id=domain,
            reservation_id=booking.reservation_id,
            project_id=project,
            user_id=user,
            user_name=apt_formats.plain(operations._actor(principal), 255) or user,
            state="requested",
            packages=specs,
            repository=place,
            reason=body.reason,
            revision=1,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.add(activity(row, resident, actor=user, what="requested"))
        result = dto(row, resident.name)
        # Somebody who asks and cancels again and again does not send a mail every time.
        repeated = any(row.state == "cancelled" and row.created_at > now - timedelta(hours=1) for row in mine)
        await session.commit()
        return result, not waiting and not repeated


async def mine(principal) -> dict:
    _, domain, user = gpu_resident._scope(principal)
    async with base._storage() as session:
        rows = await session.execute(
            select(Request, GpuResidentInstance.name)
            .join(GpuResidentInstance, GpuResidentInstance.resident_id == Request.resident_id)
            .where(Request.user_id == user, Request.domain_id == domain)
            .order_by(Request.created_at.desc(), Request.id)
            .limit(SHOWN)
        )
        return {"items": [dto(row, name) for row, name in rows], "max_open": MAX_OPEN}


async def _locked(session, domain: str, request_id: str) -> Request:
    row = await session.get(Request, request_id, with_for_update=True, populate_existing=True)
    if row is None or row.domain_id != domain:
        raise error("not_found", 404)
    return row


@identity_roles._complete_mutation
async def cancel(principal, request_id: str) -> dict:
    _, domain, user = gpu_resident._scope(principal)
    async with base._storage() as session:
        row = await _locked(session, domain, request_id)
        if row.user_id != user:
            raise error("not_found", 404)
        resident = await session.get(GpuResidentInstance, row.resident_id)
        if row.state != "cancelled":
            if row.state != "requested":
                raise error("request_decided")
            _change(row, "cancelled")
            session.add(activity(row, resident, actor=user, what="cancelled"))
        result = dto(row, resident.name)
        await session.commit()
        return result


def _change(row: Request, state: str) -> None:
    row.state = state
    row.revision += 1
    row.updated_at = base._db_time(base._clock())


# --- managers -----------------------------------------------------------------------


async def listing(principal) -> dict:
    """Everything that waits, and the last decisions."""
    _, domain, _ = gpu_resident._scope(principal)
    now = base._db_time(base._clock())
    async with base._storage() as session:
        query = (
            select(Request, GpuResidentInstance.name)
            .join(GpuResidentInstance, GpuResidentInstance.resident_id == Request.resident_id)
            .where(Request.domain_id == domain)
            .limit(SHOWN)
        )
        waiting = (await session.execute(query.where(Request.state.in_(OPEN)).order_by(Request.created_at))).all()
        decided = (
            await session.execute(query.where(Request.state.not_in(OPEN)).order_by(Request.updated_at.desc()).limit(30))
        ).all()
        items = []
        for row, name in [*waiting, *decided]:
            booking = (
                await gpu_resident_package_inventory.own_booking(session, domain, row.user_id, row.resident_id, now)
                if row.state in OPEN
                else None
            )
            items.append(_manager_dto(row, name, booking))
        return {"items": items}


@identity_roles._complete_mutation
async def check(principal, request_id: str, body: RequestCheck) -> dict:
    """A real simulation on the instance for all or a part of the request."""
    _, domain, _ = gpu_resident._scope(principal)
    async with base._storage() as session:
        row = await session.get(Request, request_id)
        if row is None or row.domain_id != domain:
            raise error("not_found", 404)
        resident_id = row.resident_id

    async def prepare(session, now, affected):
        row = await _locked(session, domain, request_id)
        if row.state != "requested":
            raise error("request_decided")
        if (row.repository or {}).get("kind") == "template":
            if body.repository or (body.packages and body.packages != row.packages):
                raise error("request_other_packages")
            choice = gpu_apt_templates.Choice(id=row.repository["id"], version=row.repository["version"])
            request = operations.CheckRequest(
                resident_ids=[UUID(resident_id)], template=choice, include_gpu=body.include_gpu
            )
            values = await operations.check_values(session, domain, resident_id, request, now)
            return {**values, "request_id": request_id}
        if not body.packages or not _names(body.packages) <= _names(row.packages):
            raise error("request_other_packages")
        if not body.include_gpu and any(map(operations.gpu_resident_package_guest.protected, body.packages)):
            raise error("gpu_choice_required")  # Asking for a driver is not yet the manager's choice to change it.
        request = operations.CheckRequest(
            resident_ids=[UUID(resident_id)],
            packages=body.packages,
            repository=body.repository,
            include_gpu=body.include_gpu,
        )
        values = await operations.check_values(session, domain, resident_id, request, now)
        return {**values, "request_id": request_id}

    return await operations._accept(principal, resident_id, "check", prepare)


@identity_roles._complete_mutation
async def approve(principal, request_id: str, body: ApproveRequest) -> dict:
    _, domain, user = gpu_resident._scope(principal)
    async with base._storage() as session:
        row = await session.get(Request, request_id)
        if row is None or row.domain_id != domain:
            raise error("not_found", 404)
        resident_id = row.resident_id
    item = operations.RunItem(
        resident_id=UUID(resident_id),
        check_id=body.check_id,
        affected_ids=body.affected_ids,
        removals=body.removals,
        digest=body.digest,
    )
    held: dict = {}

    async def prepare(session, now, affected):
        # The lock on this row is what makes the second of two approvals wait, and then find the decision.
        row = held["row"] = await _locked(session, domain, request_id)
        if row.state != "requested":
            raise error("request_decided")
        if (await gpu_resident_package_inventory.own_booking(session, domain, row.user_id, resident_id, now)) is None:
            raise error("booking_ended")
        return await operations.run_values(session, resident_id, item, affected, now, request_id=request_id)

    async def accepted(session, resident, operation):
        row = held["row"]
        _change(row, "approved")
        row.operation_id = operation.id
        row.decided_by, row.decided_name = user, apt_formats.plain(operations._actor(principal), 255)
        row.decided_at = row.updated_at
        row.approved = {
            "check_id": str(body.check_id),
            "digest": body.digest,
            "packages": operation.request["packages"],
            "removals": operation.request["removals"],
            "changes": len(operation.request.get("expected", [])),
            "repository": gpu_package_repositories.public(operation.request.get("repository")),
        }
        session.add(activity(row, resident, actor=user, what="approved"))

    return await operations._accept(principal, resident_id, "run", prepare, accepted)


@identity_roles._complete_mutation
async def reject(principal, request_id: str, body: RejectRequest) -> dict:
    _, domain, user = gpu_resident._scope(principal)
    async with base._storage() as session:
        row = await _locked(session, domain, request_id)
        if row.state != "requested":
            raise error("request_decided")
        resident = await session.get(GpuResidentInstance, row.resident_id)
        _change(row, "rejected")
        row.decided_by, row.decided_name = user, apt_formats.plain(operations._actor(principal), 255)
        row.decided_at, row.decision_note = row.updated_at, body.reason
        session.add(activity(row, resident, actor=user, what="rejected"))
        result = _manager_dto(row, resident.name, None)
        await session.commit()
    await notify(row, resident)
    return result


# --- the worker ------------------------------------------------------------------------


async def progress(session, operation, resident, *, outcome: str | None = None) -> Request | None:
    """Follow the approved run, inside the transaction that records its step."""
    request_id = operation.request.get("request_id")
    if operation.kind != "run" or not request_id:
        return None
    row = await session.get(Request, request_id, with_for_update=True, populate_existing=True)
    if row is None or row.operation_id != operation.id or row.state not in {"approved", "installing"}:
        return None
    if outcome is None:
        _change(row, "installing")
        return None
    steps = (operation.report or {}).get("steps", {})
    done = steps.get("install", {}).get("state") in {"done", "unchanged"}
    # Another repository of the instance that did not answer is no failure of this request.
    _change(row, "installed" if done else "failed")
    row.error_code = None if done else steps.get("install", {}).get("code") or operation.error_code
    if row.error_code and not row.error_code.startswith(operations.PREFIX):
        row.error_code = operations.PREFIX + row.error_code
    session.add(
        activity(
            row,
            resident,
            actor=row.decided_by or operation.actor_id,
            what=row.state,
            status="success" if done else "failed",
        )
    )
    return row


_MESSAGES: dict[Literal["installed", "failed", "rejected"], str] = {
    "installed": "The packages you asked for on GPU instance {name} were installed: {packages}.",
    "failed": "The packages you asked for on GPU instance {name} could not be installed: {packages}. A manager can see why.",
    "rejected": "Your package request for GPU instance {name} was not approved: {packages}.\n\nReason: {note}",
}


async def notify(row: Request, resident) -> None:
    """One optional mail for the end of a request. The steps before it are only shown on the page."""
    listed = (row.approved or {}).get("packages") or row.packages
    try:
        await mail_delivery.enqueue_notification(
            user_id=row.user_id,
            project_id=row.project_id,
            event_key=f"package-request:{row.id}:{row.state}",
            subject="GPU instance package request",
            body=_MESSAGES[row.state].format(
                name=gpu_resident_resize.display_name(resident), packages=", ".join(listed), note=row.decision_note
            ),
        )
    except DispatcherUnavailable:
        raise
    except Exception:
        LOG.warning("Package request notice could not be queued (request=%s)", row.id, exc_info=True)


async def notify_managers(domain_id: str, request_id: str) -> None:
    """Only when the queue was empty: whoever opens it sees all the others too."""
    try:
        found = await run_native(domain_projects.managers, domain_id)
    except Exception:
        LOG.warning("Managers could not be told about a package request (request=%s)", request_id, exc_info=True)
        return
    for item in found["items"]:
        if item["system_account"] or not found["default_project_id"]:
            continue
        try:
            await mail_delivery.enqueue_notification(
                user_id=item["user_id"],
                project_id=found["default_project_id"],
                event_key=f"package-requests-waiting:{request_id}",
                subject="Package requests are waiting",
                body="Somebody asked for packages on a GPU instance. Open the GPU reservation page to review the request.",
            )
        except Exception:
            LOG.warning("Package request notice could not be queued (request=%s)", request_id, exc_info=True)
