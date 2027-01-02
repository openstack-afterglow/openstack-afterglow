from __future__ import annotations

from contextlib import asynccontextmanager
from functools import partial
from types import SimpleNamespace
from uuid import UUID

import pytest
from keystoneauth1.exceptions import catalog
from openstack import exceptions as sdk_exceptions
from openstack.load_balancer.v2.health_monitor import HealthMonitor
from openstack.load_balancer.v2.listener import Listener
from openstack.load_balancer.v2.load_balancer import LoadBalancer
from openstack.load_balancer.v2.member import Member
from openstack.load_balancer.v2.pool import Pool
from pydantic import ValidationError

from app.services.mcp_control_plane import tools_load_balancer as tools
from app.services.mcp_control_plane.registry_types import ConsumerCloudContext

PROJECT = "project-a"
FOREIGN = "project-b"
LB, LISTENER, POOL, MEMBER, MONITOR, SUBNET, NETWORK, OTHER = (str(UUID(int=i)) for i in range(1, 9))
SECRET = "http://operator:credential@not-a-public.example"
PREFIX = "afterglow_load_balancer_"
ENTRIES = {entry.name.removeprefix(PREFIX): entry for entry in tools.ENTRIES}
READ_CASES = [
    ("list", {}, "lb"),
    ("get", {"load_balancer_id": LB}, "lb"),
    ("member_list", {"pool_id": POOL}, "member"),
]
WRITE_CASES = [
    ("create", {"name": "ingress", "vip_subnet_id": SUBNET}, "subnet", "load_balancer", LB),
    ("delete", {"load_balancer_id": LB}, "lb", "load_balancer", LB),
    (
        "listener_create",
        {"load_balancer_id": LB, "protocol": "HTTP", "protocol_port": 80, "default_pool_id": POOL},
        "pool",
        "listener",
        LISTENER,
    ),
    ("listener_delete", {"listener_id": LISTENER}, "listener", "listener", LISTENER),
    ("pool_create", {"load_balancer_id": LB, "protocol": "TCP"}, "lb", "pool", POOL),
    (
        "pool_create",
        {"listener_id": LISTENER, "protocol": "TCP", "lb_algorithm": "SOURCE_IP"},
        "listener",
        "pool",
        POOL,
    ),
    ("pool_delete", {"pool_id": POOL}, "pool", "pool", POOL),
    (
        "member_create",
        {"pool_id": POOL, "address": "2001:0db8::10", "protocol_port": 8080, "weight": 0, "subnet_id": SUBNET},
        "subnet",
        "member",
        MEMBER,
    ),
    ("member_delete", {"pool_id": POOL, "member_id": MEMBER}, "member", "member", MEMBER),
    (
        "health_monitor_create",
        {"pool_id": POOL, "type": "HTTP", "delay": 10, "timeout": 6, "max_retries": 2, "url_path": "/ready"},
        "pool",
        "health_monitor",
        MONITOR,
    ),
    ("health_monitor_delete", {"health_monitor_id": MONITOR}, "monitor", "health_monitor", MONITOR),
]


