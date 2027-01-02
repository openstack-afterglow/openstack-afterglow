"""Reservation VPN endpoints. Every response is private: one of them contains a WireGuard key."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import get_token_info, require_domain_manager, require_project_write
from app.services import gpu_vpn


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/gpu-reservations", dependencies=[Depends(_private)])
Port = Annotated[int, Field(strict=True, ge=1, le=65535)]


class ResidentVpnSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(strict=True)
    ports: list[Port] = Field(default_factory=list, max_length=gpu_vpn.MAX_EXTRA_PORTS)


class EnsureGateway(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resident_id: UUID


class ChooseInstances(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resident_ids: list[UUID] = Field(max_length=32)


@router.get("/vpn")
async def get_vpn(principal: dict = Depends(get_token_info)):
    return await gpu_vpn.overview(principal)


@router.put("/resident-instances/{resident_id}/vpn")
async def update_resident_vpn(
    resident_id: UUID, body: ResidentVpnSettings, principal: dict = Depends(require_domain_manager)
):
    return await gpu_vpn.update_resident(principal, str(resident_id), body.enabled, body.ports)


@router.post("/vpn/gateways", status_code=202)
async def ensure_gateway(body: EnsureGateway, principal: dict = Depends(require_project_write)):
    return await gpu_vpn.ensure_gateway(principal, str(body.resident_id))


@router.delete("/vpn/gateways/{gateway_id}", status_code=202)
async def remove_gateway(gateway_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await gpu_vpn.remove_gateway(principal, str(gateway_id))


@router.put("/vpn/gateways/{gateway_id}/profile", status_code=202)
async def choose_instances(gateway_id: UUID, body: ChooseInstances, principal: dict = Depends(require_project_write)):
    return await gpu_vpn.choose(principal, str(gateway_id), [str(item) for item in body.resident_ids])


@router.post("/vpn/gateways/{gateway_id}/profile/reissue", status_code=202)
async def reissue_profile(gateway_id: UUID, principal: dict = Depends(require_project_write)):
    return await gpu_vpn.reissue(principal, str(gateway_id))


# POST, not GET: the answer contains a private key and must never be cached, prefetched or retried by a browser.
@router.post("/vpn/gateways/{gateway_id}/profile/configuration")
async def get_configuration(gateway_id: UUID, principal: dict = Depends(require_project_write)):
    return await gpu_vpn.configuration(principal, str(gateway_id))
