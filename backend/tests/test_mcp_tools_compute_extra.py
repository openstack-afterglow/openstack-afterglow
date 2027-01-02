from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from keystoneauth1.exceptions.catalog import EndpointNotFound
from openstack.compute.v2.flavor import Flavor
from openstack.compute.v2.server import Server
from openstack.image.v2.image import Image
from pydantic import ValidationError

from app.services import flavor_eligibility
from app.services.mcp_control_plane.registry_types import ConsumerCloudContext
from app.services.mcp_control_plane.tools_compute_extra import ENTRIES

PROJECT = "project-a"
FOREIGN = "project-b"
SERVER = "10000000-0000-0000-0000-000000000001"
IMAGE = "20000000-0000-0000-0000-000000000001"
VOLUME = "30000000-0000-0000-0000-000000000001"
CHILD = "40000000-0000-0000-0000-000000000001"
FLAVOR = "42"
SECRET = "nebula-sensitive-marker"

TOOLS = {entry.name.removeprefix("afterglow_"): entry for entry in ENTRIES}
CASES = {
    "vm_resize": ("server", "resize_server", "update", {"server_id": SERVER, "flavor_id": FLAVOR}),
    "vm_resize_confirm": ("server", "confirm_server_resize", "update", {"server_id": SERVER}),
    "vm_resize_revert": ("server", "revert_server_resize", "update", {"server_id": SERVER}),
    "vm_console_log_get": ("server", "get_server_console_output", "read", {"server_id": SERVER}),
    "image_create": ("server", "create_server_image", "create", {"server_id": SERVER, "name": "derived image"}),
    "image_update": ("image", "update_image", "update", {"image_id": IMAGE, "visibility": "shared"}),
    "image_delete": ("image", "delete_image", "update", {"image_id": IMAGE}),
    "volume_snapshot_create": ("volume", "create_snapshot", "create", {"volume_id": VOLUME, "name": "snap"}),
    "volume_backup_create": ("volume", "create_backup", "create", {"volume_id": VOLUME, "name": "backup"}),
}


@pytest.fixture
def cloud(monkeypatch):
    state = SimpleNamespace(
        server=dict(
            id=SERVER,
            name="vm",
            tenant_id=PROJECT,
            status="ACTIVE",
            image={"id": IMAGE},
            metadata={"token": SECRET},
            flavor={"original_name": "small", "vcpus": 1, "ram": 256, "disk": 10, "extra_specs": {}},
        ),
        flavor={
            "id": FLAVOR,
            "name": "large",
            "vcpus": 2,
            "ram": 512,
            "disk": 10,
            "extra_specs": {},
            "os-flavor-access:is_public": True,
        },
        image=dict(
            id=IMAGE,
            name="image",
            owner=PROJECT,
            status="active",
            visibility="private",
            protected=False,
            locations=[{"url": f"https://host/{SECRET}"}],
        ),
        volume=dict(id=VOLUME, name="volume", project_id=PROJECT, status="available", size=5),
        child=dict(
            id=CHILD,
            name="copy",
            volume_id=VOLUME,
            status="creating",
            size=5,
            service_metadata=SECRET,
            description=SECRET,
        ),
    )

    def patch_image(image, **changes):
        assert image.id == IMAGE
        state.image.update(changes)

    def create_image(server_id, *, name):
        assert server_id == SERVER
        state.image.update(name=name, status="queued")
        return {"id": IMAGE, "status": "queued", "properties": {"secret": SECRET}}

    compute = SimpleNamespace(
        get_server=Mock(side_effect=lambda _: Server.existing(**state.server)),
        get_flavor=Mock(side_effect=lambda _: Flavor.existing(**state.flavor)),
        get_flavor_access=Mock(return_value=[{"flavor_id": FLAVOR, "tenant_id": PROJECT}]),
        resize_server=Mock(),
        confirm_server_resize=Mock(),
        revert_server_resize=Mock(),
        get_server_console_output=Mock(return_value={"output": "started\nfinished\n", "url": SECRET}),
        create_server_image=Mock(side_effect=create_image),
    )
    image = SimpleNamespace(
        get_image=Mock(side_effect=lambda _: Image.existing(**state.image)),
        update_image=Mock(side_effect=patch_image),
        delete_image=Mock(),
    )
    storage = SimpleNamespace(
        get_volume=Mock(side_effect=lambda _: state.volume.copy()),
        get_snapshot=Mock(side_effect=lambda _: {**state.child, "project_id": PROJECT}),
        # The native project-scoped Cinder policy can omit backup ownership.
        get_backup=Mock(side_effect=lambda _: state.child.copy()),
        create_snapshot=Mock(return_value={"id": CHILD}),
        create_backup=Mock(return_value={"id": CHILD}),
    )
    conn = SimpleNamespace(
        compute=compute,
        image=image,
        block_storage=storage,
        _afterglow_compute_admin=True,
        _afterglow_authenticated_project_id=PROJECT,
    )

    @asynccontextmanager
    async def fake_connection(context):
        yield conn

    quota = AsyncMock()
    monkeypatch.setattr(flavor_eligibility, "require_flavor_eligible", quota)
    monkeypatch.setattr(ConsumerCloudContext, "openstack_connection", fake_connection)
    context = ConsumerCloudContext(principal=SimpleNamespace(project_id=PROJECT))
    methods = {method: getattr(proxy, method) for proxy in (compute, image, storage) for method in vars(proxy)}
    return state, context, conn, methods, quota


