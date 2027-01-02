from __future__ import annotations

from contextlib import asynccontextmanager
from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID

import pytest
from keystoneauth1.exceptions import EndpointNotFound
from openstack.exceptions import ForbiddenException
from openstack.network.v2.floating_ip import FloatingIP
from openstack.network.v2.port import Port
from openstack.network.v2.router import Router
from openstack.network.v2.security_group_rule import SecurityGroupRule
from pydantic import ValidationError

from app.services.mcp_control_plane.registry_types import ConsumerCloudContext
from app.services.mcp_control_plane.tools_network_routing import ENTRIES, RouterInterfacesAttachedError


def uid(value):
    return str(UUID(int=value))


PROJECT, FOREIGN, ROUTER, EXT, SUBNET, PORT, FIP, GROUP, RULE, REMOTE, INTERFACE, GATEWAY = map(uid, range(1, 13))
FIXED_IP = "192.0.2.42"
SECRET = "private-provider-value"
ENTRIES_BY_NAME = {entry.name.removeprefix("afterglow_"): entry for entry in ENTRIES}
ROUTER_ARGS = {"router_id": ROUTER}
GATEWAY_ARGS = {"external_network_id": EXT}
INTERFACE_ARGS = {**ROUTER_ARGS, "subnet_id": SUBNET}
FIP_ARGS = {"floating_ip_id": FIP}
GROUP_ARGS = {"security_group_id": GROUP}
RULE_ARGS = {"rule_id": RULE}
CREATE_RULE_ARGS = {
    **GROUP_ARGS,
    "direction": "ingress",
    "ethertype": "IPv4",
    "protocol": "tcp",
    "port_range_min": 443,
    "port_range_max": 444,
    "remote_group_id": REMOTE,
}


