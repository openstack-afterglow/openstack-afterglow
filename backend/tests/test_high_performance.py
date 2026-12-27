"""The rule for high-performance systems without a GPU, and every path that creates or resizes a server."""

import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from app.models.compute import CreateInstanceRequest, FlavorCapacityInfo, FlavorInfo, InstanceInfo
from app.services import activity, high_performance, resource_policy_store
from app.services.high_performance import DEFAULT, REQUIRED, Policy, qualifies, reservation_required
from tests.flavor_stubs import stub_project_flavors
from tests.test_mcp_compute import create_cloud  # noqa: F401

APP = Path(__file__).parents[1] / "app"
QUOTA = {
    "instances": {"limit": 100, "in_use": 1},
    "cores": {"limit": 1000, "in_use": 8},
    "ram": {"limit": 4_000_000, "in_use": 8192},
}
CREATE = ("/api/v1/instances", "/api/v1/instances/async", "/api/v1/admin/instances/async")
REASON = "Yearly billing run, agreed with the domain manager"


def flavor(vcpus=16, ram_gib=64.0, *, name="cpu.large", fid="hpc", **specs):
    return FlavorInfo(id=fid, name=name, vcpus=vcpus, ram=int(ram_gib * 1024), disk=20, extra_specs=specs)


# ---------------------------------------------------------------------------
# The rule
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "vcpus,ram_mb,expected",
    [
        (12, 32768, False),
        (12, 32769, True),
        (12, 33792, True),
        (11, 32769, False),
        (11, 1_048_576, False),
        (8, 65536, False),
        (64, 32768, False),
        (64, 16384, False),
        (128, 1_048_576, True),
    ],
)
def test_exact_boundaries(vcpus, ram_mb, expected):
    size = FlavorInfo(id="f", name="cpu", vcpus=vcpus, ram=ram_mb, disk=0)
    assert qualifies(size, DEFAULT) is expected
    assert qualifies({"name": "cpu", "vcpus": vcpus, "ram": ram_mb}, DEFAULT) is expected
    assert reservation_required(size, DEFAULT) is expected
    assert reservation_required(size, Policy(enforced=False)) is False


def test_gpu_flavors_are_never_covered():
    assert not qualifies(flavor(64, 512, **{"pci_passthrough:alias": "H100:1"}), DEFAULT)
    assert not qualifies(flavor(64, 512, **{"resources:VGPU": "1"}), DEFAULT)
    # A companion audio function is not a GPU.
    assert qualifies(flavor(64, 512, **{"pci_passthrough:alias": "H100-audio:1"}), DEFAULT)


def test_thresholds_follow_the_settings():
    policy = Policy(min_vcpus=4, over_ram_gib=8)
    assert qualifies(flavor(4, 9), policy)
    assert not qualifies(flavor(4, 8), policy)
    assert not qualifies(flavor(3, 9), policy)


@pytest.mark.parametrize(
    "current,target,expected",
    [
        ((4, 16), (16, 64), True),
        ((32, 128), (16, 64), False),
        ((16, 64), (16, 64), False),
        ((16, 64), (32, 64), True),
        ((16, 64), (16, 128), True),
        ((16, 256), (32, 64), True),
        ((4, 16), (12, 32), False),
    ],
)
def test_resize_is_refused_only_when_it_grows_into_the_rule(current, target, expected):
    assert reservation_required(flavor(*target), DEFAULT, current=flavor(*current)) is expected


def test_the_message_says_what_to_do_instead():
    for text in (high_performance.guidance(flavor(), DEFAULT), high_performance.guidance_en(flavor(), DEFAULT)):
        assert "16 vCPU" in text and "64 GiB" in text and "48" in text and "12" in text and "32 GiB" in text
    assert "상주 인스턴스" in high_performance.guidance(flavor(), DEFAULT)
    assert "resident instance" in high_performance.guidance_en(flavor(), DEFAULT)


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", [high_performance.MIN_VCPUS, high_performance.OVER_RAM_GIB])
def test_threshold_settings_accept_whole_numbers_in_range_only(key):
    check = resource_policy_store._validate_runtime_value
    assert check(key, 24) == 24
    for value in (True, "24", 1.5, -1, 10**6, None):
        with pytest.raises(resource_policy_store.RuntimeSettingValidationError):
            check(key, value)