def args(name, /, **overrides):
    return TOOLS[name].arguments.model_validate({**CASES[name][3], **overrides})


def test_closed_inventory():
    assert set(TOOLS) == set(CASES)
    assert len(ENTRIES) == len(CASES)
    for name, (_, _, operation, _) in CASES.items():
        entry = TOOLS[name]
        read = operation == "read"
        assert entry.operation == operation
        assert entry.minimum_scope == ("mcp:read" if read else "mcp:write")
        assert entry.effect == ("read" if read else "external_mutation")
        assert entry.service_flag is None
        assert entry.destructive == (name == "image_delete")
        assert entry.timeout_seconds == (15 if read else 30)
        assert entry.output.model_json_schema()["additionalProperties"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("name", CASES)
async def test_success_and_redacted_outputs(cloud, name):
    state, ctx, _, methods, quota = cloud
    entry = TOOLS[name]
    if name in {"vm_resize_confirm", "vm_resize_revert"}:
        state.server["status"] = "VERIFY_RESIZE"
    parsed = args(name)
    method = methods[CASES[name][1]]
    if entry.preview_builder is not None:
        preview = await entry.preview_builder(ctx, parsed)
        assert preview.fingerprint == (await entry.preview_builder(ctx, parsed)).fingerprint
        assert len(bytes.fromhex(preview.fingerprint)) == 32
        assert preview.destructive == entry.destructive
        assert SECRET not in preview.model_dump_json()
        method.assert_not_called()
    result = await entry.handler(ctx, parsed)
    assert isinstance(result, entry.output)
    assert SECRET not in result.model_dump_json()
    method.assert_called_once()
    if name == "vm_resize":
        method.assert_called_with(SERVER, FLAVOR)
        assert result.flavor_id == FLAVOR
        assert quota.await_count == 3
        assert quota.await_args.kwargs["current_flavor"].name == "small"
    elif name in {"vm_resize_confirm", "vm_resize_revert"}:
        method.assert_called_with(SERVER)
        assert result.status == "VERIFY_RESIZE"
    elif name == "vm_console_log_get":
        method.assert_called_with(SERVER, length=100)
        assert result.output == "started\nfinished\n"
    elif name == "image_create":
        method.assert_called_with(SERVER, name="derived image")
        assert result.id == IMAGE
        assert result.status == "queued"
    elif name == "image_update":
        assert method.call_args.kwargs == {"visibility": "shared"}
        assert result.visibility == "shared"
    elif name == "image_delete":
        method.assert_called_with(IMAGE, ignore_missing=False)
        assert result.id == IMAGE
    elif name == "volume_snapshot_create":
        method.assert_called_with(volume_id=VOLUME, name="snap", is_forced=False)
        assert result.source_volume_id == VOLUME
        assert result.id == CHILD
    elif name == "volume_backup_create":
        method.assert_called_with(volume_id=VOLUME, name="backup", force=False, is_incremental=False)
        assert result.source_volume_id == VOLUME
        assert result.id == CHILD


@pytest.mark.asyncio
@pytest.mark.parametrize("name", CASES)
async def test_foreign_resource_revalidated_before_any_action(cloud, name):
    state, ctx, _, methods, _ = cloud
    entry = TOOLS[name]
    if name in {"vm_resize_confirm", "vm_resize_revert"}:
        state.server["status"] = "VERIFY_RESIZE"
    parsed = args(name)
    if entry.preview_builder is not None:
        await entry.preview_builder(ctx, parsed)
    resource = CASES[name][0]
    getattr(state, resource)[{"server": "tenant_id", "image": "owner", "volume": "project_id"}[resource]] = FOREIGN
    if resource == "image":
        state.image["visibility"] = "shared"
    with pytest.raises(ValueError, match="ownership cannot be proven"):
        await entry.handler(ctx, parsed)
    if entry.preview_builder is not None:
        with pytest.raises(ValueError, match="ownership cannot be proven"):
            await entry.preview_builder(ctx, parsed)
    methods[CASES[name][1]].assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["vm_resize", "vm_resize_confirm", "vm_resize_revert", "image_create"])
