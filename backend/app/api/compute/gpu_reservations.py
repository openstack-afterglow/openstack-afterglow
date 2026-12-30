"""Domain GPU reservation endpoints (on-demand and resident modes)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Path, Query, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.api import space_deps
from app.api.compute import (
    gpu_external_servers,
    gpu_resident_leave,
    gpu_resident_packages,
    gpu_resident_protection,
    gpu_resident_resize,
    gpu_resident_status,
    gpu_resident_volumes,
    gpu_server_setup,
    gpu_shared_volumes,
    gpu_vpn,
)
from app.api.deps import (
    get_os_conn,
    get_os_conn_write,
    get_token_info,
    require_domain_manager,
    require_project_write,
)
from app.models.gpu_reservations import (
    AddGpuSshKeyRequest,
    CreateGpuReservationRequest,
    CreateResidentReservationRequest,
    ExtendGpuReservationRequest,
    GpuBookingAccessWindowUpdate,
    GpuBookingQuotaUpdate,
    GpuGithubAccountRequest,
    GpuResidentInstanceRequest,
    ResidentAccessKey,
    ResidentDisplayName,
    UpdateGpuReservationRequest,
    UpdateGpuReservationSettingsRequest,
    UpdateResidentPowerRequest,
    UpdateResidentReservationRequest,
)
from app.rate_limit import limiter
from app.services import (
    gpu_booking_access_window,
    gpu_booking_keys,
    gpu_booking_quota,
    gpu_github_keys,
    gpu_keys,
    gpu_reservation_extension,
    gpu_reservations,
    gpu_resident,
    gpu_resident_power,
    gpu_resident_removal,
    resident_telemetry,
)
from app.services import gpu_resident_status as resident_status_service
from app.services import gpu_vpn as gpu_vpn_service


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(dependencies=[Depends(_private), Depends(space_deps.require_reservation_space)])
router.include_router(gpu_resident_volumes.router)
router.include_router(gpu_shared_volumes.router)
router.include_router(gpu_resident_resize.router)
router.include_router(gpu_resident_status.router)
router.include_router(gpu_resident_protection.router)
router.include_router(gpu_resident_packages.router)
router.include_router(gpu_vpn.router)
router.include_router(gpu_external_servers.router)
router.include_router(gpu_server_setup.router)
router.include_router(gpu_resident_leave.router)


@router.get("/gpu-reservations/server-time")
async def get_gpu_reservation_server_time(_principal: dict = Depends(get_token_info)):
    """Read the same UTC wall clock as the reservation scheduler, without consulting the browser."""
    return {"server_time": datetime.now(UTC), "timezone": "UTC"}


@router.get("/gpu-reservations/capacity")
async def get_gpu_reservation_capacity(
    conn=Depends(get_os_conn),
    token_info: dict = Depends(get_token_info),
):
    return await gpu_reservations.capacity_snapshot(conn, token_info)


@router.get("/gpu-reservations/high-performance")
async def get_high_performance_rule(
    vcpus: int | None = Query(default=None, ge=1, le=4096),
    ram_mb: int | None = Query(default=None, ge=1, le=2**31 - 1),
    token_info: dict = Depends(get_token_info),
):
    """The rule for systems without a GPU, so that no client has to know it."""
    return await gpu_reservations.high_performance_rule(token_info, vcpus, ram_mb)


@router.get("/gpu-reservations")
async def list_gpu_reservations(
    starts_at: AwareDatetime | None = Query(default=None, alias="from"),
    ends_at: AwareDatetime | None = Query(default=None, alias="to"),
    cursor: str | None = Query(default=None, max_length=128),
    include_session_end_reports: bool = False,
    resident_id: UUID | None = None,
    conn=Depends(get_os_conn),
    token_info: dict = Depends(get_token_info),
):
    now = datetime.now(UTC)
    return await gpu_reservations.list_reservations(
        conn,
        token_info,
        starts_at=starts_at or now - timedelta(days=1),
        ends_at=ends_at or now + timedelta(days=14),
        cursor=cursor,
        include_session_end_reports=include_session_end_reports,
        resident_id=str(resident_id) if resident_id else None,
    )


@router.post("/gpu-reservations", status_code=201)
async def create_gpu_reservation(
    request: CreateGpuReservationRequest,
    conn=Depends(get_os_conn_write),
    token_info: dict = Depends(require_project_write),
):
    return await gpu_reservations.create_reservation(conn, token_info, request)


@router.post("/gpu-reservations/{reservation_id}/cancel")
async def cancel_gpu_reservation(
    reservation_id: str,
    conn=Depends(get_os_conn_write),
    token_info: dict = Depends(require_project_write),
):
    return await gpu_reservations.cancel_reservation(conn, token_info, reservation_id)


@router.post("/gpu-reservations/{reservation_id}/finish")
async def finish_gpu_reservation(
    reservation_id: str,
    conn=Depends(get_os_conn_write),
    token_info: dict = Depends(require_project_write),
):
    return await gpu_reservations.finish_reservation(conn, token_info, reservation_id)


@router.get("/gpu-reservations/{reservation_id}/extension")
async def get_gpu_reservation_extension(
    reservation_id: UUID,
    conn=Depends(get_os_conn_write),
    token_info: dict = Depends(require_project_write),
):
    """How far the caller's active booking can be extended, and what sets that limit."""
    return await gpu_reservation_extension.options(conn, token_info, str(reservation_id))


