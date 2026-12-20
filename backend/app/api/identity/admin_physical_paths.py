"""Admin-only physical path views, operator-declared cables and operator-declared port VLANs.

Tenants never reach these routes: switch names, ports, hosts and cabling are physical
infrastructure detail. Project pages keep their existing virtual-NIC views.
"""

import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.api.deps import get_admin_os_conn, require_admin
from app.models.infrastructure_fabric import canonical_vlans, expand_vlans
from app.models.infrastructure_topology import HostId, InterfaceName
from app.services import activity
from app.services import physical_path as service

router = APIRouter(dependencies=[Depends(require_admin)])
ResourceId = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")]
SwitchId = Annotated[str, Path(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9_.:@/ -]+$")]
LinkId = Annotated[str, Path(min_length=36, max_length=36, pattern=r"^[0-9a-f-]{36}$")]
VLANS = re.compile(r"^\s*\d{1,4}(\s*-\s*\d{1,4})?(\s*,\s*\d{1,4}(\s*-\s*\d{1,4})?)*\s*$")


class DeclaredLinkBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)

    host_id: HostId
    host_interface: InterfaceName
    switch_id: str | None = Field(default=None, max_length=128, pattern=r"^switch:[a-z0-9][a-z0-9_.-]*$")
    switch_name: str | None = Field(default=None, min_length=1, max_length=128)
    switch_port: str = Field(min_length=1, max_length=128)
    physical_network: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")
    vlans: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=255)

    @field_validator("switch_name", "switch_port", "note")
    @classmethod
    def printable(cls, value):
        if value is not None and any(ord(char) < 32 for char in value):
            raise ValueError("Printable text only")
        return value or None

    @field_validator("vlans")
    @classmethod
    def vlan_list(cls, value):
        if not value:
            return None
        if not VLANS.match(value):
            raise ValueError("VLANs must be a list like 100,200-210")
        numbers = [int(item) for item in re.findall(r"\d+", value)]
        if any(not 1 <= number <= 4094 for number in numbers):
            raise ValueError("VLAN ids must be 1-4094")
        return re.sub(r"\s+", "", value)

    @model_validator(mode="after")
    def one_switch_identity(self):
        if bool(self.switch_id) == bool(self.switch_name):
            raise ValueError("Declare either a polled switch_id or a free switch_name")
        return self


