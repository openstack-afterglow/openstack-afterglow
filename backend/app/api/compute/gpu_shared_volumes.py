"""Volumes that several resident GPU instances of one project mount at the same time."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from app.api.deps import get_token_info, require_domain_manager, require_project_write
from app.services import gpu_shared_volumes as shared

router = APIRouter(prefix="/gpu-reservations/resident-instances/{resident_id}/shared-volumes")


class CreateSharedVolume(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,47}$")
    size_gb: Annotated[int, Field(strict=True, ge=1, le=65_536)]


class RemoveSharedVolume(BaseModel):
    confirmation: str = Field(min_length=1, max_length=48)


@router.get("")
async def list_shared(resident_id: UUID, response: Response, principal: dict = Depends(get_token_info)):
    response.headers["Cache-Control"] = "no-store"
    return await shared.list_shared(principal, str(resident_id))


@router.post("", status_code=202)
async def create_shared(resident_id: UUID, body: CreateSharedVolume, principal: dict = Depends(require_project_write)):
    return await shared.create(principal, str(resident_id), body.name, body.size_gb)


@router.post("/node", status_code=202)
async def prepare_node(
    resident_id: UUID, body: shared.PrepareRequest, principal: dict = Depends(require_domain_manager)
):
    return await shared.prepare(principal, str(resident_id), body)


@router.post("/{shared_id}/join", status_code=202)
async def join_shared(resident_id: UUID, shared_id: UUID, principal: dict = Depends(require_project_write)):
    return await shared.join(principal, str(resident_id), str(shared_id))


@router.post("/{shared_id}/leave", status_code=202)
async def leave_shared(resident_id: UUID, shared_id: UUID, principal: dict = Depends(get_token_info)):
    return await shared.leave(principal, str(resident_id), str(shared_id))


@router.delete("/{shared_id}", status_code=202)
async def remove_shared(
    resident_id: UUID, shared_id: UUID, body: RemoveSharedVolume, principal: dict = Depends(get_token_info)
):
    return await shared.remove(principal, str(resident_id), str(shared_id), body.confirmation)