class Neutron:
    def __init__(self):
        self.records = {
            "routers": {ROUTER: dict(name="edge", status="ACTIVE", admin_state_up=True, external_gateway_info=None)},
            "networks": {EXT: {"project_id": FOREIGN, "router:external": True}},
            "subnets": {SUBNET: {}},
            "ports": {
                PORT: dict(
                    device_id="",
                    device_owner="",
                    security_groups=[],
                    fixed_ips=[{"ip_address": FIXED_IP, "subnet_id": SUBNET}],
                )
            },
            "floatingips": {
                FIP: dict(floating_network_id=EXT, floating_ip_address="203.0.113.40", status="DOWN", port_id=None)
            },
            "security-groups": {GROUP: dict(name="web", description="Web access"), REMOTE: dict(name="clients")},
            "security-group-rules": {
                RULE: dict(
                    security_group_id=GROUP,
                    direction="egress",
                    ethertype="IPv6",
                    protocol=None,
                    remote_ip_prefix="::/0",
                )
            },
        }
        for collection in self.records.values():
            for resource_id, resource in collection.items():
                resource.setdefault("project_id", PROJECT)
                resource.update(id=resource_id, token=SECRET)
        self.writes = []
        self.queries = []
        self.yields = []
        self.created_owner = PROJECT
        self.computes = {}

    def get(self, path, **kwargs):
        collection, resource_id = path.strip("/").split("/")
        key = {"security-groups": "security_group", "security-group-rules": "security_group_rule"}.get(
            collection, collection[:-1]
        )
        resource = self.records[collection].get(resource_id)
        return SimpleNamespace(status_code=200 if resource else 404, json=lambda: {key: deepcopy(resource)})

    def _list(self, collection, model, **query):
        self.queries.append((collection, query))
        for resource in self.records[collection].values():
            # Honor relationship filters but deliberately ignore ownership and limit.
            if any(resource.get(key) != query[key] for key in ("security_group_id", "device_id") if key in query):
                continue
            self.yields.append(resource["id"])
            yield model.existing(**deepcopy(resource))

    def routers(self, **query):
        return self._list("routers", Router, **query)

    def ips(self, **query):
        return self._list("floatingips", FloatingIP, **query)

    def ports(self, **query):
        return self._list("ports", Port, **query)

    def security_group_rules(self, **query):
        return self._list("security-group-rules", SecurityGroupRule, **query)

    def interface(self, *, owner="network:router_interface", subnet=SUBNET, port_id=INTERFACE):
        self.records["ports"][port_id] = dict(
            id=port_id,
            project_id=PROJECT,
            device_id=ROUTER,
            device_owner=owner,
            security_groups=[],
            fixed_ips=[{"ip_address": FIXED_IP, "subnet_id": subnet}],
        )

    def _create(self, name, collection, /, **attrs):
        resource_id = uid(100 + len(self.writes))
        self.writes.append((name, attrs))
        self.records[collection][resource_id] = dict(attrs, id=resource_id, project_id=self.created_owner, token=SECRET)
        # Only the server-side reread can prove this resource's ownership.
        return SimpleNamespace(id=resource_id, project_id=PROJECT)

    def _update(self, name, collection, resource_id, /, **attrs):
        self.writes.append((name, attrs))
        self.records[collection][resource_id].update(attrs)

    def _delete(self, name, collection, resource_id, ignore_missing):
        assert not ignore_missing
        self.writes.append((name, resource_id))
        del self.records[collection][resource_id]

    def create_router(self, **attrs):
        return self._create("router_create", "routers", status="ACTIVE", admin_state_up=True, **attrs)

    def update_router(self, resource_id, **attrs):
        if "is_admin_state_up" in attrs:
            attrs["admin_state_up"] = attrs.pop("is_admin_state_up")
        self._update("router_update", "routers", resource_id, **attrs)

    def delete_router(self, resource_id, *, ignore_missing):
        self._delete("router_delete", "routers", resource_id, ignore_missing)

    def add_interface_to_router(self, resource_id, *, subnet_id):
        assert resource_id == ROUTER
        self.writes.append(("router_interface_add", subnet_id))
        self.interface(subnet=subnet_id)

    def remove_interface_from_router(self, resource_id, *, subnet_id):
        assert resource_id == ROUTER
        self.writes.append(("router_interface_remove", subnet_id))
        del self.records["ports"][INTERFACE]

    def create_ip(self, **attrs):
        return self._create("floating_ip_create", "floatingips", floating_ip_address="203.0.113.41", **attrs)

    def update_ip(self, resource_id, *, port_id, fixed_ip_address=None):
        action = "associate" if port_id else "disassociate"
        self._update(
            f"floating_ip_{action}", "floatingips", resource_id, port_id=port_id, fixed_ip_address=fixed_ip_address
        )

    def delete_ip(self, resource_id, *, ignore_missing):
        self._delete("floating_ip_delete", "floatingips", resource_id, ignore_missing)

    def create_security_group(self, **attrs):
        return self._create("security_group_create", "security-groups", **attrs)

    def delete_security_group(self, group_id, *, ignore_missing):
        self._delete("security_group_delete", "security-groups", group_id, ignore_missing)

    def create_security_group_rule(self, *, ether_type, **attrs):
        return self._create("security_group_rule_create", "security-group-rules", ethertype=ether_type, **attrs)

    def delete_security_group_rule(self, resource_id, *, ignore_missing):
        self._delete("security_group_rule_delete", "security-group-rules", resource_id, ignore_missing)


@pytest.fixture
def cloud(monkeypatch):
    network = Neutron()
    context = ConsumerCloudContext(SimpleNamespace(project_id=PROJECT))

    @asynccontextmanager
    async def connection(self):
        assert self.project_id == PROJECT
        yield SimpleNamespace(network=network, compute=SimpleNamespace(get_server=network.computes.__getitem__))

    monkeypatch.setattr(ConsumerCloudContext, "openstack_connection", connection)
    return context, network


def _arguments(name, values):
    entry = ENTRIES_BY_NAME[name]
    return entry, entry.arguments.model_validate(values)


async def _invoke(cloud, name, values, *, preview=False):
    entry, args = _arguments(name, values)
    if preview:
        assert entry.preview_builder is not None
        return await entry.preview_builder(cloud[0], args)
    result = await entry.handler(cloud[0], args)
    assert isinstance(result, entry.output)
    assert SECRET not in result.model_dump_json()
    assert "token" not in result.model_dump_json()
    return result