async def test_waygate_gateway_never_mutated_or_copied(cloud, name):
    state, ctx, _, methods, _ = cloud
    state.server["metadata"] = {"afterglow_managed": "true", "waygate_type": "gateway", "waygate_server_id": SERVER}
    entry = TOOLS[name]
    for call in (entry.preview_builder, entry.handler):
        with pytest.raises(ValueError, match="waygate_managed_resource"):
            await call(ctx, args(name))
    methods[CASES[name][1]].assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["vm_resize", "vm_resize_confirm", "vm_resize_revert"])
async def test_resize_rejects_wrong_state(cloud, name):
    state, ctx, _, methods, _ = cloud
    state.server["status"] = "ERROR"
    with pytest.raises(ValueError, match="state|VERIFY_RESIZE"):
        await TOOLS[name].handler(ctx, args(name))
    methods[CASES[name][1]].assert_not_called()


@pytest.mark.asyncio
async def test_resize_private_flavor_acl_revoked_during_admission(cloud):
    state, ctx, _, methods, quota = cloud
    state.server["status"] = "SHUTOFF"
    state.flavor["os-flavor-access:is_public"] = False
    name = "vm_resize"
    await TOOLS[name].preview_builder(ctx, args(name))

    async def revoke_after_admission(*_args, **_kwargs):
        methods["get_flavor_access"].return_value = [{"flavor_id": FLAVOR, "tenant_id": FOREIGN}]

    quota.side_effect = revoke_after_admission
    with pytest.raises(ValueError, match="not visible"):
        await TOOLS[name].handler(ctx, args(name))
    methods["resize_server"].assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["quota", "same-flavor", "disk-shrink", "hidden-flavor"])
async def test_resize_reuses_browser_admission(cloud, kind):
    state, ctx, _, methods, quota = cloud
    if kind == "quota":
        quota.side_effect = flavor_eligibility.FlavorEligibilityDenied(SimpleNamespace(blockers=[]))
    elif kind == "same-flavor":
        state.server["flavor"]["original_name"] = state.flavor["name"]
    elif kind == "disk-shrink":
        state.flavor["disk"] = 9
    else:
        state.flavor["extra_specs"] = {"afterglow:frontend_visible": "false"}
    with pytest.raises(ValueError, match="not eligible|not visible"):
        await TOOLS["vm_resize"].handler(ctx, args("vm_resize"))
    methods["resize_server"].assert_not_called()


