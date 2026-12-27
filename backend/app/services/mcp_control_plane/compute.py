"""Project-owned, redacted Nova adapters for the consumer MCP registry."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from functools import partial
from typing import Any
from urllib.parse import quote

from fastapi import HTTPException

from app.models.compute import FlavorInfo
from app.models.instance_usage import UsageScheduleRequest, UsageScheduleUpdate
from app.services import flavor_eligibility, high_performance, instance_usage_governance, nova
from app.services.gpu_inventory import is_gpu_flavor
from app.services.instance_cleanup import delete_instance
from app.services.instance_names import ensure_unique_instance_name, normalize_requested_instance_name
from app.services.instance_usage import (
    prepare_user_creation,
    require_creation_schedule_current,
    require_resume_schedule,
)
from app.services.mcp_control_plane.catalog import McpCatalogError, _flavor_visible
from app.services.mcp_control_plane.sdk import _drain, check_mutation_dispatch, run_sdk
from app.services.waygate_managed import WaygateManagedResourceError, require_server_not_waygate_managed

_logger = logging.getLogger(__name__)


class McpComputeError(ValueError):
    """Nova data is unavailable or does not prove current-project ownership."""


class McpReservationRequired(McpComputeError):
    """The size has to be booked. The message says what to do instead and is shown as it is."""


def _field(resource: Any, name: str) -> Any:
    if isinstance(resource, Mapping):
        return resource.get(name)
    return getattr(resource, name, None)


def _required_string(resource: Any, name: str) -> str:
    value = _field(resource, name)
    if not isinstance(value, str) or not value:
        raise McpComputeError(f"Nova server {name} is missing")
    return value


def _optional_timestamp(resource: Any, *names: str) -> str | None:
    for name in names:
        value = _field(resource, name)
        if value is None:
            continue
        if isinstance(value, str):
            return value
        if hasattr(value, "isoformat"):
            return value.isoformat()
        raise McpComputeError(f"Nova server {name} is malformed")
    return None


def _safe_server(resource: Any, *, project_id: str) -> dict[str, str | None]:
    owner_project_id = _field(resource, "project_id") or _field(resource, "tenant_id")
    if owner_project_id != project_id:
        raise McpComputeError("Nova server ownership cannot be proven")
    return {
        "id": _required_string(resource, "id"),
        "name": _required_string(resource, "name"),
        "status": _required_string(resource, "status"),
        "created_at": _optional_timestamp(resource, "created_at", "created"),
        "updated_at": _optional_timestamp(resource, "updated_at", "updated"),
    }


def _list_servers(conn: Any, *, project_id: str, limit: int) -> list[dict[str, str | None]]:
    servers = conn.compute.servers(details=True, project_id=project_id)
    safe_servers: list[dict[str, str | None]] = []
    for server in servers:
        safe_servers.append(_safe_server(server, project_id=project_id))
        if len(safe_servers) == limit:
            break
    return safe_servers


def _server_overview(conn: Any, *, project_id: str) -> dict[str, int]:
    counts = {"total": 0, "active": 0, "shutoff": 0, "error": 0}
    for server in conn.compute.servers(details=True, project_id=project_id):
        safe_server = _safe_server(server, project_id=project_id)
        counts["total"] += 1
        if safe_server["status"] == "ACTIVE":
            counts["active"] += 1
        elif safe_server["status"] == "SHUTOFF":
            counts["shutoff"] += 1
        elif safe_server["status"] == "ERROR":
            counts["error"] += 1
    return counts


def _get_server(conn: Any, *, project_id: str, server_id: str) -> dict[str, str | None]:
    server = conn.compute.get_server(server_id)
    if server is None:
        raise McpComputeError("Nova server was not found")
    return _safe_server(server, project_id=project_id)


_SERVER_ACTIONS: dict[str, tuple[frozenset[str], str, dict[str, Any]]] = {
    "start": (frozenset({"SHUTOFF"}), "start_server", {}),
    "stop": (frozenset({"ACTIVE"}), "stop_server", {}),
    "reboot": (frozenset({"ACTIVE"}), "reboot_server", {"reboot_type": "SOFT"}),
    "shelve": (frozenset({"ACTIVE"}), "shelve_server", {}),
    "unshelve": (frozenset({"SHELVED", "SHELVED_OFFLOADED"}), "unshelve_server", {}),
}


def _prepare_server_action(conn: Any, *, project_id: str, server_id: str, action: str) -> dict[str, str | None]:
    server = conn.compute.get_server(server_id)
    if server is None:
        raise McpComputeError("Nova server was not found")
    safe_server = _safe_server(server, project_id=project_id)
    if action == "shelve":
        # Power actions stay available to operators; shelving offloads the VPN gateway.
        require_server_not_waygate_managed(server)
    if action in {"start", "unshelve"}:
        try:
            require_resume_schedule(server)
        except HTTPException as exc:
            raise McpComputeError(str(exc.detail)) from exc
    action_spec = _SERVER_ACTIONS.get(action)
    if action_spec is None:
        raise McpComputeError("Nova server action is invalid")
    allowed_statuses, _, _ = action_spec
    if safe_server["status"] not in allowed_statuses:
        raise McpComputeError("Nova server is not in a state that permits this action")
    return {**safe_server, "requested_action": action}


def _action_server(conn: Any, *, project_id: str, server_id: str, action: str) -> dict[str, str | None]:
    safe_server = _prepare_server_action(conn, project_id=project_id, server_id=server_id, action=action)
    _, method_name, arguments = _SERVER_ACTIONS[action]
    action_method = getattr(conn.compute, method_name, None)
    if not callable(action_method):
        raise McpComputeError("Nova server action is unavailable")
    check_mutation_dispatch()
    action_method(server_id, **arguments)
    return safe_server


def _checked_server_delete(server: Any, *, project_id: str) -> dict[str, str | None]:
    if server is None:
        raise McpComputeError("Nova server was not found")
    safe_server = _safe_server(server, project_id=project_id)
    require_server_not_waygate_managed(server)
    if safe_server["status"] == "DELETED":
        raise McpComputeError("Nova server is already deleted")
    return {**safe_server, "requested_action": "delete"}


def _prepare_server_delete(conn: Any, *, project_id: str, server_id: str) -> dict[str, str | None]:
    _, safe_server = _read_server_for_delete(conn, project_id=project_id, server_id=server_id)
    return safe_server


def _read_server_for_delete(conn: Any, *, project_id: str, server_id: str) -> tuple[Any, dict[str, str | None]]:
    server = conn.compute.get_server(server_id)
    safe_server = _checked_server_delete(server, project_id=project_id)
    if safe_server["id"] != server_id:
        raise McpComputeError("Nova server identity cannot be proven")
    return server, safe_server


def _delete_server(conn: Any, server_id: str, *, project_id: str) -> None:
    _read_server_for_delete(conn, project_id=project_id, server_id=server_id)
    check_mutation_dispatch()
    conn.compute.delete_server(server_id, ignore_missing=False, force=False)


async def _run_delete_sdk(operation, *args, **kwargs):
    def dispatch():
        check_mutation_dispatch()
        return operation(*args, **kwargs)

    return await run_sdk(dispatch)


def _safe_server_interface(conn: Any, resource: Any, *, project_id: str) -> dict[str, str | None]:
    port_id = _required_string(resource, "port_id")
    port = conn.network.get_port(port_id)
    if port is None:
        raise McpComputeError("Neutron port was not found")
    owner_project_id = _field(port, "project_id") or _field(port, "tenant_id")
    if owner_project_id != project_id:
        raise McpComputeError("Neutron port ownership cannot be proven")
    mac_address = _field(resource, "mac_addr")
    if mac_address is not None and (not isinstance(mac_address, str) or not mac_address or len(mac_address) > 255):
        raise McpComputeError("Nova server interface MAC address is malformed")
    return {"port_id": port_id, "mac_address": mac_address}


def _list_server_interfaces(conn: Any, *, project_id: str, server_id: str, limit: int) -> list[dict[str, str | None]]:
    server = conn.compute.get_server(server_id)
    if server is None:
        raise McpComputeError("Nova server was not found")
    _safe_server(server, project_id=project_id)
    interfaces = conn.compute.server_interfaces(server_id)
    safe_interfaces: list[dict[str, str | None]] = []
    for interface in interfaces:
        safe_interfaces.append(_safe_server_interface(conn, interface, project_id=project_id))
        if len(safe_interfaces) == limit:
            break
    return safe_interfaces


def _list_server_volume_attachment_ids(conn: Any, *, project_id: str, server_id: str, limit: int) -> list[str]:
    server = conn.compute.get_server(server_id)
    if server is None:
        raise McpComputeError("Nova server was not found")
    _safe_server(server, project_id=project_id)
    volume_ids: list[str] = []
    for attachment in conn.compute.volume_attachments(server_id):
        volume_id = _required_string(attachment, "volume_id")
        if volume_id not in volume_ids:
            volume_ids.append(volume_id)
        if len(volume_ids) == limit:
            break
    return volume_ids


async def list_project_servers(conn: Any, *, project_id: str, limit: int) -> list[dict[str, str | None]]:
    """List only servers whose provider response independently proves ownership."""
    try:
        return await run_sdk(_list_servers, conn, project_id=project_id, limit=limit)
    except McpComputeError:
        raise
    except Exception as exc:
        raise McpComputeError("Nova server list is unavailable") from exc


async def list_project_server_interfaces(
    conn: Any, *, project_id: str, server_id: str, limit: int
) -> list[dict[str, str | None]]:
    """List interfaces only when both the server and each attached port are project owned."""
    try:
        return await run_sdk(
            _list_server_interfaces,
            conn,
            project_id=project_id,
            server_id=server_id,
            limit=limit,
        )
    except McpComputeError:
        raise
    except Exception as exc:
        raise McpComputeError("Nova server interfaces are unavailable") from exc


async def list_project_server_volume_attachment_ids(
    conn: Any, *, project_id: str, server_id: str, limit: int
) -> list[str]:
    """List attached volume IDs only after proving the parent server is project owned."""
    try:
        return await run_sdk(
            _list_server_volume_attachment_ids,
            conn,
            project_id=project_id,
            server_id=server_id,
            limit=limit,
        )
    except McpComputeError:
        raise
    except Exception as exc:
        raise McpComputeError("Nova server volume attachments are unavailable") from exc


async def get_project_server(conn: Any, *, project_id: str, server_id: str) -> dict[str, str | None]:
    """Read one Nova server only after its provider record proves exact ownership."""
    try:
        return await run_sdk(_get_server, conn, project_id=project_id, server_id=server_id)
    except McpComputeError:
        raise
    except Exception as exc:
        raise McpComputeError("Nova server is unavailable") from exc


async def project_server_overview(conn: Any, *, project_id: str) -> dict[str, int]:
    """Return fixed exact-project instance counts without server details."""
    try:
        return await run_sdk(_server_overview, conn, project_id=project_id)
    except McpComputeError:
        raise
    except Exception as exc:
        raise McpComputeError("Nova server overview is unavailable") from exc


async def preview_project_server_action(
    conn: Any, *, project_id: str, server_id: str, action: str
) -> dict[str, str | None]:
    """Validate a bounded action against current exact-project server state."""
    try:
        return await run_sdk(
            _prepare_server_action,
            conn,
            project_id=project_id,
            server_id=server_id,
            action=action,
        )
    except (McpComputeError, WaygateManagedResourceError):
        raise
    except Exception as exc:
        raise McpComputeError("Nova server action is unavailable") from exc


async def request_project_server_action(
    conn: Any, *, project_id: str, server_id: str, action: str
) -> dict[str, str | None]:
    """Request a bounded action only after final exact-project ownership/state validation."""
    try:
        return await run_sdk(_action_server, conn, project_id=project_id, server_id=server_id, action=action)
    except (McpComputeError, WaygateManagedResourceError):
        raise
    except Exception as exc:
        raise McpComputeError("Nova server action is unavailable") from exc


async def preview_project_server_delete(conn: Any, *, project_id: str, server_id: str) -> dict[str, str | None]:
    """Validate one exact-project server deletion without dispatching it."""
    try:
        return await run_sdk(_prepare_server_delete, conn, project_id=project_id, server_id=server_id)
    except (McpComputeError, WaygateManagedResourceError):
        raise
    except Exception as exc:
        raise McpComputeError("Nova server deletion is unavailable") from exc


async def request_project_server_delete(conn: Any, *, project_id: str, server_id: str) -> dict[str, str | None]:
    """Delete one exact-project Nova server without force or missing-resource suppression."""
    try:
        server, safe_server = await run_sdk(_read_server_for_delete, conn, project_id=project_id, server_id=server_id)
        from app.services.palimpsest_catalog_cleanup import McpCleanupAuthority

        authority = McpCleanupAuthority(conn, getattr(conn, "_afterglow_user_id", ""), project_id)
        await delete_instance(
            conn,
            server_id,
            server,
            authority,
            project_id=project_id,
            delete_native=partial(_delete_server, project_id=project_id),
            run_sdk=_run_delete_sdk,
        )
        return safe_server
    except (McpComputeError, WaygateManagedResourceError):
        raise
    except HTTPException as exc:
        raise McpComputeError(str(exc.detail)) from exc
    except Exception as exc:
        raise McpComputeError("Nova server deletion is unavailable") from exc


def _create_text(value: Any, *, name: str, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise McpComputeError(f"Nova create {name} is missing or malformed")
    return value


def _create_zone(value: Any) -> str | None:
    if value is None:
        return None
    zone = _create_text(value, name="availability zone", maximum=255)
    if ":" in zone:
        raise McpComputeError("Nova create cannot select a host or node")
    return zone


def _creation_schedule(
    request: UsageScheduleRequest | Mapping[str, Any] | None,
) -> UsageScheduleRequest | None:
    if request is None:
        return None
    schedule = UsageScheduleRequest.model_validate(
        request.model_dump() if isinstance(request, UsageScheduleRequest) else request
    )
    if schedule.expires_at is None:
        raise McpComputeError(
            "usage_schedule.expires_at is required; use an explicit timezone-aware date "
            "one calendar month from now by default"
        )
    return schedule


def _creation_group_ids(value: Any) -> list[str]:
    from app.services.mcp_control_plane.instance_management import _group_ids

    try:
        groups = _group_ids(value)
    except ValueError as exc:
        raise McpComputeError("Nova create security-group IDs are malformed") from exc
    if not groups:
        raise McpComputeError("Nova create requires at least one security group")
    return groups


def _prepare_server_create(
    conn: Any,
    *,
    project_id: str,
    user_id: str,
    name: str,
    image_id: str,
    flavor_id: str,
    network_id: str,
    boot_volume_size_gb: int,
    key_name: str,
    security_group_ids: list[str],
    delete_boot_volume_on_termination: bool,
    availability_zone: str | None,
    hpc_policy: high_performance.Policy,
    usage_schedule: UsageScheduleRequest | None = None,
) -> tuple[dict[str, Any], FlavorInfo, dict[str, str], UsageScheduleUpdate | None]:
    from app.services.mcp_control_plane.instance_management import _get_security_group
    from app.services.mcp_control_plane.network_management import _alias, _network

    _create_text(name, name="name", maximum=63)
    if normalize_requested_instance_name(name) != name:
        raise McpComputeError("Nova create name must use the normalized instance name")
    if type(boot_volume_size_gb) is not int or not 1 <= boot_volume_size_gb <= 16384:
        raise McpComputeError("Nova boot volume size must be 1–16384 GiB")
    if type(delete_boot_volume_on_termination) is not bool:
        raise McpComputeError("Nova boot volume lifetime is malformed")
    availability_zone = _create_zone(availability_zone)
    for identifier, label in ((image_id, "image ID"), (flavor_id, "flavor ID"), (network_id, "network ID")):
        _create_text(identifier, name=label, maximum=255)
    groups = _creation_group_ids(security_group_ids)
    _create_text(key_name, name="keypair name", maximum=255)
    if any(char in key_name for char in "/\\?#%") or any(ord(char) < 32 or ord(char) == 127 for char in key_name):
        raise McpComputeError("Nova create keypair name contains reserved characters")

    image = conn.image.get_image(image_id)
    if image is None or _field(image, "id") != image_id or _field(image, "status") != "active":
        raise McpComputeError("Glance boot image is unavailable")
    if _field(image, "owner") != project_id and _field(image, "visibility") not in {"public", "community"}:
        if _field(image, "visibility") != "shared":
            raise McpComputeError("Glance boot image visibility cannot be proven")
        member = conn.image.get_member(project_id, image_id)
        if member is None or _field(member, "member_id") != project_id or _field(member, "status") != "accepted":
            raise McpComputeError("Glance boot image membership cannot be proven")

    native_flavor = conn.compute.get_flavor(flavor_id, get_extra_specs=True)
    if native_flavor is None or _field(native_flavor, "id") != flavor_id:
        raise McpComputeError("Nova create flavor is unavailable")
    try:
        visible = _flavor_visible(conn, native_flavor, project_id=project_id, flavor_id=flavor_id)
    except McpCatalogError as exc:
        raise McpComputeError("Nova create flavor visibility cannot be proven") from exc
    if not visible:
        raise McpComputeError("Nova create flavor is unavailable")
    specs = _field(native_flavor, "extra_specs")
    if not isinstance(specs, Mapping):
        raise McpComputeError("Nova flavor requirements cannot be proven")
    flavor = FlavorInfo(
        id=flavor_id,
        name=_create_text(_field(native_flavor, "name"), name="flavor name", maximum=255),
        vcpus=_field(native_flavor, "vcpus"),
        ram=_field(native_flavor, "ram"),
        disk=_field(native_flavor, "disk"),
        extra_specs=dict(specs),
    )
    for field_name in ("vcpus", "ram", "disk"):
        value = _field(native_flavor, field_name)
        if type(value) is not int or value < (0 if field_name == "disk" else 1):
            raise McpComputeError("Nova flavor capacity is malformed")
    # MCP tools have no exception for administrators: its reason belongs to a person at the dashboard.
    if high_performance.reservation_required(flavor, hpc_policy):
        raise McpReservationRequired(high_performance.guidance_en(flavor, hpc_policy))
    metadata, usage_intent = prepare_user_creation(flavor, usage_schedule)
    for field_name, available in (("min_disk", boot_volume_size_gb), ("min_ram", flavor.ram)):
        required = _field(image, field_name)
        if type(required) is not int or required < 0 or required > available:
            raise McpComputeError("Glance boot image requirements are not satisfied")

    native_network, network = _network(conn, project_id, network_id, attachment=True)
    if _alias(native_network, "is_port_security_enabled", "port_security_enabled") is not True:
        raise McpComputeError("Neutron network port security must be explicitly enabled")
    for group_id in groups:
        _get_security_group(conn, project_id=project_id, security_group_id=group_id)
    # Keypair.name inherits the requested name and Keypair.type defaults to ssh
    # in the SDK; only original provider JSON can prove these selections.
    check_mutation_dispatch()
    key_response = conn.compute.get(
        f"/os-keypairs/{quote(key_name, safe='')}",
        microversion="2.10",
        redirect=False,
        allow_reauth=False,
        raise_exc=False,
        connect_retries=0,
        status_code_retries=0,
    )
    if type(key_response.status_code) is not int or key_response.status_code != 200:
        raise McpComputeError("Nova SSH keypair is unavailable")
    key_payload = key_response.json()
    keypair = key_payload.get("keypair") if isinstance(key_payload, Mapping) else None
    if (
        not isinstance(keypair, Mapping)
        or keypair.get("name") != key_name
        or keypair.get("user_id") != user_id
        or keypair.get("type") != "ssh"
    ):
        raise McpComputeError("Nova SSH keypair identity, ownership or type cannot be proven")
    ensure_unique_instance_name(conn, name)
    return (
        {
            "name": name,
            "image_id": image_id,
            "flavor_id": flavor_id,
            "network_id": network_id,
            "boot_volume_size_gb": boot_volume_size_gb,
            "delete_boot_volume_on_termination": delete_boot_volume_on_termination,
            "key_name": key_name,
            "security_group_ids": groups,
            "availability_zone": availability_zone,
            "network_visibility": network["visibility"],
            "usage_schedule": usage_schedule.model_dump(mode="json") if usage_schedule is not None else None,
        },
        flavor,
        metadata,
        usage_intent,
    )


async def _owned_policy_result(task: asyncio.Task[Any]) -> Any:
    """Policy helpers use threads too; retain the connection until they settle."""
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await _drain(task)
        raise


async def _server_create_zone(conn: Any, requested_zone: str | None) -> str:
    if requested_zone is not None:
        return _create_zone(requested_zone)
    from app.services.resource_policy_store import resolve_policies

    policies = await _owned_policy_result(
        asyncio.create_task(resolve_policies(conn=conn, keys=("nova.default_compute_availability_zone",)))
    )
    zone = _create_zone(policies["nova.default_compute_availability_zone"])
    if zone is None:
        raise McpComputeError("Nova default availability zone is unavailable")
    return zone


async def preview_project_server_create(
    conn: Any,
    *,
    project_id: str,
    user_id: str,
    name: str,
    image_id: str,
    flavor_id: str,
    network_id: str,
    boot_volume_size_gb: int,
    key_name: str,
    security_group_ids: list[str],
    delete_boot_volume_on_termination: bool = False,
    availability_zone: str | None = None,
    usage_schedule: UsageScheduleRequest | Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Read native dependencies and existing quota/capacity policy without reservations."""
    try:
        groups = _creation_group_ids(security_group_ids)
        schedule = _creation_schedule(usage_schedule)
        zone = await _server_create_zone(conn, availability_zone)
        plan, flavor, _, _ = await run_sdk(
            _prepare_server_create,
            conn,
            project_id=project_id,
            user_id=user_id,
            name=name,
            image_id=image_id,
            flavor_id=flavor_id,
            network_id=network_id,
            boot_volume_size_gb=boot_volume_size_gb,
            key_name=key_name,
            security_group_ids=groups,
            availability_zone=zone,
            delete_boot_volume_on_termination=delete_boot_volume_on_termination,
            hpc_policy=await high_performance.load_policy(),
            usage_schedule=schedule,
        )
        await _owned_policy_result(
            asyncio.create_task(
                flavor_eligibility.require_flavor_eligible(
                    conn,
                    project_id,
                    flavor,
                    check_capacity=True,
                    availability_zone=zone,
                )
            )
        )
        return plan
    except McpComputeError:
        raise
    except Exception as exc:
        raise McpComputeError("Nova server creation preview is unavailable") from exc