def test_switch_accepts_booleans_only():
    check = resource_policy_store._validate_runtime_value
    assert check(high_performance.ENFORCE, False) is False
    for value in (0, 1, "false", None):
        with pytest.raises(resource_policy_store.RuntimeSettingValidationError):
            check(high_performance.ENFORCE, value)


def test_settings_show_their_defaults_before_anybody_stores_them():
    shown = {
        key: resource_policy_store._runtime_public(None, spec)
        for key, spec in resource_policy_store.RUNTIME_SETTING_SPECS.items()
    }
    assert [shown[key]["value"] for key in (high_performance.MIN_VCPUS, high_performance.OVER_RAM_GIB)] == [12, 32]
    assert shown[high_performance.ENFORCE]["value"] is True
    assert shown[high_performance.ENFORCE]["state"] == "default"
    assert shown["notion.sync_enabled"]["state"] == "missing"


@pytest.mark.asyncio
async def test_the_settings_api_keeps_numbers_and_booleans_apart(admin_client, monkeypatch):
    store = AsyncMock(return_value={})
    monkeypatch.setattr(resource_policy_store, "set_runtime_setting", store)
    for value in (16, True, False, "text"):
        response = await admin_client.put("/api/v1/admin/runtime-settings/compute.hpc_min_vcpus", json={"value": value})
        assert response.status_code == 200
        assert store.await_args.kwargs["value"] is value or store.await_args.kwargs["value"] == value
        assert type(store.await_args.kwargs["value"]) is type(value)


@pytest.mark.asyncio
async def test_an_outage_keeps_the_last_known_settings(monkeypatch):
    monkeypatch.setattr("app.database.is_db_configured", lambda: True)
    monkeypatch.setattr(high_performance, "_last_known", DEFAULT)
    read = AsyncMock(return_value={high_performance.MIN_VCPUS: 4, high_performance.ENFORCE: False})
    monkeypatch.setattr(resource_policy_store, "get_runtime_settings", read)
    assert await high_performance.load_policy() == Policy(4, 32, False)
    read.side_effect = resource_policy_store.ResourcePolicyStorageUnavailable
    assert await high_performance.load_policy() == Policy(4, 32, False)


# ---------------------------------------------------------------------------
# HTTP paths
# ---------------------------------------------------------------------------


@pytest.fixture
def policy(monkeypatch):
    state = SimpleNamespace(value=DEFAULT)
    monkeypatch.setattr(high_performance, "load_policy", AsyncMock(side_effect=lambda: state.value))
    return state


@pytest.fixture
def cloud(monkeypatch, mock_conn, policy):
    """A project that could create the flavor in every other respect."""
    stub_project_flavors(monkeypatch, [flavor()])
    monkeypatch.setattr("app.services.nova.get_project_quota", lambda *_args, **_kwargs: QUOTA)
    monkeypatch.setattr("app.services.instance_names.ensure_unique_instance_name", lambda _conn, name: name)
    monkeypatch.setattr(
        "app.services.resource_policy_store.resolve_policies",
        AsyncMock(return_value={"nova.default_compute_availability_zone": "nova"}),
    )
    monkeypatch.setattr(
        "app.services.instance_orchestration.resolve_availability_zones", AsyncMock(return_value=("nova", "nova"))
    )
    monkeypatch.setattr("app.api.identity.admin_instances._make_admin_conn", lambda *_args: mock_conn)
    monkeypatch.setattr(
        "app.services.flavor_capacity.evaluate_flavor_capacities",
        AsyncMock(return_value={"hpc": FlavorCapacityInfo(status="available", checked_at="2026-12-01T00:00:00+00:00")}),
    )
    volume = Mock(side_effect=RuntimeError("the test stops at the first thing that is created"))
    monkeypatch.setattr("app.services.cinder.create_volume_from_image", volume)
    server = Mock()
    monkeypatch.setattr("app.services.nova.create_server", server)
    return SimpleNamespace(volume=volume, server=server)


def _body(path, **values):
    body = {"name": "vm", "image_id": "image", "flavor_id": "hpc", "network_id": "net", "usage_schedule": {}}
    body.update(values)
    return {**body, "project_id": "target-project"} if "/admin/" in path else body