class DeclaredPortVlanBody(BaseModel):
    """An operator's statement about one switch port: access VLAN, or trunk native + tagged VLANs."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)

    # The id shown on the switch page: a polled/LLDP-discovered "switch:…" or a "declared:<name>" switch.
    switch_id: str = Field(min_length=8, max_length=160, pattern=r"^(switch|declared):[A-Za-z0-9_.:@/ -]+$")
    switch_port: str = Field(min_length=1, max_length=128)
    mode: Literal["access", "trunk"]
    access_vlan: int | None = Field(default=None, strict=True, ge=1, le=4094)
    native_vlan: int | None = Field(default=None, strict=True, ge=1, le=4094)
    tagged_vlans: str | None = Field(default=None, max_length=2048)
    note: str | None = Field(default=None, max_length=255)

    @field_validator("switch_port", "note")
    @classmethod
    def printable(cls, value):
        if value is not None and any(ord(char) < 32 for char in value):
            raise ValueError("Printable text only")
        return value or None

    @field_validator("tagged_vlans")
    @classmethod
    def vlan_list(cls, value):
        if not value:
            return None
        if not VLANS.match(value):
            raise ValueError("VLANs must be a list like 100,200-210")
        try:
            return canonical_vlans(value)
        except ValueError:
            raise ValueError("VLAN ids must be 1-4094 in ascending ranges") from None

    @model_validator(mode="after")
    def coherent_mode(self):
        if self.mode == "access":
            if self.access_vlan is None or self.native_vlan is not None or self.tagged_vlans is not None:
                raise ValueError("An access port declares exactly one access VLAN")
            return self
        if self.access_vlan is not None or not self.tagged_vlans:
            raise ValueError("A trunk port declares tagged VLANs and an optional native VLAN")
        if self.native_vlan is not None:
            # The native VLAN is untagged by definition; an "allowed" list that repeats it is normalised.
            tagged = [value for value in expand_vlans(self.tagged_vlans) if value != self.native_vlan]
            if not tagged:
                raise ValueError("A trunk port needs at least one tagged VLAN besides the native VLAN")
            self.tagged_vlans = canonical_vlans(",".join(map(str, tagged)))
        return self


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


async def _audit(
    token_info: dict, action: str, link_id: str, resource_type: str = "infrastructure_link", **extra
) -> None:
    await activity.record(
        project_id="",
        user_id=token_info.get("user_id", ""),
        username=token_info.get("username", ""),
        resource_type=resource_type,
        action=action,
        status="success",
        resource_id=link_id,
        service="afterglow",
        extra=extra,
    )


@router.get("/physical-paths/instances/{server_id}")
async def instance_path(response: Response, server_id: ResourceId, conn=Depends(get_admin_os_conn)):
    _no_store(response)
    return await service.instance_path(conn, server_id)


@router.get("/physical-paths/networks/{network_id}")
async def network_path(response: Response, network_id: ResourceId, conn=Depends(get_admin_os_conn)):
    _no_store(response)
    return await service.network_path(conn, network_id)


@router.get("/physical-paths/routers/{router_id}")
async def router_path(response: Response, router_id: ResourceId, conn=Depends(get_admin_os_conn)):
    _no_store(response)
    return await service.router_path(conn, router_id)


@router.get("/physical-paths/cables")
async def list_cables(response: Response, conn=Depends(get_admin_os_conn)):
    """LLDP-verified and operator-declared cables with their switches (infrastructure map overlay)."""
    _no_store(response)
    return await service.cables(conn)


@router.get("/physical-paths/switches")
async def list_switches(response: Response, conn=Depends(get_admin_os_conn)):
    _no_store(response)
    return await service.switches(conn)


@router.get("/physical-paths/switches/{switch_id:path}")
async def switch_detail(response: Response, switch_id: SwitchId, conn=Depends(get_admin_os_conn)):
    _no_store(response)
    return await service.switch_detail(conn, switch_id)


@router.get("/physical-paths/declared-links")
async def list_declared_links(response: Response):
    _no_store(response)
    rows, error = await service.declared_links()
    return {"items": rows, "error": error}


@router.post("/physical-paths/declared-links", status_code=201)
async def create_declared_link(body: DeclaredLinkBody, token_info: dict = Depends(require_admin)):
    row = await service.create_declared_link(body, token_info.get("user_id", ""))
    await _audit(token_info, "infrastructure_link.declare", row["id"], after=row)
    return row


@router.put("/physical-paths/declared-links/{link_id}")
async def update_declared_link(
    body: DeclaredLinkBody,
    link_id: LinkId,
    token_info: dict = Depends(require_admin),
):
    before, after = await service.update_declared_link(link_id, body, token_info.get("user_id", ""))
    await _audit(token_info, "infrastructure_link.update", link_id, before=before, after=after)
    return after


@router.delete("/physical-paths/declared-links/{link_id}", status_code=204)
async def delete_declared_link(link_id: LinkId, token_info: dict = Depends(require_admin)):
    before = await service.delete_declared_link(link_id)
    await _audit(token_info, "infrastructure_link.delete", link_id, before=before)
    return Response(status_code=204)


@router.get("/physical-paths/declared-port-vlans")
async def list_declared_port_vlans(response: Response):
    _no_store(response)
    rows, error = await service.declared_port_vlans()
    return {"items": rows, "error": error}


@router.post("/physical-paths/declared-port-vlans", status_code=201)
async def create_declared_port_vlan(body: DeclaredPortVlanBody, token_info: dict = Depends(require_admin)):
    row = await service.create_declared_port_vlan(body, token_info.get("user_id", ""))
    await _audit(token_info, "infrastructure_port_vlan.declare", row["id"], "infrastructure_port_vlan", after=row)
    return row


@router.put("/physical-paths/declared-port-vlans/{vlan_id}")
async def update_declared_port_vlan(
    body: DeclaredPortVlanBody,
    vlan_id: LinkId,
    token_info: dict = Depends(require_admin),
):
    before, after = await service.update_declared_port_vlan(vlan_id, body, token_info.get("user_id", ""))
    await _audit(
        token_info, "infrastructure_port_vlan.update", vlan_id, "infrastructure_port_vlan", before=before, after=after
    )
    return after


@router.delete("/physical-paths/declared-port-vlans/{vlan_id}", status_code=204)
async def delete_declared_port_vlan(vlan_id: LinkId, token_info: dict = Depends(require_admin)):
    before = await service.delete_declared_port_vlan(vlan_id)
    await _audit(token_info, "infrastructure_port_vlan.delete", vlan_id, "infrastructure_port_vlan", before=before)
    return Response(status_code=204)
