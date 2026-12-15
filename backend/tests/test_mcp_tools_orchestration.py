from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import UUID

import pytest
from keystoneauth1.exceptions import EndpointNotFound
from openstack.exceptions import HttpException
from pydantic import ValidationError

from app.services.mcp_control_plane.registry_types import ConsumerCloudContext
from app.services.mcp_control_plane.tools_orchestration import ENTRIES

_PROJECT = "abc123"
_OTHER = "def456"
_STACK = str(UUID(int=1))
_NAME = "tenant-stack"
_PATH = f"/stacks/{_NAME}/{_STACK}"
_TEMPLATE = "heat_template_version: 2018-08-31\nresources: {}"
_PRIVATE = "synthetic-parameter-material"
_TOOLS = {entry.name.removeprefix("afterglow_orchestration_stack_"): entry for entry in ENTRIES}
pytestmark = pytest.mark.asyncio


def _stack(project: str = _PROJECT, stack_id: str = _STACK) -> dict:
    # Heat hides the project attribute on normal tenant lookups. Its canonical
    # self link still identifies the project's ownership independently.
    return {
        "id": stack_id,
        "stack_name": _NAME,
        "stack_status": "CREATE_COMPLETE",
        "links": [{"rel": "self", "href": f"https://heat.invalid/v1/{project}/stacks/{_NAME}/{stack_id}"}],
    }


def _response(payload: dict, code: int = 200) -> SimpleNamespace:
    return SimpleNamespace(status_code=code, json=lambda: payload)


class _Heat:
    def __init__(self) -> None:
        self.stack = _stack()
        self.stacks = [self.stack]
        self.resources = [{"resource_name": "server", "resource_type": "OS::Nova::Server", "password": _PRIVATE}]
        self.events = [
            {"id": str(UUID(int=i)), "event_time": f"2026-01-01T00:00:0{i}", "resource_status_reason": _PRIVATE}
            for i in range(1, 4)
        ]
        self.gets = []
        self.posts = []
        self.deletes = []
        self.delete_status = 204
        self.failure = None

    def get_endpoint(self):
        if self.failure:
            raise self.failure
        return "https://heat.invalid"

    def get(self, path, *, log, params=None):
        assert log is False
        self.gets.append((path, params))
        if self.failure:
            raise self.failure
        if path == "/stacks":
            return _response({"stacks": self.stacks})
        if path == f"{_PATH}/events":
            events = sorted(
                self.events, key=lambda item: item[params["sort_keys"]], reverse=params["sort_dir"] == "desc"
            )
            return _response({"events": events})
        if path == f"{_PATH}/resources":
            return _response({"resources": self.resources})
        assert path in {f"/stacks/{_STACK}", f"/stacks/{_STACK}?resolve_outputs=False"}
        return _response({"stack": self.stack})

    def post(self, path, *, json, log, redirect):
        assert log is False
        assert redirect is False
        if self.failure:
            raise self.failure
        self.posts.append((path, json))
        return _response({"stack": {"id": _STACK}}, 201)

    def delete(self, path, *, log, redirect):
        assert log is False
        assert redirect is False
        self.deletes.append(path)
        return _response({}, self.delete_status)


@pytest.fixture
def cloud(monkeypatch):
    heat = _Heat()

    @asynccontextmanager
    async def connection(self):
        yield SimpleNamespace(orchestration=heat)

    monkeypatch.setattr(ConsumerCloudContext, "openstack_connection", connection)
    return ConsumerCloudContext(SimpleNamespace(project_id=_PROJECT)), heat


def _args(tool, **overrides):
    values = (
        {"name": _NAME, "template": _TEMPLATE, "parameters": [{"name": "dbPassword", "value": _PRIVATE}]}
        if tool == "create"
        else {}
        if tool == "list"
        else {"stack_id": _STACK}
    )
    return _TOOLS[tool].arguments.model_validate(values | overrides)


async def test_registry_metadata():
    assert set(_TOOLS) == {"list", "get", "resource_list", "event_list", "create", "delete"}
    for tool, entry in _TOOLS.items():
        operation = {"create": "create", "delete": "update"}.get(tool, "read")
        read = operation == "read"
        assert entry.name == f"afterglow_orchestration_stack_{tool}"
        assert entry.operation == operation
        assert entry.minimum_scope == ("mcp:read" if read else "mcp:write")
        assert entry.effect == ("read" if read else "external_mutation")
        assert entry.destructive is (tool == "delete")
        assert (entry.preview_builder is None) is read
        assert entry.service_flag is None
        assert "OpenStack Heat" in entry.description
        assert entry.result_max_bytes == (128 if tool.endswith("list") else 16 if read else 64) * 1024