@pytest.mark.asyncio
@pytest.mark.parametrize("path", CREATE)
async def test_ordinary_creation_is_refused_before_anything_is_created(admin_client, cloud, path):
    response = await admin_client.post(path, json=_body(path))
    assert response.status_code == 409
    # An older client sends no schedule and still reads the reason, not a complaint about a missing field.
    old_client = {key: value for key, value in _body(path).items() if key != "usage_schedule"}
    assert (await admin_client.post(path, json=old_client)).json() == response.json()
    detail = response.json()["detail"]
    assert detail["code"] == REQUIRED
    assert detail["high_performance"] == {"min_vcpus": 12, "over_ram_gib": 32, "enforced": True, "max_hours": 48}
    assert "고성능 컴퓨팅 예약" in detail["message"]
    cloud.volume.assert_not_called()
    cloud.server.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", CREATE[:2])
async def test_members_cannot_grant_themselves_an_exception(non_admin_client, cloud, path):
    for extra, status, code in (
        ({}, 409, REQUIRED),
        ({"high_performance_reason": REASON}, 403, high_performance.ADMIN_ONLY),
    ):
        response = await non_admin_client.post(path, json=_body(path, **extra))
        assert (response.status_code, response.json()["detail"]["code"]) == (status, code)
    cloud.volume.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", CREATE)
async def test_switched_off_enforcement_leaves_creation_open(admin_client, cloud, policy, path):
    policy.value = Policy(enforced=False)
    await admin_client.post(path, json=_body(path))
    cloud.volume.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", CREATE)
async def test_smaller_and_gpu_flavors_are_created_as_before(admin_client, cloud, monkeypatch, path):
    stub_project_flavors(monkeypatch, [flavor(12, 32)])
    await admin_client.post(path, json=_body(path))
    assert cloud.volume.call_count == 1
    stub_project_flavors(monkeypatch, [flavor(16, 64, **{"pci_passthrough:alias": "H100:1"})])
    monkeypatch.setattr(
        "app.services.gpu_quota.get_effective_gpu_quota_status",
        AsyncMock(return_value=[{"gpu_type": "H100", "limit": -1, "available": 1, "in_use": 0}]),
    )
    monkeypatch.setattr("app.services.gpu_inventory.require_gpu_quota", AsyncMock(return_value=True))
    monkeypatch.setattr("app.services.gpu_quota.reserve_gpu_quota", AsyncMock(return_value=None))
    await admin_client.post(path, json=_body(path))
    assert cloud.volume.call_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("path", CREATE)
async def test_administrator_exception_is_recorded_before_the_creation(admin_client, cloud, monkeypatch, path):
    order = []
    record = AsyncMock(side_effect=lambda **_values: order.append("record"))
    monkeypatch.setattr(activity, "record_separately", record)
    cloud.volume.side_effect = lambda *_args, **_kwargs: order.append("create")
    await admin_client.post(path, json=_body(path, high_performance_reason=REASON))
    assert order[:2] == ["record", "create"]
    stored = record.await_args.kwargs
    assert stored["action"] == "instance.high_performance_exception"
    assert stored["extra"]["reason"] == REASON
    assert (stored["extra"]["vcpus"], stored["extra"]["ram_mb"], stored["extra"]["operation"]) == (16, 65536, "create")
    assert stored["user_id"]
    if "/admin/" in path:
        assert stored["project_id"] == "target-project"


@pytest.mark.asyncio
@pytest.mark.parametrize("path", CREATE)
async def test_no_exception_without_its_record(admin_client, cloud, monkeypatch, path):
    monkeypatch.setattr(activity, "is_db_available", lambda: False)
    response = await admin_client.post(path, json=_body(path, high_performance_reason=REASON))
    assert (response.status_code, response.json()["detail"]["code"]) == (503, high_performance.UNRECORDED)
    cloud.volume.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["", "        ", "abc", "x" * 501])
async def test_a_reason_must_say_something(admin_client, cloud, reason):
    response = await admin_client.post(CREATE[0], json=_body(CREATE[0], high_performance_reason=reason))
    assert response.status_code == 422
    cloud.volume.assert_not_called()


