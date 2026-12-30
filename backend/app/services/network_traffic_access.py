"""Which instance ports a person may see traffic of. The only place that decides it.

A project sees its own instance ports, also on a network it shares with others. A reader sees nothing. A server that
several people book (resident GPU server) is left to project managers. A system administrator opens a view with a
reason; the reason is written to every project it covers before the first number is returned.
"""

import asyncio
import json
import secrets
import time

from fastapi import HTTPException
from sqlalchemy import select

from app.models.db import GpuResidentInstance
from app.models.network_traffic import AdminViewRequest
from app.services import activity, network_traffic
from app.services.cache import cached_call
from app.services.network_traffic import Port

RESOURCE = "network_traffic"
ADMIN_VIEW = "network_traffic.admin_view"
VIEW_SECONDS = 1800
INVENTORY_SECONDS = 20


def _collect(conn, project_id: str | None) -> dict:
    """Instance ports with the names a page needs. Routers, DHCP and load balancers are never included."""
    ports = []
    for port in conn.network.ports(**({"project_id": project_id} if project_id else {})):
        owner = getattr(port, "project_id", None) or getattr(port, "tenant_id", None) or ""
        if not (port.device_owner or "").startswith("compute:") or not port.device_id or not port.mac_address:
            continue
        if project_id is not None and owner != project_id:
            continue
        ports.append([port.id, port.mac_address, port.device_id, port.network_id or "", owner])
    used = {row[3] for row in ports}
    servers = conn.compute.servers(details=False, **({"all_projects": True} if project_id is None else {}))
    return {
        "ports": ports,
        "instances": {server.id: server.name for server in servers},
        "networks": {
            network.id: {"name": network.name or "", "shared": bool(getattr(network, "is_shared", False))}
            for network in conn.network.networks()
            if network.id in used
        },
    }


