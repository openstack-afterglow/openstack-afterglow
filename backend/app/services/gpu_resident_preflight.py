"""Conditions that would leave a new resident instance unusable and that the server can tell beforehand.

The worker has to log in over SSH before an instance becomes ready. When no security group lets it in, the instance
stays in "starting" for ever, so managers see this before they create anything.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from openstack.exceptions import ResourceNotFound
from sqlalchemy import func, select

from app.config import get_settings
from app.models.db import GpuResidentInstance
from app.services import gpu_management, gpu_resident, neutron, nova
from app.services import gpu_reservations as base
from app.services.work_dispatcher import run_native

SSH_PORT = gpu_management.SSH_PORT
_OPEN = frozenset({None, "", "0.0.0.0/0"})
_RANK = {"closed": 0, "limited": 1, "open": 2}


def ssh_access(rules: list[dict]) -> str:
    """How far one group lets IPv4 SSH in: ``open``, ``limited`` to some sources, or ``closed``.

    Afterglow does not know the source address its worker is seen with, so a limited rule is neither proof nor refusal.
    """
    found = "closed"
    for rule in rules:
        if rule.get("ethertype") not in {None, "IPv4"} or not gpu_management._from_addresses(rule):
            continue
        if not gpu_management._admits(rule, SSH_PORT):
            continue
        if rule.get("remote_ip_prefix") in _OPEN:
            return "open"
        found = "limited"
    return found


def _best(states: list[str]) -> str:
    return max(states, key=_RANK.__getitem__, default="closed")


def _read_sync(conn, project_id: str, instance_id: str | None) -> tuple[list[dict], list[dict] | None]:
    groups = neutron.list_security_groups(conn, project_id=project_id)
    if instance_id is None:
        return groups, None
    server = nova.get_server(conn, instance_id)
    if base._native_field(server, "project_id") != project_id:
        raise ResourceNotFound("instance is in another project")
    return groups, neutron.list_instance_ports(conn, instance_id)


async def check(conn, principal: dict, instance_id: str | None = None) -> dict[str, Any]:
    project_id, domain_id, _ = gpu_resident._scope(principal)
    async with base._storage() as session:
        count = await session.scalar(
            select(func.count()).select_from(GpuResidentInstance).where(GpuResidentInstance.domain_id == domain_id)
        )
    result: dict[str, Any] = {
        "limit_reached": (count or 0) >= gpu_resident.MAX_RESIDENT_INSTANCES,
        "limit": gpu_resident.MAX_RESIDENT_INSTANCES,
        "security_groups": None,
        "default_always_attached": bool(
            get_settings().monitoring_auto_sg_enabled and get_settings().monitoring_scrape_cidr
        ),
        "instance_ssh": None,
    }
    try:
        groups, ports = await run_native(_read_sync, conn, project_id, instance_id)
    except ResourceNotFound:
        raise HTTPException(422, "gpu_resident_instance_not_found") from None
    except HTTPException:
        raise
    except Exception:
        return result  # Unknown: the page says so instead of claiming that SSH gets through.
    states = {group["id"]: ssh_access(group["rules"]) for group in groups}
    result["security_groups"] = [
        {"id": group["id"], "name": group["name"], "ssh": states[group["id"]]}
        for group in groups
        if not group["waygate_managed"]
    ]
    if ports is not None:
        attached = [key for port in ports for key in port["security_group_ids"]]
        # A group shared from another project is not in the list, and a port without groups may have port security off.
        known = bool(attached) and all(key in states for key in attached)
        best = _best([states[key] for key in attached if key in states])
        result["instance_ssh"] = best if known or best == "open" else "unknown"
    return result


async def private_only(conn, principal: dict, network_id: str | None, security_groups: list[str]) -> dict[str, Any]:
    """Whether the registration of a private-only instance with these choices would be refused, and why.

    ``checked`` is false when the network could not be read: that is neither an acceptance nor a refusal.
    """
    project_id, _, _ = gpu_resident._scope(principal)
    try:
        await gpu_management.check_request(conn, project_id, network_id, security_groups)
    except HTTPException as exc:
        if exc.status_code < 500:
            return {"checked": True, "refusal": exc.detail}
        return {"checked": False, "refusal": None}
    except Exception:
        return {"checked": False, "refusal": None}
    return {"checked": True, "refusal": None}
