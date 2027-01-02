"""Servers outside of OpenStack as resident instances. Only managers of the domain; every address goes through a policy."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.deps import require_domain_manager
from app.services import gpu_external_servers as servers

router = APIRouter(prefix="/gpu-reservations/external-servers")


@router.post("/host-key")
async def read_host_key(body: servers.HostKeyRequest, principal: dict = Depends(require_domain_manager)):
    """The fingerprint of the SSH host key that this address presents, for the manager to confirm."""
    return await servers.read_host_key(principal, body)


@router.post("/check")
async def check(body: servers.CheckRequest, principal: dict = Depends(require_domain_manager)):
    """Log in with the confirmed host key and report sudo, system and GPUs. Changes nothing."""
    return await servers.check(principal, body)


@router.post("", status_code=201)
async def add(body: servers.AddRequest, principal: dict = Depends(require_domain_manager)):
    return await servers.add(principal, body)


@router.post("/{resident_id}/check")
async def recheck(resident_id: UUID, principal: dict = Depends(require_domain_manager)):
    """Check a registered server again and continue its management if everything is in order."""
    return await servers.recheck(principal, str(resident_id))


@router.put("/{resident_id}/reboot-setting")
async def set_reboot_allowed(
    resident_id: UUID, body: servers.RebootSettingRequest, principal: dict = Depends(require_domain_manager)
):
    """Whether Afterglow may restart this server. The default is no; allowing it needs the name of the server."""
    return await servers.set_reboot_allowed(principal, str(resident_id), body)


@router.post("/{resident_id}/monitoring", status_code=202)
async def install_monitoring(resident_id: UUID, principal: dict = Depends(require_domain_manager)):
    """Request installation by the external-server monitoring worker."""
    return await servers.install_monitoring(principal, str(resident_id))


@router.get("/{resident_id}/removal")
async def preview_removal(resident_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await servers.removal_preview(principal, str(resident_id))


@router.post("/{resident_id}/abandon")
async def abandon(resident_id: UUID, body: servers.AbandonRequest, principal: dict = Depends(require_domain_manager)):
    """Remove a server that cannot be reached, although access may stay open on it."""
    return await servers.abandon(principal, str(resident_id), body)