@pytest.fixture
def cloud(monkeypatch):
    def cloud_record(identifier, **fields):
        return {
            "id": identifier,
            "project_id": PROJECT,
            "provisioning_status": "ACTIVE",
            "operating_status": "ONLINE",
            "name": "example",
            "description": SECRET,
            "tags": [SECRET],
            **fields,
        }

    records = {
        "lb": cloud_record(LB, listeners=[], pools=[], vip_subnet_id=SUBNET, vip_address="192.0.2.20"),
        "listener": cloud_record(LISTENER, loadbalancers=[{"id": LB}], l7policies=[], default_tls_container_ref=SECRET),
        "pool": cloud_record(POOL, loadbalancers=[{"id": LB}], listeners=[], members=[], ca_tls_container_ref=SECRET),
        "member": cloud_record(MEMBER, address="192.0.2.21", protocol_port=8080, weight=1, subnet_id=SUBNET),
        "monitor": cloud_record(MONITOR, pools=[{"id": POOL}], url_path=SECRET),
        "subnet": {"id": SUBNET, "project_id": PROJECT, "network_id": NETWORK},
        "network": {"id": NETWORK, "project_id": FOREIGN, "shared": False},
    }
    events = []
    counted = []
    state = SimpleNamespace(records=records, events=events, counted=counted, list_size=1, create_override={})

    def get(key, cls, identifier, **uri):
        events.append(("read", key, identifier))
        if key == "member" and uri["pool_id"] != POOL:
            raise sdk_exceptions.ResourceNotFound(SECRET)
        return cls.existing(**{**records[key], **uri})

    def listing(key, cls, **query):
        events.append(("list", key, query))
        for n in range(state.list_size):
            counted.append(n)
            yield cls.existing(**{**records[key], **({"id": str(UUID(int=100 + n))} if n else {})})

    def create(key, cls, *positional, **kwargs):
        assert events[-1] == ("dispatch",)
        events.append(("create", key, positional, kwargs))
        return cls.existing(**{**records[key], "provisioning_status": "PENDING_CREATE", **state.create_override})

    def delete(key, *positional, **kwargs):
        assert events[-1] == ("dispatch",)
        events.append(("delete", key, positional, kwargs))

    octavia = SimpleNamespace(
        load_balancers=lambda **kwargs: listing("lb", LoadBalancer, **kwargs),
        members=lambda pool, **kwargs: listing("member", Member, pool_id=pool, **kwargs),
        get_load_balancer=lambda ident: get("lb", LoadBalancer, ident),
        get_listener=lambda ident: get("listener", Listener, ident),
        get_pool=lambda ident: get("pool", Pool, ident),
        get_member=lambda ident, pool: get("member", Member, ident, pool_id=pool),
        get_health_monitor=lambda ident: get("monitor", HealthMonitor, ident),
    )
    for kind, key, cls in (
        ("load_balancer", "lb", LoadBalancer),
        ("listener", "listener", Listener),
        ("pool", "pool", Pool),
        ("member", "member", Member),
        ("health_monitor", "monitor", HealthMonitor),
    ):
        setattr(octavia, f"create_{kind}", partial(create, key, cls))
        setattr(octavia, f"delete_{kind}", partial(delete, key))

    def neutron_read(key, identifier):
        events.append(("read", key, identifier))
        return records[key].copy()

    @asynccontextmanager
    async def connection(context):
        yield SimpleNamespace(
            load_balancer=octavia,
            network=SimpleNamespace(
                get_subnet=lambda ident: neutron_read("subnet", ident),
                get_network=lambda ident: neutron_read("network", ident),
            ),
        )

    monkeypatch.setattr(ConsumerCloudContext, "openstack_connection", connection)
    monkeypatch.setattr(tools, "check_mutation_dispatch", lambda: events.append(("dispatch",)))
    state.context = ConsumerCloudContext(principal=SimpleNamespace(project_id=PROJECT))
    state.octavia = octavia
    return state


def _bind(name, attrs):
    entry = ENTRIES[name]
    return entry, entry.arguments.model_validate(attrs)


def test_registry_contract():
    assert len(tools.ENTRIES) == 13
    assert set(ENTRIES) == {case[0] for case in READ_CASES + WRITE_CASES}
    for name, entry in ENTRIES.items():
        assert entry.name == PREFIX + name
        assert "Octavia" in entry.description
        assert entry.service_flag is None
        if name in {case[0] for case in READ_CASES}:
            assert (entry.minimum_scope, entry.effect, entry.operation) == ("mcp:read", "read", "read")
            assert entry.preview_builder is None
            assert entry.timeout_seconds == 15
            assert entry.result_max_bytes == (128 if name.endswith("list") else 16) * 1024
        else:
            operation = "create" if name.endswith("create") else "update"
            assert (entry.minimum_scope, entry.effect, entry.operation) == ("mcp:write", "external_mutation", operation)
            assert entry.preview_builder is not None
            assert entry.timeout_seconds == 30
            assert entry.result_max_bytes == 64 * 1024
        assert entry.destructive is name.endswith("delete")


