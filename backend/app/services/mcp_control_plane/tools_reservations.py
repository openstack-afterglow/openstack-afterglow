"""High-performance computing; writes use the same reservation services as the web API."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from pydantic import AwareDatetime, Field

from app.api.deps import require_project_write
from app.models.gpu_reservations import (
    CreateGpuReservationRequest,
    CreateResidentReservationRequest,
    ExtendGpuReservationRequest,
    ResidentAccessKey,
    on_step,
    ssh_key_identity,
)
from app.services import (
    gpu_booking_keys,
    gpu_reservation_extension,
    gpu_reservations,
    gpu_resident,
    gpu_resident_status,
    space_policy,
)
from app.services.mcp_control_plane.registry_types import (
    ConsumerCloudContext,
    McpDomainArguments,
    McpDomainOutput,
    McpMutationPreview,
    RegistryEntry,
)


class Window(McpDomainArguments):
    starts_at: AwareDatetime = Field(strict=False)
    ends_at: AwareDatetime = Field(strict=False)


class BookingId(McpDomainArguments):
    reservation_id: UUID = Field(strict=False)


class ResidentCreateRequest(CreateResidentReservationRequest):
    reservation_id: UUID


class OnDemandCreateRequest(CreateGpuReservationRequest):
    reservation_id: UUID


class Create(McpDomainArguments):
    booking: ResidentCreateRequest | OnDemandCreateRequest


class Extend(BookingId):
    extension: ExtendGpuReservationRequest


class AddKey(BookingId):
    key: ResidentAccessKey


class BookingKeys(McpDomainOutput):
    reservation_id: str
    # scheduled: installed when the account opens; pending: the server has not confirmed it yet; applied: it works.
    state: str
    error_code: str | None = None
    fingerprints: list[str]


class Booking(McpDomainOutput):
    reservation_id: str
    starts_at: str
    ends_at: str
    gpu_profile: str | None = None
    gpu_count: int
    status: str


class Bookings(McpDomainOutput):
    items: list[Booking]


class Connection(McpDomainOutput):
    reservation_id: str
    state: str
    account: str | None = None
    address: str | None = None
    ssh_command: str | None = None
    vpn_required: bool
    login_phase: str | None = None
    login_starts_at: str | None = None
    login_ends_at: str | None = None
    compute_starts_at: str | None = None
    compute_ends_at: str | None = None
    reconnect_at_compute_start: bool = False


class Slot(McpDomainOutput):
    starts_at: datetime
    ends_at: datetime


class Resource(McpDomainOutput):
    resident_id: str | None = None
    profile: str | None = None
    name: str
    gpu_count: int | None = None
    project_available: int | None = None
    ready: bool
    free_slots: list[Slot]


class Availability(McpDomainOutput):
    mode: str
    lead_minutes: int
    resources: list[Resource]
    # Capacity and gaps are a snapshot, not an assurance of admission or guest readiness.
    advisory: bool = True


@asynccontextmanager
async def _actor(context: ConsumerCloudContext, *, write: bool = False):
    try:
        async with context.openstack_connection() as conn:
            actor = {
                "user_id": context.user_id,
                "project_id": context.project_id,
                "domain_id": conn._afterglow_domain_id,
                "username": conn._afterglow_username,
                "roles": conn._afterglow_roles,
            }
            await space_policy.require_principal(actor)
            if write:
                require_project_write(actor)
            yield conn, actor
    except HTTPException as exc:
        code = exc.detail
        if (
            not isinstance(code, str)
            or not code.startswith(("gpu_", "space_"))
            or not code.isascii()
            or not code.isidentifier()
        ):
            code = "request_denied"
        raise ValueError(f"Reservation request refused: {code}") from None


def _booking(row: dict) -> Booking:
    return Booking(**{name: row[name] for name in Booking.model_fields})


def _gaps(start: datetime, end: datetime, busy: list[Slot]) -> list[Slot]:
    gaps = []
    for slot in sorted(busy, key=lambda item: item.starts_at):
        if slot.starts_at >= end:
            break
        if slot.ends_at <= start:
            continue
        if slot.starts_at > start:
            gaps.append(Slot(starts_at=start, ends_at=slot.starts_at))
        start = max(start, slot.ends_at)
    if start < end:
        gaps.append(Slot(starts_at=start, ends_at=end))
    return gaps


async def _availability(context: ConsumerCloudContext, args: Window) -> Availability:
    async with _actor(context) as (conn, actor):
        start, end = args.starts_at, args.ends_at
        if end <= start or end - start > timedelta(days=7):
            raise ValueError("Availability requires a positive window of at most seven days")
        settings = await gpu_resident.get_settings(actor, booking_only=True)
        mode = settings["mode"]
        lead = settings["on_demand_lead_minutes"]
        busy: dict[str | None, list[Slot]] = {}
        cursor = None
        for _ in range(10):
            page = await gpu_reservations.list_reservations(conn, actor, starts_at=start, ends_at=end, cursor=cursor)
            for row in page["items"]:
                if row["mode"] == mode and row["status"] not in {"closed", "cancelled", "completed", "failed"}:
                    busy.setdefault(row["resident_id"], []).append(
                        Slot.model_validate(
                            {
                                "starts_at": row["starts_at"],
                                "ends_at": row["ends_at"],
                            }
                        )
                    )
            cursor = page["next_cursor"]
            if cursor is None:
                break
        else:
            raise ValueError("Reservation schedule is too large; try a shorter window")
        resources = []
        now = datetime.now(UTC)
        if mode == "resident":
            for row in settings["resident_instances"]:
                if row["status"] == "removing":
                    continue
                resident_id = row["resident_id"]
                # Whole-server gaps are conservative when partial GPU selection is available.
                resources.append(
                    Resource(
                        resident_id=resident_id,
                        name=row["name"],
                        profile=row["gpu_profile"],
                        gpu_count=row["gpu_count"],
                        ready=row["ready"],
                        free_slots=_gaps(max(start, now + timedelta(minutes=lead)), end, busy.get(resident_id, [])),
                    )
                )
        else:
            capacity = await gpu_reservations.capacity_snapshot(conn, actor)
            for row in capacity["profiles"]:
                available = row["project_available"]
                ready = row["policy_ready"] and available is not None and (available > 0 or available == -1)
                resources.append(
                    Resource(
                        name=row["name"],
                        profile=row["name"],
                        project_available=available,
                        ready=ready,
                        free_slots=_gaps(max(start, now + timedelta(minutes=lead)), end, busy.get(None, []))
                        if ready
                        else [],
                    )
                )
            compute = capacity.get("compute") or {}
            if compute:
                ready = all(item["project_available"] not in {0, None} for item in compute.values())
                resources.append(
                    Resource(
                        name="High-performance CPU and memory",
                        ready=ready,
                        free_slots=_gaps(max(start, now + timedelta(minutes=lead)), end, busy.get(None, []))
                        if ready
                        else [],
                    )
                )
        return Availability(mode=mode, lead_minutes=lead, resources=resources)


async def _mine(context: ConsumerCloudContext, _: McpDomainArguments) -> Bookings:
    async with _actor(context) as (_, actor):
        result = await gpu_resident_status.my_current_and_upcoming(actor, include_future=True)
    return Bookings(items=[_booking(row) for row in result["items"]])


async def _own(actor: dict, args: BookingId) -> dict:
    return await gpu_resident_status.own_reservation(actor, str(args.reservation_id))


async def _connection(context: ConsumerCloudContext, args: BookingId) -> Connection:
    async with _actor(context) as (_, actor):
        row = await _own(actor, args)
    window = row.get("login_window") or {}
    access = (
        (row["access"] or {})
        if window.get("phase") in {"pre", "post"}
        or (row["status"] == "active" and datetime.fromisoformat(row["ends_at"]) > datetime.now(UTC))
        else {}
    )
    return Connection(
        reservation_id=row["reservation_id"],
        state=row["status"],
        account=access.get("user"),
        address=access.get("host"),
        ssh_command=access.get("command"),
        vpn_required=row["vpn_required"],
        login_phase=window.get("phase"),
        login_starts_at=window.get("starts_at"),
        login_ends_at=window.get("ends_at"),
        compute_starts_at=row["starts_at"] if window else None,
        compute_ends_at=row["ends_at"] if window else None,
        reconnect_at_compute_start=window.get("phase") == "pre",
    )


async def _create(context: ConsumerCloudContext, args: Create) -> Booking:
    async with _actor(context, write=True) as (conn, actor):
        service = (
            gpu_resident.create_resident_reservation
            if isinstance(args.booking, CreateResidentReservationRequest)
            else gpu_reservations.create_reservation
        )
        return _booking(await service(conn, actor, args.booking))


async def _extend(context: ConsumerCloudContext, args: Extend) -> Booking:
    async with _actor(context, write=True) as (conn, actor):
        return _booking(await gpu_reservation_extension.extend(conn, actor, str(args.reservation_id), args.extension))


async def _cancel(context: ConsumerCloudContext, args: BookingId) -> Booking:
    async with _actor(context, write=True) as (conn, actor):
        return _booking(await gpu_reservations.cancel_reservation(conn, actor, str(args.reservation_id)))


async def _add_key(context: ConsumerCloudContext, args: AddKey) -> BookingKeys:
    async with _actor(context, write=True) as (conn, actor):
        row = await gpu_booking_keys.add(conn, actor, str(args.reservation_id), args.key)
    access = row["ssh_access"]
    update = access.get("update") or {"state": "applied", "error_code": None}
    return BookingKeys(
        reservation_id=row["reservation_id"],
        state=update["state"],
        error_code=update["error_code"],
        fingerprints=[key["fingerprint"] for key in access["keys"]],
    )


async def _add_key_preview(context: ConsumerCloudContext, args: AddKey) -> McpMutationPreview:
    async with _actor(context, write=True) as (_, actor):
        row = await _own(actor, args)
        if row["mode"] != "resident":
            raise ValueError("Reservation request refused: gpu_booking_keys_resident_only")
        if row["status"] not in {*gpu_reservations._EDITABLE, "active"}:
            raise ValueError("Reservation request refused: gpu_booking_keys_ended")
    key = args.key
    if key.github_username:
        what = f"every public key of the GitHub account {key.github_username}"
    elif key.ssh_public_key:
        what = f"the public key {ssh_key_identity(key.ssh_public_key)[2]}"
    else:
        what = "a saved public key"
    return McpMutationPreview(
        resource_identity=row["reservation_id"],
        current_state=row["status"],
        intended_transition=f"Let {what} log in until the booking ends",
        dependent_resources=[],
        destructive=False,
        estimated_effect="Keys the booking has stay. An open account is changed shortly after; see state in the result.",
        fingerprint=row["revision"],
    )


async def _finish(context: ConsumerCloudContext, args: BookingId) -> Booking:
    async with _actor(context, write=True) as (conn, actor):
        return _booking(await gpu_reservations.finish_reservation(conn, actor, str(args.reservation_id)))


async def _finish_preview(context: ConsumerCloudContext, args: BookingId) -> McpMutationPreview:
    async with _actor(context, write=True) as (_, actor):
        row = await _own(actor, args)
        status = row["status"]
        if status in gpu_reservations._TERMINAL:
            raise ValueError("Reservation request refused: gpu_reservation_already_ended")
        if datetime.now(UTC) < datetime.fromisoformat(row["starts_at"]):
            raise ValueError(
                "Reservation request refused: gpu_reservation_not_started (cancel a booking that has not started)"
            )
        # A resident booking past its start may still wait for its login. Its instance ID is hidden for an
        # external server or another project, so only the service can judge a running resident booking.
        resident = row["mode"] == "resident"
        if not (resident and status in gpu_reservations._EDITABLE) and (
            status not in {"active", "starting"} or (not resident and row["instance_id"] is None)
        ):
            raise ValueError("Reservation request refused: gpu_reservation_not_active")
    return McpMutationPreview(
        resource_identity=row["reservation_id"],
        current_state=status,
        intended_transition="End this running booking now",
        dependent_resources=[],
        destructive=True,
        estimated_effect="The booking ends now and its remaining time is released; it cannot be resumed.",
        fingerprint=row["revision"],
    )


async def _create_preview(context: ConsumerCloudContext, args: Create) -> McpMutationPreview:
    async with _actor(context, write=True) as (_, actor):
        gpu_reservations.require_step(args.booking.starts_at, args.booking.ends_at)
        settings = await gpu_resident.get_settings(actor, booking_only=True)
        resident = isinstance(args.booking, CreateResidentReservationRequest)
        expected_mode = "resident" if resident else "on_demand"
        if settings["mode"] != expected_mode:
            raise ValueError("Reservation request refused: booking mode differs from the domain mode")
        target = str(args.booking.resident_id) if resident else args.booking.instance.flavor_id
        if resident and not any(
            item["resident_id"] == target and item["status"] != "removing" for item in settings["resident_instances"]
        ):
            raise ValueError("Reservation request refused: gpu_resident_not_found")
    return McpMutationPreview(
        resource_identity=target,
        current_state=expected_mode,
        intended_transition=f"Book from {args.booking.starts_at.isoformat()} to {args.booking.ends_at.isoformat()}",
        dependent_resources=[],
        destructive=False,
        estimated_effect="The reservation service checks availability at execution.",
        fingerprint=expected_mode,
    )


async def _extend_preview(context: ConsumerCloudContext, args: Extend) -> McpMutationPreview:
    async with _actor(context, write=True) as (conn, actor):
        row = await _own(actor, args)
        options = await gpu_reservation_extension.options(conn, actor, str(args.reservation_id))
        if (
            not options["extendable"]
            or not datetime.fromisoformat(row["ends_at"])
            < args.extension.ends_at
            <= datetime.fromisoformat(options["latest_ends_at"])
            or not on_step(args.extension.ends_at)
        ):
            raise ValueError("Reservation request refused: requested extension is not currently available")
    return McpMutationPreview(
        resource_identity=row["reservation_id"],
        current_state=row["status"],
        intended_transition=f"Extend until {args.extension.ends_at.isoformat()}",
        dependent_resources=[],
        destructive=False,
        estimated_effect="Access is updated asynchronously.",
        fingerprint=row["revision"],
    )


async def _cancel_preview(context: ConsumerCloudContext, args: BookingId) -> McpMutationPreview:
    async with _actor(context, write=True) as (_, actor):
        row = await _own(actor, args)
        started = datetime.fromisoformat(row["starts_at"]) <= datetime.now(UTC)
        if row["status"] not in gpu_reservations._EDITABLE and not (
            started and row["status"] in {"active", "starting"}
        ):
            raise ValueError("Reservation request refused: gpu_reservation_not_active")
    return McpMutationPreview(
        resource_identity=row["reservation_id"],
        current_state=row["status"],
        intended_transition="End this running booking now" if started else "Cancel this unstarted booking",
        dependent_resources=[],
        destructive=True,
        estimated_effect="Its programs and GPU access end; the time used so far stays in the history."
        if started
        else "Release its reserved time and capacity.",
        fingerprint=row["revision"],
    )


def _read(name, description, arguments, output, handler):
    return RegistryEntry(
        f"afterglow_reservation_{name}",
        description,
        arguments,
        output,
        "mcp:read",
        "read",
        None,
        20,
        128 * 1024,
        handler,
        minimum_catalogue_version=2,
    )


def _write(name, description, arguments, handler, preview, *, destructive=False, output=Booking, version=2):
    return RegistryEntry(
        f"afterglow_reservation_{name}",
        description
        + " Call without confirmation to preview; after user approval repeat with the same arguments and idempotency_key, adding the returned confirmation.",
        arguments,
        output,
        "mcp:write",
        "external_mutation",
        None,
        30,
        8 * 1024,
        handler,
        preview,
        destructive=destructive,
        minimum_catalogue_version=version,
        public_confirmation=True,
    )


ENTRIES = (
    _read(
        "availability_list",
        "List domain bookable resources and advisory whole-resource free windows (up to seven days). "
        "Bookings use 5-minute steps; round a window start up and its end down.",
        Window,
        Availability,
        _availability,
    ),
    _read(
        "mine_list",
        "List your current and upcoming bookings in the approved project.",
        McpDomainArguments,
        Bookings,
        _mine,
    ),
    _read(
        "connection_get",
        "Get the SSH account, address, command and state of your own booking.",
        BookingId,
        Connection,
        _connection,
    ),
    _write(
        "create",
        "Create a resident or on-demand high-performance computing booking. Start and end are on a 5-minute step "
        "(minute 00, 05, 10, ... 55), at least 5 minutes apart and at most 48 hours. Supply a stable booking.reservation_id for retries.",
        Create,
        _create,
        _create_preview,
    ),
    _write(
        "extend",
        "Extend your own active booking to a new end time on a 5-minute step.",
        Extend,
        _extend,
        _extend_preview,
    ),
    _write(
        "cancel",
        "Cancel your own booking. A booking that has started ends now, as with finishing it.",
        BookingId,
        _cancel,
        _cancel_preview,
        destructive=True,
    ),
    _write(
        "key_add",
        "Add an SSH public key to your own scheduled or active resident booking: a pasted key, a saved key or the keys "
        "of a GitHub account. Afterglow installs it on the server; it ends with the booking.",
        AddKey,
        _add_key,
        _add_key_preview,
        output=BookingKeys,
        version=4,
    ),
    _write(
        "finish",
        "End your own running booking now. Choose its reservation_id from afterglow_reservation_mine_list. "
        "A booking of another person is reported as gpu_reservation_not_found.",
        BookingId,
        _finish,
        _finish_preview,
        destructive=True,
        version=5,
    ),
)