READS = {
    "router_list": ({}, "routers"),
    "router_get": (ROUTER_ARGS, "external_gateway_network_id"),
    "floating_ip_list": ({}, "floating_ips"),
    "floating_ip_get": (FIP_ARGS, "floating_ip_address"),
    "security_group_rule_list": (GROUP_ARGS, "rules"),
}
WRITES = {
    "router_create": ({"name": "new-edge", **GATEWAY_ARGS}, {"name": "new-edge", "external_gateway_network_id": EXT}),
    "router_update": (
        {**ROUTER_ARGS, **GATEWAY_ARGS, "name": "renamed", "admin_state_up": False},
        {"name": "renamed", "admin_state_up": False, "external_gateway_network_id": EXT},
    ),
    "router_delete": (ROUTER_ARGS, {"id": ROUTER, "requested_action": "delete"}),
    "router_interface_add": (INTERFACE_ARGS, {"attached": True, **INTERFACE_ARGS}),
    "router_interface_remove": (INTERFACE_ARGS, {"attached": False, **INTERFACE_ARGS}),
    "floating_ip_create": ({**GATEWAY_ARGS, "port_id": PORT}, {"floating_network_id": EXT, "port_id": PORT}),
    "floating_ip_associate": (
        {**FIP_ARGS, "port_id": PORT, "fixed_ip": FIXED_IP},
        {"port_id": PORT, "fixed_ip_address": FIXED_IP},
    ),
    "floating_ip_disassociate": (FIP_ARGS, {"port_id": None, "fixed_ip_address": None}),
    "floating_ip_delete": (FIP_ARGS, {"id": FIP, "requested_action": "delete"}),
    "security_group_create": (
        {"name": "app", "description": "App access"},
        {"name": "app", "description": "App access"},
    ),
    "security_group_delete": (GROUP_ARGS, {"id": GROUP, "requested_action": "delete"}),
    "security_group_rule_create": (CREATE_RULE_ARGS, CREATE_RULE_ARGS),
    "security_group_rule_delete": (RULE_ARGS, {"id": RULE, "requested_action": "delete"}),
}


