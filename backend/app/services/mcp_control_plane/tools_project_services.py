"""Closed, grant-scoped Drover and Waygate catalogue v3 tools."""

import json
import re
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import Field

from app.services.keystone import get_drover_proxy, get_waygate_proxy
from app.services.mcp_control_plane.connection import require_native_service_permission
from app.services.mcp_control_plane.registry_types import (
    McpDomainArguments,
    McpDomainOutput,
    McpMutationPreview,
    RegistryEntry,
)
from app.services.mcp_control_plane.sdk import run_sdk

ID = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")]
Name = Annotated[str, Field(min_length=1, max_length=128)]
Count = Annotated[int, Field(ge=0, le=20)]


class Cluster(McpDomainArguments):
    cluster_id: ID


class ClusterCreate(McpDomainArguments):
    name: Name
    agent_count: int = Field(default=1, ge=0, le=10)
    agent_flavor_id: ID | None = None
    network_id: ID | None = None
    template_id: ID | None = None


class ClusterScale(Cluster):
    agent_count: int = Field(ge=0, le=10)


class Group(Cluster):
    nodegroup_id: ID


class GroupCreate(Cluster):
    name: Name
    role: Literal["agent", "server"] = "agent"
    node_count: Count = 0
    flavor_id: ID | None = None


class GroupUpdate(Group):
    flavor_id: ID | None = None
    stampede_enabled: bool | None = None
    min_size: Count | None = None
    max_size: Count | None = None


class Gateway(McpDomainArguments):
    server_id: ID


class GatewayCreate(McpDomainArguments):
    name: Name
    expected_clients: int | None = Field(default=None, ge=1, le=10000)


class GatewayUpdate(Gateway):
    dns: Name | None = None
    persistent_keepalive: int | None = Field(default=None, ge=0, le=65535)


class Client(Gateway):
    client_id: ID


class ClientCreate(Gateway):
    name: Name


class ClientUpdate(Client):
    name: Name | None = None
    enabled: bool | None = None
    dns: Name | None = None
    inherit_dns: bool | None = None


class Summary(McpDomainOutput):
    id: ID
    name: Name | None = None
    status: str | None = None
    updated_at: str | None = None
    count: int | None = None
    enabled: bool | None = None


class Inventory(McpDomainOutput):
    items: list[Summary]


class Submitted(McpDomainOutput):
    accepted: Literal[True] = True
    resource_id: ID | None = None
    native_operation_id: ID | None = None


def _row(value, key, expected, identity=None):
    if (
        not isinstance(value, dict)
        or value.get(key) != expected
        or (identity is not None and value.get("id") != identity)
    ):
        raise ValueError("Native resource ownership or identity could not be verified")
    return Summary(
        id=value.get("id"),
        name=value.get("name"),
        status=value.get("status"),
        updated_at=value.get("updated_at"),
        count=value.get("node_count", value.get("agent_count")),
        enabled=value.get("enabled"),
    )


def _request(proxy, method, path, body=None):
    response = proxy.request(
        path,
        method,
        json=body,
        raise_exc=True,
        redirect=False,
        allow_reauth=False,
        connect_retries=0,
        status_code_retries=0,
    )
    if not 200 <= response.status_code < 300:
        raise ValueError("Native operation did not succeed")
    return response.json() if response.content else None


def _submit_cluster(proxy, body):
    # Drover persists and enqueues the operation before returning the SSE response.
    # Observe its first durable event; closing the stream does not cancel the job.
    with proxy.request(
        "/v1/clusters/async",
        "POST",
        json=body,
        stream=True,
        raise_exc=True,
        redirect=False,
        allow_reauth=False,
        connect_retries=0,
        status_code_retries=0,
    ) as response:
        if response.status_code != 200 or not response.headers.get("content-type", "").startswith("text/event-stream"):
            raise ValueError("Drover provisioning did not return an operation stream")
        for line in response.iter_lines(chunk_size=1024):
            if not line.startswith(b"data:"):
                continue
            event = json.loads(line[5:])
            operation_id = event.get("operation_id")
            cluster_id = event.get("cluster_id")
            if event.get("error") or event.get("step") == "failed":
                raise ValueError("Drover provisioning failed")
            if all(
                isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value)
                for value in (operation_id, cluster_id)
            ):
                return Submitted(resource_id=cluster_id, native_operation_id=operation_id)
    raise ValueError("Drover provisioning acknowledgement is missing")


