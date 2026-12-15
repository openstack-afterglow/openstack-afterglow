"""Consumer-MCP tools: Designate zones and recordsets."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from hashlib import sha256
from ipaddress import IPv4Address, IPv6Address
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from keystoneauth1 import exceptions as keystone_errors
from openstack import exceptions as sdk_errors
from pydantic import AfterValidator, Field, SerializerFunctionWrapHandler, model_serializer, model_validator
from pydantic.json_schema import SkipJsonSchema

from app.services.mcp_control_plane.registry_types import (
    ConsumerCloudContext,
    McpDomainArguments,
    McpDomainOutput,
    McpMutationPreview,
    RegistryEntry,
)
from app.services.mcp_control_plane.sdk import check_mutation_dispatch, run_sdk

_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII | re.IGNORECASE)
_SERVICE_LABEL = re.compile(r"_[a-z0-9](?:[a-z0-9_-]{0,60}[a-z0-9])?", re.ASCII | re.IGNORECASE)
_DOT_ATOM = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*")
_QUOTED = r'"(?:[^"\\]|\\.)*"'
_TXT = re.compile(rf'(?:{_QUOTED}|[^"\\\s]+)')
_CAA = re.compile(rf'([0-9]{{1,3}}) ([A-Za-z0-9]{{1,15}}) ({_QUOTED}|[^"\\\s]+)')
_UNAVAILABLE = "Designate is unavailable for this project"
_INVALID = "Designate returned invalid resource metadata"
_LIST_RESULT_BYTES = 128 * 1024
_OUTPUT_TEXT_CHARS = 255
_OUTPUT_RECORDS = 20
_OUTPUT_TEXT_JSON_BYTES = 700  # Keep 20 values, description, and metadata under 16 KiB.


def _json_bytes(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _output_text(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError(_INVALID)
    value = value[:_OUTPUT_TEXT_CHARS]
    try:
        if _json_bytes(value) <= _OUTPUT_TEXT_JSON_BYTES:
            return value
        lower, upper = 0, len(value)
        while lower + 1 < upper:
            middle = (lower + upper) // 2
            if _json_bytes(value[:middle]) <= _OUTPUT_TEXT_JSON_BYTES:
                lower = middle
            else:
                upper = middle
        return value[:lower]
    except UnicodeEncodeError:
        raise ValueError(_INVALID) from None


def _fqdn(value: str, *, owner: bool = False) -> str:
    if not value.endswith(".") or len(value) > 254:
        raise ValueError("Expected a fully qualified DNS name ending with a dot")
    for index, label in enumerate(value[:-1].split(".")):
        if _HOST_LABEL.fullmatch(label) or (
            owner and (_SERVICE_LABEL.fullmatch(label) or (index == 0 and label == "*"))
        ):
            continue
        raise ValueError("Invalid DNS name label")
    return value.lower()


def _owner_name(value: str) -> str:
    return _fqdn(value, owner=True)


def _email(value: str) -> str:
    local, _, domain = value.rpartition("@")
    if len(local) > 64 or not _DOT_ATOM.fullmatch(local) or "." not in domain or domain.endswith("."):
        raise ValueError("Expected a zone contact email address")
    return f"{local}@{_fqdn(domain + '.')[:-1]}"


def _plain(value: str) -> str:
    if not value.isprintable() and value:
        raise ValueError("Control and non-printing characters are not allowed")
    return value


RecordType = Literal["A", "AAAA", "CNAME", "MX", "TXT", "SRV", "CAA"]
RecordValues = Annotated[
    list[Annotated[str, Field(min_length=1, max_length=272), AfterValidator(_plain)]],
    Field(min_length=1, max_length=20),
]
TTL = Annotated[int, Field(ge=60, le=86400)]
Description = Annotated[str, Field(max_length=255), AfterValidator(_plain)]
Limit = Annotated[int, Field(ge=1, le=100)]


def _uint16(value: str) -> bool:
    return bool(re.fullmatch(r"[0-9]{1,5}", value)) and int(value) <= 65535


def _validate_records(kind: str, records: list[str]) -> None:
    if kind == "CNAME" and len(records) != 1:
        raise ValueError("A CNAME recordset must contain exactly one record")
    for record in records:
        try:
            match kind:
                case "A":
                    IPv4Address(record)
                case "AAAA":
                    if "%" in record:
                        raise ValueError
                    IPv6Address(record)
                case "CNAME":
                    _fqdn(record)
                case "MX" | "SRV":
                    fields = record.split(" ")
                    if len(fields) != (2 if kind == "MX" else 4) or not all(_uint16(v) for v in fields[:-1]):
                        raise ValueError
                    if fields[-1] != ".":
                        _fqdn(fields[-1])
                case "TXT":
                    if len(record.encode("utf-8")) > 255 or not _TXT.fullmatch(record):
                        raise ValueError
                case "CAA":
                    caa = _CAA.fullmatch(record)
                    if not caa or int(caa[1]) > 255 or len(caa[3].encode("utf-8")) > 255:
                        raise ValueError
                case _:
                    raise ValueError
        except ValueError:
            raise ValueError(f"Invalid {kind} record data") from None


class ZoneListArguments(McpDomainArguments):
    limit: Limit = 50


class ZoneArguments(McpDomainArguments):
    zone_id: UUID = Field(strict=False)


class ZoneCreateArguments(McpDomainArguments):
    name: Annotated[str, Field(min_length=1, max_length=254), AfterValidator(_fqdn)]
    email: Annotated[str, Field(min_length=3, max_length=254), AfterValidator(_email)]
    ttl: TTL


class RecordsetListArguments(ZoneArguments):
    limit: Limit = 50


class RecordsetArguments(ZoneArguments):
    recordset_id: UUID = Field(strict=False)


class RecordsetCreateArguments(ZoneArguments):
    name: Annotated[str, Field(min_length=1, max_length=254), AfterValidator(_owner_name)]
    type: RecordType
    records: RecordValues
    ttl: TTL | None = None
    description: Description | None = None

    @model_validator(mode="after")
    def validate_record_data(self) -> Self:
        _validate_records(self.type, self.records)
        return self


class RecordsetUpdateArguments(RecordsetArguments):
    records: RecordValues | SkipJsonSchema[None] = None
    ttl: TTL | None = None
    description: Description | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        if not self.model_fields_set.intersection({"records", "ttl", "description"}):
            raise ValueError("A recordset update must supply records, TTL, or description")
        if "records" in self.model_fields_set and self.records is None:
            raise ValueError("Record data cannot be null")
        return self

    @model_serializer(mode="wrap")
    def serialize_patch(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # Preserve omission separately from explicit null across registry revalidation.
        return {key: value for key, value in handler(self).items() if key in self.model_fields_set}


class ZoneOutput(McpDomainOutput):
    id: UUID
    name: str
    type: Literal["PRIMARY", "SECONDARY"]
    ttl: int | None
    status: str


class ZoneListOutput(McpDomainOutput):
    zones: list[ZoneOutput]


class RecordsetOutput(McpDomainOutput):
    id: UUID
    zone_id: UUID
    name: str
    type: str
    ttl: int | None
    status: str
    records: list[Annotated[str, Field(max_length=_OUTPUT_TEXT_CHARS)]] = Field(max_length=_OUTPUT_RECORDS)
    description: str | None = Field(max_length=_OUTPUT_TEXT_CHARS)
    record_count: int


class RecordsetListOutput(McpDomainOutput):
    recordsets: list[RecordsetOutput]


class ZoneDeleteOutput(ZoneOutput):
    requested_action: Literal["delete"] = "delete"


class RecordsetDeleteOutput(RecordsetOutput):
    requested_action: Literal["delete"] = "delete"


def _request(dns: Any, method: str, path: str, *, expected: tuple[int, ...], **kwargs: Any) -> Any:
    # Exact native JSON proves ids and ownership without SDK request-seeded attributes.
    check_mutation_dispatch()
    response = dns.request(
        path,
        method,
        raise_exc=False,
        allow_reauth=False,
        redirect=False,
        connect_retries=0,
        status_code_retries=0,
        skip_cache=True,
        **kwargs,
    )
    if response.status_code not in expected:
        raise ValueError(_UNAVAILABLE)
    if method == "DELETE":
        return None
    try:
        payload = response.json()
    except ValueError:
        raise ValueError(_INVALID) from None
    if not isinstance(payload, dict):
        raise ValueError(_INVALID)
    return payload


def _zone_is_owned(zone: dict[str, Any], project_id: str) -> bool:
    return zone.get("project_id") == project_id and zone.get("shared") is False


def _zone(dns: Any, project_id: str, zone_id: UUID) -> dict[str, Any]:
    zone = _request(dns, "GET", f"/zones/{zone_id}", expected=(200,))
    if not _zone_is_owned(zone, project_id) or zone.get("id") != str(zone_id):
        raise ValueError("Designate zone ownership cannot be proven")
    return zone


def _zone_metadata(zone: dict[str, Any]) -> dict[str, Any]:
    kind = zone.get("type")
    if kind not in ("PRIMARY", "SECONDARY"):
        raise ValueError(_INVALID)
    return {
        "id": _resource_id(zone),
        "name": _provider_name(zone),
        "type": kind,
        "ttl": _resource_ttl(zone),
        "status": _resource_enum(zone, "status"),
    }


def _resource_id(resource: dict[str, Any]) -> UUID:
    value = resource.get("id")
    if isinstance(value, str) and len(value) == 36:
        try:
            return UUID(value)
        except ValueError:
            pass
    raise ValueError(_INVALID)


def _resource_enum(resource: dict[str, Any], name: str) -> str:
    value = resource.get(name)
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,31}", value):
        raise ValueError(_INVALID)
    return value


def _resource_ttl(resource: dict[str, Any]) -> int | None:
    ttl = resource.get("ttl")
    if ttl is not None and (type(ttl) is not int or not 0 <= ttl <= 2147483647):
        raise ValueError(_INVALID)
    return ttl


def _provider_name(resource: dict[str, Any], *, owner: bool = False) -> str:
    name = resource.get("name")
    if isinstance(name, str):
        try:
            return _fqdn(name, owner=owner)
        except ValueError:
            pass
    raise ValueError(_INVALID)


def _in_zone(name: str, zone_name: str) -> bool:
    return name == zone_name or name.endswith("." + zone_name)


def _recordset_metadata(recordset: dict[str, Any], zone: dict[str, Any], project_id: str) -> dict[str, Any]:
    if recordset.get("project_id") != project_id or recordset.get("zone_id") != zone["id"]:
        raise ValueError("Designate recordset ownership cannot be proven")
    name = _provider_name(recordset, owner=True)
    if not _in_zone(name, _provider_name(zone)):
        raise ValueError("Designate recordset does not belong to the zone")
    records = recordset.get("records")
    if not isinstance(records, list):
        raise ValueError(_INVALID)
    description = recordset.get("description")
    return {
        "id": _resource_id(recordset),
        "zone_id": UUID(zone["id"]),
        "name": name,
        "type": _resource_enum(recordset, "type"),
        "ttl": _resource_ttl(recordset),
        "status": _resource_enum(recordset, "status"),
        "record_count": len(records),
        "records": [_output_text(value) for value in records[:_OUTPUT_RECORDS]],
        "description": _output_text(description) if description is not None else None,
    }


def _page(dns: Any, path: str, key: str, limit: int) -> list[dict[str, Any]]:
    page = _request(dns, "GET", path, expected=(200,), params={"limit": limit}).get(key)
    if not isinstance(page, list):
        raise ValueError(_INVALID)
    page = page[:limit]
    if not all(isinstance(item, dict) for item in page):
        raise ValueError(_INVALID)
    return page


def _recordset_path(args: ZoneArguments) -> str:
    return f"/zones/{args.zone_id}/recordsets"


def _read_recordset(
    dns: Any, project_id: str, args: RecordsetArguments
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    zone = _zone(dns, project_id, args.zone_id)
    record = _request(dns, "GET", f"{_recordset_path(args)}/{args.recordset_id}", expected=(200,))
    summary = _recordset_metadata(record, zone, project_id)
    if summary["id"] != args.recordset_id:
        raise ValueError("Designate recordset identity cannot be proven")
    return zone, record, summary


async def _with_dns[Result](context: ConsumerCloudContext, operation: Callable[..., Result], *args: Any) -> Result:
    def invoke(conn: Any) -> Result:
        return operation(conn.dns, context.project_id, *args)

    try:
        async with context.openstack_connection() as conn:
            return await run_sdk(invoke, conn)
    except (keystone_errors.ClientException, sdk_errors.SDKException):
        raise ValueError(_UNAVAILABLE) from None


def _list_zones(dns: Any, project_id: str, args: ZoneListArguments) -> ZoneListOutput:
    return ZoneListOutput(
        zones=[
            ZoneOutput(**_zone_metadata(zone))
            for zone in _page(dns, "/zones", "zones", args.limit)
            if _zone_is_owned(zone, project_id)
        ]
    )


async def _zone_list(context: ConsumerCloudContext, args: ZoneListArguments) -> ZoneListOutput:
    return await _with_dns(context, _list_zones, args)


def _get_zone(dns: Any, project_id: str, args: ZoneArguments) -> ZoneOutput:
    return ZoneOutput(**_zone_metadata(_zone(dns, project_id, args.zone_id)))


async def _zone_get(context: ConsumerCloudContext, args: ZoneArguments) -> ZoneOutput:
    return await _with_dns(context, _get_zone, args)


def _preview(
    project_id: str,
    identity: str,
    action: str,
    change: dict[str, Any],
    effect: str,
    *,
    state: str | None = None,
    parent: str | None = None,
) -> McpMutationPreview:
    fingerprint = sha256(
        json.dumps(
            {"project_id": project_id, "identity": identity, "action": action, "change": change},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return McpMutationPreview(
        resource_identity=identity,
        current_state=state,
        intended_transition=action,
        dependent_resources=[parent] if parent else [],
        destructive=action == "delete",
        estimated_effect=effect,
        fingerprint=fingerprint,
    )


def _zone_create_or_preview(
    dns: Any, project_id: str, args: ZoneCreateArguments, *, preview: bool
) -> ZoneOutput | McpMutationPreview:
    # Only primary zones are created; the type is not an argument (a single-value schema is a `const`).
    change = {"name": args.name, "email": args.email, "ttl": args.ttl, "type": "PRIMARY"}
    if preview:
        if not dns.get_endpoint():
            raise ValueError(_UNAVAILABLE)
        return _preview(project_id, f"designate-zone:{args.name}", "create", change, "Create a primary DNS zone")
    zone = _request(dns, "POST", "/zones", expected=(201, 202), json=change)
    if not _zone_is_owned(zone, project_id) or _provider_name(zone) != args.name or zone.get("type") != "PRIMARY":
        raise ValueError("Designate zone ownership or identity cannot be proven")
    return ZoneOutput(**_zone_metadata(zone))


def _zone_delete_or_preview(
    dns: Any, project_id: str, args: ZoneArguments, *, preview: bool
) -> ZoneDeleteOutput | McpMutationPreview:
    zone = _zone(dns, project_id, args.zone_id)
    summary = _zone_metadata(zone)
    if preview:
        return _preview(
            project_id,
            f"designate-zone:{args.zone_id}",
            "delete",
            {"version": zone.get("version"), "serial": zone.get("serial")},
            f"Delete {summary['name']} and its recordsets",
            state=summary["status"],
        )
    _request(dns, "DELETE", f"/zones/{args.zone_id}", expected=(202,))
    return ZoneDeleteOutput(**summary)


def _list_recordsets(dns: Any, project_id: str, args: RecordsetListArguments) -> RecordsetListOutput:
    zone = _zone(dns, project_id, args.zone_id)
    recordsets = []
    remaining = _LIST_RESULT_BYTES - _json_bytes({"recordsets": []})
    for record in _page(dns, _recordset_path(args), "recordsets", args.limit):
        result = RecordsetOutput(**_recordset_metadata(record, zone, project_id))
        remaining -= _json_bytes(result.model_dump(mode="json")) + bool(recordsets)
        if remaining < 0:
            break
        recordsets.append(result)
    return RecordsetListOutput(recordsets=recordsets)


async def _recordset_list(context: ConsumerCloudContext, args: RecordsetListArguments) -> RecordsetListOutput:
    return await _with_dns(context, _list_recordsets, args)


def _get_recordset(dns: Any, project_id: str, args: RecordsetArguments) -> RecordsetOutput:
    _, _, summary = _read_recordset(dns, project_id, args)
    return RecordsetOutput(**summary)


async def _recordset_get(context: ConsumerCloudContext, args: RecordsetArguments) -> RecordsetOutput:
    return await _with_dns(context, _get_recordset, args)


def _recordset_create_or_preview(
    dns: Any,
    project_id: str,
    args: RecordsetCreateArguments,
    *,
    preview: bool,
) -> RecordsetOutput | McpMutationPreview:
    zone = _zone(dns, project_id, args.zone_id)
    if not _in_zone(args.name, _provider_name(zone)):
        raise ValueError("Recordset name must be within the Designate zone")
    change = {
        "name": args.name,
        "type": args.type,
        "records": args.records,
        **({"ttl": args.ttl} if args.ttl is not None else {}),
        **({"description": args.description} if args.description is not None else {}),
    }
    if preview:
        return _preview(
            project_id,
            f"designate-recordset:{args.zone_id}:{args.name}:{args.type}",
            "create",
            change,
            f"Create a {args.type} recordset with {len(args.records)} records",
            parent=f"designate-zone:{args.zone_id}",
        )
    record = _request(dns, "POST", _recordset_path(args), expected=(201, 202), json=change)
    summary = _recordset_metadata(record, zone, project_id)
    if summary["name"] != args.name or summary["type"] != args.type:
        raise ValueError("Designate recordset identity cannot be proven")
    return RecordsetOutput(**summary)


def _recordset_change_or_preview(
    dns: Any,
    project_id: str,
    args: RecordsetArguments,
    *,
    preview: bool,
) -> RecordsetOutput | RecordsetDeleteOutput | McpMutationPreview:
    zone, record, summary = _read_recordset(dns, project_id, args)
    kind = summary["type"]
    if kind in {"NS", "SOA"}:
        raise ValueError("Designate SOA and NS recordsets cannot be modified")
    path = f"{_recordset_path(args)}/{args.recordset_id}"
    identity = f"designate-recordset:{args.zone_id}:{args.recordset_id}"
    parent = f"designate-zone:{args.zone_id}"
    version = record.get("version")
    if isinstance(args, RecordsetUpdateArguments):
        patch = args.model_dump(include={"records", "ttl", "description"}, exclude_unset=True)
        if args.records is not None:
            _validate_records(kind, args.records)
        if preview:
            return _preview(
                project_id,
                identity,
                "update",
                {"version": version, "patch": patch},
                f"Update {', '.join(sorted(patch))} on the {kind} recordset",
                state=summary["status"],
                parent=parent,
            )
        updated = _request(dns, "PUT", path, expected=(200, 202), json=patch)
        after = _recordset_metadata(updated, zone, project_id)
        if after["id"] != args.recordset_id or after["name"] != summary["name"] or after["type"] != kind:
            raise ValueError("Designate recordset identity cannot be proven")
        return RecordsetOutput(**after)
    if preview:
        return _preview(
            project_id,
            identity,
            "delete",
            {"version": version},
            f"Delete the {kind} recordset",
            state=summary["status"],
            parent=parent,
        )
    _request(dns, "DELETE", path, expected=(202,))
    return RecordsetDeleteOutput(**summary)


def _mutation(
    name: str,
    description: str,
    arguments: type[McpDomainArguments],
    output: type[McpDomainOutput],
    operation: Callable[..., Any],
) -> RegistryEntry:
    async def handler(context: ConsumerCloudContext, args: McpDomainArguments) -> McpDomainOutput:
        return await _with_dns(context, lambda dns, project: operation(dns, project, args, preview=False))

    async def preview(context: ConsumerCloudContext, args: McpDomainArguments) -> McpMutationPreview:
        return await _with_dns(context, lambda dns, project: operation(dns, project, args, preview=True))

    return RegistryEntry(
        name=f"afterglow_dns_{name}",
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
        destructive=name.endswith("_delete"),
    )


def _read(
    name: str,
    description: str,
    arguments: type[McpDomainArguments],
    output: type[McpDomainOutput],
    handler: Callable[..., Any],
) -> RegistryEntry:
    return RegistryEntry(
        name=f"afterglow_dns_{name}",
        description=description,
        arguments=arguments,
        output=output,
        minimum_scope="mcp:read",
        effect="read",
        service_flag=None,
        timeout_seconds=15,
        result_max_bytes=_LIST_RESULT_BYTES if name.endswith("_list") else 16 * 1024,
        handler=handler,
    )


ENTRIES: tuple[RegistryEntry, ...] = (
    _read("zone_list", "List owned unshared Designate DNS zones.", ZoneListArguments, ZoneListOutput, _zone_list),
    _read("zone_get", "Get metadata for an owned unshared Designate DNS zone.", ZoneArguments, ZoneOutput, _zone_get),
    _mutation(
        "zone_create", "Create a primary Designate DNS zone.", ZoneCreateArguments, ZoneOutput, _zone_create_or_preview
    ),
    _mutation(
        "zone_delete",
        "Delete an owned unshared Designate DNS zone and its recordsets.",
        ZoneArguments,
        ZoneDeleteOutput,
        _zone_delete_or_preview,
    ),
    _read(
        "recordset_list",
        "List Designate DNS recordsets and their bounded record data in an owned unshared zone.",
        RecordsetListArguments,
        RecordsetListOutput,
        _recordset_list,
    ),
    _read(
        "recordset_get",
        "Get an owned Designate DNS recordset and its bounded record data in an unshared zone.",
        RecordsetArguments,
        RecordsetOutput,
        _recordset_get,
    ),
    _mutation(
        "recordset_create",
        "Create a Designate DNS recordset in an owned unshared zone.",
        RecordsetCreateArguments,
        RecordsetOutput,
        _recordset_create_or_preview,
    ),
    _mutation(
        "recordset_update",
        "Update records, TTL, or description on an owned Designate DNS recordset.",
        RecordsetUpdateArguments,
        RecordsetOutput,
        _recordset_change_or_preview,
    ),
    _mutation(
        "recordset_delete",
        "Delete an owned Designate DNS recordset other than SOA or NS.",
        RecordsetArguments,
        RecordsetDeleteOutput,
        _recordset_change_or_preview,
    ),
)
