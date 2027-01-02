"""Consumer-MCP tools: Octavia load balancers, listeners, pools, members and health monitors."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from ipaddress import ip_address
from itertools import islice
from typing import Annotated, Any, Literal
from uuid import UUID

from keystoneauth1.exceptions import ClientException, catalog
from openstack import exceptions as sdk_exceptions
from openstack.resource import Resource
from pydantic import Field, ValidationError, field_validator, model_validator
from requests.exceptions import RequestException

from app.services.mcp_control_plane.registry_types import (
    ConsumerCloudContext,
    McpDomainArguments,
    McpDomainOutput,
    McpMutationPreview,
    RegistryEntry,
)
from app.services.mcp_control_plane.sdk import check_mutation_dispatch, run_sdk

_MAX_LIST = 100
_Id = Annotated[UUID, Field(strict=False)]
_Name = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$")]
_Port = Annotated[int, Field(ge=1, le=65535)]
_Protocol = Literal["HTTP", "HTTPS", "TCP", "UDP"]
_Status = Annotated[str, Field(max_length=32, pattern=r"^[A-Z_]+$")]
_Transition = Literal["create", "delete"]


class ListArguments(McpDomainArguments):
    limit: int = Field(default=50, ge=1, le=_MAX_LIST)


class LoadBalancerArguments(McpDomainArguments):
    load_balancer_id: _Id


class LoadBalancerCreateArguments(McpDomainArguments):
    name: _Name
    vip_subnet_id: _Id


class ListenerCreateArguments(LoadBalancerArguments):
    name: _Name | None = None
    protocol: _Protocol
    protocol_port: _Port
    default_pool_id: _Id | None = None


class ListenerDeleteArguments(McpDomainArguments):
    listener_id: _Id


class PoolCreateArguments(McpDomainArguments):
    load_balancer_id: _Id | None = None
    listener_id: _Id | None = None
    name: _Name | None = None
    protocol: _Protocol
    lb_algorithm: Literal["ROUND_ROBIN", "LEAST_CONNECTIONS", "SOURCE_IP"] = "ROUND_ROBIN"

    @model_validator(mode="after")
    def require_one_parent(self):
        if (self.load_balancer_id is None) == (self.listener_id is None):
            raise ValueError("Specify one load_balancer_id or listener_id")
        return self


class PoolArguments(McpDomainArguments):
    pool_id: _Id


class MemberListArguments(PoolArguments, ListArguments):
    pass


class MemberCreateArguments(PoolArguments):
    name: _Name | None = None
    address: str = Field(max_length=45)
    protocol_port: _Port
    subnet_id: _Id | None = None
    weight: int = Field(default=1, ge=0, le=256)

    @field_validator("address")
    @classmethod
    def validate_address(cls, value: str) -> str:
        if "%" in value:
            raise ValueError("Member address must not include an IPv6 zone")
        return str(ip_address(value))


class MemberDeleteArguments(PoolArguments):
    member_id: _Id


class HealthMonitorCreateArguments(PoolArguments):
    name: _Name | None = None
    type: Literal["HTTP", "HTTPS", "TCP", "PING"] = "HTTP"
    delay: int = Field(default=5, ge=1, le=2147483647)
    timeout: int = Field(default=5, ge=1, le=2147483647)
    max_retries: int = Field(default=3, ge=1, le=10)
    url_path: str | None = Field(default=None, max_length=255, pattern=r"^/[^\s\x00-\x1f\x7f-\x9f?#\\]*$")

    @model_validator(mode="after")
    def validate_monitor(self):
        if self.timeout > self.delay:
            raise ValueError("Health monitor timeout must not exceed delay")
        if self.url_path is not None and (self.type not in {"HTTP", "HTTPS"} or self.url_path.startswith("//")):
            raise ValueError("url_path requires an HTTP or HTTPS monitor and an absolute path without a host")
        return self


class HealthMonitorDeleteArguments(McpDomainArguments):
    health_monitor_id: _Id


class ResourceOutput(McpDomainOutput):
    id: str
    provisioning_status: _Status | None


class LoadBalancerOutput(ResourceOutput):
    name: _Name | Literal[""] | None
    vip_address: str | None
    vip_subnet_id: str | None
    operating_status: _Status | None


class LoadBalancerDetailOutput(LoadBalancerOutput):
    listeners: list[str] = Field(max_length=_MAX_LIST)
    pools: list[str] = Field(max_length=_MAX_LIST)
    listeners_truncated: bool
    pools_truncated: bool


class LoadBalancerListOutput(McpDomainOutput):
    load_balancers: list[LoadBalancerOutput] = Field(max_length=_MAX_LIST)


class MemberOutput(ResourceOutput):
    name: _Name | Literal[""] | None
    address: str
    protocol_port: _Port
    weight: int = Field(ge=0, le=256)
    subnet_id: str | None
    operating_status: _Status | None


class MemberListOutput(McpDomainOutput):
    members: list[MemberOutput] = Field(max_length=_MAX_LIST)


class DeleteOutput(ResourceOutput):
    requested_action: Literal["delete"] = "delete"


def _field(resource: Any, name: str, *, wire_name: str | None = None) -> Any:
    # SDK resources also inherit dict, but translated fields need their Body descriptors.
    if isinstance(resource, dict) and not isinstance(resource, Resource):
        return resource.get(wire_name or name)
    return getattr(resource, name, None)


def _id(value: Any) -> str:
    if isinstance(value, str):
        try:
            return str(UUID(value))
        except ValueError:
            pass
    raise ValueError("Octavia or Neutron resource identity cannot be proven")


def _optional_id(value: Any) -> str | None:
    return None if value is None else _id(value)


def _owner(resource: Any) -> str:
    project, tenant = _field(resource, "project_id"), _field(resource, "tenant_id")
    owner = project if project is not None else tenant
    if not isinstance(owner, str) or not owner or (tenant is not None and owner != tenant):
        raise ValueError("Octavia or Neutron resource ownership cannot be proven")
    return owner


def _owned(resource: Any, project_id: str, expected_id: str | None = None) -> str:
    identifier = _id(_field(resource, "id"))
    if _owner(resource) != project_id or (expected_id is not None and identifier != expected_id):
        raise ValueError("Octavia or Neutron resource ownership or identity cannot be proven")
    return identifier


def _links(resource: Any, field: str, *, wire_name: str | None = None) -> list:
    links = _field(resource, field, wire_name=wire_name)
    if not isinstance(links, list):
        raise ValueError("Octavia resource relationships cannot be proven")
    return links


def _parent_id(resource: Any, field: str, *aliases: str, wire_name: str | None = None) -> str:
    # Only GET/POST response body relationships authorize unscoped child URLs.
    links = _links(resource, field, wire_name=wire_name)
    if len(links) != 1:
        raise ValueError("Octavia parent relationship cannot be proven")
    parent = _id(_field(links[0], "id"))
    if any(_id(value) != parent for key in aliases if (value := _field(resource, key)) is not None):
        raise ValueError("Octavia parent relationship cannot be proven")
    return parent


def _lb(proxy: Any, project: str, identifier: str, *, active: bool = False) -> Any:
    resource = proxy.get_load_balancer(identifier)
    _owned(resource, project, identifier)
    if active and _field(resource, "provisioning_status") != "ACTIVE":
        raise ValueError("Octavia load balancer provisioning status must be ACTIVE")
    return resource


def _pool(proxy: Any, project: str, identifier: str) -> tuple[Any, str]:
    resource = proxy.get_pool(identifier)
    _owned(resource, project, identifier)
    return resource, _parent_id(resource, "loadbalancers", "loadbalancer_id", "load_balancer_id")


def _listener_parent(listener: Any) -> str:
    return _parent_id(
        listener,
        "load_balancers",
        "load_balancer_id",
        "loadbalancer_id",
        wire_name="loadbalancers",
    )


def _subnet(conn: Any, project: str, identifier: str, *, allow_shared: bool = False) -> list[str]:
    subnet = conn.network.get_subnet(identifier)
    if _id(_field(subnet, "id")) != identifier:
        raise ValueError("Neutron subnet identity cannot be proven")
    subnet_owner = _owner(subnet)
    if subnet_owner == project:
        return [f"neutron-subnet:{identifier}"]
    if allow_shared:
        network_id = _id(_field(subnet, "network_id"))
        network = conn.network.get_network(network_id)
        if (
            _id(_field(network, "id")) == network_id
            and _owner(network) == subnet_owner
            and (_field(network, "is_shared") is True or _field(network, "shared") is True)
        ):
            return [f"neutron-subnet:{identifier}", f"neutron-network:{network_id}"]
    raise ValueError("Neutron subnet ownership or shared visibility cannot be proven")


def _status(resource: Any) -> str | None:
    return _field(resource, "provisioning_status")


def _provider_address(value: Any) -> str:
    if isinstance(value, str) and "%" not in value:
        try:
            return str(ip_address(value))
        except ValueError:
            pass
    raise ValueError("Octavia returned an invalid IP address")


def _lb_summary(resource: Any, project: str) -> LoadBalancerOutput:
    address = _field(resource, "vip_address")
    return LoadBalancerOutput(
        id=_owned(resource, project),
        name=_field(resource, "name"),
        vip_address=_provider_address(address) if address else None,
        vip_subnet_id=_optional_id(_field(resource, "vip_subnet_id")),
        provisioning_status=_status(resource),
        operating_status=_field(resource, "operating_status"),
    )


def _member_id(member: Any, project: str, pool_id: str, expected_id: str | None = None) -> str:
    # Member identity comes from the provider's response on a verified pool-scoped URI.
    # SDK's member.pool_id is taken from that URI, not independent ownership evidence.
    identifier = _owned(member, project, expected_id)
    parent = _field(member, "pool_id")
    if parent is not None and _id(parent) != pool_id:
        raise ValueError("Octavia member pool relationship cannot be proven")
    return identifier


async def _call[Result](
    context: ConsumerCloudContext, operation: Callable[..., Result], arguments: McpDomainArguments
) -> Result:
    try:
        async with context.openstack_connection() as conn:
            return await run_sdk(operation, conn, context.project_id, arguments)
    except (catalog.CatalogException, sdk_exceptions.EndpointNotFound, sdk_exceptions.ServiceDisabledException):
        raise ValueError("Octavia is unavailable for this project") from None
    except (ClientException, sdk_exceptions.SDKException, RequestException, ValidationError):
        raise ValueError("Octavia could not complete the request") from None


def _list_load_balancers(conn: Any, project: str, args: ListArguments) -> LoadBalancerListOutput:
    resources = conn.load_balancer.load_balancers(project_id=project, limit=args.limit)
    return LoadBalancerListOutput(load_balancers=[_lb_summary(lb, project) for lb in islice(resources, args.limit)])


def _get_load_balancer(conn: Any, project: str, args: LoadBalancerArguments) -> LoadBalancerDetailOutput:
    resource = _lb(conn.load_balancer, project, str(args.load_balancer_id))
    listeners, pools = _links(resource, "listeners"), _links(resource, "pools")
    return LoadBalancerDetailOutput(
        **_lb_summary(resource, project).model_dump(),
        listeners=[_id(_field(item, "id")) for item in islice(listeners, _MAX_LIST)],
        pools=[_id(_field(item, "id")) for item in islice(pools, _MAX_LIST)],
        listeners_truncated=len(listeners) > _MAX_LIST,
        pools_truncated=len(pools) > _MAX_LIST,
    )


def _list_members(conn: Any, project: str, args: MemberListArguments) -> MemberListOutput:
    proxy = conn.load_balancer
    pool_id = str(args.pool_id)
    _, lb_id = _pool(proxy, project, pool_id)
    _lb(proxy, project, lb_id)
    return MemberListOutput(
        members=[
            MemberOutput(
                id=_member_id(member, project, pool_id),
                name=_field(member, "name"),
                address=_provider_address(_field(member, "address")),
                protocol_port=_field(member, "protocol_port"),
                weight=_field(member, "weight"),
                subnet_id=_optional_id(_field(member, "subnet_id")),
                provisioning_status=_status(member),
                operating_status=_field(member, "operating_status"),
            )
            for member in islice(proxy.members(pool_id, limit=args.limit), args.limit)
        ]
    )


@dataclass(frozen=True)
class _Plan:
    identity: str
    current_state: _Status | None
    dependencies: list[str]
    change: dict[str, Any]
    apply: Callable[[], ResourceOutput]
    estimated_effect: str

    def preview(self, project: str, action: _Transition) -> McpMutationPreview:
        fingerprint = sha256(
            json.dumps(
                {
                    "project_id": project,
                    "resource_identity": self.identity,
                    "action": action,
                    "dependencies": self.dependencies,
                    "change": self.change,
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        return McpMutationPreview(
            resource_identity=self.identity,
            current_state=self.current_state,
            intended_transition=action,
            dependent_resources=self.dependencies,
            destructive=action == "delete",
            estimated_effect=self.estimated_effect,
            fingerprint=fingerprint,
        )


def _create(call: Callable[[], Any], project: str, verify: Callable[[Any], None] | None = None) -> ResourceOutput:
    resource = call()
    identifier = _owned(resource, project)
    if verify is not None:
        verify(resource)
    return ResourceOutput(id=identifier, provisioning_status=_status(resource))


def _require_parent(resource: Any, actual: Callable[[Any], str], expected: str) -> None:
    if actual(resource) != expected:
        raise ValueError("Octavia parent relationship cannot be proven")


def _delete(call: Callable[[], Any], resource_id: str, status: _Status | None) -> DeleteOutput:
    call()
    return DeleteOutput(id=resource_id, provisioning_status=status)


def _create_plan(
    kind: str,
    project: str,
    lb: Any,
    dependencies: list[str],
    attrs: dict[str, Any],
    call: Callable[[], Any],
    verify: Callable[[Any], None] | None = None,
) -> _Plan:
    return _Plan(
        f"octavia-{kind}:new",
        _status(lb),
        dependencies,
        attrs,
        partial(_create, call, project, verify),
        f"Request creation of one Octavia {kind.replace('-', ' ')}",
    )


def _delete_plan(
    kind: str,
    identifier: str,
    resource: Any,
    dependencies: list[str],
    call: Callable[[], Any],
    *,
    estimated_effect: str | None = None,
) -> _Plan:
    status = _status(resource)
    return _Plan(
        f"octavia-{kind}:{identifier}",
        status,
        dependencies,
        {},
        partial(_delete, call, identifier, status),
        estimated_effect or f"Request deletion of one Octavia {kind.replace('-', ' ')}",
    )


def _prepare_lb_create(conn: Any, project: str, args: LoadBalancerCreateArguments) -> _Plan:
    subnet = str(args.vip_subnet_id)
    deps = _subnet(conn, project, subnet, allow_shared=True)
    attrs = {"name": args.name, "vip_subnet_id": subnet}
    return _create_plan(
        "load-balancer",
        project,
        None,
        deps,
        attrs,
        partial(conn.load_balancer.create_load_balancer, **attrs),
        partial(_require_parent, actual=lambda lb: _id(_field(lb, "vip_subnet_id")), expected=subnet),
    )


def _prepare_lb_delete(conn: Any, project: str, args: LoadBalancerArguments) -> _Plan:
    proxy = conn.load_balancer
    identifier = str(args.load_balancer_id)
    lb = _lb(proxy, project, identifier, active=True)
    if _links(lb, "listeners") or _links(lb, "pools"):
        raise ValueError("Octavia load balancer must have no listeners or pools before deletion")
    return _delete_plan(
        "load-balancer",
        identifier,
        lb,
        [],
        partial(proxy.delete_load_balancer, identifier, cascade=False, ignore_missing=False),
    )


def _prepare_listener_create(conn: Any, project: str, args: ListenerCreateArguments) -> _Plan:
    proxy = conn.load_balancer
    lb_id = str(args.load_balancer_id)
    deps = [f"octavia-load-balancer:{lb_id}"]
    attrs = args.model_dump(mode="json", exclude={"project_id"}, exclude_none=True)
    if args.default_pool_id is not None:
        pool_id = str(args.default_pool_id)
        _, parent_id = _pool(proxy, project, pool_id)
        if parent_id != lb_id:
            raise ValueError("Octavia default pool must belong to the same load balancer")
        deps.append(f"octavia-pool:{pool_id}")
    lb = _lb(proxy, project, lb_id, active=True)
    return _create_plan(
        "listener",
        project,
        lb,
        deps,
        attrs,
        partial(proxy.create_listener, **attrs),
        partial(_require_parent, actual=_listener_parent, expected=lb_id),
    )


def _prepare_listener_delete(conn: Any, project: str, args: ListenerDeleteArguments) -> _Plan:
    proxy = conn.load_balancer
    identifier = str(args.listener_id)
    listener = proxy.get_listener(identifier)
    _owned(listener, project, identifier)
    lb_id = _listener_parent(listener)
    _lb(proxy, project, lb_id, active=True)
    if _links(listener, "l7_policies", wire_name="l7policies"):
        raise ValueError("Octavia listener must have no L7 policies before deletion")
    return _delete_plan(
        "listener",
        identifier,
        listener,
        [f"octavia-load-balancer:{lb_id}"],
        partial(proxy.delete_listener, identifier, ignore_missing=False),
    )


def _prepare_pool_create(conn: Any, project: str, args: PoolCreateArguments) -> _Plan:
    proxy = conn.load_balancer
    attrs = args.model_dump(mode="json", exclude={"project_id", "load_balancer_id"}, exclude_none=True)
    deps = []
    if args.listener_id is not None:
        listener_id = str(args.listener_id)
        listener = proxy.get_listener(listener_id)
        _owned(listener, project, listener_id)
        lb_id = _listener_parent(listener)
        deps.append(f"octavia-listener:{listener_id}")
    else:
        lb_id = str(args.load_balancer_id)
        attrs["loadbalancer_id"] = lb_id  # Pool uses the wire spelling as its SDK property.
    lb = _lb(proxy, project, lb_id, active=True)
    deps.append(f"octavia-load-balancer:{lb_id}")
    return _create_plan(
        "pool",
        project,
        lb,
        deps,
        attrs,
        partial(proxy.create_pool, **attrs),
        partial(_require_parent, actual=partial(_parent_id, field="loadbalancers"), expected=lb_id),
    )


def _prepare_pool_delete(conn: Any, project: str, args: PoolArguments) -> _Plan:
    proxy = conn.load_balancer
    identifier = str(args.pool_id)
    pool, lb_id = _pool(proxy, project, identifier)
    deps = [f"octavia-load-balancer:{lb_id}"]
    if _links(pool, "members"):
        raise ValueError("Octavia pool must have no members before deletion")
    monitor = _field(pool, "health_monitor_id") or _field(pool, "healthmonitor_id")
    if monitor is not None:
        raise ValueError("Octavia pool must have no health monitor before deletion")
    deps.extend(sorted(f"octavia-listener:{_id(_field(item, 'id'))}" for item in _links(pool, "listeners")))
    _lb(proxy, project, lb_id, active=True)
    return _delete_plan(
        "pool",
        identifier,
        pool,
        deps,
        partial(proxy.delete_pool, identifier, ignore_missing=False),
        estimated_effect="Request deletion of one Octavia pool and clear its listener references",
    )


def _prepare_member_create(conn: Any, project: str, args: MemberCreateArguments) -> _Plan:
    proxy = conn.load_balancer
    pool_id = str(args.pool_id)
    _, lb_id = _pool(proxy, project, pool_id)
    deps = [f"octavia-load-balancer:{lb_id}", f"octavia-pool:{pool_id}"]
    if args.subnet_id is not None:
        deps.extend(_subnet(conn, project, str(args.subnet_id)))
    lb = _lb(proxy, project, lb_id, active=True)
    attrs = args.model_dump(mode="json", exclude={"project_id", "pool_id"}, exclude_none=True)
    return _create_plan(
        "member",
        project,
        lb,
        deps,
        attrs,
        partial(proxy.create_member, pool_id, **attrs),
        partial(_member_id, project=project, pool_id=pool_id),
    )


def _prepare_member_delete(conn: Any, project: str, args: MemberDeleteArguments) -> _Plan:
    proxy = conn.load_balancer
    pool_id, identifier = str(args.pool_id), str(args.member_id)
    _, lb_id = _pool(proxy, project, pool_id)
    member = proxy.get_member(identifier, pool_id)
    _member_id(member, project, pool_id, identifier)
    _lb(proxy, project, lb_id, active=True)
    return _delete_plan(
        "member",
        identifier,
        member,
        [f"octavia-load-balancer:{lb_id}", f"octavia-pool:{pool_id}"],
        partial(proxy.delete_member, identifier, pool_id, ignore_missing=False),
    )


def _monitor_parent(monitor: Any) -> str:
    return _parent_id(monitor, "pools", "pool_id")


def _prepare_monitor_create(conn: Any, project: str, args: HealthMonitorCreateArguments) -> _Plan:
    proxy = conn.load_balancer
    pool_id = str(args.pool_id)
    _, lb_id = _pool(proxy, project, pool_id)
    lb = _lb(proxy, project, lb_id, active=True)
    attrs = args.model_dump(mode="json", exclude={"project_id"}, exclude_none=True)
    return _create_plan(
        "health-monitor",
        project,
        lb,
        [f"octavia-load-balancer:{lb_id}", f"octavia-pool:{pool_id}"],
        attrs,
        partial(proxy.create_health_monitor, **attrs),
        partial(_require_parent, actual=_monitor_parent, expected=pool_id),
    )


def _prepare_monitor_delete(conn: Any, project: str, args: HealthMonitorDeleteArguments) -> _Plan:
    proxy = conn.load_balancer
    identifier = str(args.health_monitor_id)
    monitor = proxy.get_health_monitor(identifier)
    _owned(monitor, project, identifier)
    pool_id = _monitor_parent(monitor)
    _, lb_id = _pool(proxy, project, pool_id)
    _lb(proxy, project, lb_id, active=True)
    return _delete_plan(
        "health-monitor",
        identifier,
        monitor,
        [f"octavia-load-balancer:{lb_id}", f"octavia-pool:{pool_id}"],
        partial(proxy.delete_health_monitor, identifier, ignore_missing=False),
    )


def _read[Args: McpDomainArguments, Result: McpDomainOutput](
    name: str,
    description: str,
    arguments: type[Args],
    output: type[Result],
    read: Callable[[Any, str, Args], Result],
    *,
    is_list: bool = False,
) -> RegistryEntry:
    async def handler(context: ConsumerCloudContext, args: Args) -> Result:
        return await _call(context, read, args)

    return RegistryEntry(
        name=f"afterglow_load_balancer_{name}",
        description=description,
        arguments=arguments,
        output=output,
        minimum_scope="mcp:read",
        effect="read",
        service_flag=None,
        timeout_seconds=15,
        result_max_bytes=(128 if is_list else 16) * 1024,
        handler=handler,
    )


def _write[Args: McpDomainArguments](
    name: str,
    description: str,
    arguments: type[Args],
    prepare: Callable[[Any, str, Args], _Plan],
    *,
    action: _Transition,
) -> RegistryEntry:
    def make_preview(conn: Any, project: str, args: Args) -> McpMutationPreview:
        return prepare(conn, project, args).preview(project, action)

    def execute(conn: Any, project: str, args: Args) -> ResourceOutput:
        plan = prepare(conn, project, args)
        check_mutation_dispatch()
        return plan.apply()

    async def preview(context: ConsumerCloudContext, args: Args) -> McpMutationPreview:
        return await _call(context, make_preview, args)

    async def handler(context: ConsumerCloudContext, args: Args) -> ResourceOutput:
        return await _call(context, execute, args)

    destructive = action == "delete"
    return RegistryEntry(
        name=f"afterglow_load_balancer_{name}",
        description=description,
        arguments=arguments,
        output=DeleteOutput if destructive else ResourceOutput,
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
    _read(
        "list",
        "List Octavia load balancers owned by the selected project.",
        ListArguments,
        LoadBalancerListOutput,
        _list_load_balancers,
        is_list=True,
    ),
    _read(
        "get",
        "Get an owned Octavia load balancer's VIP, status, listener IDs, and pool IDs.",
        LoadBalancerArguments,
        LoadBalancerDetailOutput,
        _get_load_balancer,
    ),
    _write(
        "create",
        "Create an Octavia load balancer on an owned or explicitly shared Neutron VIP subnet.",
        LoadBalancerCreateArguments,
        _prepare_lb_create,
        action="create",
    ),
    _write(
        "delete",
        "Delete an owned Octavia load balancer with no listeners or pools without cascading.",
        LoadBalancerArguments,
        _prepare_lb_delete,
        action="delete",
    ),
    _write(
        "listener_create",
        "Create an Octavia listener on an owned load balancer with an optional default pool.",
        ListenerCreateArguments,
        _prepare_listener_create,
        action="create",
    ),
    _write(
        "listener_delete",
        "Delete an Octavia listener without L7 policies from an owned load balancer.",
        ListenerDeleteArguments,
        _prepare_listener_delete,
        action="delete",
    ),
    _write(
        "pool_create",
        "Create an Octavia backend pool on an owned load balancer or listener.",
        PoolCreateArguments,
        _prepare_pool_create,
        action="create",
    ),
    _write(
        "pool_delete",
        "Delete an Octavia pool with no members or health monitor from an owned load balancer.",
        PoolArguments,
        _prepare_pool_delete,
        action="delete",
    ),
    _read(
        "member_list",
        "List Octavia backend members in a pool on an owned load balancer.",
        MemberListArguments,
        MemberListOutput,
        _list_members,
        is_list=True,
    ),
    _write(
        "member_create",
        "Create an Octavia backend member in a pool on an owned load balancer.",
        MemberCreateArguments,
        _prepare_member_create,
        action="create",
    ),
    _write(
        "member_delete",
        "Delete an Octavia backend member from a pool on an owned load balancer.",
        MemberDeleteArguments,
        _prepare_member_delete,
        action="delete",
    ),
    _write(
        "health_monitor_create",
        "Create an Octavia health monitor for a pool on an owned load balancer.",
        HealthMonitorCreateArguments,
        _prepare_monitor_create,
        action="create",
    ),
    _write(
        "health_monitor_delete",
        "Delete an Octavia health monitor from a pool on an owned load balancer.",
        HealthMonitorDeleteArguments,
        _prepare_monitor_delete,
        action="delete",
    ),
)