async def test_list_is_bounded_and_returns_only_summary(cloud):
    context, heat = cloud
    heat.stacks = [_stack(stack_id=str(UUID(int=i))) | {"parameters": {"raw": _PRIVATE}} for i in range(1, 4)]
    result = await _TOOLS["list"].handler(context, _args("list", limit=2))
    assert heat.gets == [("/stacks", {"limit": 2})]
    assert result.model_dump() == {
        "stacks": [{"id": str(UUID(int=i)), "name": _NAME, "status": "CREATE_COMPLETE"} for i in (1, 2)]
    }


async def test_get_output_filter_and_utf8_bounding(cloud):
    context, heat = cloud
    heat.stack.update(
        parameters={"dbPassword": _PRIVATE, "Comment": "parameter-only"},
        stack_status_reason="é" * 900,
        outputs=[
            {"output_key": "node", "description": "VM name", "output_value": "vm-one"},
            {"output_key": "replicas", "output_value": 3},
            {"output_key": "healthy", "output_value": True},
            {"output_key": "address", "output_value": {"ip": "192.0.2.10"}},
            {"output_key": "large", "output_value": "é" * 1100},
            {"output_key": "apiKey", "output_value": "hidden-by-key"},
            {"output_key": "opaque", "description": "Database PASSWORD", "output_value": "hidden-by-description"},
            {"output_key": "nested", "output_value": {"token": "hidden-by-nested-key"}},
            {"output_key": "leaked", "output_value": f"prefix {_PRIVATE}"},
            {"output_key": "link", "output_value": "https://storage.invalid/private?temp_url_sig=hidden-signature"},
        ],
    )
    result = await _TOOLS["get"].handler(context, _args("get"))
    assert result.status == "CREATE_COMPLETE"
    assert result.status_reason == "é" * 512
    assert result.parameter_names == ["dbPassword", "Comment"]
    assert result.outputs == {
        "node": "vm-one",
        "replicas": 3,
        "healthy": True,
        "address": '{"ip":"192.0.2.10"}',
        "large": "é" * 1024,
    }
    assert _PRIVATE not in result.model_dump_json()
    assert "parameter-only" not in result.model_dump_json()


async def test_get_bounds_large_numeric_output_and_redacts_secret_reason(cloud):
    context, heat = cloud
    heat.stack.update(
        stack_status_reason=f"Attempt failed: {_PRIVATE}",
        parameters={"password": _PRIVATE},
        outputs=[{"output_key": "count", "output_value": 10**2500}],
    )
    result = await _TOOLS["get"].handler(context, _args("get"))
    assert result.status_reason is None
    assert result.outputs == {"count": "1" + "0" * 2047}


async def test_resource_list_limits_results_and_scopes_child_path(cloud):
    context, heat = cloud
    heat.resources.append({"resource_name": "disk"})
    result = await _TOOLS["resource_list"].handler(context, _args("resource_list", limit=1))
    assert heat.gets == [(f"/stacks/{_STACK}?resolve_outputs=False", None), (f"{_PATH}/resources", None)]
    assert result.model_dump() == {
        "resources": [
            {"name": "server", "resource_type": "OS::Nova::Server", "physical_resource_id": None, "status": None}
        ]
    }


async def test_event_list_requests_latest_before_truncating(cloud):
    context, heat = cloud
    result = await _TOOLS["event_list"].handler(context, _args("event_list", limit=2))
    assert heat.gets[-1] == (f"{_PATH}/events", {"limit": 2, "sort_keys": "event_time", "sort_dir": "desc"})
    assert [event.id for event in result.events] == [str(UUID(int=3)), str(UUID(int=2))]
    assert _PRIVATE not in result.model_dump_json()


@pytest.mark.parametrize("tool", ["list", "get", "resource_list", "event_list", "create", "delete"])
async def test_foreign_stack_rejected(cloud, tool):
    context, heat = cloud
    heat.stack = _stack(_OTHER)
    heat.stacks = [heat.stack]
    with pytest.raises(ValueError, match="^Heat stack ownership cannot be proven$"):
        await _TOOLS[tool].handler(context, _args(tool))
    assert all(not path.endswith(("/resources", "/events")) for path, _ in heat.gets)
    assert not heat.deletes


@pytest.mark.parametrize("patch", [{"links": []}, {"project_id": _OTHER}, {"stack_name": "../unsafe"}])
async def test_stack_detail_rejects_missing_or_contradictory_identity(cloud, patch):
    context, heat = cloud
    heat.stack.update(patch)
    with pytest.raises(ValueError, match="^Heat stack (?:identity|ownership) cannot be proven$"):
        await _TOOLS["get"].handler(context, _args("get"))