@pytest.mark.asyncio
@pytest.mark.parametrize("name, attrs, foreign_key", READ_CASES)
async def test_read_output_and_foreign_target(name, attrs, foreign_key, cloud):
    cloud.records["lb"].update(listeners=[{"id": LISTENER, "private_key": SECRET}], pools=[{"id": POOL}])
    entry, args = _bind(name, attrs)
    result = await entry.handler(cloud.context, args)
    assert isinstance(result, entry.output)
    if name == "list":
        assert result.load_balancers[0].id == LB
        assert result.load_balancers[0].vip_address == "192.0.2.20"
    elif name == "get":
        assert (result.id, result.vip_address, result.vip_subnet_id) == (LB, "192.0.2.20", SUBNET)
        assert (result.provisioning_status, result.operating_status) == ("ACTIVE", "ONLINE")
        assert (result.listeners, result.pools) == ([LISTENER], [POOL])
    else:
        assert [(m.id, m.address, m.protocol_port, m.weight) for m in result.members] == [
            (MEMBER, "192.0.2.21", 8080, 1)
        ]
    assert SECRET not in result.model_dump_json()
    assert "description" not in result.model_dump_json()
    cloud.records[foreign_key]["project_id"] = FOREIGN
    with pytest.raises(ValueError, match="ownership") as caught:
        await entry.handler(cloud.context, args)
    assert SECRET not in str(caught.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("name, attrs, foreign_key, kind, resource_id", WRITE_CASES)
async def test_mutation_previews_then_independently_dispatches(name, attrs, foreign_key, kind, resource_id, cloud):
    entry, args = _bind(name, attrs)
    preview = await entry.preview_builder(cloud.context, args)
    assert preview == await entry.preview_builder(cloud.context, args)
    assert preview.destructive is entry.destructive
    assert preview.intended_transition == ("delete" if entry.destructive else "create")
    assert len(bytes.fromhex(preview.fingerprint)) == 32
    assert SECRET not in preview.model_dump_json()
    reads = cloud.events[:]
    assert reads and all(event[0] == "read" for event in reads)
    cloud.events.clear()
    result = await entry.handler(cloud.context, args)
    assert isinstance(result, entry.output)
    assert result.id == resource_id
    assert SECRET not in result.model_dump_json()
    assert cloud.events[:-2] == reads[: len(reads) // 2]
    action, key, positional, native = cloud.events[-1]
    assert (action, key) == (
        preview.intended_transition,
        {
            "load_balancer": "lb",
            "health_monitor": "monitor",
        }.get(kind, kind),
    )
    assert "project_id" not in native
    if entry.destructive:
        assert result.requested_action == "delete"
        assert positional == ((resource_id, POOL) if name == "member_delete" else (resource_id,))
        assert native == (
            {"ignore_missing": False, "cascade": False} if name == "delete" else {"ignore_missing": False}
        )
    else:
        assert result.provisioning_status == "PENDING_CREATE"
        expected = {**attrs}
        if kind == "pool" and "load_balancer_id" in expected:
            expected["loadbalancer_id"] = expected.pop("load_balancer_id")
        if kind == "pool":
            expected.setdefault("lb_algorithm", "ROUND_ROBIN")
        if kind == "member":
            assert positional == (expected.pop("pool_id"),)
            expected["address"] = "2001:db8::10"
        else:
            assert positional == ()
        assert native == expected
    cloud.events.clear()
    cloud.records[foreign_key]["project_id"] = FOREIGN
    for call in (entry.preview_builder, entry.handler):
        with pytest.raises(ValueError, match="ownership"):
            await call(cloud.context, args)
    assert all(event[0] == "read" for event in cloud.events)


@pytest.mark.asyncio
@pytest.mark.parametrize("name, attrs", [(name, attrs) for name, attrs, *_ in WRITE_CASES if name != "create"])
@pytest.mark.parametrize("status", ["PENDING_UPDATE", "ERROR"])
async def test_mutation_requires_active_parent(name, attrs, status, cloud):
    entry, args = _bind(name, attrs)
    cloud.records["lb"]["provisioning_status"] = status
    for call in (entry.preview_builder, entry.handler):
        with pytest.raises(ValueError, match="provisioning status must be ACTIVE"):
            await call(cloud.context, args)
    assert all(event[0] == "read" for event in cloud.events)


@pytest.mark.asyncio
@pytest.mark.parametrize("name, attrs", [(name, attrs) for name, attrs, *_ in WRITE_CASES if name != "create"])
async def test_foreign_load_balancer_blocks_even_owned_children(name, attrs, cloud):
    entry, args = _bind(name, attrs)
    cloud.records["lb"]["project_id"] = FOREIGN
    for call in (entry.preview_builder, entry.handler):
        with pytest.raises(ValueError, match="ownership"):
            await call(cloud.context, args)
    assert all(event[0] == "read" for event in cloud.events)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name, attrs, key, field, value, error",
    [
        ("delete", {"load_balancer_id": LB}, "lb", "listeners", [{"id": LISTENER}], "listeners or pools"),
        ("delete", {"load_balancer_id": LB}, "lb", "pools", [{"id": POOL}], "listeners or pools"),
        ("delete", {"load_balancer_id": LB}, "lb", "pools", None, "relationships"),
        ("listener_delete", {"listener_id": LISTENER}, "listener", "l7policies", [{"id": OTHER}], "L7 policies"),
        ("pool_delete", {"pool_id": POOL}, "pool", "members", [{"id": MEMBER}], "no members"),
        ("pool_delete", {"pool_id": POOL}, "pool", "healthmonitor_id", MONITOR, "no health monitor"),
        ("member_delete", {"pool_id": POOL, "member_id": MEMBER}, "member", "id", OTHER, "identity"),
        ("member_list", {"pool_id": POOL}, "pool", "loadbalancers", [], "parent relationship"),
        (
            "listener_create",
            {"load_balancer_id": LB, "default_pool_id": POOL, "protocol": "TCP", "protocol_port": 80},
            "pool",
            "loadbalancers",
            [{"id": OTHER}],
            "same load balancer",
        ),
        ("health_monitor_delete", {"health_monitor_id": MONITOR}, "monitor", "pools", [{"id": OTHER}], "identity"),
    ],
)
async def test_relationship_and_empty_delete_guards(name, attrs, key, field, value, error, cloud):
    entry, args = _bind(name, attrs)
    if entry.preview_builder is not None:
        await entry.preview_builder(cloud.context, args)
    cloud.records[key][field] = value
    for call in filter(None, (entry.preview_builder, entry.handler)):
        with pytest.raises(ValueError, match=error):
            await call(cloud.context, args)
    assert all(event[0] == "read" for event in cloud.events)


@pytest.mark.asyncio
async def test_shared_vip_requires_explicit_neutron_share_and_matching_owner(cloud):
    entry, args = _bind("create", {"name": "shared", "vip_subnet_id": SUBNET})
    cloud.records["subnet"]["project_id"] = FOREIGN
    cloud.records["network"]["shared"] = True
    preview = await entry.preview_builder(cloud.context, args)
    assert preview.dependent_resources == [f"neutron-subnet:{SUBNET}", f"neutron-network:{NETWORK}"]
    assert (await entry.handler(cloud.context, args)).id == LB
    cloud.records["subnet"]["project_id"] = "different-project"
    with pytest.raises(ValueError, match="shared visibility"):
        await entry.handler(cloud.context, args)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name, attrs, query",
    [
        ("list", {}, {"project_id": PROJECT, "limit": 50}),
        ("member_list", {"pool_id": POOL, "limit": 100}, {"pool_id": POOL, "limit": 100}),
    ],
)
async def test_provider_list_consumption_is_bounded(name, attrs, query, cloud):
    cloud.list_size = 101
    entry, args = _bind(name, attrs)
    result = await entry.handler(cloud.context, args)
    assert len(next(iter(result.model_dump().values()))) == query["limit"]
    assert len(cloud.counted) == query["limit"]
    assert cloud.events[-1][2] == query


