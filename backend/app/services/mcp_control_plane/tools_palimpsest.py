"""Project-scoped Palimpsest package metadata and own-key controls."""

import json
import ssl
from hashlib import sha256
from typing import Annotated
from uuid import UUID

import httpx
from pydantic import Field

from app.config import get_settings
from app.services.mcp_control_plane.connection import require_native_service_permission
from app.services.mcp_control_plane.registry_types import (
    McpDomainArguments,
    McpDomainOutput,
    McpMutationPreview,
    RegistryEntry,
)
from app.services.mcp_control_plane.sdk import run_sdk
from app.services.service_proxy import _configured_internal_endpoint, _package_endpoint, join_version_aware_url

Segment = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"
PackageName = Annotated[str, Field(max_length=253, pattern=rf"^{Segment}(?:/{Segment})*$")]
TagName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")]
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
Cursor = Annotated[str, Field(max_length=2048, pattern=r"^[A-Za-z0-9_-]+$")]


class Package(McpDomainArguments):
    package: PackageName


class Page(McpDomainArguments):
    limit: int = Field(default=25, ge=1, le=50)
    cursor: Cursor | None = None


class Versions(Package, Page):
    pass


class Version(Package):
    digest: Digest


class Resolve(Package):
    tag: TagName


class Key(McpDomainArguments):
    key_id: Annotated[str, Field(min_length=32, max_length=36, pattern=r"^[0-9a-fA-F-]+$")]


class Tag(McpDomainOutput):
    tag: TagName
    digest: Digest


class PackageInfo(McpDomainOutput):
    name: PackageName
    package_type: str
    version_count: int
    tags: list[Tag]


class VersionInfo(McpDomainOutput):
    package: PackageName
    root_digest: Digest
    tag: TagName | None = None
    pushed_at: str | None = None
    archive_size_bytes: int | None = None


class PackagePage(McpDomainOutput):
    items: list[PackageInfo]
    next_cursor: Cursor | None = None


class VersionPage(McpDomainOutput):
    items: list[VersionInfo]
    next_cursor: Cursor | None = None


class KeyInfo(McpDomainOutput):
    key_id: str
    name: str
    expires_at: str | None = None
    revoked_at: str | None = None


class KeyList(McpDomainOutput):
    items: list[KeyInfo]


class Revoked(McpDomainOutput):
    revoked_key_id: str


async def _request(client, endpoint, headers, method, path, query=None):
    url = join_version_aware_url(endpoint, path)
    async with client.stream(method, url, headers=headers, params=query) as response:
        if method == "DELETE" and response.status_code == 204:
            return None
        if response.status_code != 200 or method != "GET":
            raise ValueError("Palimpsest rejected the operation")
        content = bytearray()
        async for chunk in response.aiter_bytes():
            if len(content) + len(chunk) > 1_048_576:
                raise ValueError("Palimpsest response exceeds the safe size limit")
            content.extend(chunk)
        return json.loads(content)


def _attrs(row, *fields):
    return {key: row[key] for key in fields if key in row}


def _package(row):
    return PackageInfo(
        **_attrs(row, "name", "package_type", "version_count"),
        tags=[Tag(**_attrs(tag, "tag", "digest")) for tag in row["tags"][:100]],
    )


def _version(row):
    return VersionInfo(**_attrs(row, "package", "root_digest", "tag", "pushed_at", "archive_size_bytes"))