@pytest.mark.asyncio
async def test_lists_show_the_outcome_and_older_clients_read_the_same_as_before(admin_client, cloud, policy):
    item = (await admin_client.get("/api/v1/flavors?capacity=create")).json()[0]
    assert (item["high_performance"], item["reservation_required"]) == (True, True)
    assert item["eligibility"]["selectable"] is True
    policy.value = Policy(enforced=False)
    item = (await admin_client.get("/api/v1/flavors?capacity=create")).json()[0]
    assert (item["high_performance"], item["reservation_required"]) == (True, False)


@pytest.mark.asyncio
async def test_reservation_code_passes_and_no_request_can_pretend_to_be_it(client, mock_conn, cloud):
    from app.api.compute.instances import create_instance_for_gpu_reservation

    forged = {
        "gpu_reservation_id": "8d1d4c1e-8d0c-4c80-9f0c-7a3a4a4d0001",
        "gpu_resident_id": "8d1d4c1e-8d0c-4c80-9f0c-7a3a4a4d0002",
    }
    path = CREATE[0]
    body = _body(path, **forged, state=forged)
    response = await client.post(path, params=forged, headers=forged, json=body)
    assert response.status_code == 409
    cloud.volume.assert_not_called()

    actor = {"user_id": "u", "project_id": "p", "domain_id": "d", "roles": ["member"], "is_system_admin": False}
    with pytest.raises(HTTPException):  # Stops at the volume.
        await create_instance_for_gpu_reservation(
            CreateInstanceRequest(**_body(path)), mock_conn, actor, forged["gpu_reservation_id"]
        )
    cloud.volume.assert_called_once()


# ---------------------------------------------------------------------------
# Resize
# ---------------------------------------------------------------------------


@pytest.fixture
def resize(monkeypatch, policy):
    sizes = [flavor(4, 16, fid="small"), flavor(16, 64, fid="hpc"), flavor(32, 128, fid="huge")]
    state = SimpleNamespace(current="small", sent=Mock())

    def server(*_args):
        return InstanceInfo(
            id="inst-1", name="vm", status="ACTIVE", project_id="test-project-123", flavor_id=state.current
        )

    monkeypatch.setattr("app.api.compute.instances.nova.get_server", server)
    monkeypatch.setattr("app.api.identity.admin_instances._server", server)
    monkeypatch.setattr("app.services.nova.list_flavors", lambda *_args, **_kwargs: sizes)
    monkeypatch.setattr("app.services.nova._list_flavors", lambda *_args, **_kwargs: sizes)
    monkeypatch.setattr("app.services.nova.get_project_quota", lambda *_args, **_kwargs: QUOTA)
    monkeypatch.setattr("app.services.nova.resize_server", state.sent)
    monkeypatch.setattr("app.api.compute.instances._invalidate_resized_instance", AsyncMock())
    return state


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/v1/instances/inst-1/resize", "/api/v1/admin/instances/inst-1/resize"])
async def test_resize_into_the_rule_is_refused_and_down_is_open(admin_client, resize, path):
    for current, target, allowed in (
        ("small", "hpc", False),
        ("hpc", "huge", False),
        ("huge", "hpc", True),
        ("hpc", "small", True),
    ):
        resize.current = current
        resize.sent.reset_mock()
        response = await admin_client.post(path, json={"flavor_id": target})
        assert response.status_code == (200 if allowed else 409), (current, target, response.text)
        assert resize.sent.called is allowed
        if not allowed:
            assert response.json()["detail"]["code"] == REQUIRED


@pytest.mark.asyncio
async def test_member_cannot_resize_into_the_rule_with_a_reason(non_admin_client, resize):
    response = await non_admin_client.post(
        "/api/v1/instances/inst-1/resize", json={"flavor_id": "hpc", "high_performance_reason": REASON}
    )
    assert response.status_code == 403
    resize.sent.assert_not_called()


