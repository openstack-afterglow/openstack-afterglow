"""Consumer-MCP tools: Heat stacks, resources and events."""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Mapping
from datetime import date
from hashlib import sha256
from itertools import islice
from math import isfinite
from typing import Annotated, Any, Literal
from urllib.parse import unquote, urlsplit
from uuid import UUID

import yaml
from keystoneauth1 import exceptions as keystone_errors
from openstack import exceptions as sdk_errors
from pydantic import BaseModel, ConfigDict, Field, field_validator
from requests.exceptions import RequestException

from app.services import high_performance
from app.services.mcp_control_plane.connection import McpConsumerConnectionError
from app.services.mcp_control_plane.registry_types import (
    ConsumerCloudContext,
    McpDomainArguments,
    McpDomainOutput,
    McpMutationPreview,
    RegistryEntry,
)
from app.services.mcp_control_plane.sdk import check_mutation_dispatch, run_sdk
from app.services.mcp_control_plane.stack_flavors import flavor_references

_LIMIT = 100
_TEMPLATE_BYTES = 64 * 1024
_OUTPUT_BYTES = 2 * 1024
_NAME_PATTERN = r"^[A-Za-z][A-Za-z0-9_.-]*$"
_STACK_NAME = re.compile(_NAME_PATTERN)
_SENSITIVE = re.compile(r"pass(?:word|phrase|wd)|secret|key|token|credential|console|tempurl|auth[_ -]?url", re.I)
_SENSITIVE_VALUE = re.compile(
    r"-----BEGIN [^-\r\n]+-----|(?:Bearer|Basic)\s+\S+|"
    r"(?:password|passwd|secret|token|key|credential)[\"']?\s*[:=]|"
    r"\b[a-z][a-z0-9+.-]{0,15}://(?:[^\s/]+@|[^\s?]+\?\S+|[^\s]*(?:/console|/auth(?:/|\b)))",
    re.I,
)

_ParameterName = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$")]
_ParameterValue = str | int | Annotated[float, Field(allow_inf_nan=False)] | bool
_OutputValue = str | int | float | bool | None


