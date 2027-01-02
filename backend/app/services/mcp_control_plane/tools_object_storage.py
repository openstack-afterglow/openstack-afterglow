"""Consumer-MCP tools: Swift containers and objects."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from hashlib import sha256
from itertools import islice
from typing import Annotated, Any, Literal
from unicodedata import category
from urllib.parse import quote, unquote, urlsplit

from keystoneauth1.exceptions import ClientException
from keystoneauth1.exceptions.catalog import CatalogException
from openstack.exceptions import EndpointNotFound, SDKException
from pydantic import AfterValidator, Field, ValidationError, field_validator
from requests import Response
from requests.exceptions import RequestException

from app.services import swift
from app.services.mcp_control_plane.connection import McpConsumerConnectionError
from app.services.mcp_control_plane.registry_types import (
    ConsumerCloudContext,
    McpDomainArguments,
    McpDomainOutput,
    McpMutationPreview,
    RegistryEntry,
)
from app.services.mcp_control_plane.sdk import check_mutation_dispatch, run_sdk

_MAX_READ_CONTENT = 64 * 1024
_MAX_WRITE_CONTENT = 256 * 1024
_LIST_RESULT_BYTES = 128 * 1024
_SWIFT_UNAVAILABLE = "Swift is unavailable for this project"
_MIME_TYPE = re.compile(r"[a-z0-9!#$%&'*+.^_`|~-]+/[a-z0-9!#$%&'*+.^_`|~-]+")
_ETAG = re.compile(r"[0-9a-fA-F]{32}")
_JSON_OPTIONS = {"ensure_ascii": False, "separators": (",", ":"), "sort_keys": True}


def _validate_path(name: str) -> str:
    if (
        name.startswith("/")
        or "\\" in name
        or any(part in {".", ".."} for part in name.split("/"))
        or any(category(char) in {"Cc", "Cs"} for char in name)
    ):
        raise ValueError("Invalid Swift resource name")
    return name


def _validate_container(name: str) -> str:
    if "/" in name:
        raise ValueError("Invalid Swift container name")
    return _validate_path(name)


def _validate_object(name: str) -> str:
    _validate_path(name)
    if len(name.encode()) > 1024:
        raise ValueError("Swift object name exceeds 1024 UTF-8 bytes")
    return name


ContainerName = Annotated[str, Field(min_length=1, max_length=256), AfterValidator(_validate_container)]
ObjectName = Annotated[str, Field(min_length=1, max_length=1024), AfterValidator(_validate_object)]
ObjectPrefix = Annotated[str, Field(max_length=1024), AfterValidator(_validate_object)]
ContentType = Literal["text/plain", "text/markdown", "text/csv", "application/json"]


class _ContainerListArguments(McpDomainArguments):
    limit: int = Field(default=50, ge=1, le=100)
    marker: ContainerName | None = None


class _ContainerArguments(McpDomainArguments):
    container_name: ContainerName


class _ObjectListArguments(_ContainerArguments):
    limit: int = Field(default=50, ge=1, le=100)
    prefix: ObjectPrefix | None = None
    marker: ObjectName | None = None


class _ObjectArguments(_ContainerArguments):
    object_name: ObjectName


class _ObjectCreateArguments(_ObjectArguments):
    content: str = Field(max_length=_MAX_WRITE_CONTENT, repr=False)
    content_type: ContentType

    @field_validator("content")
    @classmethod
    def _check_utf8(cls, content: str) -> str:
        try:
            size = len(content.encode())
        except UnicodeEncodeError:
            raise ValueError("Swift object content must be UTF-8") from None
        if size > _MAX_WRITE_CONTENT:
            raise ValueError("Swift object content exceeds 256 KiB")
        return content


class _ContainerSummary(McpDomainOutput):
    name: ContainerName
    object_count: int = Field(ge=0)
    bytes_used: int = Field(ge=0)


class _ContainerDetail(_ContainerSummary):
    is_public: bool


class _ContainerList(McpDomainOutput):
    containers: list[_ContainerSummary]
    next_marker: ContainerName | None


class _ObjectSummary(McpDomainOutput):
    name: ObjectName
    bytes: int = Field(ge=0)
    content_type: str | None
    etag: str | None


class _ObjectList(McpDomainOutput):
    container_name: ContainerName
    objects: list[_ObjectSummary]
    next_marker: ObjectName | None


class _ObjectDetail(_ObjectSummary):
    container_name: ContainerName
    content: str | None = None
    content_omitted_reason: (
        Literal[
            "unsupported_content_type", "too_large", "not_utf8", "object_changed", "encoded_content", "indirect_object"
        ]
        | None
    ) = None


class _ObjectCreated(_ObjectSummary):
    container_name: ContainerName


class _ContainerDeleted(McpDomainOutput):
    container_name: ContainerName
    deleted: Literal[True]


class _ObjectDeleted(_ContainerDeleted):
    object_name: ObjectName


def _container_path(name: str) -> str:
    return "/" + quote(name, safe="")


def _object_path(args: _ObjectArguments) -> str:
    return _container_path(args.container_name) + "/" + quote(args.object_name, safe="/")


def _account_proxy(conn: Any, project_id: str) -> Any:
    if getattr(conn, "_afterglow_authenticated_project_id", None) != project_id:
        raise ValueError(_SWIFT_UNAVAILABLE)
    proxy = conn.object_store
    override = swift._get_swift_endpoint(conn)
    endpoint = override or proxy.get_endpoint()
    if not isinstance(endpoint, str):
        raise ValueError(_SWIFT_UNAVAILABLE)
    endpoint = endpoint.replace("%(project_id)s", project_id)
    try:
        parts = urlsplit(endpoint)
    except ValueError:
        raise ValueError(_SWIFT_UNAVAILABLE) from None
    prefix, _, account = parts.path.rstrip("/").rpartition("/")
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or prefix.rsplit("/", 1)[-1] != "v1"
        or account != "AUTH_" + project_id
        or any(part in {".", ".."} or part.startswith("AUTH_") for part in unquote(prefix).split("/"))
    ):
        raise ValueError(_SWIFT_UNAVAILABLE)
    # Pin requests to the verified account. Keystoneauth interpolates endpoint overrides.
    proxy.endpoint_override = endpoint.replace("%", "%%")
    return proxy


async def _run[Result](context: ConsumerCloudContext, operation: Callable[[Any, str], Result]) -> Result:
    def invoke(conn: Any) -> Result:
        return operation(_account_proxy(conn, context.project_id), context.project_id)

    try:
        async with context.openstack_connection() as conn:
            return await run_sdk(invoke, conn)
    except (CatalogException, EndpointNotFound):
        raise ValueError(_SWIFT_UNAVAILABLE) from None
    except ValidationError:
        raise ValueError("Swift response metadata is malformed") from None
    except (ClientException, SDKException, RequestException, McpConsumerConnectionError):
        raise ValueError("Swift operation failed") from None


def _request(proxy: Any, method: str, path: str, **kwargs: Any) -> Response:
    check_mutation_dispatch()
    return getattr(proxy, method)(
        path,
        redirect=False,
        allow_reauth=False,
        raise_exc=False,
        connect_retries=0,
        status_code_retries=0,
        log=False,
        **kwargs,
    )


def _inspect(proxy: Any, path: str, label: str, *, missing_ok: bool = False, **kwargs: Any) -> Mapping[str, str] | None:
    with _request(proxy, "head", path, **kwargs) as response:
        if response.status_code == 204 or response.status_code == 200:
            return response.headers
        if missing_ok and response.status_code == 404:
            return None
        if response.status_code in {401, 403, 404}:
            raise ValueError(f"Swift {label} is unavailable")
        raise ValueError("Swift metadata lookup failed")


def _container_headers(
    proxy: Any, name: str, project_id: str, *, missing_ok: bool = False, private: bool = False
) -> Mapping[str, str] | None:
    headers = _inspect(proxy, _container_path(name), "container", missing_ok=missing_ok)
    if headers is None:
        return None
    owner = headers.get("X-Container-Meta-Owner-Project-Id")
    if owner is not None and owner != project_id:
        raise ValueError("Swift container is unavailable")
    if private and (headers.get("X-Container-Read", "").strip() or headers.get("X-Container-Write", "").strip()):
        raise ValueError("Swift mutations require a private container")
    return headers


def _owned_container(proxy: Any, name: str, project_id: str, *, private: bool = False) -> Mapping[str, str]:
    headers = _container_headers(proxy, name, project_id, private=private)
    assert headers is not None  # Required HEAD cannot return an absent resource.
    return headers


def _object_headers(proxy: Any, args: _ObjectArguments, *, missing_ok: bool = False) -> Mapping[str, str] | None:
    # Swift symlink middleware otherwise follows the link on HEAD and GET.
    return _inspect(proxy, _object_path(args), "object", missing_ok=missing_ok, params={"symlink": "get"})


def _required_number(value: object) -> int:
    if type(value) is int and 0 <= value < 2**63:
        return value
    if isinstance(value, str) and len(value) <= 19 and value.isascii() and value.isdecimal():
        number = int(value)
        if number < 2**63:
            return number
    raise ValueError("Swift numeric metadata is unavailable")


def _content_type(value: object) -> str | None:
    if isinstance(value, str):
        media_type = value.partition(";")[0].strip().lower()
        if len(media_type) <= 127 and _MIME_TYPE.fullmatch(media_type):
            return media_type
    return None


def _etag(value: object) -> str | None:
    if isinstance(value, str) and _ETAG.fullmatch(value.strip('"')):
        return value.strip('"').lower()
    return None


def _list_page(proxy: Any, path: str, query: Mapping[str, Any], *, account: bool = False) -> list:
    with _request(proxy, "get", path, params={**query, "format": "json"}) as response:
        if response.status_code == 204 or (account and response.status_code == 404):
            return []
        if response.status_code != 200:
            raise ValueError("Swift listing is unavailable")
        try:
            records = response.json()
        except ValueError:
            raise ValueError("Swift listing is malformed") from None
        if not isinstance(records, list):
            raise ValueError("Swift listing is malformed")
        return records


async def _container_list(context: ConsumerCloudContext, args: _ContainerListArguments) -> _ContainerList:
    def read(proxy: Any, project_id: str) -> _ContainerList:
        records = _list_page(proxy, "/", {"limit": args.limit, "marker": args.marker}, account=True)
        containers = []
        for record in islice(records, args.limit):
            if not isinstance(record, dict) or record.get("project_id", project_id) != project_id:
                raise ValueError("Swift container is unavailable")
            containers.append(
                _ContainerSummary(
                    name=record.get("name"),
                    object_count=_required_number(record.get("count")),
                    bytes_used=_required_number(record.get("bytes")),
                )
            )
        return _ContainerList(
            containers=containers, next_marker=containers[-1].name if len(containers) == args.limit else None
        )

    return await _run(context, read)


async def _container_get(context: ConsumerCloudContext, args: _ContainerArguments) -> _ContainerDetail:
    def read(proxy: Any, project_id: str) -> _ContainerDetail:
        headers = _owned_container(proxy, args.container_name, project_id)
        acl = headers.get("X-Container-Read", "")
        return _ContainerDetail(
            name=args.container_name,
            object_count=_required_number(headers.get("X-Container-Object-Count")),
            bytes_used=_required_number(headers.get("X-Container-Bytes-Used")),
            is_public=any(rule.strip() == ".r:*" for rule in acl.split(",")),
        )

    return await _run(context, read)


async def _object_list(context: ConsumerCloudContext, args: _ObjectListArguments) -> _ObjectList:
    def read(proxy: Any, project_id: str) -> _ObjectList:
        _owned_container(proxy, args.container_name, project_id)
        records = _list_page(
            proxy,
            _container_path(args.container_name),
            {"limit": args.limit, "prefix": args.prefix, "marker": args.marker},
        )
        objects = []
        # Leave room for the outer fields and the largest escaped pagination marker.
        remaining = _LIST_RESULT_BYTES - 4096
        for record in islice(records, args.limit):
            if not isinstance(record, dict) or record.get("project_id", project_id) != project_id:
                raise ValueError("Swift object is unavailable")
            item = _ObjectSummary(
                name=record.get("name"),
                bytes=_required_number(record.get("bytes")),
                content_type=_content_type(record.get("content_type")),
                etag=_etag(record.get("hash")),
            )
            remaining -= len(json.dumps(item.model_dump(), **_JSON_OPTIONS).encode()) + 1
            if remaining < 0:
                break
            objects.append(item)
        has_more = len(objects) < len(records) or len(objects) == args.limit
        return _ObjectList(
            container_name=args.container_name, objects=objects, next_marker=objects[-1].name if has_more else None
        )

    return await _run(context, read)


def _indirect(headers: Mapping[str, str]) -> bool:
    return bool(
        headers.get("X-Symlink-Target")
        or headers.get("X-Object-Manifest")
        or headers.get("X-Static-Large-Object", "").lower() == "true"
    )


def _head_object(proxy: Any, args: _ObjectArguments) -> tuple[_ObjectDetail, Mapping[str, str]]:
    headers = _object_headers(proxy, args)
    assert headers is not None  # Required HEAD cannot return an absent resource.
    return (
        _ObjectDetail(
            container_name=args.container_name,
            name=args.object_name,
            bytes=_required_number(headers.get("Content-Length")),
            content_type=_content_type(headers.get("Content-Type")),
            etag=_etag(headers.get("ETag")),
        ),
        headers,
    )


def _read_content(proxy: Any, args: _ObjectArguments, item: _ObjectDetail, headers: Mapping[str, str]) -> _ObjectDetail:
    if _indirect(headers):
        item.content_omitted_reason = "indirect_object"
    elif item.bytes > _MAX_READ_CONTENT:
        item.content_omitted_reason = "too_large"
    elif not (item.content_type and (item.content_type.startswith("text/") or item.content_type == "application/json")):
        item.content_omitted_reason = "unsupported_content_type"
    else:
        request_headers = {"Accept-Encoding": "identity"}
        if item.etag:
            request_headers["If-Match"] = f'"{item.etag}"'
        with _request(
            proxy, "get", _object_path(args), stream=True, params={"symlink": "get"}, headers=request_headers
        ) as response:
            if response.status_code in {404, 412}:
                item.content_omitted_reason = "object_changed"
            elif response.status_code != 200:
                raise ValueError("Swift object content is unavailable")
            elif _indirect(response.headers):
                item.content_omitted_reason = "indirect_object"
            elif response.headers.get("Content-Encoding", "identity").lower() != "identity":
                item.content_omitted_reason = "encoded_content"
            elif (
                _content_type(response.headers.get("Content-Type")) != item.content_type
                or _etag(response.headers.get("ETag")) != item.etag
            ):
                item.content_omitted_reason = "object_changed"
            else:
                data = bytearray()
                for chunk in response.iter_content(chunk_size=8192):
                    if len(data) + len(chunk) > _MAX_READ_CONTENT:
                        item.content_omitted_reason = "too_large"
                        return item
                    data.extend(chunk)
                if len(data) != item.bytes:
                    item.content_omitted_reason = "object_changed"
                else:
                    try:
                        item.content = data.decode("utf-8")
                    except UnicodeDecodeError:
                        item.content_omitted_reason = "not_utf8"
    return item


async def _object_get(context: ConsumerCloudContext, args: _ObjectArguments) -> _ObjectDetail:
    def read(proxy: Any, project_id: str) -> _ObjectDetail:
        _owned_container(proxy, args.container_name, project_id)
        item, headers = _head_object(proxy, args)
        return _read_content(proxy, args, item, headers)

    return await _run(context, read)


def _preview(
    project_id: str,
    container_name: str,
    *,
    action: Literal["create", "delete"],
    state: str,
    estimate: str,
    object_name: str | None = None,
    revision: dict[str, Any] | None = None,
) -> McpMutationPreview:
    container_identity = f"swift-container:{container_name}"
    fingerprint = sha256(
        json.dumps(
            {
                "project_id": project_id,
                "container_name": container_name,
                "object_name": object_name,
                "action": action,
                "revision": revision,
            },
            **_JSON_OPTIONS,
        ).encode()
    ).hexdigest()
    return McpMutationPreview(
        resource_identity=(
            container_identity if object_name is None else f"swift-object:{container_name}/{object_name}"
        ),
        current_state=state,
        intended_transition=action,
        dependent_resources=[] if object_name is None else [container_identity],
        destructive=action == "delete",
        estimated_effect=estimate,
        fingerprint=fingerprint,
    )


def _require_new_container(proxy: Any, name: str, project_id: str) -> None:
    if _container_headers(proxy, name, project_id, missing_ok=True) is not None:
        raise ValueError("Swift container already exists")


async def _container_create_preview(context: ConsumerCloudContext, args: _ContainerArguments) -> McpMutationPreview:
    def preview(proxy: Any, project_id: str) -> McpMutationPreview:
        _require_new_container(proxy, args.container_name, project_id)
        return _preview(
            project_id, args.container_name, action="create", state="absent", estimate="Create a private container"
        )

    return await _run(context, preview)


async def _container_create(context: ConsumerCloudContext, args: _ContainerArguments) -> _ContainerDetail:
    def create(proxy: Any, project_id: str) -> _ContainerDetail:
        _require_new_container(proxy, args.container_name, project_id)
        # Swift creates private containers by default; no ACL or metadata write may update a racing container.
        with _request(proxy, "put", _container_path(args.container_name), headers={"Content-Length": "0"}) as response:
            if response.status_code != 201:
                raise ValueError("Swift container was not created")
        return _ContainerDetail(name=args.container_name, object_count=0, bytes_used=0, is_public=False)

    return await _run(context, create)


def _require_empty_container(proxy: Any, name: str, project_id: str) -> None:
    headers = _owned_container(proxy, name, project_id, private=True)
    if _required_number(headers.get("X-Container-Object-Count")) != 0:
        raise ValueError("Swift container is not empty")
    # HEAD counters can lag. The provider must also reject a non-empty container at DELETE time.
    if _list_page(proxy, _container_path(name), {"limit": 1}):
        raise ValueError("Swift container is not empty")


async def _container_delete_preview(context: ConsumerCloudContext, args: _ContainerArguments) -> McpMutationPreview:
    def preview(proxy: Any, project_id: str) -> McpMutationPreview:
        _require_empty_container(proxy, args.container_name, project_id)
        return _preview(
            project_id, args.container_name, action="delete", state="empty", estimate="Delete the empty container"
        )

    return await _run(context, preview)


async def _container_delete(context: ConsumerCloudContext, args: _ContainerArguments) -> _ContainerDeleted:
    def delete(proxy: Any, project_id: str) -> _ContainerDeleted:
        _require_empty_container(proxy, args.container_name, project_id)
        with _request(proxy, "delete", _container_path(args.container_name)) as response:
            if response.status_code != 204:
                raise ValueError("Swift container was not deleted")
        return _ContainerDeleted(container_name=args.container_name, deleted=True)

    return await _run(context, delete)


def _require_new_object(proxy: Any, args: _ObjectArguments, project_id: str) -> None:
    _owned_container(proxy, args.container_name, project_id, private=True)
    if _object_headers(proxy, args, missing_ok=True) is not None:
        raise ValueError("Swift object already exists")


async def _object_create_preview(context: ConsumerCloudContext, args: _ObjectCreateArguments) -> McpMutationPreview:
    def preview(proxy: Any, project_id: str) -> McpMutationPreview:
        _require_new_object(proxy, args, project_id)
        data = args.content.encode()
        return _preview(
            project_id,
            args.container_name,
            action="create",
            state="absent",
            object_name=args.object_name,
            estimate=f"Upload {len(data)} UTF-8 bytes as {args.content_type}",
            revision={"sha256": sha256(data).hexdigest(), "content_type": args.content_type},
        )

    return await _run(context, preview)


async def _object_create(context: ConsumerCloudContext, args: _ObjectCreateArguments) -> _ObjectCreated:
    def create(proxy: Any, project_id: str) -> _ObjectCreated:
        _require_new_object(proxy, args, project_id)
        data = args.content.encode()
        # Use the raw proxy so the condition travels on the actual Swift PUT.
        with _request(
            proxy,
            "put",
            _object_path(args),
            data=data,
            headers={"If-None-Match": "*", "Content-Type": args.content_type, "Content-Length": str(len(data))},
        ) as response:
            if response.status_code == 412:
                raise ValueError("Swift object already exists")
            if response.status_code != 201:
                raise ValueError("Swift object was not created")
            etag = _etag(response.headers.get("ETag"))
        return _ObjectCreated(
            container_name=args.container_name,
            name=args.object_name,
            bytes=len(data),
            content_type=args.content_type,
            etag=etag,
        )

    return await _run(context, create)


async def _object_delete_preview(context: ConsumerCloudContext, args: _ObjectArguments) -> McpMutationPreview:
    def preview(proxy: Any, project_id: str) -> McpMutationPreview:
        _owned_container(proxy, args.container_name, project_id, private=True)
        item, _ = _head_object(proxy, args)
        return _preview(
            project_id,
            args.container_name,
            action="delete",
            state="present",
            object_name=args.object_name,
            estimate=f"Delete the {item.bytes}-byte object",
            revision={"etag": item.etag, "bytes": item.bytes},
        )

    return await _run(context, preview)


async def _object_delete(context: ConsumerCloudContext, args: _ObjectArguments) -> _ObjectDeleted:
    def delete(proxy: Any, project_id: str) -> _ObjectDeleted:
        _owned_container(proxy, args.container_name, project_id, private=True)
        _head_object(proxy, args)
        # No recursive SLO deletion: segments may be shared with other objects.
        with _request(proxy, "delete", _object_path(args)) as response:
            if response.status_code != 204:
                raise ValueError("Swift object was not deleted")
        return _ObjectDeleted(container_name=args.container_name, object_name=args.object_name, deleted=True)

    return await _run(context, delete)


ENTRIES: tuple[RegistryEntry, ...] = (
    RegistryEntry(
        name="afterglow_object_storage_container_list",
        description="List containers and usage in the project's OpenStack Swift account.",
        arguments=_ContainerListArguments,
        output=_ContainerList,
        minimum_scope="mcp:read",
        effect="read",
        service_flag="service_swift_enabled",
        timeout_seconds=15,
        result_max_bytes=_LIST_RESULT_BYTES,
        handler=_container_list,
    ),
    RegistryEntry(
        name="afterglow_object_storage_container_get",
        description="Get an OpenStack Swift container's object count, bytes used, and public-read flag.",
        arguments=_ContainerArguments,
        output=_ContainerDetail,
        minimum_scope="mcp:read",
        effect="read",
        service_flag="service_swift_enabled",
        timeout_seconds=15,
        result_max_bytes=16 * 1024,
        handler=_container_get,
    ),
    RegistryEntry(
        name="afterglow_object_storage_container_create",
        description="Create a private container in the project's OpenStack Swift account.",
        arguments=_ContainerArguments,
        output=_ContainerDetail,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag="service_swift_enabled",
        timeout_seconds=30,
        result_max_bytes=64 * 1024,
        handler=_container_create,
        preview_builder=_container_create_preview,
    ),
    RegistryEntry(
        name="afterglow_object_storage_container_delete",
        description="Permanently delete an empty private OpenStack Swift container.",
        arguments=_ContainerArguments,
        output=_ContainerDeleted,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag="service_swift_enabled",
        timeout_seconds=30,
        result_max_bytes=64 * 1024,
        handler=_container_delete,
        preview_builder=_container_delete_preview,
        destructive=True,
    ),
    RegistryEntry(
        name="afterglow_object_storage_object_list",
        description="List objects in an OpenStack Swift container with prefix and marker filtering.",
        arguments=_ObjectListArguments,
        output=_ObjectList,
        minimum_scope="mcp:read",
        effect="read",
        service_flag="service_swift_enabled",
        timeout_seconds=15,
        result_max_bytes=_LIST_RESULT_BYTES,
        handler=_object_list,
    ),
    RegistryEntry(
        name="afterglow_object_storage_object_get",
        description="Get OpenStack Swift object metadata and inline UTF-8 text or JSON of at most 64 KiB.",
        arguments=_ObjectArguments,
        output=_ObjectDetail,
        minimum_scope="mcp:read",
        effect="read",
        service_flag="service_swift_enabled",
        timeout_seconds=15,
        # JSON escapes one-byte control characters as six-byte sequences.
        result_max_bytes=6 * _MAX_READ_CONTENT + 16 * 1024,
        handler=_object_get,
    ),
    RegistryEntry(
        name="afterglow_object_storage_object_create",
        description="Create a UTF-8 text object in a private OpenStack Swift container without overwriting an existing object.",
        arguments=_ObjectCreateArguments,
        output=_ObjectCreated,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag="service_swift_enabled",
        timeout_seconds=30,
        result_max_bytes=64 * 1024,
        handler=_object_create,
        preview_builder=_object_create_preview,
    ),
    RegistryEntry(
        name="afterglow_object_storage_object_delete",
        description="Permanently delete one OpenStack Swift object from a private container.",
        arguments=_ObjectArguments,
        output=_ObjectDeleted,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag="service_swift_enabled",
        timeout_seconds=30,
        result_max_bytes=64 * 1024,
        handler=_object_delete,
        preview_builder=_object_delete_preview,
        destructive=True,
    ),
)