@pytest.mark.asyncio
async def test_administrator_resize_exception_is_recorded(admin_client, resize, monkeypatch):
    record = AsyncMock()
    monkeypatch.setattr(activity, "record_separately", record)
    response = await admin_client.post(
        "/api/v1/admin/instances/inst-1/resize", json={"flavor_id": "hpc", "high_performance_reason": REASON}
    )
    assert response.status_code == 200
    assert record.await_args.kwargs["resource_id"] == "inst-1"
    assert record.await_args.kwargs["extra"]["operation"] == "resize"


# ---------------------------------------------------------------------------
# Palimpsest environments and layers
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("reason,admin", [(None, True), (None, False), (REASON, False), (REASON, True)])
async def test_layer_consumer_chosen_by_a_person_follows_the_rule(monkeypatch, policy, reason, admin):
    from app.services import layer_build

    native = SimpleNamespace(id="hpc", name="cpu.large", vcpus=16, ram=65536)
    conn = SimpleNamespace(compute=SimpleNamespace(find_flavor=lambda _ref: native))
    monkeypatch.setattr("app.services.nova.flavor_extra_specs", lambda *_args: {})
    monkeypatch.setattr(layer_build, "_consume_creation_schedule", AsyncMock())
    monkeypatch.setattr(
        "app.services.resource_policies.validate_existing_selection", AsyncMock(return_value={"id": "n", "name": "n"})
    )
    monkeypatch.setattr(
        resource_policy_store,
        "get_policy_snapshot",
        AsyncMock(return_value={"openstack.service_project": {"id": "service", "name": "service"}}),
    )
    record = AsyncMock()
    monkeypatch.setattr(activity, "record_separately", record)
    call = layer_build.resolve_layer_consume_resource_snapshot(
        conn,
        flavor_ref="hpc",
        network_id="n",
        principal={"user_id": "u", "is_system_admin": admin},
        high_performance_reason=reason,
    )
    if reason and admin:
        assert (await call)["flavor"]["id"] == "hpc"
        record.assert_awaited_once()
        return
    with pytest.raises(HTTPException) as refused:
        await call
    assert refused.value.status_code == (403 if reason else 409)
    record.assert_not_awaited()


# ---------------------------------------------------------------------------
# MCP tools
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mcp_create_is_refused_in_preview_and_execution(create_cloud, policy):  # noqa: F811
    from app.services.mcp_control_plane.compute import (
        McpReservationRequired,
        preview_project_server_create,
        request_project_server_create,
    )

    conn, arguments, state, _, native, _, _ = create_cloud
    native.update(vcpus=12, ram=32769)
    schedule = {"expires_at": (datetime.now(UTC) + timedelta(days=7)).isoformat(), "reason": "batch"}
    for operation in (preview_project_server_create, request_project_server_create):
        with pytest.raises(McpReservationRequired, match="resident instance"):
            await operation(conn, **arguments)
        with pytest.raises(McpReservationRequired):
            await operation(conn, **arguments, usage_schedule=schedule)
    assert state["create_bodies"] == [] and state["admissions"] == 0
    native.update(ram=32768)
    await request_project_server_create(conn, **arguments, usage_schedule=schedule)
    assert len(state["create_bodies"]) == 1