@router.post("/gpu-reservations/{reservation_id}/extension")
async def extend_gpu_reservation(
    reservation_id: UUID,
    request: ExtendGpuReservationRequest,
    conn=Depends(get_os_conn_write),
    token_info: dict = Depends(require_project_write),
):
    """Move the end of the caller's active booking. ``extension.state`` says whether access already lasts that long."""
    return await gpu_reservation_extension.extend(conn, token_info, str(reservation_id), request)


@router.post("/gpu-reservations/{reservation_id}/keys")
@limiter.limit("10/minute")
async def add_gpu_reservation_key(
    request: Request,
    reservation_id: UUID,
    key: ResidentAccessKey,
    conn=Depends(get_os_conn_write),
    principal: dict = Depends(require_project_write),
):
    """Add SSH keys to the caller's own booking. ``ssh_access.update`` says whether the server already accepts them."""
    return await gpu_booking_keys.add(conn, principal, str(reservation_id), key)


@router.get("/gpu-reservations/settings")
async def get_gpu_reservation_settings(token_info: dict = Depends(get_token_info)):
    return await gpu_resident.get_settings(token_info)


@router.put("/gpu-reservations/settings")
async def update_gpu_reservation_settings(
    request: UpdateGpuReservationSettingsRequest,
    token_info: dict = Depends(require_domain_manager),
):
    return await gpu_resident.set_mode(token_info, request.mode)


@router.get("/gpu-reservations/booking-quota")
async def own_booking_quota(principal: dict = Depends(get_token_info)):
    return await gpu_booking_quota.own_usage(principal)


@router.get("/gpu-reservations/settings/booking-access-window")
async def booking_access_window_settings(principal: dict = Depends(require_domain_manager)):
    return await gpu_booking_access_window.get_settings(principal)


@router.put("/gpu-reservations/settings/booking-access-window")
async def update_booking_access_window(
    request: GpuBookingAccessWindowUpdate, principal: dict = Depends(require_domain_manager)
):
    return await gpu_booking_access_window.update_settings(principal, request)


@router.get("/gpu-reservations/settings/booking-quota")
async def booking_quota_settings(principal: dict = Depends(require_domain_manager)):
    return await gpu_booking_quota.manager_settings(principal)


@router.put("/gpu-reservations/settings/booking-quota")
async def update_booking_quota_default(
    request: GpuBookingQuotaUpdate, principal: dict = Depends(require_domain_manager)
):
    return await gpu_booking_quota.set_default(principal, request.limit)


@router.put("/gpu-reservations/settings/booking-quota/users/{user_id}")
async def update_booking_quota_override(
    request: GpuBookingQuotaUpdate,
    user_id: str = Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$"),
    principal: dict = Depends(require_domain_manager),
):
    return await gpu_booking_quota.set_override(principal, user_id, request.limit)