def _add_gpu_monitoring(conn: Any, body: dict[str, Any], *, project_id: str, image_id: str) -> None:
    """Give an MCP-created GPU server the dashboard path's guest installer and exporter security groups.

    Windows images get no Linux cloud-init. A security-group failure is logged and left to the background
    GPU monitoring reconciliation, exactly like the dashboard path.
    """
    from app.config import get_settings
    from app.services import cloudinit, neutron

    settings = get_settings()
    image = conn.image.get_image(image_id)
    properties = _field(image, "properties")
    os_type = (properties.get("os_type") if isinstance(properties, Mapping) else None) or _field(image, "os_type")
    if not (isinstance(os_type, str) and os_type.strip().lower() == "windows"):
        body["user_data"] = cloudinit.generate_userdata(
            libraries=[],
            strategy="none",
            file_storages=[],
            upper_device="",
            ceph_monitors=settings.ceph_monitors,
            gpu_available=True,
        )
    if not (settings.monitoring_auto_sg_enabled and settings.monitoring_scrape_cidr):
        return
    try:
        group_ids = neutron.ensure_gpu_monitoring_sg_ids(conn, project_id, settings)
    except Exception:
        _logger.warning("GPU exporter security groups unavailable for MCP create", exc_info=True)
        return
    requested = {group["name"] for group in body["security_groups"]}
    body["security_groups"] += [{"name": group_id} for group_id in group_ids if group_id not in requested]


