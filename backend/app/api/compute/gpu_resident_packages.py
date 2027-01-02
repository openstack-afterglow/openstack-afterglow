"""Packages of resident GPU instances.

Changes are for managers of the domain only. A person with a booking on an instance can look at its packages and ask for
others; ``gpu_resident_package_inventory`` and ``gpu_package_requests`` check that booking.
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Query

from app.api.deps import get_token_info, require_admin, require_domain_manager
from app.services import gpu_apt_cache_search as cache_search
from app.services import gpu_apt_templates as templates
from app.services import gpu_package_repositories as repositories
from app.services import gpu_package_requests as requests
from app.services import gpu_resident_package_inventory as inventory
from app.services import gpu_resident_packages as packages

router = APIRouter(prefix="/gpu-reservations/resident-packages")


@router.get("")
async def list_instances(principal: dict = Depends(require_domain_manager)):
    return await packages.view(principal)


@router.get("/instances/{resident_id}")
async def get_instance_packages(resident_id: UUID, principal: dict = Depends(get_token_info)):
    return await inventory.view(principal, str(resident_id))


@router.get("/instances/{resident_id}/search")
async def search_instance_packages(
    resident_id: UUID,
    which: Literal["installed", "available"] = Query(default="installed", alias="list"),
    query: str = Query(default="", max_length=100, alias="q"),
    offset: int = Query(default=0, ge=0, le=200_000),
    principal: dict = Depends(get_token_info),
):
    return await inventory.search(principal, str(resident_id), which, query, offset)


@router.get("/instances/{resident_id}/apt-cache")
async def search_apt_cache(
    resident_id: UUID,
    query: str = Query(default="", max_length=100, alias="q"),
    offset: int = Query(default=0, ge=0, le=200_000),
    principal: dict = Depends(get_token_info),
):
    return await cache_search.search(principal, str(resident_id), query, offset)


@router.post("/instances/{resident_id}/apt-cache/refresh", status_code=202)
async def refresh_apt_cache(resident_id: UUID, principal: dict = Depends(require_domain_manager)):
    return await packages.check(principal, packages.CheckRequest(resident_ids=[resident_id]))


@router.post("/analysis")
async def analyse(body: repositories.AnalysisRequest, principal: dict = Depends(require_domain_manager)):
    return await repositories.analyse(principal, body)


@router.post("/source", status_code=202)
async def change_source(body: packages.SourceRequest, principal: dict = Depends(require_domain_manager)):
    return await packages.change_source(principal, body)


@router.get("/requests")
async def list_requests(principal: dict = Depends(require_domain_manager)):
    return await requests.listing(principal)


@router.get("/requests/mine")
async def list_own_requests(principal: dict = Depends(get_token_info)):
    return await requests.mine(principal)


@router.post("/requests", status_code=201)
async def create_request(
    body: requests.CreateRequest, background: BackgroundTasks, principal: dict = Depends(get_token_info)
):
    created, first = await requests.create(principal, body)
    if first:
        background.add_task(requests.notify_managers, principal["domain_id"], created["id"])
    return created


@router.post("/requests/{request_id}/cancel")
async def cancel_request(request_id: UUID, principal: dict = Depends(get_token_info)):
    return await requests.cancel(principal, str(request_id))


@router.post("/requests/{request_id}/check", status_code=202)
async def check_request(
    request_id: UUID, body: requests.RequestCheck, principal: dict = Depends(require_domain_manager)
):
    return await requests.check(principal, str(request_id), body)


@router.post("/requests/{request_id}/approve", status_code=202)
async def approve_request(
    request_id: UUID, body: requests.ApproveRequest, principal: dict = Depends(require_domain_manager)
):
    return await requests.approve(principal, str(request_id), body)


@router.post("/requests/{request_id}/reject")
async def reject_request(
    request_id: UUID, body: requests.RejectRequest, principal: dict = Depends(require_domain_manager)
):
    return await requests.reject(principal, str(request_id), body)


@router.get("/templates")
async def approved_templates(
    offset: int = Query(default=0, ge=0, le=100_000), principal: dict = Depends(get_token_info)
):
    return await templates.listing(offset=offset)


@router.get("/templates/admin")
async def template_history(offset: int = Query(default=0, ge=0, le=100_000), principal: dict = Depends(require_admin)):
    return await templates.listing(principal=principal, offset=offset)


@router.get("/templates/prefill/docker")
async def docker_prefill(principal: dict = Depends(require_admin)):
    return templates.DOCKER


@router.post("/templates/admin", status_code=201)
async def draft_template(body: templates.Recipe, principal: dict = Depends(require_admin)):
    return await templates.draft(principal, body)


@router.post("/templates/admin/{template_id}", status_code=201)
async def revise_template(template_id: UUID, body: templates.Recipe, principal: dict = Depends(require_admin)):
    return await templates.draft(principal, body, str(template_id))


@router.post("/templates/admin/{template_id}/{version}/confirm")
async def confirm_template(
    template_id: UUID,
    body: templates.Confirmation,
    version: int = Path(ge=1, le=2147483647),
    principal: dict = Depends(require_admin),
):
    return await templates.confirm(principal, str(template_id), version, body.fingerprint)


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
