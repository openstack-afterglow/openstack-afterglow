"""Observed state of resident GPU instances and the checks shown before one is created."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_os_conn, require_domain_manager
from app.services import gpu_resident_preflight, gpu_resident_status

router = APIRouter(prefix="/gpu-reservations/resident-instances")


@router.get("/status")
async def get_resident_status(principal: dict = Depends(require_domain_manager)):
    return await gpu_resident_status.manager_status(principal)


@router.get("/preflight")
async def get_resident_preflight(
    instance_id: UUID | None = Query(default=None),
    conn=Depends(get_os_conn),
    principal: dict = Depends(require_domain_manager),
):
    return await gpu_resident_preflight.check(conn, principal, str(instance_id) if instance_id else None)


@router.get("/preflight/private-only")
async def get_private_only_preflight(
    network_id: UUID | None = Query(default=None),
    security_group: list[str] = Query(default=[], max_length=8),
    conn=Depends(get_os_conn),
    principal: dict = Depends(require_domain_manager),
):
    return await gpu_resident_preflight.private_only(
        conn, principal, str(network_id) if network_id else None, security_group
    )