def _entry(name, model, output, leaf, suffix):
    write = name == "key_revoke"

    async def perform(context, args, *, preview=False):
        async with context.openstack_connection() as conn:
            await require_native_service_permission(conn, context.project_id, "palimpsest", f"palimpsest-{leaf}")
            access = await run_sdk(conn.session.auth.get_access, conn.session)
            if access.project_id != context.project_id or access.user_id != context.user_id:
                raise ValueError("Palimpsest subject does not match the grant")
            endpoint = _package_endpoint(_configured_internal_endpoint("palimpsest"))
            headers = {
                "x-auth-token": access.auth_token,
                "x-project-id": context.project_id,
                "accept": "application/json",
            }
            verify = ssl.create_default_context(cafile=get_settings().os_cacert or None)
            async with httpx.AsyncClient(verify=verify, follow_redirects=False, timeout=10, trust_env=False) as client:
                project = await _request(client, endpoint, headers, "GET", "/v1/projects/current")
                namespace = project.get("namespace")
                # Namespace comes only from the project-scoped native context.
                import re

                if (
                    project.get("project_id") != context.project_id
                    or not isinstance(namespace, str)
                    or len(namespace) > 63
                    or not re.fullmatch(Segment, namespace)
                ):
                    raise ValueError("Current project has no verified package namespace")
                root = f"/v1/projects/{namespace}"
                query = args.model_dump(exclude={"project_id", "digest", "key_id"}, exclude_none=True)
                if "package" in query and len(f"{namespace}/{query['package']}") > 255:
                    raise ValueError("Package reference is too long")
                path = f"{root}/{suffix.format(digest=getattr(args, 'digest', None))}"
                value = await _request(client, endpoint, headers, "GET", path, query)
                rows = value.get("items", [value])
                if not isinstance(rows, list) or any(
                    not isinstance(row, dict)
                    or row.get("project_id") != context.project_id
                    or row.get("namespace") != namespace
                    for row in [value, *rows]
                ):
                    raise ValueError("Palimpsest resource does not match the project")
                if suffix == "keys":
                    if any(row.get("owner_user_id") != context.user_id for row in rows):
                        raise ValueError("Package key owner does not match the caller")
                    keys = [KeyInfo(**_attrs(row, "key_id", "name", "expires_at", "revoked_at")) for row in rows]
                    if not write:
                        return KeyList(items=keys[:50])
                    key_id = str(UUID(args.key_id))
                    matches = [key for key in keys if key.key_id == key_id and key.revoked_at is None]
                    if len(matches) != 1:
                        raise ValueError("An active caller-owned package key is required")
                    if preview:
                        snapshot = matches[0].model_dump_json()
                        return McpMutationPreview(
                            resource_identity=key_id,
                            current_state=snapshot,
                            intended_transition="Revoke this package key permanently",
                            dependent_resources=[],
                            destructive=True,
                            estimated_effect="Clients using the key lose access.",
                            fingerprint=sha256(f"{path}/{key_id}:{snapshot}".encode()).hexdigest(),
                        )
                    await _request(client, endpoint, headers, "DELETE", f"{path}/{key_id}")
                    return Revoked(revoked_key_id=key_id)
                package = query.get("package")
                if package is not None and any(
                    row.get("name" if suffix == "package" else "package") != package for row in [value, *rows]
                ):
                    raise ValueError("Package identity does not match")
                if output is PackagePage:
                    return PackagePage(
                        items=[_package(row) for row in rows[: args.limit]], next_cursor=value.get("next_cursor")
                    )
                if output is VersionPage:
                    return VersionPage(
                        items=[_version(row) for row in rows[: args.limit]], next_cursor=value.get("next_cursor")
                    )
                if output is PackageInfo:
                    return _package(value)
                version = _version(value)
                if isinstance(args, Version) and version.root_digest != args.digest:
                    raise ValueError("Version digest does not match")
                if isinstance(args, Resolve) and version.tag != args.tag:
                    raise ValueError("Tag identity does not match")
                return version

    async def handle(context, args):
        try:
            return await perform(context, args)
        except Exception:
            raise ValueError("Palimpsest operation is unavailable") from None

    async def preview(context, args):
        try:
            return await perform(context, args, preview=True)
        except Exception:
            raise ValueError("Palimpsest operation cannot be previewed") from None

    return RegistryEntry(
        name=f"afterglow_palimpsest_{name}",
        description=f"Palimpsest {name.replace('_', ' ')} for the selected project.",
        arguments=model,
        output=output,
        minimum_scope="mcp:write" if write else "mcp:read",
        effect="external_mutation" if write else "read",
        service_flag="service_palimpsest_enabled",
        timeout_seconds=30,
        result_max_bytes=65_536,
        handler=handle,
        preview_builder=preview if write else None,
        destructive=write,
        public_confirmation=write,
        service_permission=f"palimpsest-{leaf}",
        minimum_catalogue_version=3,
    )


ENTRIES = (
    _entry("package_list", Page, PackagePage, "inventory_reader", "packages"),
    _entry("package_get", Package, PackageInfo, "inventory_reader", "package"),
    _entry("version_list", Versions, VersionPage, "inventory_reader", "versions"),
    _entry("version_get", Version, VersionInfo, "inventory_reader", "versions/{digest}"),
    _entry("tag_resolve", Resolve, VersionInfo, "inventory_reader", "resolve"),
    _entry("key_list", McpDomainArguments, KeyList, "inventory_reader", "keys"),
    _entry("key_revoke", Key, Revoked, "keys_admin", "keys"),
)
