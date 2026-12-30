"""Instance traffic analytics: a node writes counters, a project reads its own, an administrator reads with a record."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Response
from pydantic import ValidationError

from app.api.common.activity_recorder import rec
from app.api.deps import get_admin_os_conn, get_os_conn, get_token_info, require_admin
from app.models.network_traffic import (
    AdminViewRequest,
    NodeId,
    NodePauseRequest,
    NodeReport,
    Range,
    Section,
    TrafficFilters,
)
from app.services import network_traffic as service
from app.services import network_traffic_access as access


def private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


node_router = APIRouter(dependencies=[Depends(private)])
router = APIRouter(dependencies=[Depends(private)])
admin_router = APIRouter(dependencies=[Depends(private), Depends(require_admin)])
ViewId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{32}$")]


def node(host_id: NodeId, authorization: Annotated[str | None, Header()] = None) -> str:
    service.verify_node(host_id, authorization)
    return host_id


@node_router.post("/nodes/{host_id}", status_code=202)
async def report_counters(body: NodeReport, host_id: str = Depends(node)):
    return await service.ingest(host_id, body)


def read_filters(
    direction: str | None = Query(None),
    family: int | None = Query(None),
    protocol: str | None = Query(None),
    scope: str | None = Query(None),
    port: int | None = Query(None),
    peer: str | None = Query(None, max_length=45),
    country: str | None = Query(None),
) -> TrafficFilters:
    try:
        return TrafficFilters(
            direction=direction, family=family, protocol=protocol, scope=scope, port=port, peer=peer, country=country
        )
    except ValidationError:
        raise HTTPException(422, "network_traffic_filter_invalid") from None


def enabled() -> None:
    service._settings()


@router.get("/targets", dependencies=[Depends(enabled)])
async def list_targets(principal: dict = Depends(get_token_info), conn=Depends(get_os_conn)):
    ports, found, withheld = await access.member_view(conn, principal)
    return {**access.targets(ports, found), "withheld_instances": withheld}


@router.get("/report/{section}", dependencies=[Depends(enabled)])
async def read_report(
    section: Section,
    period: Range = Query("24h", alias="range"),
    instance_id: UUID | None = Query(None),
    network_id: UUID | None = Query(None),
    filters: TrafficFilters = Depends(read_filters),
    principal: dict = Depends(get_token_info),
    conn=Depends(get_os_conn),
):
    ports, _, _ = await access.member_view(conn, principal)
    ports = access.narrow(ports, str(instance_id) if instance_id else None, str(network_id) if network_id else None)
    return (await service.report(ports, period, filters))[section]


@router.get("/access-log", dependencies=[Depends(enabled)])
async def list_admin_access(principal: dict = Depends(get_token_info)):
    """Who among the administrators looked at this project's traffic, and why. Every role of the project sees it."""
    if not principal.get("project_id"):
        raise HTTPException(403, "network_traffic_project_required")
    return {"items": await access.access_log(principal["project_id"])}


@admin_router.get("/nodes")
async def list_nodes():
    return {"items": await service.node_states()}


@admin_router.put("/nodes/{host_id}/paused", status_code=204)
async def pause_node(host_id: NodeId, body: NodePauseRequest, principal: dict = Depends(require_admin)):
    await service.pause_node(host_id, body.paused)
    await rec(
        principal,
        None,
        resource_type=access.RESOURCE,
        action="network_traffic.node_pause" if body.paused else "network_traffic.node_resume",
        resource_id=host_id,
    )


@admin_router.get("/targets", dependencies=[Depends(enabled)])
async def list_admin_targets(conn=Depends(get_admin_os_conn)):
    """Names only, as on the administrator's other lists. No traffic is read here."""
    found = await access.inventory(conn, None)
    listed = access.targets(access._ports(found), found)
    names = await access.project_names(conn, {row["project_id"] for row in listed["instances"]})
    projects = sorted(
        {row["project_id"] for row in listed["instances"]}, key=lambda one: names.get(one, one).casefold()
    )
    return {**listed, "projects": [{"id": one, "name": names.get(one, one)} for one in projects]}


@admin_router.post("/views", status_code=201, dependencies=[Depends(enabled)])
async def open_view(body: AdminViewRequest, principal: dict = Depends(require_admin), conn=Depends(get_admin_os_conn)):
    return await access.open_admin_view(conn, principal, body)


@admin_router.get("/views/{view_id}/report/{section}", dependencies=[Depends(enabled)])
async def read_admin_report(
    view_id: ViewId,
    section: Section,
    period: Range = Query("24h", alias="range"),
    instance_id: UUID | None = Query(None),
    network_id: UUID | None = Query(None),
    filters: TrafficFilters = Depends(read_filters),
    principal: dict = Depends(require_admin),
    conn=Depends(get_admin_os_conn),
):
    ports, _ = await access.admin_view(conn, principal, view_id)
    ports = access.narrow(ports, str(instance_id) if instance_id else None, str(network_id) if network_id else None)
    return (await service.report(ports, period, filters))[section]
