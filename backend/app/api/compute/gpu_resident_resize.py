"""Change vCPU and memory of a managed resident GPU instance."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.deps import require_domain_manager
from app.models.flavor_composition import ResidentSizeOptions
from app.services import gpu_resident_resize as resize

router = APIRouter(prefix="/gpu-reservations/resident-instances/{resident_id}/resize")


@router.get("")
async def get_resize(resident_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await resize.view(principal, str(resident_id))


@router.get("/flavors")
async def list_resize_flavors(resident_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await resize.options(principal, str(resident_id))


@router.get("/composer-options", response_model=ResidentSizeOptions)
async def resize_composer_options(resident_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await resize.size_options(principal, str(resident_id))


@router.post("", status_code=202)
async def start_resize(
    resident_id: UUID, request: resize.ResizeRequest, principal: dict = Depends(require_domain_manager)
):
    return await resize.start(principal, str(resident_id), request)


@router.post("/retry", status_code=202)
async def retry_resize(resident_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await resize.retry(principal, str(resident_id))