@router.get("/gpu-reservations/resident-instances/{resident_id}/settings")
async def get_gpu_resident_settings(resident_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await gpu_resident.get_resident_settings(principal, str(resident_id))


@router.put("/gpu-reservations/resident-instances/{resident_id}/power")
async def update_gpu_resident_power(
    resident_id: UUID,
    request: UpdateResidentPowerRequest,
    principal: dict = Depends(require_domain_manager),
):
    return await gpu_resident_power.set_mode(principal, str(resident_id), request)


@router.post("/gpu-reservations/resident-instances", status_code=201)
async def add_gpu_resident_instance(
    request: GpuResidentInstanceRequest,
    conn=Depends(get_os_conn_write),
    token_info: dict = Depends(require_project_write),
    _manager: dict = Depends(require_domain_manager),
):
    return await gpu_resident.add_resident(conn, token_info, request)


class GpuDeviceLimitRequest(BaseModel):
    enabled: StrictBool
    confirm_active_bookings: StrictBool = False


@router.put("/gpu-reservations/resident-instances/{resident_id}/display-name")
async def rename_gpu_resident(
    resident_id: UUID,
    request: ResidentDisplayName,
    principal: dict = Depends(require_domain_manager),
):
    return await gpu_resident.rename_resident(principal, str(resident_id), request.name)


@router.put("/gpu-reservations/resident-instances/{resident_id}/gpu-device-limit")
async def set_gpu_resident_device_limit(
    resident_id: UUID,
    request: GpuDeviceLimitRequest,
    principal: dict = Depends(require_domain_manager),
):
    return await gpu_resident.set_gpu_device_limit(
        principal, str(resident_id), request.enabled, confirm_active_bookings=request.confirm_active_bookings
    )


class ResourceLimitsRequest(BaseModel):
    """Shares of the whole server that its bookings divide by their GPUs. 0 does not limit that resource."""

    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool
    cpu_percent: Annotated[int, Field(strict=True, ge=0, le=100)]
    memory_percent: Annotated[int, Field(strict=True, ge=0, le=100)]
    tasks_per_gpu: Annotated[int, Field(strict=True, ge=0, le=99_999)]
    confirm_active_bookings: StrictBool = False

    @model_validator(mode="after")
    def _useful(self):
        # Below this a login or a container engine does not even start.
        if any(0 < value < least for value, least in ((self.cpu_percent, 10), (self.memory_percent, 10))):
            raise ValueError("a share is 0 or at least 10 percent")
        if 0 < self.tasks_per_gpu < 512:
            raise ValueError("tasks are 0 or at least 512")
        if self.enabled and not (self.cpu_percent or self.memory_percent or self.tasks_per_gpu):
            raise ValueError("nothing to limit")
        return self


@router.put("/gpu-reservations/resident-instances/{resident_id}/resource-limits")
async def set_gpu_resident_resource_limits(
    resident_id: UUID,
    request: ResourceLimitsRequest,
    principal: dict = Depends(require_domain_manager),
):
    return await gpu_resident.set_resource_limits(
        principal,
        str(resident_id),
        request.model_dump(exclude={"confirm_active_bookings"}),
        confirm_active_bookings=request.confirm_active_bookings,
    )


@router.delete("/gpu-reservations/resident-instances/{resident_id}")
async def remove_gpu_resident_instance(
    resident_id: str,
    request: gpu_resident_removal.RemoveResidentRequest | None = Body(default=None),
    token_info: dict = Depends(require_domain_manager),
):
    return await gpu_resident.remove_resident(token_info, resident_id, request)


@router.get("/gpu-reservations/resident-instances/{resident_id}/removal")
async def preview_gpu_resident_removal(resident_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await gpu_resident_removal.preview(principal, str(resident_id))


@router.get("/gpu-reservations/resident-metrics")
async def get_gpu_resident_metrics(
    starts_at: AwareDatetime | None = Query(default=None, alias="from"),
    ends_at: AwareDatetime | None = Query(default=None, alias="to"),
    token_info: dict = Depends(get_token_info),
):
    now = datetime.now(UTC)
    return await gpu_resident.resident_metrics(
        token_info,
        starts_at or now - timedelta(days=1),
        ends_at or now,
    )


@router.get("/gpu-reservations/resident-metrics/history")
async def get_gpu_resident_metrics_history(
    starts_at: AwareDatetime = Query(alias="from"),
    ends_at: AwareDatetime = Query(alias="to"),
    step: int = Query(description="Seconds: " + ", ".join(map(str, resident_telemetry.STEPS))),
    metrics: str = Query(max_length=400, description="Comma separated: " + ", ".join(resident_telemetry.METRICS)),
    resident_id: UUID | None = Query(default=None),
    principal: dict = Depends(get_token_info),
):
    """Averages on a fixed time grid for the graphs of the booking calendar; the same readers as resident-metrics."""
    return await resident_telemetry.history(
        principal,
        starts_at=starts_at,
        ends_at=ends_at,
        step=step,
        metrics=metrics,
        resident_id=str(resident_id) if resident_id else None,
    )


@router.post("/gpu-reservations/resident", status_code=201)
async def create_gpu_resident_reservation(
    request: CreateResidentReservationRequest,
    background_tasks: BackgroundTasks,
    conn=Depends(get_os_conn_write),
    token_info: dict = Depends(require_project_write),
):
    booking = await gpu_resident.create_resident_reservation(conn, token_info, request)
    background_tasks.add_task(gpu_vpn_service.prepare, token_info, str(request.resident_id))
    return booking


@router.put("/gpu-reservations/resident/{reservation_id}")
async def update_gpu_resident_reservation(
    reservation_id: str,
    request: UpdateResidentReservationRequest,
    conn=Depends(get_os_conn_write),
    token_info: dict = Depends(require_project_write),
):
    return await gpu_resident.update_resident_reservation(conn, token_info, reservation_id, request)


@router.get("/gpu-reservations/keys")
async def list_gpu_ssh_keys(token_info: dict = Depends(get_token_info)):
    return await gpu_keys.list_keys(token_info)


@router.post("/gpu-reservations/keys", status_code=201)
async def add_gpu_ssh_key(
    request: AddGpuSshKeyRequest,
    token_info: dict = Depends(get_token_info),
):
    return await gpu_keys.add_key(token_info, request)


@router.delete("/gpu-reservations/keys/{key_id}")
async def delete_gpu_ssh_key(
    key_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    token_info: dict = Depends(get_token_info),
):
    return await gpu_keys.delete_key(token_info, key_id)


@router.get("/gpu-reservations/github-accounts")
async def list_gpu_github_accounts(token_info: dict = Depends(get_token_info)):
    return {"accounts": await gpu_github_keys.list_accounts(token_info)}


@router.post("/gpu-reservations/github-accounts")
@limiter.limit("10/minute")
async def verify_gpu_github_account(
    request: Request,
    account: GpuGithubAccountRequest,
    token_info: dict = Depends(get_token_info),
):
    """Show the public keys of a GitHub account and keep the account in the caller's list."""
    return await gpu_github_keys.lookup(token_info, account.username)


@router.delete("/gpu-reservations/github-accounts/{github_user_id}", status_code=204)
async def delete_gpu_github_account(
    github_user_id: int = Path(ge=1),
    token_info: dict = Depends(get_token_info),
):
    await gpu_github_keys.forget_account(token_info, github_user_id)


# Registered last: a path parameter must not shadow the static /settings route.
@router.put("/gpu-reservations/{reservation_id}")
async def update_gpu_reservation(
    reservation_id: str,
    request: UpdateGpuReservationRequest,
    conn=Depends(get_os_conn_write),
    token_info: dict = Depends(require_project_write),
):
    return await gpu_reservations.update_reservation(conn, token_info, reservation_id, request)


@router.get("/gpu-reservations/mine")
async def list_my_gpu_bookings(principal: dict = Depends(get_token_info)):
    return await resident_status_service.my_current_and_upcoming(principal)


@router.get("/gpu-reservations/{reservation_id}")
async def get_own_gpu_reservation(
    reservation_id: UUID,
    token_info: dict = Depends(get_token_info),
):
    return await resident_status_service.own_reservation(token_info, str(reservation_id))