@pytest.mark.asyncio
async def test_get_reports_truncated_native_relationships(cloud):
    cloud.records["lb"]["listeners"] = [{"id": str(UUID(int=i))} for i in range(100, 201)]
    entry, args = _bind("get", {"load_balancer_id": LB})
    result = await entry.handler(cloud.context, args)
    assert len(result.listeners) == 100
    assert result.listeners_truncated and not result.pools_truncated


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "exception_type, error",
    [
        (sdk_exceptions.EndpointNotFound, "Octavia is unavailable for this project"),
        (catalog.EndpointNotFound, "Octavia is unavailable for this project"),
        (sdk_exceptions.ForbiddenException, "Octavia could not complete the request"),
    ],
)
async def test_provider_errors_are_redacted(exception_type, error, cloud):
    def denied(_):
        raise exception_type(SECRET)

    cloud.octavia.get_load_balancer = denied
    entry, args = _bind("get", {"load_balancer_id": LB})
    with pytest.raises(ValueError) as caught:
        await entry.handler(cloud.context, args)
    assert str(caught.value) == error


@pytest.mark.asyncio
async def test_preview_fingerprint_binds_transition_attributes(cloud):
    entry, args = _bind("listener_create", {"load_balancer_id": LB, "protocol": "HTTP", "protocol_port": 80})
    original = await entry.preview_builder(cloud.context, args)
    updated = await entry.preview_builder(cloud.context, args.model_copy(update={"protocol_port": 81}))
    assert original.fingerprint != updated.fingerprint


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "override, error", [({"project_id": FOREIGN}, "ownership"), ({"loadbalancers": [{"id": OTHER}]}, "relationship")]
)
async def test_mutation_never_returns_unverified_created_child(override, error, cloud):
    entry, args = _bind("pool_create", {"load_balancer_id": LB, "protocol": "TCP"})
    cloud.create_override = override
    with pytest.raises(ValueError, match=error):
        await entry.handler(cloud.context, args)
    assert sum(event[0] == "create" for event in cloud.events) == 1