@pytest.mark.asyncio
async def test_console_uses_requested_tail_and_bounds_escaped_wire_bytes(cloud):
    _, ctx, _, methods, _ = cloud
    entry = TOOLS["vm_console_log_get"]
    methods["get_server_console_output"].return_value = {"output": "one\ntwo\nthree\n"}
    result = await entry.handler(ctx, args("vm_console_log_get", lines=2))
    assert (result.output, result.truncated) == ("two\nthree\n", True)
    methods["get_server_console_output"].assert_called_with(SERVER, length=2)
    methods["get_server_console_output"].return_value = {"output": "😺\x00" * 10_000 + "\nlatest"}
    result = await entry.handler(ctx, args("vm_console_log_get", lines=500))
    assert result.output.endswith("\nlatest")
    assert result.truncated
    assert len(result.model_dump_json().encode()) < entry.result_max_bytes
    assert len(result.output.encode()) <= 60 * 1024


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "secret_text",
    [
        f"https://console.invalid/?token={SECRET}",
        f"Bearer {SECRET}",
        f"password={SECRET}",
        f"-----BEGIN {'PRIVATE KEY'}-----\n{SECRET}\n-----END {'PRIVATE KEY'}-----",
        f"{SECRET}\n-----END {'PRIVATE KEY'}-----",
    ],
)
async def test_console_removes_recognizable_credentials(cloud, secret_text):
    _, ctx, _, methods, _ = cloud
    methods["get_server_console_output"].return_value = {"output": f"booted\n{secret_text}"}
    result = await TOOLS["vm_console_log_get"].handler(ctx, args("vm_console_log_get"))
    assert SECRET not in result.output
    assert "console.invalid" not in result.output
    assert "***" in result.output


@pytest.mark.asyncio
@pytest.mark.parametrize("visibility,protected", [("public", False), ("community", False), ("shared", True)])
async def test_delete_refuses_operator_published_and_protected_images(cloud, visibility, protected):
    state, ctx, _, methods, _ = cloud
    state.image.update(visibility=visibility, protected=protected)
    entry = TOOLS["image_delete"]
    for call in (entry.preview_builder, entry.handler):
        with pytest.raises(ValueError, match="private or shared|unprotected"):
            await call(ctx, args("image_delete"))
    methods["delete_image"].assert_not_called()


@pytest.mark.asyncio
async def test_image_update_accepts_explicit_zero_and_empty_tags_on_owned_shared_image(cloud):
    state, ctx, _, methods, _ = cloud
    state.image["visibility"] = "shared"
    entry = TOOLS["image_update"]
    changes = dict(visibility="private", tags=[], min_disk=0, min_ram=512, name="renamed")
    result = await entry.handler(ctx, args("image_update", **changes))
    assert result.visibility == "private"
    assert result.name == "renamed"
    assert methods["update_image"].call_args.kwargs == changes
    state.image["visibility"] = "public"
    with pytest.raises(ValueError, match="private or shared"):
        await entry.handler(ctx, args("image_update", **changes))
    methods["update_image"].assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,readback",
    [
        ("image_create", "get_image"),
        ("image_update", "get_image"),
        ("volume_snapshot_create", "get_snapshot"),
        ("volume_backup_create", "get_backup"),
    ],
)
async def test_created_or_updated_resource_must_be_owned_on_readback(cloud, name, readback):
    state, ctx, _, methods, _ = cloud
    if name == "image_update":
        methods["get_image"].side_effect = [Image.existing(**state.image), {**state.image, "owner": FOREIGN}]
    elif name == "image_create":
        state.image["owner"] = FOREIGN
    else:
        methods[readback].side_effect = None
        methods[readback].return_value = {**state.child, "project_id": FOREIGN}
    with pytest.raises(ValueError, match="ownership cannot be proven"):
        await TOOLS[name].handler(ctx, args(name))
    methods[CASES[name][1]].assert_called_once()


