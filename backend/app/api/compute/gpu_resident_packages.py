"""Package updates and installations in resident GPU instances, for domain managers only."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.deps import require_domain_manager
from app.services import gpu_resident_packages as packages

router = APIRouter(prefix="/gpu-reservations/resident-packages")


@router.get("")
async def list_instances(principal: dict = Depends(require_domain_manager)):
    return await packages.view(principal)


@router.get("/{operation_id}")
async def get_operation(operation_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await packages.read(principal, str(operation_id))


@router.post("/check", status_code=202)
async def check(body: packages.CheckRequest, principal: dict = Depends(require_domain_manager)):
    return await packages.check(principal, body)


@router.post("/run", status_code=202)
async def run(body: packages.RunRequest, principal: dict = Depends(require_domain_manager)):
    return await packages.run(principal, body)


@router.post("/reboot", status_code=202)
async def reboot(body: packages.RebootRequest, principal: dict = Depends(require_domain_manager)):
    return await packages.reboot(principal, body)


@router.post("/{operation_id}/cancel", status_code=202)
async def cancel(operation_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await packages.cancel(principal, str(operation_id))
