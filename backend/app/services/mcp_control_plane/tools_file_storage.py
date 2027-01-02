"""Consumer-MCP tools: Manila shares, access rules and export locations."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from hashlib import sha256
from ipaddress import ip_address, ip_network
from typing import Annotated, Any, Literal, Self
from unicodedata import category
from uuid import UUID

from keystoneauth1.exceptions import CatalogException, ClientException
from openstack import exceptions as sdk_exceptions
from pydantic import AfterValidator, Field, model_validator
from requests import RequestException

from app.services.mcp_control_plane.connection import McpConsumerConnectionError
from app.services.mcp_control_plane.registry_types import (
    ConsumerCloudContext,
    McpDomainArguments,
    McpDomainOutput,
    McpMutationPreview,
    RegistryEntry,
)
from app.services.mcp_control_plane.sdk import check_mutation_dispatch, run_sdk

_MICROVERSION = "2.65"
_SNAPSHOT_SAMPLE_SIZE = 5
_EXPORT_LIMIT = 8
_UNAVAILABLE = "Manila is unavailable for this project"
_NOT_FOUND = "Manila resource was not found in this project"
_BAD_RESPONSE = "Manila returned incomplete or invalid resource data"


def _plain(value: str) -> str:
    if not value.strip() or any(category(char) in {"Cc", "Cf", "Cs"} for char in value):
        raise ValueError("Text must not be blank or contain control characters")
    return value


_Name = Annotated[str, Field(min_length=1, max_length=255), AfterValidator(_plain)]
_ResourceId = Annotated[UUID, Field(strict=False)]
_Size = Annotated[int, Field(ge=1, le=16384)]
_Limit = Annotated[int, Field(ge=1, le=100)]


class ShareListArguments(McpDomainArguments):
    limit: _Limit = 50


class ShareArguments(McpDomainArguments):
    share_id: _ResourceId


class ShareCreateArguments(McpDomainArguments):
    name: _Name
    size_gb: _Size
    protocol: Literal["NFS", "CIFS", "CEPHFS"]
    share_type: _Name | None = None
    share_network_id: _ResourceId | None = None


class ShareExtendArguments(ShareArguments):
    new_size_gb: _Size


class AccessRuleListArguments(ShareArguments):
    limit: _Limit = 50


class AccessRuleGrantArguments(ShareArguments):
    access_type: Literal["ip", "cephx", "user"]
    access_to: _Name
    access_level: Literal["rw", "ro"]

    @model_validator(mode="after")
    def validate_access_target(self) -> Self:
        target = self.access_to
        if self.access_type == "ip":
            try:
                if "%" in target:
                    raise ValueError
                if "/" in target:
                    ip_network(target)
                else:
                    ip_address(target)
            except ValueError:
                raise ValueError("Manila IP access requires an IP address or network CIDR") from None
        elif self.access_type == "cephx":
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", target):
                raise ValueError("Invalid Manila CephX identity")
        elif not re.fullmatch(r"[A-Za-z0-9_.@$-]{4,255}", target) or not target.strip("."):
            raise ValueError("Invalid Manila user identity")
        return self


class AccessRuleRevokeArguments(ShareArguments):
    access_rule_id: _ResourceId


class ShareOutput(McpDomainOutput):
    id: str
    name: str | None
    status: str
    size_gb: int
    protocol: str
    share_type: str | None
    share_network_id: str | None


class ShareListOutput(McpDomainOutput):
    shares: list[ShareOutput]


class AccessRulesSummary(McpDomainOutput):
    status: str | None
    read_only: int
    read_write: int
    truncated: bool


class ShareDetailOutput(ShareOutput):
    export_locations: list[str]
    export_locations_truncated: bool
    access_rules: AccessRulesSummary


class AccessRuleOutput(McpDomainOutput):
    id: str
    share_id: str
    access_type: str
    access_to: str
    access_level: Literal["rw", "ro"]
    state: str | None


class AccessRuleListOutput(McpDomainOutput):
    access_rules: list[AccessRuleOutput]
    truncated: bool


class ShareExtendOutput(McpDomainOutput):
    share_id: str
    requested_size_gb: int
    status: Literal["accepted"] = "accepted"


class ShareDeleteOutput(McpDomainOutput):
    share_id: str
    status: Literal["accepted"] = "accepted"


class AccessRuleRevokeOutput(McpDomainOutput):
    share_id: str
    access_rule_id: str
    status: Literal["accepted"] = "accepted"


@asynccontextmanager
async def _manila(context: ConsumerCloudContext) -> AsyncIterator[Any]:
    try:
        async with context.openstack_connection() as conn:
            yield await run_sdk(lambda: conn.shared_file_system)
    except (
        CatalogException,
        sdk_exceptions.EndpointNotFound,
        sdk_exceptions.ServiceDisabledException,
        sdk_exceptions.ServiceDiscoveryException,
        sdk_exceptions.NotSupported,
        McpConsumerConnectionError,
    ):
        raise ValueError(_UNAVAILABLE) from None
    except sdk_exceptions.ResourceNotFound:
        raise ValueError(_NOT_FOUND) from None
    except (sdk_exceptions.SDKException, ClientException, RequestException):
        raise ValueError("Manila could not complete the request") from None


def _request(proxy: Any, method: str, path: str, **kwargs: Any) -> Any:
    # Raw proxy requests preserve the exact provider response (without SDK-seeded IDs),
    # support snapshot share_id filtering, and send a single deny_access action.
    if method != "get":
        check_mutation_dispatch()
    response = getattr(proxy, method)(path, microversion=_MICROVERSION, **kwargs)
    sdk_exceptions.raise_from_response(response)
    if not 200 <= response.status_code < 300:
        raise ValueError("Manila could not complete the request")
    return response


def _payload(response: Any) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        raise ValueError(_BAD_RESPONSE) from None
    if not isinstance(payload, dict):
        raise ValueError(_BAD_RESPONSE)
    return payload


def _record(payload: dict[str, Any], key: str) -> dict[str, Any]:
    value = payload.get(key)
    if not isinstance(value, dict):
        raise ValueError(_BAD_RESPONSE)
    return value


def _records(payload: dict[str, Any], key: str) -> list[Any]:
    value = payload.get(key)
    if not isinstance(value, list):
        raise ValueError(_BAD_RESPONSE)
    return value


def _id(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError(_BAD_RESPONSE)
    try:
        return str(UUID(value))
    except ValueError:
        raise ValueError(_BAD_RESPONSE) from None


def _text(value: Any, *, max_length: int = 255) -> str:
    if not isinstance(value, str) or not value or len(value) > max_length:
        raise ValueError(_BAD_RESPONSE)
    return _plain(value)


def _optional_text(value: Any) -> str | None:
    return None if value in (None, "") else _text(value)


def _require_owner(raw: dict[str, Any], project_id: str) -> None:
    owners = [raw[key] for key in ("project_id", "tenant_id", "owner") if raw.get(key) is not None]
    if not owners or any(owner != project_id for owner in owners):
        raise ValueError(_NOT_FOUND)


def _require_private(raw: dict[str, Any]) -> None:
    if raw.get("is_public") is not False:
        raise ValueError("Manila mutations require a private resource")


def _share_output(raw: dict[str, Any]) -> ShareOutput:
    size = raw.get("size")
    if type(size) is not int or size < 1:
        raise ValueError(_BAD_RESPONSE)
    network_id = raw.get("share_network_id")
    return ShareOutput(
        id=_id(raw.get("id")),
        name=_optional_text(raw.get("name")),
        status=_text(raw.get("status")),
        size_gb=size,
        protocol=_text(raw.get("share_proto")),
        share_type=_optional_text(raw.get("share_type_name") or raw.get("share_type")),
        share_network_id=_id(network_id) if network_id else None,
    )


async def _share(proxy: Any, project_id: str, share_id: str, *, mutation: bool = False) -> dict[str, Any]:
    raw = _record(_payload(await run_sdk(_request, proxy, "get", f"/shares/{share_id}")), "share")
    _require_owner(raw, project_id)
    if _id(raw.get("id")) != share_id:
        raise ValueError(_NOT_FOUND)
    if mutation:
        _require_private(raw)
    return raw


def _rule_level(raw: Any, share_id: str, *, scoped_list: bool) -> Literal["rw", "ro"]:
    if not isinstance(raw, dict):
        raise ValueError(_BAD_RESPONSE)
    # Manila's share-filtered index omits share_id; the exact rule GET includes it.
    # Any explicit relationship must match, even on the scoped index.
    if raw.get("share_id", share_id if scoped_list else None) != share_id:
        raise ValueError(_NOT_FOUND)
    level = raw.get("access_level")
    if level not in ("rw", "ro"):
        raise ValueError(_BAD_RESPONSE)
    return level


def _rule_output(raw: Any, share_id: str, *, scoped_list: bool = False) -> AccessRuleOutput:
    level = _rule_level(raw, share_id, scoped_list=scoped_list)
    return AccessRuleOutput(
        id=_id(raw.get("id")),
        share_id=share_id,
        access_type=_text(raw.get("access_type")),
        access_to=_text(raw.get("access_to")),
        access_level=level,
        state=_optional_text(raw.get("state")),
    )


async def _rules(proxy: Any, share_id: str) -> list[Any]:
    response = await run_sdk(_request, proxy, "get", "/share-access-rules", params={"share_id": share_id})
    return _records(_payload(response), "access_list")


async def _rule(proxy: Any, share_id: str, rule_id: str) -> AccessRuleOutput:
    response = await run_sdk(_request, proxy, "get", f"/share-access-rules/{rule_id}")
    rule = _rule_output(_record(_payload(response), "access"), share_id)
    if rule.id != rule_id:
        raise ValueError(_NOT_FOUND)
    return rule


async def _exports(proxy: Any, share_id: str) -> tuple[list[str], bool]:
    response = await run_sdk(_request, proxy, "get", f"/shares/{share_id}/export_locations")
    paths: list[str] = []
    for item in _records(_payload(response), "export_locations"):
        if not isinstance(item, dict) or item.get("is_admin_only") is not False:
            continue
        path = _text(item.get("path"), max_length=1024)
        # Return native mount paths only, not a URL or credential-bearing URI.
        if len(path.encode()) > 1024 or any(token in path for token in ("://", "@", "?", "#")):
            continue
        if len(paths) == _EXPORT_LIMIT:
            return paths, True
        paths.append(path)
    return paths, False


async def _share_list(context: ConsumerCloudContext, args: ShareListArguments) -> ShareListOutput:
    async with _manila(context) as proxy:
        response = await run_sdk(_request, proxy, "get", "/shares/detail", params={"limit": args.limit})
    shares = []
    for raw in _records(_payload(response), "shares")[: args.limit]:
        if not isinstance(raw, dict):
            raise ValueError(_BAD_RESPONSE)
        _require_owner(raw, context.project_id)
        shares.append(_share_output(raw))
    return ShareListOutput(shares=shares)


async def _share_get(context: ConsumerCloudContext, args: ShareArguments) -> ShareDetailOutput:
    share_id = str(args.share_id)
    async with _manila(context) as proxy:
        raw = await _share(proxy, context.project_id, share_id)
        share = _share_output(raw)
        paths, paths_truncated = await _exports(proxy, share_id)
        rules = await _rules(proxy, share_id)
    sample_size = min(len(rules), 100)
    read_only = sum(_rule_level(item, share_id, scoped_list=True) == "ro" for item in rules[:sample_size])
    return ShareDetailOutput(
        **share.model_dump(),
        export_locations=paths,
        export_locations_truncated=paths_truncated,
        access_rules=AccessRulesSummary(
            status=_optional_text(raw.get("access_rules_status")),
            read_only=read_only,
            read_write=sample_size - read_only,
            truncated=sample_size < len(rules),
        ),
    )


def _preview(
    context: ConsumerCloudContext,
    identity: str,
    transition: str,
    change: dict[str, Any],
    *,
    state: str | None = None,
    dependencies: tuple[str, ...] = (),
    destructive: bool = False,
    effect: str,
) -> McpMutationPreview:
    fingerprint = sha256(
        json.dumps(
            {
                "project_id": context.project_id,
                "identity": identity,
                "transition": transition,
                "state": state,
                "dependencies": dependencies,
                "change": change,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return McpMutationPreview(
        resource_identity=identity,
        current_state=state,
        intended_transition=transition,
        dependent_resources=list(dependencies),
        destructive=destructive,
        estimated_effect=effect,
        fingerprint=fingerprint,
    )


async def _create_fields(proxy: Any, project_id: str, args: ShareCreateArguments) -> dict[str, Any]:
    fields: dict[str, Any] = {"name": args.name, "size": args.size_gb, "share_proto": args.protocol, "is_public": False}
    if args.share_type is not None:
        fields["share_type"] = args.share_type
    if args.share_network_id is not None:
        network_id = str(args.share_network_id)
        response = await run_sdk(_request, proxy, "get", f"/share-networks/{network_id}")
        network = _record(_payload(response), "share_network")
        _require_owner(network, project_id)
        if _id(network.get("id")) != network_id or network.get("is_public") is True:
            raise ValueError(_NOT_FOUND)
        fields["share_network_id"] = network_id
    return fields


async def _share_create_preview(context: ConsumerCloudContext, args: ShareCreateArguments) -> McpMutationPreview:
    async with _manila(context) as proxy:
        fields = await _create_fields(proxy, context.project_id, args)
    network = (f"manila-share-network:{args.share_network_id}",) if args.share_network_id is not None else ()
    return _preview(
        context,
        f"manila-share:{args.name}",
        "create",
        fields,
        dependencies=network,
        effect=f"Create a private {args.size_gb} GiB {args.protocol} share",
    )


async def _share_create(context: ConsumerCloudContext, args: ShareCreateArguments) -> ShareOutput:
    async with _manila(context) as proxy:
        fields = await _create_fields(proxy, context.project_id, args)
        response = await run_sdk(_request, proxy, "post", "/shares", json={"share": fields})
        created = _record(_payload(response), "share")
        if any(created.get(key) is not None for key in ("project_id", "tenant_id", "owner")):
            _require_owner(created, context.project_id)
        raw = await _share(proxy, context.project_id, _id(created.get("id")), mutation=True)
    return _share_output(raw)


async def _extend_source(proxy: Any, project_id: str, args: ShareExtendArguments) -> ShareOutput:
    share = _share_output(await _share(proxy, project_id, str(args.share_id), mutation=True))
    if args.new_size_gb <= share.size_gb:
        raise ValueError("Manila share size must increase")
    return share


async def _share_extend_preview(context: ConsumerCloudContext, args: ShareExtendArguments) -> McpMutationPreview:
    async with _manila(context) as proxy:
        share = await _extend_source(proxy, context.project_id, args)
    return _preview(
        context,
        f"manila-share:{share.id}",
        "extend",
        {"old_size_gb": share.size_gb, "new_size_gb": args.new_size_gb},
        state=share.status,
        effect=f"Extend the share from {share.size_gb} to {args.new_size_gb} GiB",
    )


async def _share_extend(context: ConsumerCloudContext, args: ShareExtendArguments) -> ShareExtendOutput:
    async with _manila(context) as proxy:
        share = await _extend_source(proxy, context.project_id, args)
        await run_sdk(
            _request, proxy, "post", f"/shares/{share.id}/action", json={"extend": {"new_size": args.new_size_gb}}
        )
    return ShareExtendOutput(share_id=share.id, requested_size_gb=args.new_size_gb)


async def _snapshot_sample(proxy: Any, project_id: str, share_id: str) -> tuple[str, ...]:
    response = await run_sdk(
        _request, proxy, "get", "/snapshots/detail", params={"share_id": share_id, "limit": _SNAPSHOT_SAMPLE_SIZE}
    )
    payload = _payload(response)
    records = _records(payload, "snapshots")
    if not records and payload.get("share_snapshots_links"):
        raise ValueError("Manila share snapshot inventory could not be verified")
    snapshot_ids = []
    for raw in records[:_SNAPSHOT_SAMPLE_SIZE]:
        if not isinstance(raw, dict) or raw.get("share_id") != share_id:
            raise ValueError("Manila share snapshot inventory could not be verified")
        _require_owner(raw, project_id)
        snapshot_ids.append(_id(raw.get("id")))
    return tuple(sorted(snapshot_ids))


async def _share_delete_preview(context: ConsumerCloudContext, args: ShareArguments) -> McpMutationPreview:
    share_id = str(args.share_id)
    async with _manila(context) as proxy:
        raw = await _share(proxy, context.project_id, share_id, mutation=True)
        snapshots = await _snapshot_sample(proxy, context.project_id, share_id)
    effect = "Delete the share and its data" if not snapshots else "Deletion is blocked by existing snapshots"
    return _preview(
        context,
        f"manila-share:{share_id}",
        "delete",
        {},
        state=_text(raw.get("status")),
        dependencies=tuple(f"manila-snapshot:{snapshot}" for snapshot in snapshots),
        destructive=True,
        effect=effect,
    )


async def _share_delete(context: ConsumerCloudContext, args: ShareArguments) -> ShareDeleteOutput:
    share_id = str(args.share_id)
    async with _manila(context) as proxy:
        await _share(proxy, context.project_id, share_id, mutation=True)
        snapshots = await _snapshot_sample(proxy, context.project_id, share_id)
        if snapshots:
            raise ValueError(f"Manila share cannot be deleted while it has snapshots: {', '.join(snapshots)}")
        # Non-force deletion lets Manila enforce snapshot constraints at dispatch, too.
        await run_sdk(_request, proxy, "delete", f"/shares/{share_id}")
    return ShareDeleteOutput(share_id=share_id)


async def _access_rule_list(context: ConsumerCloudContext, args: AccessRuleListArguments) -> AccessRuleListOutput:
    share_id = str(args.share_id)
    async with _manila(context) as proxy:
        await _share(proxy, context.project_id, share_id)
        rules = await _rules(proxy, share_id)
    return AccessRuleListOutput(
        access_rules=[_rule_output(item, share_id, scoped_list=True) for item in rules[: args.limit]],
        truncated=len(rules) > args.limit,
    )


def _access_fields(args: AccessRuleGrantArguments) -> dict[str, str]:
    return {"access_to": args.access_to, "access_type": args.access_type, "access_level": args.access_level}


async def _access_rule_grant_preview(
    context: ConsumerCloudContext, args: AccessRuleGrantArguments
) -> McpMutationPreview:
    share_id = str(args.share_id)
    async with _manila(context) as proxy:
        raw = await _share(proxy, context.project_id, share_id, mutation=True)
    return _preview(
        context,
        f"manila-share:{share_id}",
        "grant_access",
        _access_fields(args),
        state=_text(raw.get("status")),
        effect=f"Grant {args.access_level} access to {args.access_type} target {args.access_to}",
    )


async def _access_rule_grant(context: ConsumerCloudContext, args: AccessRuleGrantArguments) -> AccessRuleOutput:
    share_id = str(args.share_id)
    async with _manila(context) as proxy:
        await _share(proxy, context.project_id, share_id, mutation=True)
        response = await run_sdk(
            _request, proxy, "post", f"/shares/{share_id}/action", json={"allow_access": _access_fields(args)}
        )
        raw = _record(_payload(response), "access")
        if raw.get("share_id") not in (None, share_id):
            raise ValueError(_NOT_FOUND)
        return await _rule(proxy, share_id, _id(raw.get("id")))


async def _access_rule_revoke_preview(
    context: ConsumerCloudContext, args: AccessRuleRevokeArguments
) -> McpMutationPreview:
    share_id = str(args.share_id)
    async with _manila(context) as proxy:
        await _share(proxy, context.project_id, share_id, mutation=True)
        rule = await _rule(proxy, share_id, str(args.access_rule_id))
    return _preview(
        context,
        f"manila-access-rule:{rule.id}",
        "revoke_access",
        rule.model_dump(),
        state=rule.state,
        dependencies=(f"manila-share:{share_id}",),
        destructive=True,
        effect=f"Revoke {rule.access_level} access for {rule.access_type} target {rule.access_to}",
    )


async def _access_rule_revoke(context: ConsumerCloudContext, args: AccessRuleRevokeArguments) -> AccessRuleRevokeOutput:
    share_id = str(args.share_id)
    async with _manila(context) as proxy:
        await _share(proxy, context.project_id, share_id, mutation=True)
        rule = await _rule(proxy, share_id, str(args.access_rule_id))
        await run_sdk(
            _request, proxy, "post", f"/shares/{share_id}/action", json={"deny_access": {"access_id": rule.id}}
        )
    return AccessRuleRevokeOutput(share_id=share_id, access_rule_id=rule.id)


ENTRIES: tuple[RegistryEntry, ...] = (
    RegistryEntry(
        name="afterglow_file_storage_share_list",
        description="List OpenStack Manila file shares in the selected project.",
        arguments=ShareListArguments,
        output=ShareListOutput,
        minimum_scope="mcp:read",
        effect="read",
        service_flag="service_manila_enabled",
        timeout_seconds=15,
        result_max_bytes=128 * 1024,
        handler=_share_list,
    ),
    RegistryEntry(
        name="afterglow_file_storage_share_get",
        description="Inspect an OpenStack Manila file share, its mount paths and its access-rule summary.",
        arguments=ShareArguments,
        output=ShareDetailOutput,
        minimum_scope="mcp:read",
        effect="read",
        service_flag="service_manila_enabled",
        timeout_seconds=15,
        result_max_bytes=16 * 1024,
        handler=_share_get,
    ),
    RegistryEntry(
        name="afterglow_file_storage_share_create",
        description="Request a private OpenStack Manila NFS, CIFS or CephFS file share.",
        arguments=ShareCreateArguments,
        output=ShareOutput,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag="service_manila_enabled",
        timeout_seconds=30,
        result_max_bytes=64 * 1024,
        handler=_share_create,
        preview_builder=_share_create_preview,
    ),
    RegistryEntry(
        name="afterglow_file_storage_share_extend",
        description="Increase the requested capacity of a private OpenStack Manila file share.",
        arguments=ShareExtendArguments,
        output=ShareExtendOutput,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag="service_manila_enabled",
        timeout_seconds=30,
        result_max_bytes=64 * 1024,
        handler=_share_extend,
        preview_builder=_share_extend_preview,
    ),
    RegistryEntry(
        name="afterglow_file_storage_share_delete",
        description="Delete a private OpenStack Manila file share that has no snapshots.",
        arguments=ShareArguments,
        output=ShareDeleteOutput,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag="service_manila_enabled",
        timeout_seconds=30,
        result_max_bytes=64 * 1024,
        handler=_share_delete,
        preview_builder=_share_delete_preview,
        destructive=True,
    ),
    RegistryEntry(
        name="afterglow_file_storage_access_rule_list",
        description="List OpenStack Manila file share access rules without their credentials.",
        arguments=AccessRuleListArguments,
        output=AccessRuleListOutput,
        minimum_scope="mcp:read",
        effect="read",
        service_flag="service_manila_enabled",
        timeout_seconds=15,
        result_max_bytes=128 * 1024,
        handler=_access_rule_list,
    ),
    RegistryEntry(
        name="afterglow_file_storage_access_rule_grant",
        description="Grant an IP address, CephX identity or user access to a private OpenStack Manila file share.",
        arguments=AccessRuleGrantArguments,
        output=AccessRuleOutput,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag="service_manila_enabled",
        timeout_seconds=30,
        result_max_bytes=64 * 1024,
        handler=_access_rule_grant,
        preview_builder=_access_rule_grant_preview,
    ),
    RegistryEntry(
        name="afterglow_file_storage_access_rule_revoke",
        description="Revoke an access rule on a private OpenStack Manila file share.",
        arguments=AccessRuleRevokeArguments,
        output=AccessRuleRevokeOutput,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag="service_manila_enabled",
        timeout_seconds=30,
        result_max_bytes=64 * 1024,
        handler=_access_rule_revoke,
        preview_builder=_access_rule_revoke_preview,
        destructive=True,
    ),
)