async def inventory(conn, project_id: str | None) -> dict:
    try:
        return await cached_call(
            f"afterglow:nettraffic-inventory:{project_id or 'all'}",
            INVENTORY_SECONDS,
            lambda: _collect(conn, project_id),
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise network_traffic.unavailable("network_traffic_inventory_unavailable") from exc


def _ports(found: dict) -> list[Port]:
    return [Port(*row) for row in found["ports"]]


async def _resident_instances(project_id: str) -> set[str]:
    from app.database import get_session_factory
    from app.services import gpu_reservations

    if get_session_factory() is None:
        return set()  # Without a database there are no bookable servers.
    async with gpu_reservations._storage() as session:
        rows = await session.scalars(
            select(GpuResidentInstance.instance_id).where(GpuResidentInstance.project_id == project_id)
        )
        return {row for row in rows if row}


async def member_view(conn, principal: dict) -> tuple[list[Port], dict, int]:
    """The caller's own instance ports, their names, and how many bookable servers were left out."""
    from app.api.deps import has_project_write_permission
    from app.services.project_service import get_project_access
    from app.services.service_permissions import PROJECT_WRITE_ROLE_NAMES

    project_id, user_id = principal.get("project_id"), principal.get("user_id")
    if not project_id or not user_id:
        raise HTTPException(403, "network_traffic_project_required")
    if not has_project_write_permission(principal):
        raise HTTPException(403, "network_traffic_member_required")
    access = None
    if principal.get("is_system_admin") is True:
        # An administrator without a role here is not a member: that access needs a reason and leaves a record.
        access = await get_project_access(project_id, user_id)
        if not {role.lower() for role in access["roles"]} & PROJECT_WRITE_ROLE_NAMES:
            raise HTTPException(403, "network_traffic_admin_view_required")
    found = await inventory(conn, project_id)
    ports = [port for port in _ports(found) if port.project_id == project_id]
    residents = await _resident_instances(project_id) & {port.instance_id for port in ports}
    if residents:
        access = access or await get_project_access(project_id, user_id)
        if access["is_manager"]:
            residents = set()
    return [port for port in ports if port.instance_id not in residents], found, len(residents)


def narrow(ports: list[Port], instance_id: str | None, network_id: str | None) -> list[Port]:
    """Only ever removes ports. An unknown ID gives the same answer as somebody else's."""
    chosen = [
        port
        for port in ports
        if (instance_id is None or port.instance_id == instance_id)
        and (network_id is None or port.network_id == network_id)
    ]
    if (instance_id or network_id) and not chosen:
        raise HTTPException(404, "network_traffic_target_not_found")
    return chosen


def targets(ports: list[Port], found: dict) -> dict:
    instances: dict[str, set] = {}
    networks: dict[str, set] = {}
    projects: dict[str, str] = {}
    for port in ports:
        instances.setdefault(port.instance_id, set()).add(port.network_id)
        networks.setdefault(port.network_id, set()).add(port.instance_id)
        projects[port.instance_id] = port.project_id
    return {
        "instances": sorted(
            (
                {
                    "id": instance,
                    "name": found["instances"].get(instance) or instance,
                    "network_ids": sorted(used),
                    "project_id": projects[instance],
                }
                for instance, used in instances.items()
            ),
            key=lambda row: (row["name"].casefold(), row["id"]),
        ),
        "networks": sorted(
            (
                {
                    "id": network,
                    "name": found["networks"].get(network, {}).get("name") or network,
                    "shared": found["networks"].get(network, {}).get("shared", False),
                    "instances": len(attached),
                }
                for network, attached in networks.items()
            ),
            key=lambda row: (row["name"].casefold(), row["id"]),
        ),
    }


def _within(ports: list[Port], scope: str, target_id: str | None) -> list[Port]:
    field = {"project": "project_id", "network": "network_id", "instance": "instance_id"}.get(scope)
    return ports if field is None else [port for port in ports if getattr(port, field) == target_id]


def _view_key(view_id: str) -> str:
    return f"{network_traffic._root()}:view:{view_id}"


async def open_admin_view(conn, principal: dict, body: AdminViewRequest) -> dict:
    """Record first, then allow. If one project's record cannot be written, nothing is opened."""
    ports = _within(_ports(await inventory(conn, None)), body.scope, body.target_id)
    projects = sorted({port.project_id for port in ports if port.project_id})
    if not projects:
        raise HTTPException(404, "network_traffic_target_not_found")
    try:
        for project_id in projects:
            await activity.record(
                project_id=project_id,
                user_id=principal["user_id"],
                username=principal.get("username", ""),
                resource_type=RESOURCE,
                action=ADMIN_VIEW,
                status="success",
                resource_id=body.target_id or "all",
                extra={"scope": body.scope, "reason": body.reason, "minutes": VIEW_SECONDS // 60},
                required=True,
            )
    except activity.ActivityNotRecorded:
        raise network_traffic.unavailable("network_traffic_audit_unavailable") from None
    view_id = secrets.token_urlsafe(24)
    view = {
        "user_id": principal["user_id"],
        "scope": body.scope,
        "target_id": body.target_id,
        "projects": projects,
        "expires_at": int(time.time()) + VIEW_SECONDS,
    }
    await network_traffic._call("set", _view_key(view_id), json.dumps(view), ex=VIEW_SECONDS)
    return {
        "view_id": view_id,
        **{key: view[key] for key in ("scope", "target_id", "expires_at")},
        "projects": len(projects),
    }


async def admin_view(conn, principal: dict, view_id: str) -> tuple[list[Port], dict]:
    raw = await network_traffic._call("get", _view_key(view_id))
    view = json.loads(raw) if raw else None
    if view is None or view["user_id"] != principal["user_id"] or view["expires_at"] <= time.time():
        raise HTTPException(403, "network_traffic_view_expired")
    found = await inventory(conn, None)
    recorded = set(view["projects"])  # A project that joined later has no record yet, so it stays out.
    ports = [port for port in _within(_ports(found), view["scope"], view["target_id"]) if port.project_id in recorded]
    return ports, found


async def access_log(project_id: str) -> list[dict]:
    rows = await activity.list_for_project(project_id, limit=50, resource_type=RESOURCE, action=ADMIN_VIEW)
    return [
        {
            "at": row["created_at"],
            "username": row["username"],
            "scope": (row.get("extra") or {}).get("scope"),
            "reason": (row.get("extra") or {}).get("reason"),
        }
        for row in rows
    ]


async def project_names(conn, project_ids: set[str]) -> dict[str, str]:
    """Names for the administrator's target list; an ID stays readable without them."""
    try:
        rows = await asyncio.to_thread(lambda: list(conn.identity.projects()))
    except Exception:
        return {}
    return {row.id: row.name for row in rows if row.id in project_ids}