class _Parameter(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    name: _ParameterName
    value: _ParameterValue


class _ListArguments(McpDomainArguments):
    limit: int = Field(default=50, ge=1, le=_LIMIT)


class _StackArguments(McpDomainArguments):
    stack_id: UUID = Field(strict=False)


class _StackListArguments(_StackArguments, _ListArguments):
    pass


class _CreateArguments(McpDomainArguments):
    model_config = ConfigDict(hide_input_in_errors=True)

    name: str = Field(min_length=1, max_length=255, pattern=_NAME_PATTERN)
    template: str = Field(
        min_length=1,
        max_length=_TEMPLATE_BYTES,
        repr=False,
        description="Inline Heat YAML without aliases (up to 64 KiB).",
    )
    # A list of closed items, not a map: MCP clients (Lumen) require every object schema to be closed.
    parameters: list[_Parameter] = Field(default_factory=list, max_length=50, repr=False)
    timeout_minutes: int = Field(default=60, ge=1, le=240)

    @field_validator("parameters")
    @classmethod
    def _unique_parameter_names(cls, value: list[_Parameter]) -> list[_Parameter]:
        if len({item.name for item in value}) != len(value):
            raise ValueError("Heat parameter names must be unique")
        return value

    @property
    def parameter_map(self) -> dict[str, str | int | float | bool]:
        return {item.name: item.value for item in self.parameters}


class _StackSummary(McpDomainOutput):
    id: str
    name: str
    status: str | None


class _StackList(McpDomainOutput):
    stacks: list[_StackSummary]


class _StackDetail(_StackSummary):
    status_reason: str | None
    parameter_names: list[str]
    outputs: dict[str, _OutputValue]


class _Resource(McpDomainOutput):
    name: str | None
    resource_type: str | None
    physical_resource_id: str | None
    status: str | None


class _Resources(McpDomainOutput):
    resources: list[_Resource]


class _Event(McpDomainOutput):
    id: str | None
    resource_name: str | None
    status: str | None
    event_time: str | None


class _Events(McpDomainOutput):
    events: list[_Event]


class _CreatedStack(_StackSummary):
    parameter_names: list[str]
    requested_action: Literal["create"] = "create"


class _DeletedStack(_StackSummary):
    requested_action: Literal["delete"] = "delete"


def _field(record: Any, *names: str) -> Any:
    for name in names:
        value = record.get(name) if isinstance(record, Mapping) else getattr(record, name, None)
        if value is not None:
            return value
    return None


def _stack_id(value: Any) -> str:
    try:
        if isinstance(value, str):
            return str(UUID(value))
    except ValueError:
        pass
    raise ValueError("Heat stack identity cannot be proven")


def _stack_name(value: Any) -> str:
    if isinstance(value, str) and len(value) <= 255 and _STACK_NAME.fullmatch(value):
        return value
    raise ValueError("Heat stack identity cannot be proven")


def _require_owner(stack: Any, project_id: str, *, stack_id: str, name: str) -> None:
    owners = [
        value
        for field in ("project", "project_id", "tenant_id", "owner")
        if (value := _field(stack, field)) is not None
    ]
    # Standard Heat omits an owner field for non-admin callers. Its canonical
    # self link is built from the stack's tenant, not the caller's scope.
    # Use only the identity segments as evidence; never request or return the link.
    for link in _field(stack, "links") or ():
        href = _field(link, "href")
        if _field(link, "rel") != "self" or not isinstance(href, str):
            continue
        try:
            parts = [unquote(part) for part in urlsplit(href).path.rsplit("/", 4)[-4:]]
        except ValueError:
            raise ValueError("Heat stack ownership cannot be proven") from None
        if len(parts) != 4 or parts[1:] != ["stacks", name, stack_id]:
            raise ValueError("Heat stack ownership cannot be proven")
        owners.append(parts[0])
    if not owners or any(owner != project_id for owner in owners):
        raise ValueError("Heat stack ownership cannot be proven")


def _text(value: Any, limit: int = 255) -> str | None:
    if not isinstance(value, str) or _SENSITIVE_VALUE.search(value):
        return None
    return value[:limit].encode("utf-8", errors="replace")[:limit].decode("utf-8", errors="ignore")


def _summary(stack: Any, project_id: str, expected_id: str | None = None) -> _StackSummary:
    stack_id = _stack_id(_field(stack, "id"))
    name = _stack_name(_field(stack, "name", "stack_name"))
    if expected_id is not None and stack_id != expected_id:
        raise ValueError("Heat stack identity cannot be proven")
    _require_owner(stack, project_id, stack_id=stack_id, name=name)
    return _StackSummary(id=stack_id, name=name, status=_text(_field(stack, "status", "stack_status"), 64))


def _body[Body: (dict, list)](
    response: Any,
    key: str,
    expected: type[Body],
    *,
    status_code: int = 200,
) -> Body:
    if response.status_code != status_code:
        raise ValueError("Heat stack request failed")
    payload = response.json()
    body = payload.get(key) if isinstance(payload, dict) else None
    if not isinstance(body, expected):
        raise ValueError("Heat stack response is malformed")
    return body


def _get_owned(
    heat: Any, project_id: str, stack_id: str, *, resolve_outputs: bool = False
) -> tuple[dict, _StackSummary]:
    check_mutation_dispatch()
    # Heat redirects ID lookups to the canonical stack route. Keep the resolve
    # flag in the URL so the redirect does not receive duplicate query args.
    suffix = "" if resolve_outputs else "?resolve_outputs=False"
    stack = _body(heat.get(f"/stacks/{stack_id}{suffix}", log=False), "stack", dict)
    return stack, _summary(stack, project_id, stack_id)


def _stack_path(summary: _StackSummary) -> str:
    return f"/stacks/{summary.name}/{summary.id}"


def _secret_parameters(stack: dict) -> set[str]:
    parameters = stack.get("parameters")
    if not isinstance(parameters, dict):
        return set()
    return {
        text
        for key, value in parameters.items()
        if isinstance(key, str)
        and _SENSITIVE.search(key)
        and isinstance(value, (str, int, float))
        and (text := str(value))
        and text.strip("*")
    }


def _contains_secret(value: Any, secrets: set[str]) -> bool:
    if value is None or not secrets:
        return False
    text = str(value)
    return any(text == secret or (len(secret) >= 4 and secret in text) for secret in secrets)


def _limit_output_value(value: Any, secrets: set[str]) -> _OutputValue:
    if isinstance(value, str):
        return None if _contains_secret(value, secrets) else _text(value, _OUTPUT_BYTES)
    if value is None or isinstance(value, (bool, int)):
        if _contains_secret(value, secrets):
            return None
        if type(value) is int and value.bit_length() > (_OUTPUT_BYTES - 1) * 3:
            rendered = str(value)
            if len(rendered) > _OUTPUT_BYTES:
                return rendered[:_OUTPUT_BYTES]
        return value
    if isinstance(value, float):
        return value if isfinite(value) and not _contains_secret(value, secrets) else None
    if isinstance(value, (dict, list)):
        # Render compounds as bounded JSON text. Drop the whole value if a
        # nested field looks sensitive, rather than slicing before inspection.
        rendered = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        if not _SENSITIVE.search(rendered) and not _contains_secret(rendered, secrets):
            return _text(rendered, _OUTPUT_BYTES)
    return None


def _stack_outputs(stack: dict, secrets: set[str]) -> dict[str, _OutputValue]:
    values: dict[str, _OutputValue] = {}
    budget = 8 * 1024  # Leave room in the 16 KiB result for names and status.
    for output in _field(stack, "outputs") or ():
        key = _field(output, "output_key")
        description = _field(output, "description")
        if _text(key) != key or not key or _SENSITIVE.search(key) or _contains_secret(key, secrets):
            continue
        if isinstance(description, str) and _SENSITIVE.search(description):
            continue
        raw = _field(output, "output_value")
        value = _limit_output_value(raw, secrets)
        if raw is not None and value is None:
            continue
        size = len(json.dumps({key: value}, ensure_ascii=False).encode("utf-8", errors="replace"))
        if size <= budget:
            values[key] = value
            budget -= size
    return values


def _parameter_names(stack: Any) -> list[str]:
    parameters = _field(stack, "parameters")
    if not isinstance(parameters, Mapping):
        return []
    names = []
    budget = 4 * 1024
    for key in islice(parameters, _LIMIT):
        if _text(key) != key or not key:
            continue
        size = len(json.dumps(key, ensure_ascii=False).encode("utf-8")) + 1
        if size <= budget:
            names.append(key)
            budget -= size
    return names


def _list_stacks(heat: Any, project_id: str, arguments: _ListArguments) -> _StackList:
    stacks = _body(heat.get("/stacks", params={"limit": arguments.limit}, log=False), "stacks", list)
    return _StackList(stacks=[_summary(stack, project_id) for stack in islice(stacks, arguments.limit)])


def _get_stack(heat: Any, project_id: str, arguments: _StackArguments) -> _StackDetail:
    stack, summary = _get_owned(heat, project_id, str(arguments.stack_id), resolve_outputs=True)
    secrets = _secret_parameters(stack)
    reason = _field(stack, "status_reason", "stack_status_reason")
    return _StackDetail(
        **summary.model_dump(),
        status_reason=None if _contains_secret(reason, secrets) else _text(reason, 1024),
        parameter_names=_parameter_names(stack),
        outputs=_stack_outputs(stack, secrets),
    )


def _list_resources(heat: Any, project_id: str, arguments: _StackListArguments) -> _Resources:
    _, summary = _get_owned(heat, project_id, str(arguments.stack_id))
    check_mutation_dispatch()
    path = f"{_stack_path(summary)}/resources"
    resources = _body(heat.get(path, log=False), "resources", list)
    return _Resources(
        resources=[
            _Resource(
                name=_text(_field(resource, "name", "resource_name", "logical_resource_id")),
                resource_type=_text(_field(resource, "resource_type")),
                physical_resource_id=_text(_field(resource, "physical_resource_id")),
                status=_text(_field(resource, "status", "resource_status"), 64),
            )
            for resource in islice(resources, arguments.limit)
        ],
    )


def _list_events(heat: Any, project_id: str, arguments: _StackListArguments) -> _Events:
    _, summary = _get_owned(heat, project_id, str(arguments.stack_id))
    check_mutation_dispatch()
    path = f"{_stack_path(summary)}/events"
    query = {"limit": arguments.limit, "sort_keys": "event_time", "sort_dir": "desc"}
    events = _body(heat.get(path, params=query, log=False), "events", list)
    return _Events(
        events=[
            _Event(
                id=_text(_field(event, "id"), 64),
                resource_name=_text(_field(event, "resource_name", "logical_resource_id")),
                status=_text(_field(event, "resource_status"), 64),
                event_time=_text(_field(event, "event_time"), 64),
            )
            for event in islice(events, arguments.limit)
        ],
    )


def _parse_template(source: str) -> dict[str, Any]:
    try:
        if len(source.encode("utf-8")) > _TEMPLATE_BYTES:
            raise ValueError("Heat template must not exceed 64 KiB")
    except UnicodeEncodeError:
        raise ValueError("Heat template must be valid UTF-8") from None
    try:
        # SafeLoader expands YAML merge aliases during construction, before the
        # parsed tree can be measured. Require self-contained nodes instead.
        has_aliases = any(isinstance(token, yaml.AliasToken) for token in yaml.scan(source))
        template = None if has_aliases else yaml.safe_load(source)
    except (yaml.YAMLError, ValueError, OverflowError, RecursionError):
        raise ValueError("Heat template must be valid YAML") from None
    if has_aliases:
        raise ValueError("Heat template must not use YAML aliases")
    if not isinstance(template, dict) or "heat_template_version" not in template:
        raise ValueError("Heat template must be a mapping with heat_template_version")
    version = template["heat_template_version"]
    if type(version) is date:  # PyYAML reads unquoted HOT version dates as dates.
        template["heat_template_version"] = version.isoformat()

    # Bound the JSON shape before sending it to Heat.
    remaining = _TEMPLATE_BYTES

    def check(value: Any, depth: int) -> None:
        nonlocal remaining
        remaining -= 1 + (len(value) if isinstance(value, str) else 0)
        if remaining < 0 or depth > 64:
            raise ValueError("Heat template structure is too large or deeply nested")
        if isinstance(value, dict):
            for key, child in value.items():
                if not isinstance(key, str):
                    raise ValueError("Heat template mapping keys must be strings")
                check(key, depth + 1)
                check(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                check(child, depth + 1)
        elif value is not None and not (
            isinstance(value, (str, int, bool)) or isinstance(value, float) and isfinite(value)
        ):
            raise ValueError("Heat template values must be JSON-compatible")

    check(template, 0)
    return template


def _fingerprint(payload: dict[str, Any]) -> str:
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _preview_create(heat: Any, project_id: str, arguments: _CreateArguments) -> McpMutationPreview:
    template = _parse_template(arguments.template)
    if not heat.get_endpoint():
        raise ValueError("Heat is unavailable for this project")
    return McpMutationPreview(
        resource_identity=f"heat-stack:new:{project_id}:{arguments.name}",
        current_state=None,
        intended_transition="create",
        dependent_resources=[],
        destructive=False,
        estimated_effect="Submit a stack and provision its template resources.",
        fingerprint=_fingerprint(
            {
                "action": "create",
                "project_id": project_id,
                "name": arguments.name,
                "template": template,
                "parameters": arguments.parameter_map,
                "timeout_minutes": arguments.timeout_minutes,
            },
        ),
    )


def _create_stack(heat: Any, project_id: str, arguments: _CreateArguments) -> _CreatedStack:
    template = _parse_template(arguments.template)
    check_mutation_dispatch()
    # The SDK convenience methods do not let callers suppress HTTP body logs.
    response = heat.post(
        "/stacks",
        json={
            "stack_name": arguments.name,
            "template": template,
            "parameters": arguments.parameter_map,
            "timeout_mins": arguments.timeout_minutes,
        },
        log=False,
        redirect=False,
    )
    created = _body(response, "stack", dict, status_code=201)
    _, summary = _get_owned(heat, project_id, _stack_id(created.get("id")))
    if summary.name != arguments.name:
        raise ValueError("Heat stack identity cannot be proven")
    return _CreatedStack(**summary.model_dump(), parameter_names=sorted(arguments.parameter_map))


def _preview_delete(heat: Any, project_id: str, arguments: _StackArguments) -> McpMutationPreview:
    _, summary = _get_owned(heat, project_id, str(arguments.stack_id))
    return McpMutationPreview(
        resource_identity=f"heat-stack:{summary.id}",
        current_state=summary.status,
        intended_transition="delete",
        dependent_resources=[],
        destructive=True,
        estimated_effect="Request deletion of the stack and resources not marked for retention.",
        fingerprint=_fingerprint({"project_id": project_id, "stack_id": summary.id, "action": "delete"}),
    )


def _delete_stack(heat: Any, project_id: str, arguments: _StackArguments) -> _DeletedStack:
    _, summary = _get_owned(heat, project_id, str(arguments.stack_id))
    check_mutation_dispatch()
    # The SDK delete-by-ID path needs a redirect. Consumer writes disallow
    # redirects, so build the canonical relative path from the verified identity.
    response = heat.delete(_stack_path(summary), redirect=False, log=False)
    if response.status_code != 204:
        raise ValueError("Heat stack deletion was not accepted")
    return _DeletedStack(**summary.model_dump())


def _require_ordinary_sizes(conn: Any, arguments: _CreateArguments, policy: high_performance.Policy) -> None:
    """Refuse a stack with a server that has to be booked."""
    template = _parse_template(arguments.template)
    for reference in sorted(flavor_references(template, arguments.parameter_map, _parse_template)):
        flavor = conn.compute.find_flavor(reference, ignore_missing=True, get_extra_specs=True)
        if flavor is None:
            raise ValueError("A server flavor in the template does not exist in this project")
        if high_performance.reservation_required(flavor, policy):
            raise ValueError(high_performance.guidance_en(flavor, policy))


def _checked[Result](
    action: Callable[[Any, str, _CreateArguments], Result],
) -> Callable[[ConsumerCloudContext, _CreateArguments], Awaitable[Result]]:
    """The preview and the creation of a stack, each after its own check of the sizes."""
    run = _handler(action)

    async def handle(context: ConsumerCloudContext, arguments: _CreateArguments) -> Result:
        policy = await high_performance.load_policy()
        if policy.enforced:
            await _in_project(context, lambda conn, _project: _require_ordinary_sizes(conn, arguments, policy))
        return await run(context, arguments)

    return handle


def _handler[Args: McpDomainArguments, Result](
    action: Callable[[Any, str, Args], Result],
) -> Callable[[ConsumerCloudContext, Args], Awaitable[Result]]:
    def invoke(conn: Any, project_id: str, arguments: Args) -> Result:
        return action(conn.orchestration, project_id, arguments)

    async def handle(context: ConsumerCloudContext, arguments: Args) -> Result:
        return await _in_project(context, lambda conn, project_id: invoke(conn, project_id, arguments))

    return handle


async def _in_project[Result](context: ConsumerCloudContext, action: Callable[[Any, str], Result]) -> Result:
    try:
        async with context.openstack_connection() as conn:
            return await run_sdk(action, conn, context.project_id)
    except (
        keystone_errors.CatalogException,
        keystone_errors.DiscoveryFailure,
        sdk_errors.EndpointNotFound,
        sdk_errors.ServiceDisabledException,
        sdk_errors.ServiceDiscoveryException,
    ):
        raise ValueError("Heat is unavailable for this project") from None
    except (keystone_errors.ClientException, sdk_errors.SDKException, McpConsumerConnectionError, RequestException):
        raise ValueError("Heat stack request failed") from None


ENTRIES: tuple[RegistryEntry, ...] = (
    RegistryEntry(
        name="afterglow_orchestration_stack_list",
        description="List OpenStack Heat stacks in the authorized project.",
        arguments=_ListArguments,
        output=_StackList,
        minimum_scope="mcp:read",
        effect="read",
        service_flag=None,
        timeout_seconds=15,
        result_max_bytes=128 * 1024,
        handler=_handler(_list_stacks),
    ),
    RegistryEntry(
        name="afterglow_orchestration_stack_get",
        description="Get an OpenStack Heat stack's status, parameter names, and filtered outputs.",
        arguments=_StackArguments,
        output=_StackDetail,
        minimum_scope="mcp:read",
        effect="read",
        service_flag=None,
        timeout_seconds=15,
        result_max_bytes=16 * 1024,
        handler=_handler(_get_stack),
    ),
    RegistryEntry(
        name="afterglow_orchestration_stack_resource_list",
        description="List resources in an OpenStack Heat stack.",
        arguments=_StackListArguments,
        output=_Resources,
        minimum_scope="mcp:read",
        effect="read",
        service_flag=None,
        timeout_seconds=15,
        result_max_bytes=128 * 1024,
        handler=_handler(_list_resources),
    ),
    RegistryEntry(
        name="afterglow_orchestration_stack_event_list",
        description="List the latest events in an OpenStack Heat stack.",
        arguments=_StackListArguments,
        output=_Events,
        minimum_scope="mcp:read",
        effect="read",
        service_flag=None,
        timeout_seconds=15,
        result_max_bytes=128 * 1024,
        handler=_handler(_list_events),
    ),
    RegistryEntry(
        name="afterglow_orchestration_stack_create",
        description="Create an OpenStack Heat stack from an inline template and parameters.",
        arguments=_CreateArguments,
        output=_CreatedStack,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag=None,
        timeout_seconds=60,
        result_max_bytes=64 * 1024,
        handler=_checked(_create_stack),
        preview_builder=_checked(_preview_create),
    ),
    RegistryEntry(
        name="afterglow_orchestration_stack_delete",
        description="Delete an OpenStack Heat stack and its non-retained resources.",
        arguments=_StackArguments,
        output=_DeletedStack,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag=None,
        timeout_seconds=30,
        result_max_bytes=64 * 1024,
        handler=_handler(_delete_stack),
        preview_builder=_handler(_preview_delete),
        destructive=True,
    ),
)
