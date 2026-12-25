"""HTTP intent endpoints for resident GPU data volumes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from app.api.deps import get_token_info, require_project_write
from app.services import gpu_resident_volume_loans as loans
from app.services import gpu_resident_volumes as volumes

router = APIRouter(prefix="/gpu-reservations/resident-instances/{resident_id}/volumes")
Size = Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]


class CreateVolume(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,47}$")
    size_gb: Size


class ExtendVolume(BaseModel):
    size_gb: Size
    revision: int = Field(strict=True, ge=1)


class RemoveVolume(BaseModel):
    confirmation: str = Field(min_length=1, max_length=48)


class BorrowVolume(BaseModel):
    volume_id: UUID


@router.get("/loans")
async def list_loans(resident_id: UUID, response: Response, principal: dict = Depends(get_token_info)):
    response.headers["Cache-Control"] = "no-store"
    return await loans.list_loans(principal, str(resident_id))


@router.post("/loans", status_code=202)
async def borrow_volume(resident_id: UUID, body: BorrowVolume, principal: dict = Depends(require_project_write)):
    return await loans.borrow(principal, str(resident_id), str(body.volume_id))


@router.post("/loans/{loan_id}/release", status_code=202)
async def release_volume(resident_id: UUID, loan_id: UUID, principal: dict = Depends(get_token_info)):
    return await loans.release(principal, str(resident_id), str(loan_id))


@router.get("")
async def list_volumes(resident_id: UUID, response: Response, principal: dict = Depends(get_token_info)):
    response.headers["Cache-Control"] = "no-store"
    return await volumes.list_volumes(principal, str(resident_id))


@router.post("", status_code=202)
async def add_volume(resident_id: UUID, body: CreateVolume, principal: dict = Depends(require_project_write)):
    return await volumes.request(principal, str(resident_id), "create", name=body.name, size=body.size_gb)


@router.post("/{volume}/extend", status_code=202)
async def extend_volume(
    resident_id: UUID,
    volume: UUID,
    body: ExtendVolume,
    principal: dict = Depends(require_project_write),
):
    return await volumes.request(
        principal,
        str(resident_id),
        "extend",
        volume=str(volume),
        size=body.size_gb,
        revision=body.revision,
    )


@router.delete("/{volume}", status_code=202)
async def remove_volume(resident_id: UUID, volume: UUID, body: RemoveVolume, principal: dict = Depends(get_token_info)):
    return await volumes.request(principal, str(resident_id), "remove", volume=str(volume), name=body.confirmation)


@router.post("/{volume}/retry", status_code=202)
async def retry_volume(resident_id: UUID, volume: UUID, principal: dict = Depends(get_token_info)):
    return await volumes.request(principal, str(resident_id), "retry", volume=str(volume))