def _create_server(
    conn: Any, *, project_id: str, expected_flavor: FlavorInfo, admission=None, **arguments: Any
) -> tuple[dict[str, Any], UsageScheduleUpdate | None]:
    plan, flavor, metadata, usage_intent = _prepare_server_create(conn, project_id=project_id, **arguments)
    if flavor != expected_flavor:
        raise McpComputeError("Nova flavor changed after creation admission")
    body = {
        "name": plan["name"],
        "flavor_id": plan["flavor_id"],
        "networks": [{"uuid": plan["network_id"]}],
        # Nova resolves UUIDs before names; do not substitute mutable group names.
        # Keep Nova responsible for port allocation and its failure cleanup.
        "security_groups": [{"name": group_id} for group_id in plan["security_group_ids"]],
        "key_name": plan["key_name"],
        "availability_zone": plan["availability_zone"],
        "metadata": metadata,
        "block_device_mapping": [
            {
                "uuid": plan["image_id"],
                "source_type": "image",
                "destination_type": "volume",
                "boot_index": 0,
                "volume_size": plan["boot_volume_size_gb"],
                "delete_on_termination": plan["delete_boot_volume_on_termination"],
            }
        ],
    }
    require_creation_schedule_current(metadata)
    if is_gpu_flavor(flavor):
        check_mutation_dispatch()
        _add_gpu_monitoring(conn, body, project_id=project_id, image_id=plan["image_id"])
    check_mutation_dispatch()
    body["metadata"].update(flavor_eligibility.mark_admission_dispatched(admission))
    created = nova.submit_server(conn.compute, **body)
    server_id = _required_string(created, "id")
    for owner_field in ("project_id", "tenant_id"):
        owner = _field(created, owner_field)
        if owner is not None and owner != project_id:
            raise McpComputeError("Nova created server ownership cannot be proven")
    # Nova's normal create reply contains only ID/links/adminPass, never infer an owner.
    server = conn.compute.get_server(server_id)
    if server is None:
        raise McpComputeError("Nova created server was not found")
    for owner_field in ("project_id", "tenant_id"):
        owner = _field(server, owner_field)
        if owner is not None and owner != project_id:
            raise McpComputeError("Nova created server ownership cannot be proven")
    safe_server = _safe_server(server, project_id=project_id)
    if safe_server["id"] != server_id:
        raise McpComputeError("Nova created server identity cannot be proven")
    return {**safe_server, "requested_action": "create"}, usage_intent