def _entry(service, noun, verb, model, leaf, method, *, destructive=False):
    drover = service == "k3s"
    provider = "drover" if drover else "waygate"
    flag = "service_k3s_enabled" if drover else "service_waygate_enabled"
    write = method != "GET"

    async def perform(context, args, *, preview=False):
        parent = getattr(args, "cluster_id" if drover else "server_id", None)
        child = getattr(args, "nodegroup_id" if drover else "client_id", None)
        nested = noun in {"nodegroup", "client"}
        root = "/v1/clusters" if drover else "/v1/servers"
        path = f"{root}/{parent}" if parent else root
        body = args.model_dump(
            exclude={"project_id", "cluster_id", "server_id", "nodegroup_id", "client_id"}, exclude_unset=True
        )
        if verb == "update" and not body:
            raise ValueError("Supply at least one change")

        def execute(conn):
            proxy = (get_drover_proxy if drover else get_waygate_proxy)(conn)
            before = []
            if parent:
                before.append(_row(_request(proxy, "GET", path), "project_id", context.project_id, parent))
            target = path
            key, owner = "project_id", context.project_id
            if nested:
                target += "/nodegroups" if drover else "/clients"
                key, owner = ("cluster_id", parent) if drover else ("server_id", parent)
                if child:
                    target += f"/{child}"
                    if drover:
                        before.append(_row(_request(proxy, "GET", target), key, owner, child))
                    else:
                        matches = [
                            item
                            for item in _request(proxy, "GET", target.rsplit("/", 1)[0])
                            if isinstance(item, dict) and item.get("id") == child
                        ]
                        if len(matches) != 1 or matches[0].get("project_id") != context.project_id:
                            raise ValueError("VPN client identity could not be verified")
                        before.append(_row(matches[0], key, owner, child))
            if preview:
                snapshot = [row.model_dump(mode="json") for row in before]
                return McpMutationPreview(
                    resource_identity=child or parent or body["name"],
                    current_state=json.dumps(snapshot[-1], sort_keys=True) if snapshot else None,
                    intended_transition=f"{verb} {noun}: {json.dumps(body, sort_keys=True)}",
                    dependent_resources=[parent] if nested else [],
                    destructive=destructive,
                    estimated_effect="Native service may apply the operation asynchronously.",
                    fingerprint=sha256(json.dumps([target, snapshot, body], sort_keys=True).encode()).hexdigest(),
                )
            if verb == "get":
                return before[-1]
            if verb == "list":
                rows = _request(proxy, "GET", target)
                if not isinstance(rows, list):
                    raise ValueError("Native inventory is invalid")
                if not drover and any(
                    not isinstance(item, dict) or item.get("project_id") != context.project_id for item in rows[:50]
                ):
                    raise ValueError("VPN client project could not be verified")
                return Inventory(items=[_row(row, key, owner) for row in rows[:50]])
            if verb == "scale":
                target += "/scale"
            if drover and noun == "cluster" and verb == "create":
                return _submit_cluster(proxy, body)
            result = _request(proxy, method, target, body if method != "DELETE" else None)
            # Provisioning responses may be operation acknowledgements rather than resources.
            # For writes on existing resources use the independently verified input identity.
            resource_id = child or (parent if not nested else None)
            if verb == "create" and isinstance(result, dict) and isinstance(result.get("id"), str):
                if not drover and nested and result.get("project_id") != context.project_id:
                    raise ValueError("VPN client project could not be verified")
                resource_id = _row(result, key, owner).id
            return Submitted(resource_id=resource_id)

        async with context.openstack_connection() as conn:
            await require_native_service_permission(conn, context.project_id, provider, f"{provider}-{leaf}")
            return await run_sdk(execute, conn)

    async def handle(context, args):
        try:
            return await perform(context, args)
        except Exception:
            raise ValueError(f"{provider} {noun} {verb} is unavailable") from None

    async def preview(context, args):
        try:
            return await perform(context, args, preview=True)
        except Exception:
            raise ValueError(f"{provider} {noun} {verb} cannot be previewed") from None

    return RegistryEntry(
        name=f"afterglow_{service}_{noun}_{verb}",
        description=f"{verb.title()} project {provider} {noun} (no credentials).",
        arguments=model,
        output=Submitted if write else (Inventory if verb == "list" else Summary),
        minimum_scope="mcp:write" if write else "mcp:read",
        effect="external_mutation" if write else "read",
        service_flag=flag,
        timeout_seconds=60 if write else 25,
        result_max_bytes=32_768,
        handler=handle,
        preview_builder=preview if write else None,
        destructive=destructive,
        public_confirmation=write,
        service_permission=f"{provider}-{leaf}",
        minimum_catalogue_version=3,
    )


ENTRIES = (
    _entry("k3s", "cluster", "create", ClusterCreate, "clusters_editor", "POST"),
    _entry("k3s", "cluster", "scale", ClusterScale, "clusters_editor", "PATCH", destructive=True),
    _entry("k3s", "cluster", "delete", Cluster, "clusters_admin", "DELETE", destructive=True),
    _entry("k3s", "nodegroup", "list", Cluster, "inventory_reader", "GET"),
    _entry("k3s", "nodegroup", "get", Group, "inventory_reader", "GET"),
    _entry("k3s", "nodegroup", "create", GroupCreate, "clusters_editor", "POST"),
    _entry("k3s", "nodegroup", "update", GroupUpdate, "clusters_editor", "PATCH", destructive=True),
    _entry("k3s", "nodegroup", "delete", Group, "clusters_admin", "DELETE", destructive=True),
    _entry("waygate", "server", "create", GatewayCreate, "gateways_editor", "POST"),
    _entry("waygate", "server", "update", GatewayUpdate, "gateways_editor", "PATCH"),
    _entry("waygate", "server", "delete", Gateway, "gateways_admin", "DELETE", destructive=True),
    _entry("waygate", "client", "list", Gateway, "inventory_reader", "GET"),
    _entry("waygate", "client", "get", Client, "inventory_reader", "GET"),
    _entry("waygate", "client", "create", ClientCreate, "clients_editor", "POST"),
    _entry("waygate", "client", "update", ClientUpdate, "clients_editor", "PATCH"),
    _entry("waygate", "client", "delete", Client, "clients_admin", "DELETE", destructive=True),
)