async def test_create_preview_binds_mutation_and_dispatch_redacts(cloud):
    context, heat = cloud
    entry = _TOOLS["create"]
    args = _args(
        "create",
        timeout_minutes=12,
        parameters=[
            {"name": "dbPassword", "value": _PRIVATE},
            {"name": "replicas", "value": 3},
            {"name": "enabled", "value": True},
        ],
    )
    preview = await entry.preview_builder(context, args)
    assert preview.fingerprint == (await entry.preview_builder(context, args)).fingerprint
    assert (
        preview.fingerprint
        != (
            await entry.preview_builder(
                context,
                _args(
                    "create",
                    parameters=[{"name": "dbPassword", "value": "different"}, *args.model_dump()["parameters"][1:]],
                    timeout_minutes=12,
                ),
            )
        ).fingerprint
    )
    assert not preview.destructive and _PRIVATE not in preview.model_dump_json()
    assert not heat.posts
    result = await entry.handler(context, args)
    assert heat.posts == [
        (
            "/stacks",
            {
                "stack_name": _NAME,
                "template": {"heat_template_version": "2018-08-31", "resources": {}},
                "parameters": args.parameter_map,
                "timeout_mins": 12,
            },
        )
    ]
    assert heat.gets == [(f"/stacks/{_STACK}?resolve_outputs=False", None)]
    assert result.parameter_names == ["dbPassword", "enabled", "replicas"]
    assert result.requested_action == "create" and _PRIVATE not in result.model_dump_json()


async def test_delete_preview_revalidates_ownership_and_dispatches_canonical_path(cloud):
    context, heat = cloud
    entry = _TOOLS["delete"]
    args = _args("delete")
    preview = await entry.preview_builder(context, args)
    assert preview.fingerprint == (await entry.preview_builder(context, args)).fingerprint
    assert preview.destructive and preview.resource_identity == f"heat-stack:{_STACK}"
    assert not heat.deletes
    heat.stack = _stack(_OTHER)
    for action in (entry.preview_builder, entry.handler):
        with pytest.raises(ValueError, match="^Heat stack ownership cannot be proven$"):
            await action(context, args)
    assert not heat.deletes
    heat.stack = _stack()
    result = await entry.handler(context, args)
    assert result.id == _STACK and result.requested_action == "delete"
    assert heat.deletes == [_PATH]


async def test_delete_does_not_accept_redirect(cloud):
    context, heat = cloud
    heat.delete_status = 302
    with pytest.raises(ValueError, match="^Heat stack deletion was not accepted$"):
        await _TOOLS["delete"].handler(context, _args("delete"))
    assert heat.deletes == [_PATH]


@pytest.mark.parametrize(
    "template",
    [
        "[1, 2]",
        "resources: {}",
        "invalid: [\nsensitive-reading",
        "!!python/object:unsafe {}",
        "é" * 33000,
        "heat_template_version: 2018-08-31\nresources: &recursive [*recursive]",
    ],
)
async def test_preview_and_create_reject_unsafe_templates_without_dispatch(cloud, template):
    context, heat = cloud
    entry = _TOOLS["create"]
    for action in (entry.preview_builder, entry.handler):
        with pytest.raises(ValueError, match="^Heat template") as err:
            await action(context, _args("create", template=template))
        assert "sensitive-reading" not in str(err.value)
    assert not heat.posts


@pytest.mark.parametrize(
    ("tool", "override"),
    [
        ("get", {"stack_id": "../../another-project"}),
        ("list", {"limit": "1"}),
        ("resource_list", {"limit": 101}),
        ("event_list", {"limit": 0}),
        ("create", {"name": "not\na-stack"}),
        ("create", {"timeout_minutes": 241}),
        ("create", {"parameters": [{"name": str(i), "value": i} for i in range(51)]}),
        ("create", {"parameters": [{"name": "a", "value": 1}, {"name": "a", "value": 2}]}),
        ("create", {"parameters": [{"name": "test", "value": [1]}]}),
        ("create", {"parameters": [{"name": "test", "value": float("inf")}]}),
    ],
)
async def test_rejects_invalid_domain_arguments(tool, override):
    with pytest.raises(ValidationError):
        _args(tool, **override)


async def test_provider_errors_do_not_expose_raw_text(cloud):
    context, heat = cloud
    heat.failure = EndpointNotFound(_PRIVATE)
    for tool, entry in _TOOLS.items():
        with pytest.raises(ValueError, match="^Heat is unavailable for this project$"):
            await entry.handler(context, _args(tool))
        if entry.preview_builder:
            with pytest.raises(ValueError, match="^Heat is unavailable for this project$"):
                await entry.preview_builder(context, _args(tool))
    heat.failure = HttpException(_PRIVATE)
    with pytest.raises(ValueError, match="^Heat stack request failed$"):
        await _TOOLS["create"].handler(context, _args("create"))