def test_registry_contract():
    assert len(ENTRIES) == len(ENTRIES_BY_NAME)
    assert set(ENTRIES_BY_NAME) == READS.keys() | WRITES.keys()
    for name, entry in ENTRIES_BY_NAME.items():
        read = name in READS
        assert entry.name == f"afterglow_{name}"
        assert entry.name.startswith(("afterglow_router_", "afterglow_floating_ip_", "afterglow_security_group_"))
        assert entry.operation == ("read" if read else "create" if name.endswith("_create") else "update")
        assert entry.effect == ("read" if read else "external_mutation")
        assert entry.minimum_scope == ("mcp:read" if read else "mcp:write")
        assert entry.destructive == name.endswith("_delete")
        assert (entry.preview_builder is None) == read
        assert entry.service_flag is None and "Neutron" in entry.description
        assert entry.timeout_seconds == (15 if read else 30)
        assert entry.result_max_bytes == (128 if name.endswith("_list") else 16 if read else 64) * 1024
        assert entry.output.model_json_schema()["additionalProperties"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("name", READS)
async def test_read_success(cloud, name):
    values, field = READS[name]
    if name == "router_get":
        cloud[1].records["routers"][ROUTER]["external_gateway_info"] = {"network_id": EXT, "secret": SECRET}
        cloud[1].interface(owner="network:router_interface_distributed")
        cloud[1].interface(owner="network:ha_router_replicated_interface", port_id=uid(71))
        cloud[1].interface(owner="network:router_gateway", subnet=uid(72), port_id=GATEWAY)
    result = await _invoke(cloud, name, values)
    assert getattr(result, field)
    if name == "router_get":
        assert result.external_gateway_network_id == EXT
        assert result.interface_subnet_ids == [SUBNET]
        assert result.admin_state_up is True and result.status == "ACTIVE"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", WRITES)
async def test_mutation_success_and_preview(cloud, name):
    if name == "router_interface_remove":
        cloud[1].interface()
    if name == "floating_ip_disassociate":
        cloud[1].records["floatingips"][FIP].update(port_id=PORT, fixed_ip_address=FIXED_IP)
    values, expected = WRITES[name]
    first = await _invoke(cloud, name, values, preview=True)
    second = await _invoke(cloud, name, values, preview=True)
    assert first == second
    assert len(bytes.fromhex(first.fingerprint)) == 32
    assert first.destructive == name.endswith("_delete")
    assert SECRET not in first.model_dump_json()
    assert not cloud[1].writes
    result = await _invoke(cloud, name, values)
    assert result.model_dump(include=set(expected)) == expected
    assert cloud[1].writes[0][0] == name
    assert len(cloud[1].writes) == 1


FOREIGN_TARGETS = {
    "router_list": ("routers", ROUTER),
    "router_get": ("routers", ROUTER),
    "router_update": ("routers", ROUTER),
    "router_delete": ("routers", ROUTER),
    "router_interface_add": ("subnets", SUBNET),
    "router_interface_remove": ("subnets", SUBNET),
    "floating_ip_list": ("floatingips", FIP),
    "floating_ip_get": ("floatingips", FIP),
    "floating_ip_create": ("ports", PORT),
    "floating_ip_associate": ("ports", PORT),
    "floating_ip_disassociate": ("floatingips", FIP),
    "floating_ip_delete": ("floatingips", FIP),
    "security_group_delete": ("security-groups", GROUP),
    "security_group_rule_list": ("security-groups", GROUP),
    "security_group_rule_create": ("security-groups", REMOTE),
    "security_group_rule_delete": ("security-groups", GROUP),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", FOREIGN_TARGETS)
async def test_foreign_resources_fail_closed(cloud, name):
    collection, resource_id = FOREIGN_TARGETS[name]
    cloud[1].records[collection][resource_id]["project_id"] = FOREIGN
    values = (READS | WRITES)[name][0]
    if name in WRITES:
        with pytest.raises(ValueError, match="ownership"):
            await _invoke(cloud, name, values, preview=True)
    with pytest.raises(ValueError, match="ownership"):
        await _invoke(cloud, name, values)
    assert not cloud[1].writes


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name", ["router_create", "floating_ip_create", "security_group_create", "security_group_rule_create"]
)
async def test_creates_prove_owner_using_native_reread(cloud, name):
    cloud[1].created_owner = FOREIGN
    with pytest.raises(ValueError, match="ownership"):
        await _invoke(cloud, name, WRITES[name][0])
    assert len(cloud[1].writes) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "collection", "field"),
    [
        ("router_list", "routers", "routers"),
        ("floating_ip_list", "floatingips", "floating_ips"),
        ("security_group_rule_list", "security-group-rules", "rules"),
    ],
)
async def test_lists_limit_native_query_and_iteration(cloud, name, collection, field):
    network = cloud[1]
    records = network.records[collection]
    row = next(iter(records.values()))
    records.update({uid(i): dict(row, id=uid(i)) for i in range(200, 303)})
    values = READS[name][0]
    result = await _invoke(cloud, name, values)
    assert len(getattr(result, field)) == 50
    assert len(network.yields) == 50
    assert network.queries[-1] == (
        collection,
        {"limit": 50, **(GROUP_ARGS if field == "rules" else {"project_id": PROJECT})},
    )
    result = await _invoke(cloud, name, {**values, "limit": 100})
    assert len(getattr(result, field)) == 100
    assert len(network.yields) == 150
    with pytest.raises(ValidationError):
        _arguments(name, {**values, "limit": 101})


