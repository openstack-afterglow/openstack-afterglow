"""Two separate ways for a resident server to leave: its management ends, or the instance is deleted.

Only managers of the domain. The older ``DELETE`` of a resident instance keeps its meaning for clients that know it.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.api.deps import get_os_conn_write, require_domain_manager, require_project_write
from app.services import gpu_resident_disconnect as disconnect
from app.services import gpu_resident_removal as removal

router = APIRouter(prefix="/gpu-reservations/resident-instances/{resident_id}")


@router.get("/disconnect")
async def preview_disconnect(resident_id: UUID, principal: dict = Depends(require_domain_manager)):
    """What ending the management removes and keeps, what stands in its way, and the command for doing it by hand."""
    return await disconnect.preview(principal, str(resident_id))


@router.post("/disconnect", status_code=202)
async def request_disconnect(
    resident_id: UUID, body: disconnect.DisconnectRequest, principal: dict = Depends(require_domain_manager)
):
    """End the management and take back everything that was made for it. The server keeps running."""
    return await disconnect.request(principal, str(resident_id), body)


@router.get("/disconnect/status")
async def disconnect_status(resident_id: UUID, response: Response, principal: dict = Depends(require_domain_manager)):
    """Progress, and the result after the resident is gone. Does not contact the server."""
    response.headers["Cache-Control"] = "no-store"
    return await disconnect.status(principal, str(resident_id))


@router.post("/disconnect/abandon")
async def abandon(
    resident_id: UUID, body: disconnect.AbandonRequest, principal: dict = Depends(require_domain_manager)
):
    """End the management of a server that cannot be reached or cleaned, although access may stay open on it."""
    return await disconnect.abandon(principal, str(resident_id), body)


@router.post("/delete", status_code=202)
async def delete_instance(
    resident_id: UUID,
    body: removal.DeleteInstanceRequest,
    conn=Depends(get_os_conn_write),
    principal: dict = Depends(require_project_write),
    _manager: dict = Depends(require_domain_manager),
):
    """Delete an instance of this cloud. The boot disk is kept unless chosen; data volumes always are."""
    return await removal.delete(conn, principal, str(resident_id), body)
