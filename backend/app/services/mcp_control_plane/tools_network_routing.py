"""Consumer-MCP tools for project-owned Neutron routing and security rules."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from hashlib import sha256
from ipaddress import ip_address, ip_network
from typing import Annotated, Any, Literal
from uuid import UUID

from keystoneauth1 import exceptions as auth_errors
from openstack import exceptions as sdk_errors
from pydantic import Field, SerializerFunctionWrapHandler, field_validator, model_serializer, model_validator

from app.services.mcp_control_plane.connection import McpConsumerConnectionError
from app.services.mcp_control_plane.network import McpNetworkError
from app.services.mcp_control_plane.network_management import (
    _alias,
    _field,
    _groups,
    _id,
    _owned,
    _raw_exact_resource,
    _text,
)
from app.services.mcp_control_plane.registry_types import (
    ConsumerCloudContext,
    McpDomainArguments,
    McpDomainOutput,
    McpMutationPreview,
    RegistryEntry,
)
from app.services.mcp_control_plane.sdk import check_mutation_dispatch, run_sdk
from app.services.waygate_managed import (
    WaygateManagedResourceError,
    is_waygate_managed_security_group,
    port_device_is_waygate_managed,
)

_ResourceId = Annotated[UUID, Field(strict=False)]
_Name = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$")]
_Description = Annotated[str, Field(max_length=255, pattern=r"^[^\x00-\x1f\x7f-\x9f]*$")]
_PortNumber = Annotated[int, Field(ge=1, le=65535)]
_Direction = Literal["ingress", "egress"]
_EtherType = Literal["IPv4", "IPv6"]
_ROUTER_INTERFACES = frozenset(
    {"network:router_interface", "network:router_interface_distributed", "network:ha_router_replicated_interface"}
)


class RouterInterfacesAttachedError(ValueError):
    """A router still has attached interfaces; the message contains only subnet UUIDs."""

    def __init__(self, subnet_ids: list[str]) -> None:
        identities = ", ".join(str(UUID(subnet_id)) for subnet_id in subnet_ids)
        super().__init__(f"Neutron router has attached interface subnets: {identities}")


class ListArguments(McpDomainArguments):
    limit: int = Field(default=50, ge=1, le=100)


class RouterArguments(McpDomainArguments):
    router_id: _ResourceId


class RouterCreateArguments(McpDomainArguments):
    name: _Name
    external_network_id: _ResourceId | None = None


class RouterUpdateArguments(RouterArguments):
    name: _Name | None = None
    admin_state_up: bool | None = None
    external_network_id: _ResourceId | None = Field(default=None, description="Pass null to clear the gateway.")

    @field_validator("name", "admin_state_up")
    @classmethod
    def _reject_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("Only external_network_id may explicitly be null")
        return value

    @model_validator(mode="after")
    def _validate_change(self) -> RouterUpdateArguments:
        if not self.model_fields_set.intersection({"name", "admin_state_up", "external_network_id"}):
            raise ValueError("At least one router change is required")
        return self

    @model_serializer(mode="wrap")
    def _serialize_patch(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # MCP and Lumen round-trip arguments without exclude_unset.
        return {key: value for key, value in handler(self).items() if key in self.model_fields_set}


class RouterInterfaceArguments(RouterArguments):
    subnet_id: _ResourceId


class FloatingIpArguments(McpDomainArguments):
    floating_ip_id: _ResourceId


class FloatingIpCreateArguments(McpDomainArguments):
    external_network_id: _ResourceId
    port_id: _ResourceId | None = None


class FloatingIpAssociateArguments(FloatingIpArguments):
    port_id: _ResourceId
    fixed_ip: str | None = Field(default=None, max_length=45)

    @field_validator("fixed_ip")
    @classmethod
    def _validate_address(cls, value: str | None) -> str | None:
        return _address(value) if value is not None else None


class SecurityGroupArguments(McpDomainArguments):
    security_group_id: _ResourceId


class SecurityGroupCreateArguments(McpDomainArguments):
    name: _Name
    description: _Description = ""


class SecurityGroupRuleListArguments(SecurityGroupArguments, ListArguments):
    pass


class SecurityGroupRuleCreateArguments(SecurityGroupArguments):
    direction: _Direction
    ethertype: _EtherType
    protocol: Literal["tcp", "udp", "icmp", "any"]
    port_range_min: _PortNumber | None = None
    port_range_max: _PortNumber | None = None
    remote_ip_prefix: str | None = Field(default=None, max_length=49)
    remote_group_id: _ResourceId | None = None

    @model_validator(mode="after")
    def _validate_rule(self) -> SecurityGroupRuleCreateArguments:
        minimum, maximum = self.port_range_min, self.port_range_max
        if (minimum is not None or maximum is not None) and (
            self.protocol not in {"tcp", "udp"} or minimum is None or maximum is None or minimum > maximum
        ):
            raise ValueError("Port ranges require TCP or UDP and both endpoints in ascending order")
        if self.remote_ip_prefix is not None:
            if self.remote_group_id is not None:
                raise ValueError("Specify only one of remote_ip_prefix and remote_group_id")
            if "/" not in self.remote_ip_prefix or "%" in self.remote_ip_prefix:
                raise ValueError("remote_ip_prefix must be a CIDR")
            try:
                network = ip_network(self.remote_ip_prefix)
            except ValueError:
                raise ValueError("remote_ip_prefix must be a CIDR") from None
            if f"IPv{network.version}" != self.ethertype:
                raise ValueError("remote_ip_prefix must match ethertype")
            self.remote_ip_prefix = str(network)
        return self


class SecurityGroupRuleArguments(McpDomainArguments):
    rule_id: _ResourceId


class RouterOutput(McpDomainOutput):
    id: str
    name: str | None
    status: str | None
    admin_state_up: bool
    external_gateway_network_id: str | None


class RouterDetailOutput(RouterOutput):
    interface_subnet_ids: list[str]


class RouterListOutput(McpDomainOutput):
    routers: list[RouterOutput]


class RouterInterfaceOutput(McpDomainOutput):
    router_id: str
    subnet_id: str
    attached: bool


class FloatingIpOutput(McpDomainOutput):
    id: str
    floating_network_id: str
    floating_ip_address: str
    fixed_ip_address: str | None
    port_id: str | None
    router_id: str | None
    status: str | None


class FloatingIpListOutput(McpDomainOutput):
    floating_ips: list[FloatingIpOutput]


class SecurityGroupOutput(McpDomainOutput):
    id: str
    name: str
    description: str | None


class SecurityGroupRuleOutput(McpDomainOutput):
    id: str
    security_group_id: str
    direction: _Direction
    ethertype: _EtherType
    protocol: str | None
    port_range_min: int | None
    port_range_max: int | None
    remote_ip_prefix: str | None
    remote_group_id: str | None
    remote_address_group_id: str | None


class SecurityGroupRuleListOutput(McpDomainOutput):
    rules: list[SecurityGroupRuleOutput]


class DeleteOutput(McpDomainOutput):
    id: str
    requested_action: Literal["delete"] = "delete"


@dataclass(frozen=True)
class _Plan:
    identity: str
    dispatch: Callable[[], McpDomainOutput]
    current: McpDomainOutput | None = None
    dependencies: tuple[str, ...] = ()
    change: str | None = None


def _address(value: Any) -> str:
    if not isinstance(value, str) or "%" in value:
        raise ValueError("Expected an IP address without a zone identifier")
    try:
        return str(ip_address(value))
    except ValueError:
        raise ValueError("Expected a valid IP address") from None


def _optional_id(value: Any, label: str) -> str | None:
    return _id(value, label) if value is not None else None


def _resource(conn: Any, collection: str, key: str, resource_id: str, project: str | None) -> Mapping[str, Any]:
    _id(resource_id, key)
    result = _raw_exact_resource(
        conn.network, f"/{collection}/{UUID(resource_id)}", resource_key=key, resource_id=resource_id
    )
    if project is not None:
        _owned(result, project)
    return result


def _external_network(conn: Any, network_id: str) -> str:
    network = _resource(conn, "networks", "network", network_id, None)
    # External networks may belong to an infrastructure project; this only reads the network.
    if _alias(network, "router:external", "is_router_external") is not True:
        raise McpNetworkError("Neutron network is not external")
    return f"neutron-network:{network_id}"


def _items(method: Callable[..., Iterator[Any]], limit: int, **query: Any) -> Iterator[Any]:
    check_mutation_dispatch()
    items = iter(method(limit=limit, **query))
    for _ in range(limit):
        check_mutation_dispatch()
        try:
            yield next(items)
        except StopIteration:
            return


def _router(resource: Any, project: str) -> RouterOutput:
    _owned(resource, project)
    gateway = _field(resource, "external_gateway_info")
    if gateway is not None and not isinstance(gateway, Mapping):
        raise McpNetworkError("Neutron router gateway is malformed")
    admin_state = _alias(resource, "admin_state_up", "is_admin_state_up")
    if type(admin_state) is not bool:
        raise McpNetworkError("Neutron router admin state is malformed")
    return RouterOutput(
        id=_id(_field(resource, "id"), "router"),
        name=_text(_field(resource, "name"), "router name", nullable=True),
        status=_text(_field(resource, "status"), "router status", maximum=32, nullable=True),
        admin_state_up=admin_state,
        external_gateway_network_id=_optional_id(gateway.get("network_id") if gateway else None, "gateway network"),
    )


def _get_router(conn: Any, project: str, router_id: str) -> RouterOutput:
    return _router(_resource(conn, "routers", "router", router_id, project), project)


def _guard_port(conn: Any, project: str, port: Any, *, interface: bool = False) -> None:
    check_mutation_dispatch()
    if port_device_is_waygate_managed(conn, port):
        raise WaygateManagedResourceError()
    # Neutron service ports do not always include the security-group extension.
    groups = _alias(port, "security_groups", "security_group_ids")
    if groups is not None or not interface:
        _groups(conn, project, groups, refuse_waygate=True)


def _fixed_subnets(port: Any) -> set[str]:
    fixed_ips = _field(port, "fixed_ips")
    if not isinstance(fixed_ips, list) or not fixed_ips:
        raise McpNetworkError("Neutron router interface subnet cannot be proven")
    return {_id(_field(item, "subnet_id"), "interface subnet") for item in fixed_ips}


def _interface_subnets(
    conn: Any, project: str, router_id: str, *, protect: bool = False, target: str | None = None
) -> list[str]:
    check_mutation_dispatch()
    ports = iter(conn.network.ports(device_id=router_id, limit=100))
    subnets: set[str] = set()
    while True:
        check_mutation_dispatch()
        port = next(ports, None)
        if port is None:
            return sorted(subnets)
        if _field(port, "device_id") != router_id:
            raise McpNetworkError("Neutron router interface binding cannot be proven")
        if _field(port, "device_owner") not in _ROUTER_INTERFACES:
            continue
        _owned(port, project)
        attached = _fixed_subnets(port)
        if protect and (target is None or target in attached):
            port_id = _id(_field(port, "id"), "router interface port")
            exact = _resource(conn, "ports", "port", port_id, project)
            if (
                _field(exact, "device_id") != router_id
                or _field(exact, "device_owner") not in _ROUTER_INTERFACES
                or _fixed_subnets(exact) != attached
            ):
                raise McpNetworkError("Neutron router interface binding cannot be proven")
            _guard_port(conn, project, exact, interface=True)
        subnets.update(attached)


def _router_list(conn: Any, project: str, arguments: ListArguments) -> RouterListOutput:
    return RouterListOutput(
        routers=[_router(item, project) for item in _items(conn.network.routers, arguments.limit, project_id=project)]
    )


def _router_get(conn: Any, project: str, arguments: RouterArguments) -> RouterDetailOutput:
    router = _get_router(conn, project, str(arguments.router_id))
    return RouterDetailOutput.model_validate(
        {**router.model_dump(), "interface_subnet_ids": _interface_subnets(conn, project, router.id)}
    )


def _gateway_patch(conn: Any, network_id: UUID | None) -> tuple[dict[str, str], tuple[str, ...]]:
    if network_id is None:
        return {}, ()
    identity = str(network_id)
    return {"network_id": identity}, (_external_network(conn, identity),)


def _router_create(conn: Any, project: str, arguments: RouterCreateArguments) -> _Plan:
    gateway, dependencies = _gateway_patch(conn, arguments.external_network_id)
    attrs = {"external_gateway_info": gateway} if gateway else {}

    def dispatch() -> RouterOutput:
        result = conn.network.create_router(name=arguments.name, **attrs)
        return _get_router(conn, project, _id(_field(result, "id"), "created router"))

    return _Plan(
        f"neutron-router:new:{project}", dispatch, dependencies=dependencies, change=f"create {arguments.name}"
    )


def _router_update(conn: Any, project: str, arguments: RouterUpdateArguments) -> _Plan:
    current = _get_router(conn, project, str(arguments.router_id))
    _interface_subnets(conn, project, current.id, protect=True)
    attrs: dict[str, Any] = {}
    changes: list[str] = []
    dependencies: tuple[str, ...] = ()
    if arguments.name is not None:
        attrs["name"] = arguments.name
        changes.append(f"rename to {arguments.name}")
    if arguments.admin_state_up is not None:
        attrs["is_admin_state_up"] = arguments.admin_state_up
        changes.append("enable router" if arguments.admin_state_up else "disable router")
    if "external_network_id" in arguments.model_fields_set:
        gateway, dependencies = _gateway_patch(conn, arguments.external_network_id)
        attrs["external_gateway_info"] = gateway
        changes.append("set external gateway" if gateway else "clear external gateway")

    def dispatch() -> RouterOutput:
        conn.network.update_router(current.id, **attrs)
        return _get_router(conn, project, current.id)

    return _Plan(f"neutron-router:{current.id}", dispatch, current, dependencies, "; ".join(changes))


def _delete(
    identity: str,
    method: Callable[..., Any],
    current: RouterOutput | FloatingIpOutput | SecurityGroupOutput | SecurityGroupRuleOutput,
    *,
    dependencies: tuple[str, ...] = (),
) -> _Plan:
    def dispatch() -> DeleteOutput:
        method(current.id, ignore_missing=False)
        return DeleteOutput(id=current.id)

    return _Plan(f"neutron-{identity}:{current.id}", dispatch, current, dependencies)


def _router_delete(conn: Any, project: str, arguments: RouterArguments) -> _Plan:
    current = _get_router(conn, project, str(arguments.router_id))
    interfaces = _interface_subnets(conn, project, current.id, protect=True)
    if interfaces:
        raise RouterInterfacesAttachedError(interfaces)
    return _delete("router", conn.network.delete_router, current)


def _router_interface(conn: Any, project: str, arguments: RouterInterfaceArguments, *, attach: bool) -> _Plan:
    current = _get_router(conn, project, str(arguments.router_id))
    subnet_id = str(arguments.subnet_id)
    _resource(conn, "subnets", "subnet", subnet_id, project)
    attached = subnet_id in _interface_subnets(
        conn, project, current.id, protect=True, target=None if attach else subnet_id
    )
    if attached == attach:
        raise ValueError(
            "Neutron router interface is already attached" if attach else "Neutron router interface is not attached"
        )

    def dispatch() -> RouterInterfaceOutput:
        if attach:
            conn.network.add_interface_to_router(current.id, subnet_id=subnet_id)
        else:
            conn.network.remove_interface_from_router(current.id, subnet_id=subnet_id)
        return RouterInterfaceOutput(router_id=current.id, subnet_id=subnet_id, attached=attach)

    return _Plan(f"neutron-router:{current.id}", dispatch, current, (f"neutron-subnet:{subnet_id}",))


def _floating_ip(resource: Any, project: str) -> FloatingIpOutput:
    _owned(resource, project)
    fixed_ip = _field(resource, "fixed_ip_address")
    return FloatingIpOutput(
        id=_id(_field(resource, "id"), "floating IP"),
        floating_network_id=_id(_field(resource, "floating_network_id"), "external network"),
        floating_ip_address=_address(_field(resource, "floating_ip_address")),
        fixed_ip_address=_address(fixed_ip) if fixed_ip is not None else None,
        port_id=_optional_id(_field(resource, "port_id"), "port"),
        router_id=_optional_id(_field(resource, "router_id"), "router"),
        status=_text(_field(resource, "status"), "floating IP status", maximum=32, nullable=True),
    )


def _get_floating_ip(conn: Any, project: str, floating_ip_id: str) -> FloatingIpOutput:
    return _floating_ip(_resource(conn, "floatingips", "floatingip", floating_ip_id, project), project)


def _floating_ip_list(conn: Any, project: str, arguments: ListArguments) -> FloatingIpListOutput:
    return FloatingIpListOutput(
        floating_ips=[
            _floating_ip(item, project) for item in _items(conn.network.ips, arguments.limit, project_id=project)
        ]
    )


def _floating_ip_get(conn: Any, project: str, arguments: FloatingIpArguments) -> FloatingIpOutput:
    return _get_floating_ip(conn, project, str(arguments.floating_ip_id))


def _floating_port(conn: Any, project: str, port_id: str, fixed_ip: str | None = None) -> str:
    port = _resource(conn, "ports", "port", port_id, project)
    _guard_port(conn, project, port)
    if fixed_ip is not None:
        addresses = _field(port, "fixed_ips")
        if not isinstance(addresses, list) or not any(
            _address(_field(item, "ip_address")) == fixed_ip for item in addresses
        ):
            raise ValueError("Requested fixed IP does not belong to the Neutron port")
    return f"neutron-port:{port_id}"


def _floating_ip_create(conn: Any, project: str, arguments: FloatingIpCreateArguments) -> _Plan:
    network_id = str(arguments.external_network_id)
    dependencies = (_external_network(conn, network_id),)
    attrs = {}
    if arguments.port_id is not None:
        port_id = str(arguments.port_id)
        dependencies += (_floating_port(conn, project, port_id),)
        attrs["port_id"] = port_id

    def dispatch() -> FloatingIpOutput:
        result = conn.network.create_ip(floating_network_id=network_id, **attrs)
        return _get_floating_ip(conn, project, _id(_field(result, "id"), "created floating IP"))

    return _Plan(f"neutron-floating-ip:new:{project}", dispatch, dependencies=dependencies)


def _floating_ip_change(conn: Any, project: str, arguments: FloatingIpArguments) -> _Plan:
    current = _get_floating_ip(conn, project, str(arguments.floating_ip_id))
    target = str(arguments.port_id) if isinstance(arguments, FloatingIpAssociateArguments) else None
    fixed_ip = arguments.fixed_ip if isinstance(arguments, FloatingIpAssociateArguments) else None
    dependencies: tuple[str, ...] = ()
    if current.port_id and current.port_id != target:
        dependencies = (_floating_port(conn, project, current.port_id),)
    if target is not None:
        dependencies += (_floating_port(conn, project, target, fixed_ip),)
    attrs = {"fixed_ip_address": fixed_ip} if fixed_ip is not None else {}

    def dispatch() -> FloatingIpOutput:
        conn.network.update_ip(current.id, port_id=target, **attrs)
        return _get_floating_ip(conn, project, current.id)

    change = f"associate with port {target}" if target else "disassociate from port"
    if fixed_ip is not None:
        change += f" at fixed IP {fixed_ip}"
    return _Plan(f"neutron-floating-ip:{current.id}", dispatch, current, dependencies, change)


def _floating_ip_delete(conn: Any, project: str, arguments: FloatingIpArguments) -> _Plan:
    current = _get_floating_ip(conn, project, str(arguments.floating_ip_id))
    dependencies = (_floating_port(conn, project, current.port_id),) if current.port_id else ()
    return _delete("floating-ip", conn.network.delete_ip, current, dependencies=dependencies)


def _group(conn: Any, project: str, group_id: str, *, mutable: bool = False) -> SecurityGroupOutput:
    group = _resource(conn, "security-groups", "security_group", group_id, project)
    name = _text(_field(group, "name"), "security group name")
    if mutable:
        if is_waygate_managed_security_group(name):
            raise WaygateManagedResourceError()
        if _alias(group, "shared", "is_shared") is True:
            raise McpNetworkError("Neutron shared security groups cannot be mutated")
    return SecurityGroupOutput(
        id=group_id,
        name=name,
        description=_text(_field(group, "description"), "security group description", nullable=True),
    )


def _group_create(conn: Any, project: str, arguments: SecurityGroupCreateArguments) -> _Plan:
    if is_waygate_managed_security_group(arguments.name):
        raise WaygateManagedResourceError()
    if arguments.name == "default":
        raise ValueError("Neutron reserves the default security group name")

    def dispatch() -> SecurityGroupOutput:
        result = conn.network.create_security_group(name=arguments.name, description=arguments.description)
        return _group(conn, project, _id(_field(result, "id"), "created security group"))

    return _Plan(f"neutron-security-group:new:{project}", dispatch, change=f"create {arguments.name}")


def _group_delete(conn: Any, project: str, arguments: SecurityGroupArguments) -> _Plan:
    current = _group(conn, project, str(arguments.security_group_id), mutable=True)
    if current.name == "default":
        raise ValueError("The project's default Neutron security group cannot be deleted")
    return _delete("security-group", conn.network.delete_security_group, current)


def _rule(resource: Any, project: str, group_id: str) -> SecurityGroupRuleOutput:
    _owned(resource, project)
    if _field(resource, "security_group_id") != group_id:
        raise McpNetworkError("Neutron security group rule binding cannot be proven")
    protocol = _field(resource, "protocol")
    return SecurityGroupRuleOutput(
        id=_id(_field(resource, "id"), "security group rule"),
        security_group_id=group_id,
        direction=_field(resource, "direction"),
        ethertype=_alias(resource, "ether_type", "ethertype"),
        protocol=_text(
            str(protocol) if type(protocol) is int else protocol, "rule protocol", maximum=32, nullable=True
        ),
        port_range_min=_field(resource, "port_range_min"),
        port_range_max=_field(resource, "port_range_max"),
        remote_ip_prefix=_text(_field(resource, "remote_ip_prefix"), "rule CIDR", maximum=49, nullable=True),
        remote_group_id=_optional_id(_field(resource, "remote_group_id"), "remote group"),
        remote_address_group_id=_optional_id(_field(resource, "remote_address_group_id"), "remote address group"),
    )


def _rule_list(conn: Any, project: str, arguments: SecurityGroupRuleListArguments) -> SecurityGroupRuleListOutput:
    group = _group(conn, project, str(arguments.security_group_id))
    return SecurityGroupRuleListOutput(
        rules=[
            _rule(item, project, group.id)
            for item in _items(conn.network.security_group_rules, arguments.limit, security_group_id=group.id)
        ]
    )


def _rule_create(conn: Any, project: str, arguments: SecurityGroupRuleCreateArguments) -> _Plan:
    group = _group(conn, project, str(arguments.security_group_id), mutable=True)
    protocol = arguments.protocol
    attrs: dict[str, Any] = {
        "security_group_id": group.id,
        "direction": arguments.direction,
        "ether_type": arguments.ethertype,
    }
    if protocol != "any":
        attrs["protocol"] = "ipv6-icmp" if protocol == "icmp" and arguments.ethertype == "IPv6" else protocol
    if arguments.port_range_min is not None:
        attrs.update(port_range_min=arguments.port_range_min, port_range_max=arguments.port_range_max)
    if arguments.remote_ip_prefix is not None:
        attrs["remote_ip_prefix"] = arguments.remote_ip_prefix
    dependencies = (f"neutron-security-group:{group.id}",)
    if arguments.remote_group_id is not None:
        remote_id = str(arguments.remote_group_id)
        if remote_id != group.id:
            _group(conn, project, remote_id)
            dependencies += (f"neutron-security-group:{remote_id}",)
        attrs["remote_group_id"] = remote_id

    def dispatch() -> SecurityGroupRuleOutput:
        result = conn.network.create_security_group_rule(**attrs)
        resource = _resource(
            conn, "security-group-rules", "security_group_rule", _id(_field(result, "id"), "created rule"), project
        )
        return _rule(resource, project, group.id)

    action = f"create {arguments.direction} {arguments.ethertype} {protocol} rule"
    if arguments.port_range_min is not None:
        action += f" for ports {arguments.port_range_min}–{arguments.port_range_max}"
    if arguments.remote_ip_prefix is not None:
        action += f" with remote CIDR {arguments.remote_ip_prefix}"
    elif arguments.remote_group_id is not None:
        action += f" with remote group {arguments.remote_group_id}"
    return _Plan(f"neutron-security-group-rule:new:{group.id}", dispatch, dependencies=dependencies, change=action)


def _rule_delete(conn: Any, project: str, arguments: SecurityGroupRuleArguments) -> _Plan:
    resource = _resource(conn, "security-group-rules", "security_group_rule", str(arguments.rule_id), project)
    group = _group(conn, project, _id(_field(resource, "security_group_id"), "security group"), mutable=True)
    current = _rule(resource, project, group.id)
    return _delete(
        "security-group-rule",
        conn.network.delete_security_group_rule,
        current,
        dependencies=(f"neutron-security-group:{group.id}",),
    )


async def _call[A: McpDomainArguments, T](
    context: ConsumerCloudContext, operation: Callable[[Any, str, A], T], arguments: A
) -> T:
    try:
        async with context.openstack_connection() as conn:
            return await run_sdk(operation, conn, context.project_id, arguments)
    except (
        auth_errors.CatalogException,
        sdk_errors.EndpointNotFound,
        sdk_errors.ServiceDiscoveryException,
        sdk_errors.ServiceDisabledException,
    ):
        raise ValueError("Neutron is unavailable for this project") from None
    except (auth_errors.ClientException, sdk_errors.SDKException, McpConsumerConnectionError):
        raise ValueError("Neutron request could not be completed") from None


def _read_entry[A: McpDomainArguments](
    name: str,
    description: str,
    arguments: type[A],
    output: type[McpDomainOutput],
    read: Callable[[Any, str, A], McpDomainOutput],
    *,
    many: bool = False,
) -> RegistryEntry:
    async def handler(context: ConsumerCloudContext, arguments: A) -> McpDomainOutput:
        return await _call(context, read, arguments)

    return RegistryEntry(
        name=f"afterglow_{name}",
        description=description,
        arguments=arguments,
        output=output,
        minimum_scope="mcp:read",
        effect="read",
        service_flag=None,
        timeout_seconds=15,
        result_max_bytes=(128 if many else 16) * 1024,
        handler=handler,
    )


def _write_entry[A: McpDomainArguments](
    name: str,
    description: str,
    arguments: type[A],
    output: type[McpDomainOutput],
    prepare: Callable[[Any, str, A], _Plan],
) -> RegistryEntry:
    destructive = name.endswith("_delete")

    def execute(conn: Any, project: str, arguments: A) -> McpDomainOutput:
        plan = prepare(conn, project, arguments)
        check_mutation_dispatch()
        return plan.dispatch()

    async def handler(context: ConsumerCloudContext, arguments: A) -> McpDomainOutput:
        return await _call(context, execute, arguments)

    async def preview(context: ConsumerCloudContext, arguments: A) -> McpMutationPreview:
        plan = await _call(context, prepare, arguments)
        current = plan.current.model_dump(mode="json", exclude={"description"}) if plan.current is not None else None
        fingerprint = sha256(
            json.dumps(
                {
                    "action": name,
                    "project": context.project_id,
                    "resource": plan.identity,
                    "state": current,
                    "dependencies": plan.dependencies,
                    "arguments": arguments.model_dump(mode="json", exclude={"project_id"}),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        return McpMutationPreview(
            resource_identity=plan.identity,
            current_state=json.dumps(current, sort_keys=True, separators=(",", ":")) if current is not None else None,
            intended_transition=plan.change or name.replace("_", " "),
            dependent_resources=list(plan.dependencies),
            destructive=destructive,
            estimated_effect=description,
            fingerprint=fingerprint,
        )

    return RegistryEntry(
        name=f"afterglow_{name}",
        description=description,
        arguments=arguments,
        output=output,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag=None,
        timeout_seconds=30,
        result_max_bytes=64 * 1024,
        handler=handler,
        preview_builder=preview,
        destructive=destructive,
    )


ENTRIES: tuple[RegistryEntry, ...] = (
    _read_entry(
        "router_list", "List project-owned Neutron routers.", ListArguments, RouterListOutput, _router_list, many=True
    ),
    _read_entry(
        "router_get",
        "Get a Neutron router's gateway, administrative state, status, and attached subnet IDs.",
        RouterArguments,
        RouterDetailOutput,
        _router_get,
    ),
    _write_entry(
        "router_create",
        "Create a Neutron router with an optional external network gateway.",
        RouterCreateArguments,
        RouterOutput,
        _router_create,
    ),
    _write_entry(
        "router_update",
        "Update a Neutron router's name, administrative state, or external network gateway.",
        RouterUpdateArguments,
        RouterOutput,
        _router_update,
    ),
    _write_entry(
        "router_delete",
        "Delete a Neutron router only when no subnet interfaces remain attached.",
        RouterArguments,
        DeleteOutput,
        _router_delete,
    ),
    _write_entry(
        "router_interface_add",
        "Attach an owned subnet interface to a Neutron router.",
        RouterInterfaceArguments,
        RouterInterfaceOutput,
        lambda conn, project, args: _router_interface(conn, project, args, attach=True),
    ),
    _write_entry(
        "router_interface_remove",
        "Detach an owned subnet interface from a Neutron router.",
        RouterInterfaceArguments,
        RouterInterfaceOutput,
        lambda conn, project, args: _router_interface(conn, project, args, attach=False),
    ),
    _read_entry(
        "floating_ip_list",
        "List project-owned Neutron floating IP addresses.",
        ListArguments,
        FloatingIpListOutput,
        _floating_ip_list,
        many=True,
    ),
    _read_entry(
        "floating_ip_get",
        "Get a Neutron floating IP address and its port and router association.",
        FloatingIpArguments,
        FloatingIpOutput,
        _floating_ip_get,
    ),
    _write_entry(
        "floating_ip_create",
        "Allocate a Neutron floating IP from an external network, optionally associating an owned port.",
        FloatingIpCreateArguments,
        FloatingIpOutput,
        _floating_ip_create,
    ),
    _write_entry(
        "floating_ip_associate",
        "Associate a Neutron floating IP with an owned port and optionally one of its fixed IP addresses.",
        FloatingIpAssociateArguments,
        FloatingIpOutput,
        _floating_ip_change,
    ),
    _write_entry(
        "floating_ip_disassociate",
        "Disassociate a Neutron floating IP from its port without releasing the floating address.",
        FloatingIpArguments,
        FloatingIpOutput,
        _floating_ip_change,
    ),
    _write_entry(
        "floating_ip_delete",
        "Delete a Neutron floating IP and release its address.",
        FloatingIpArguments,
        DeleteOutput,
        _floating_ip_delete,
    ),
    _write_entry(
        "security_group_create",
        "Create a Neutron security group with a name and description.",
        SecurityGroupCreateArguments,
        SecurityGroupOutput,
        _group_create,
    ),
    _write_entry(
        "security_group_delete",
        "Delete an owned Neutron security group other than the default group.",
        SecurityGroupArguments,
        DeleteOutput,
        _group_delete,
    ),
    _read_entry(
        "security_group_rule_list",
        "List ingress and egress rules for one owned Neutron security group.",
        SecurityGroupRuleListArguments,
        SecurityGroupRuleListOutput,
        _rule_list,
        many=True,
    ),
    _write_entry(
        "security_group_rule_create",
        "Create an ingress or egress rule in an owned Neutron security group.",
        SecurityGroupRuleCreateArguments,
        SecurityGroupRuleOutput,
        _rule_create,
    ),
    _write_entry(
        "security_group_rule_delete",
        "Delete a rule from its owned Neutron security group.",
        SecurityGroupRuleArguments,
        DeleteOutput,
        _rule_delete,
    ),
)
