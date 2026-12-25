"""Periodic snapshots and backups of the boot disks of managed resident GPU instances."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.deps import get_os_conn, require_domain_manager
from app.services import gpu_resident_protection as protection

router = APIRouter(prefix="/gpu-reservations")


@router.get("/resident-protection")
async def list_protection(principal: dict = Depends(require_domain_manager)):
    return await protection.overview(principal)


@router.post("/resident-protection/plan")
async def plan_protection(
    request: protection.PlanRequest,
    conn=Depends(get_os_conn),
    principal: dict = Depends(require_domain_manager),
):
    """Compare the quota with what a choice needs. Changes nothing."""
    return await protection.plan(principal, request, conn)


@router.put("/resident-protection")
async def set_protection(request: protection.ProtectionRequest, principal: dict = Depends(require_domain_manager)):
    """Turn on, change or pause the same policy for one or several residents."""
    return await protection.configure(principal, request)


@router.get("/resident-instances/{resident_id}/protection")
async def get_protection(resident_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await protection.detail(principal, str(resident_id))


@router.delete("/resident-instances/{resident_id}/protection")
async def remove_protection(resident_id: UUID, principal: dict = Depends(require_domain_manager)):
    """Remove the schedule; existing recovery points stay."""
    return await protection.turn_off(principal, str(resident_id))