_HEAT = "heat_template_version: 2018-08-31\nparameters:\n  size: {type: string, default: hpc}\nresources:\n  box:\n"
_SERVER = "type: OS::Nova::Server\nproperties: {flavor: %s}"
_GROUP = "type: OS::Heat::ResourceGroup\nproperties:\n  count: 3\n  resource_def: %s"
_NESTED = (
    "type: OS::Heat::Stack\nproperties:\n  template: |\n    heat_template_version: 2018-08-31\n    resources:\n"
    "      box: {type: OS::Nova::Server, properties: {flavor: hpc}}"
)
_BOOK, _WRITE = "resident instance", "Write the server flavor"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "resource,parameters,message",
    [
        (_SERVER % "hpc", {}, _BOOK),
        (_SERVER % "{get_param: size}", {}, _BOOK),
        (_SERVER % "{get_param: size}", {"size": "small"}, None),
        (_SERVER % "small", {}, None),
        (_SERVER % "missing", {}, "does not exist"),
        (_SERVER % "{str_replace: {template: hXc, params: {X: p}}}", {}, _WRITE),
        (_SERVER % "{get_param: [size, 0]}", {}, _WRITE),
        ("type: OS::Nova::Server\nproperties: {image: i}", {}, _WRITE),
        (_GROUP % "{type: OS::Nova::Server, properties: {flavor: hpc}}", {}, _BOOK),
        (_GROUP % "{type: OS::Nova::Server, properties: {flavor: small}}", {}, None),
        (_GROUP % "{get_param: size}", {}, _WRITE),
        (_NESTED, {}, _BOOK),
        ("type: https://example.org/server.yaml", {}, _WRITE),
        ("type: OS::Trove::Instance\nproperties: {flavor: hpc}", {}, None),
        ("type: OS::Neutron::Net", {}, None),
    ],
)
async def test_heat_templates_cannot_hide_a_size(monkeypatch, policy, resource, parameters, message):
    from app.services.mcp_control_plane.registry_types import ConsumerCloudContext
    from tests import test_mcp_tools_orchestration as orchestration

    heat = orchestration._Heat()
    flavors = {"hpc": flavor(), "small": flavor(2, 4, fid="small")}

    def find_flavor(reference, *, ignore_missing, get_extra_specs):
        assert ignore_missing is True and get_extra_specs is True
        return flavors.get(reference)

    @asynccontextmanager
    async def connection(_self):
        yield SimpleNamespace(orchestration=heat, compute=SimpleNamespace(find_flavor=find_flavor))

    monkeypatch.setattr(ConsumerCloudContext, "openstack_connection", connection)
    context = ConsumerCloudContext(SimpleNamespace(project_id=orchestration._PROJECT))
    tool = orchestration._TOOLS["create"]
    arguments = tool.arguments.model_validate(
        {
            "name": orchestration._NAME,
            "template": _HEAT + "\n".join("    " + line for line in resource.splitlines()),
            "parameters": [{"name": name, "value": value} for name, value in parameters.items()],
        }
    )
    if message is None:
        await tool.preview_builder(context, arguments)
        await tool.handler(context, arguments)
        assert len(heat.posts) == 1
        return
    for run in (tool.preview_builder, tool.handler):
        with pytest.raises(ValueError, match=message):
            await run(context, arguments)
    assert heat.posts == []


# ---------------------------------------------------------------------------
# No path is forgotten
# ---------------------------------------------------------------------------

# Every file that creates or resizes a Nova server, and why it is covered or not.
CHECKED = "a person chooses the flavor"
OWN = "Afterglow creates the server for itself from an administrator's policy"
RESERVED = "code of the reservations"
WRAPPER = "a wrapper that the listed callers use"
SERVER_CALLS = {
    "api/compute/instances.py": CHECKED,
    "api/identity/admin.py": CHECKED,
    "api/identity/admin_instances.py": CHECKED,
    "services/mcp_control_plane/compute.py": CHECKED,
    "services/mcp_control_plane/tools_compute_extra.py": CHECKED,
    "services/mcp_control_plane/tools_orchestration.py": CHECKED,
    "services/layer_build.py": CHECKED,
    "services/nova.py": WRAPPER,
    "services/heat.py": OWN,
    "services/builder_vm.py": OWN,
    "services/dockerfile_verify.py": OWN,
    "services/dockerfile_import.py": OWN,
    "services/ephemeral_build.py": OWN,
    "services/gpu_resident_resize_native.py": RESERVED,
    "services/gpu_resident_resize_worker.py": RESERVED,
}
_CALL = re.compile(
    r"\b(?:nova|native|compute|compute_proxy|proxy)\.(?:create_server|submit_server|resize_server|rebuild_server)\b"
    r"|orchestration\.create_stack|\"/stacks\",\s*json="
)


def test_every_call_that_creates_or_resizes_a_server_is_classified():
    found = {str(path.relative_to(APP)) for path in APP.rglob("*.py") if _CALL.search(path.read_text())}
    assert found == set(SERVER_CALLS)
    for name, reason in SERVER_CALLS.items():
        if reason is CHECKED:
            text = (APP / name).read_text()
            assert re.search(r"high_performance\.(require_ordinary|refused_text|reservation_required)", text), name
    # The person chooses the flavor of a catalog environment too; the server itself is created in layer_build.
    assert "high_performance.require_ordinary" in (APP / "services/palimpsest_catalog_consume.py").read_text()