async def request_project_server_create(
    conn: Any,
    *,
    project_id: str,
    user_id: str,
    name: str,
    image_id: str,
    flavor_id: str,
    network_id: str,
    boot_volume_size_gb: int,
    key_name: str,
    security_group_ids: list[str],
    delete_boot_volume_on_termination: bool = False,
    availability_zone: str | None = None,
    usage_schedule: UsageScheduleRequest | Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Admit one VM and send one asynchronous Nova image-to-volume boot request."""
    admission_task = None
    try:
        groups = _creation_group_ids(security_group_ids)
        schedule = _creation_schedule(usage_schedule)
        zone = await _server_create_zone(conn, availability_zone)
        arguments = dict(
            user_id=user_id,
            name=name,
            image_id=image_id,
            flavor_id=flavor_id,
            network_id=network_id,
            boot_volume_size_gb=boot_volume_size_gb,
            key_name=key_name,
            security_group_ids=groups,
            availability_zone=zone,
            usage_schedule=schedule,
        )
        arguments["hpc_policy"] = await high_performance.load_policy()
        arguments["delete_boot_volume_on_termination"] = delete_boot_volume_on_termination
        _, flavor, _, _ = await run_sdk(_prepare_server_create, conn, project_id=project_id, **arguments)
        admission_task = asyncio.create_task(
            flavor_eligibility.admit_flavor(
                conn,
                project_id,
                flavor,
                availability_zone=zone,
            )
        )
        admission = await _owned_policy_result(admission_task)
        server, usage_intent = await run_sdk(
            _create_server, conn, project_id=project_id, expected_flavor=flavor, admission=admission, **arguments
        )
        usage_request = await instance_usage_governance.submit_creation_request(
            conn, server["id"], server["name"], usage_intent, {"project_id": project_id, "user_id": user_id}
        )
        if usage_request:
            server = {**server, "usage_request": usage_request}
        return server
    except McpComputeError:
        raise
    except Exception as exc:
        raise McpComputeError("Nova server creation is unavailable") from exc
    finally:
        if (
            admission_task is not None
            and admission_task.done()
            and not admission_task.cancelled()
            and admission_task.exception() is None
        ):
            try:
                await _owned_policy_result(
                    asyncio.create_task(flavor_eligibility.release_admission(admission_task.result()))
                )
            except Exception as exc:
                raise McpComputeError("Nova creation admission cleanup is unavailable") from exc