@pytest.mark.asyncio
async def test_snapshot_force_is_explicit_and_limited_to_in_use(cloud):
    state, ctx, _, methods, _ = cloud
    entry = TOOLS["volume_snapshot_create"]
    state.volume["status"] = "in-use"
    with pytest.raises(ValueError, match="state"):
        await entry.handler(ctx, args("volume_snapshot_create"))
    methods["create_snapshot"].assert_not_called()
    await entry.handler(ctx, args("volume_snapshot_create", force=True, description="consistent copy"))
    methods["create_snapshot"].assert_called_once_with(
        volume_id=VOLUME, name="snap", is_forced=True, description="consistent copy"
    )
    state.volume["status"] = "error"
    with pytest.raises(ValueError, match="state"):
        await entry.handler(ctx, args("volume_snapshot_create", force=True))
    methods["create_snapshot"].assert_called_once()


@pytest.mark.asyncio
async def test_backup_can_be_incremental_but_never_forced(cloud):
    state, ctx, _, methods, _ = cloud
    entry = TOOLS["volume_backup_create"]
    parsed = args("volume_backup_create", incremental=True)
    await entry.handler(ctx, parsed)
    methods["create_backup"].assert_called_once_with(volume_id=VOLUME, name="backup", force=False, is_incremental=True)
    state.volume["status"] = "in-use"
    with pytest.raises(ValueError, match="state"):
        await entry.handler(ctx, parsed)
    methods["create_backup"].assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,overrides",
    [
        ("image_create", {"name": "different"}),
        ("image_update", {"tags": []}),
        ("volume_snapshot_create", {"description": "different"}),
        ("volume_backup_create", {"incremental": True}),
        ("vm_resize", {"flavor_id": "43"}),
    ],
)
async def test_preview_fingerprint_binds_mutation_arguments(cloud, name, overrides):
    state, ctx, _, _, _ = cloud
    preview = TOOLS[name].preview_builder
    first = await preview(ctx, args(name))
    if name == "vm_resize":
        state.flavor["id"] = "43"
    second = await preview(ctx, args(name, **overrides))
    assert first.fingerprint != second.fingerprint


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,service,method",
    [
        ("vm_console_log_get", "Nova", "get_server"),
        ("image_delete", "Glance", "get_image"),
        ("volume_backup_create", "Cinder", "get_volume"),
    ],
)
async def test_missing_catalog_endpoint_is_generic(cloud, name, service, method):
    _, ctx, _, methods, _ = cloud
    methods[method].side_effect = EndpointNotFound(SECRET)
    with pytest.raises(ValueError, match=f"^{service} is unavailable for this project$"):
        await TOOLS[name].handler(ctx, args(name))


@pytest.mark.parametrize(
    "name,overrides",
    [
        ("vm_resize", {"flavor_id": "../cross-project"}),
        ("vm_console_log_get", {"server_id": "not-uuid"}),
        ("vm_console_log_get", {"lines": 0}),
        ("vm_console_log_get", {"lines": 501}),
        ("vm_console_log_get", {"lines": "500"}),
        ("image_create", {"name": "not\nallowed"}),
        ("image_create", {"name": " "}),
        ("image_create", {"name": "x" * 256}),
        ("image_update", {"visibility": "public"}),
        ("image_update", {"visibility": "community"}),
        ("image_update", {"visibility": None}),
        ("image_update", {"visibility": None, "min_disk": -1}),
        ("image_update", {"owner": FOREIGN}),
        ("image_update", {"tags": ["tag"] * 129}),
        ("volume_snapshot_create", {"force": "true"}),
        ("volume_backup_create", {"force": True}),
    ],
)
def test_strict_bounded_arguments(name, overrides):
    with pytest.raises(ValidationError):
        args(name, **overrides)