@pytest.mark.asyncio
async def test_router_gateway_clear_survives_round_trip(cloud):
    cloud[1].records["routers"][ROUTER]["external_gateway_info"] = {"network_id": EXT}
    entry, rename = _arguments("router_update", {**ROUTER_ARGS, "name": "renamed"})
    _, clear = _arguments("router_update", {**ROUTER_ARGS, "name": "renamed", "external_network_id": None})
    assert "external_network_id" not in rename.model_dump(mode="json")
    assert clear.model_dump(mode="json")["external_network_id"] is None
    before = await entry.preview_builder(cloud[0], rename)
    after = await entry.preview_builder(cloud[0], clear)
    assert before.fingerprint != after.fingerprint
    retained = await _invoke(cloud, "router_update", rename.model_dump(mode="json"))
    cleared = await _invoke(cloud, "router_update", clear.model_dump(mode="json"))
    assert retained.external_gateway_network_id == EXT
    assert cleared.external_gateway_network_id is None
    assert cloud[1].writes[-1][1]["external_gateway_info"] == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["router_create", "router_update", "floating_ip_create"])
async def test_gateway_network_requires_explicit_external_flag(cloud, name):
    cloud[1].records["networks"][EXT]["router:external"] = False
    with pytest.raises(ValueError, match="not external"):
        await _invoke(cloud, name, WRITES[name][0], preview=True)
    with pytest.raises(ValueError, match="not external"):
        await _invoke(cloud, name, WRITES[name][0])
    assert not cloud[1].writes


@pytest.mark.asyncio
async def test_router_delete_reports_interfaces_added_after_preview(cloud):
    await _invoke(cloud, "router_delete", ROUTER_ARGS, preview=True)
    cloud[1].interface()
    for preview in (True, False):
        with pytest.raises(RouterInterfacesAttachedError, match=f"attached interface subnets: {SUBNET}"):
            await _invoke(cloud, "router_delete", ROUTER_ARGS, preview=preview)
    assert not cloud[1].writes


@pytest.mark.asyncio
async def test_floating_ip_requires_requested_fixed_ip_on_owned_port(cloud):
    values = {**FIP_ARGS, "port_id": PORT, "fixed_ip": "192.0.2.43"}
    with pytest.raises(ValueError, match="fixed IP does not belong"):
        await _invoke(cloud, "floating_ip_associate", values)
    assert not cloud[1].writes


@pytest.mark.asyncio
async def test_default_security_group_cannot_be_deleted(cloud):
    cloud[1].records["security-groups"][GROUP]["name"] = "default"
    for preview in (True, False):
        with pytest.raises(ValueError, match="default Neutron security group"):
            await _invoke(cloud, "security_group_delete", GROUP_ARGS, preview=preview)
    assert not cloud[1].writes


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["security_group_delete", "security_group_rule_create", "security_group_rule_delete"])
async def test_waygate_security_groups_cannot_be_changed(cloud, name):
    cloud[1].records["security-groups"][GROUP]["name"] = "afterglow-waygate-gateway"
    for preview in (True, False):
        with pytest.raises(ValueError, match="waygate_managed_resource"):
            await _invoke(cloud, name, WRITES[name][0], preview=preview)
    assert not cloud[1].writes


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name", ["floating_ip_create", "floating_ip_associate", "floating_ip_disassociate", "floating_ip_delete"]
)
@pytest.mark.parametrize("waygate", ["server", "security group"])
async def test_waygate_floating_ip_ports_cannot_be_changed(cloud, name, waygate):
    network = cloud[1]
    if name in {"floating_ip_disassociate", "floating_ip_delete"}:
        network.records["floatingips"][FIP]["port_id"] = PORT
    if waygate == "server":
        server_id = uid(135)
        network.records["ports"][PORT].update(device_id=server_id, device_owner="compute:nova")
        network.computes[server_id] = SimpleNamespace(
            metadata={"afterglow_managed": "true", "waygate_type": "gateway", "waygate_server_id": "wg"}
        )
    else:
        network.records["ports"][PORT]["security_groups"] = [GROUP]
        network.records["security-groups"][GROUP]["name"] = "afterglow-waygate-gateway"
    for preview in (True, False):
        with pytest.raises(ValueError, match="waygate_managed_resource"):
            await _invoke(cloud, name, WRITES[name][0], preview=preview)
    assert not network.writes