@pytest.mark.parametrize(
    "name, attrs",
    [
        ("list", {"limit": 101}),
        ("member_list", {"pool_id": POOL, "limit": "20"}),
        ("get", {"load_balancer_id": "not-a-uuid"}),
        ("create", {"vip_subnet_id": SUBNET, "name": "a\nb"}),
        ("create", {"vip_subnet_id": SUBNET, "name": "x" * 256}),
        ("delete", {"load_balancer_id": LB, "cascade": True}),
        ("listener_create", {"load_balancer_id": LB, "protocol": "TERMINATED_HTTPS", "protocol_port": 42}),
        ("listener_create", {"load_balancer_id": LB, "protocol": "HTTP", "protocol_port": 65536}),
        ("pool_create", {"listener_id": LISTENER, "load_balancer_id": LB, "protocol": "HTTP"}),
        ("pool_create", {"listener_id": LISTENER, "protocol": "TCP", "lb_algorithm": "INVALID"}),
        ("member_create", {"pool_id": POOL, "address": "nothost.example", "protocol_port": 1}),
        ("member_create", {"pool_id": POOL, "address": "fe80::1%en0", "protocol_port": 1}),
        ("member_create", {"pool_id": POOL, "address": "192.0.2.23", "protocol_port": 1, "weight": 257}),
        ("health_monitor_create", {"pool_id": POOL, "delay": 5, "timeout": 6}),
        ("health_monitor_create", {"pool_id": POOL, "max_retries": 11}),
        ("health_monitor_create", {"pool_id": POOL, "type": "TCP", "url_path": "/ready"}),
        ("health_monitor_create", {"pool_id": POOL, "type": "HTTP", "url_path": "//not-a-path.example"}),
        ("health_monitor_create", {"pool_id": POOL, "type": "HTTP", "url_path": "https://not-a-path.example"}),
    ],
)
def test_strict_inputs(name, attrs):
    with pytest.raises(ValidationError):
        _bind(name, attrs)
