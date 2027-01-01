"""System-administrator record of which organization provided each compute host."""

import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.common.errors import openstack_error_to_http
from app.api.deps import get_admin_os_conn, require_admin
from app.services import activity, host_providers, identity_directory, nova_hosts, space_policy

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(require_admin)])
HostId = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9-]+$")]
# Shared account and personal spaces cannot provide hardware.
PROVIDER_KINDS = frozenset({"organization", "legacy"})


class HostProviderBody(BaseModel):
    """``provider_domain_id: null`` returns the host to the platform; leaving it out is an error."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    provider_domain_id: str | None = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    reason: str | None = Field(default=None, max_length=255)

    @field_validator("reason")
    @classmethod
    def printable(cls, value):
        if value is not None and any(ord(char) < 32 for char in value):
            raise ValueError("Printable text only")
        return value or None


@router.get("/host-providers")
async def list_host_providers(response: Response, conn=Depends(get_admin_os_conn)):
    """Recorded providers. A host that is not listed is owned by the platform."""
    response.headers["Cache-Control"] = "no-store"
    stored, directory = await asyncio.gather(
        host_providers.snapshot(), asyncio.to_thread(identity_directory.read_domains, conn)
    )
    return {
        **stored,
        "domains": [
            {
                "id": item["id"],
                "name": item["name"],
                "selectable": item["enabled"] and item["kind"] in PROVIDER_KINDS,
            }
            for item in directory["items"]
        ],
        "domains_complete": directory["complete"],
    }


@router.put("/hypervisors/{hypervisor_id}/provider")
async def set_host_provider(
    hypervisor_id: HostId,
    body: HostProviderBody,
    principal: dict = Depends(require_admin),
    conn=Depends(get_admin_os_conn),
):
    """Record who provided this host. It changes no quota, scheduling, access or charge."""
    try:
        host = await asyncio.to_thread(nova_hosts.get_hypervisor, conn, hypervisor_id)
    except HTTPException:
        raise
    except Exception as exc:
        if getattr(getattr(exc, "response", None), "status_code", None) == 404:
            raise HTTPException(404, "hypervisor_not_found") from exc
        logger.warning("Hypervisor could not be read", exc_info=True)
        raise openstack_error_to_http(exc) from exc
    if body.provider_domain_id is not None:
        await space_policy.require_domain_target(body.provider_domain_id)
    name = str(host.get("hypervisor_hostname") or hypervisor_id)[:255]
    row, previous, changed = await host_providers.assign(
        hypervisor_id, name, body.provider_domain_id, actor_id=principal["user_id"], reason=body.reason
    )
    if changed:
        # The transactional history is the audit record; this one feeds the administrator activity view.
        await activity.record(
            project_id="",
            user_id=principal["user_id"],
            username=principal.get("username", ""),
            resource_type="hypervisor",
            action="host_provider.update",
            status="success",
            resource_id=hypervisor_id,
            resource_name=name,
            service="afterglow",
            extra={
                "previous_domain_id": previous,
                "provider_domain_id": body.provider_domain_id,
                "reason": body.reason,
            },
        )
    return {**row, "changed": changed}
