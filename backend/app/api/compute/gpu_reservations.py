"""Project-scoped GPU reservation endpoints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime

from app.api.deps import get_os_conn, get_os_conn_write, get_token_info, require_project_write
from app.models.gpu_reservations import CreateGpuReservationRequest, UpdateGpuReservationRequest
from app.services import gpu_reservations


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(dependencies=[Depends(_private)])


@router.get("/gpu-reservations/capacity")
async def get_gpu_reservation_capacity(
    conn=Depends(get_os_conn),
    token_info: dict = Depends(get_token_info),
):
    return await gpu_reservations.capacity_snapshot(conn, token_info)


@router.get("/gpu-reservations")
async def list_gpu_reservations(
    starts_at: AwareDatetime | None = Query(default=None, alias="from"),
    ends_at: AwareDatetime | None = Query(default=None, alias="to"),
    cursor: str | None = Query(default=None, max_length=128),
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
    )


@router.post("/gpu-reservations", status_code=201)
async def create_gpu_reservation(
    request: CreateGpuReservationRequest,
    conn=Depends(get_os_conn_write),
    token_info: dict = Depends(require_project_write),
):
    return await gpu_reservations.create_reservation(conn, token_info, request)


@router.put("/gpu-reservations/{reservation_id}")
async def update_gpu_reservation(
    reservation_id: str,
    request: UpdateGpuReservationRequest,
    conn=Depends(get_os_conn_write),
    token_info: dict = Depends(require_project_write),
):
    return await gpu_reservations.update_reservation(conn, token_info, reservation_id, request)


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