@pytest.mark.asyncio
async def test_floating_ip_cannot_be_moved_away_from_current_waygate_port(cloud):
    network = cloud[1]
    new_port = uid(139)
    ports = network.records["ports"]
    ports[new_port] = dict(ports[PORT], id=new_port)
    ports[PORT]["security_groups"] = [GROUP]
    network.records["security-groups"][GROUP]["name"] = "afterglow-waygate-gateway"
    network.records["floatingips"][FIP]["port_id"] = PORT
    for preview in (True, False):
        with pytest.raises(ValueError, match="waygate_managed_resource"):
            await _invoke(cloud, "floating_ip_associate", {**FIP_ARGS, "port_id": new_port}, preview=preview)
    assert not network.writes


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("router_update", {**ROUTER_ARGS, "external_network_id": None}),
        ("router_delete", ROUTER_ARGS),
        ("router_interface_remove", INTERFACE_ARGS),
    ],
)
async def test_waygate_router_interface_port_cannot_be_affected(cloud, name, values):
    cloud[1].interface()
    cloud[1].records["ports"][INTERFACE]["security_groups"] = [GROUP]
    cloud[1].records["security-groups"][GROUP]["name"] = "afterglow-waygate-gateway"
    for preview in (True, False):
        with pytest.raises(ValueError, match="waygate_managed_resource"):
            await _invoke(cloud, name, values, preview=preview)
    assert not cloud[1].writes


@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("router_get", {"router_id": "invalid"}),
        ("router_create", {"name": "bad\nname"}),
        ("router_update", ROUTER_ARGS),
        ("router_update", {**ROUTER_ARGS, "admin_state_up": "false"}),
        ("router_update", {**ROUTER_ARGS, "name": None}),
        ("security_group_create", {"name": "x", "description": SECRET, "arbitrary": True}),
        ("floating_ip_associate", {**FIP_ARGS, "port_id": PORT, "fixed_ip": "fe80::1%eth0"}),
        ("security_group_rule_create", {**CREATE_RULE_ARGS, "port_range_min": 0}),
        ("security_group_rule_create", {**CREATE_RULE_ARGS, "port_range_min": 445}),
        ("security_group_rule_create", {**CREATE_RULE_ARGS, "port_range_max": None}),
        ("security_group_rule_create", {**CREATE_RULE_ARGS, "protocol": "icmp"}),
        ("security_group_rule_create", {**CREATE_RULE_ARGS, "protocol": "all"}),
        ("security_group_rule_create", {**CREATE_RULE_ARGS, "remote_ip_prefix": "192.0.2.0/24"}),
        ("security_group_rule_create", {**CREATE_RULE_ARGS, "remote_group_id": None, "remote_ip_prefix": "192.0.2.1"}),
        ("security_group_rule_create", {**CREATE_RULE_ARGS, "remote_group_id": None, "remote_ip_prefix": "::/0"}),
    ],
)
def test_invalid_inputs_never_reach_sdk(name, values):
    with pytest.raises(ValidationError):
        _arguments(name, values)


@pytest.mark.asyncio
@pytest.mark.parametrize(("protocol", "expected"), [("icmp", "ipv6-icmp"), ("any", None)])
async def test_ipv6_rule_protocol_mapping(cloud, protocol, expected):
    values = {
        **GROUP_ARGS,
        "direction": "egress",
        "ethertype": "IPv6",
        "protocol": protocol,
        "remote_ip_prefix": "2001:0DB8::/32",
    }
    result = await _invoke(cloud, "security_group_rule_create", values)
    assert result.protocol == expected
    assert result.ethertype == "IPv6"
    assert result.remote_ip_prefix == "2001:db8::/32"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("exception", "message"),
    [
        (EndpointNotFound(SECRET), "Neutron is unavailable for this project"),
        (ForbiddenException(SECRET), "Neutron request could not be completed"),
    ],
)
async def test_provider_errors_are_safe(cloud, monkeypatch, exception, message):
    def fail(*args, **kwargs):
        raise exception

    monkeypatch.setattr(cloud[1], "get", fail)
    with pytest.raises(ValueError) as error:
        await _invoke(cloud, "router_get", ROUTER_ARGS)
    assert str(error.value) == message
    assert error.value.__cause__ is None
