"""Consumer-MCP tools: Keystone caller context, project members and application credentials."""

from __future__ import annotations

import json
from collections import defaultdict
from contextlib import contextmanager
from hashlib import sha256
from heapq import nsmallest
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import HTTPException
from keystoneauth1 import exceptions as auth_exc
from openstack import exceptions as sdk_exc
from pydantic import Field, ValidationError

from app.services import identity_roles, keystone, project_service
from app.services.mcp_control_plane.registry_types import (
    ConsumerCloudContext,
    McpDomainArguments,
    McpDomainOutput,
    McpMutationPreview,
    RegistryEntry,
)
from app.services.mcp_control_plane.sdk import check_mutation_dispatch, run_sdk
from app.services.retired_project_roles import current_names, current_role_rows

_MANAGEMENT_ROLES = frozenset({"project_owner", "project_admin"})
_KeystoneName = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$")]


class IdentityListArguments(McpDomainArguments):
    limit: int = Field(default=50, ge=1, le=100)


class CredentialDeleteArguments(McpDomainArguments):
    credential_id: UUID = Field(strict=False)


class IdentityContextOutput(McpDomainOutput):
    user_id: str
    username: _KeystoneName
    project_id: str
    project_name: _KeystoneName
    project_domain_id: str
    project_domain_name: _KeystoneName
    roles: list[_KeystoneName]


class ProjectMemberOutput(McpDomainOutput):
    user_id: str
    username: _KeystoneName
    roles: list[_KeystoneName]


class ProjectMemberListOutput(McpDomainOutput):
    members: list[ProjectMemberOutput]


class CredentialRoleOutput(McpDomainOutput):
    id: str
    name: _KeystoneName


class CredentialOutput(McpDomainOutput):
    id: str
    name: _KeystoneName
    description: str | None
    project_id: str
    expires_at: str | None
    roles: list[CredentialRoleOutput]
    unrestricted: Annotated[bool, Field(strict=True)]


class CredentialListOutput(McpDomainOutput):
    credentials: list[CredentialOutput]


class CredentialDeleteOutput(McpDomainOutput):
    id: str
    project_id: str
    requested_action: Literal["delete"]


@contextmanager
def _identity_errors():
    try:
        yield
    except (HTTPException, auth_exc.ClientException, sdk_exc.SDKException, ValidationError) as exc:
        cause = exc
        while cause is not None:
            if isinstance(cause, (auth_exc.CatalogException, sdk_exc.EndpointNotFound)):
                raise ValueError("Keystone is unavailable for this project") from None
            cause = cause.__cause__
        status = getattr(exc, "status_code", None) or getattr(exc, "http_status", None)
        if status in (401, 403) or isinstance(exc, (auth_exc.Forbidden, sdk_exc.ForbiddenException)):
            raise ValueError("Keystone access is denied for this caller") from None
        raise ValueError("Keystone identity data is unavailable") from None


async def _scoped_access(conn, context):
    access = await run_sdk(conn.session.auth.get_access, conn.session)
    if (access.user_id, access.project_id) != (context.user_id, context.project_id) or not access.project_domain_id:
        raise ValueError("Keystone caller scope cannot be verified")
    return access


async def _context_get(context: ConsumerCloudContext, arguments: McpDomainArguments) -> IdentityContextOutput:
    with _identity_errors():
        async with context.openstack_connection() as conn:
            access = await _scoped_access(conn, context)
            return IdentityContextOutput(
                user_id=access.user_id,
                username=access.username,
                project_id=access.project_id,
                project_name=access.project_name,
                project_domain_id=access.project_domain_id,
                project_domain_name=access.project_domain_name,
                roles=sorted(set(current_names(access.role_names or ()))),
            )


async def _project_member_list(
    context: ConsumerCloudContext, arguments: IdentityListArguments
) -> ProjectMemberListOutput:
    project_id, user_id = context.project_id, context.user_id
    with _identity_errors():
        async with context.openstack_connection() as conn:
            access = await _scoped_access(conn, context)
            if _MANAGEMENT_ROLES.isdisjoint(access.role_names or ()):
                raise ValueError("Project management role required")
            token_info = {"project_id": project_id, "user_id": user_id, "domain_id": access.project_domain_id}
            # The UI uses a trusted reader for effective assignment expansion. Keep
            # its project/domain guards but do not import browser domain authority.
            await project_service._domain_access(project_id, token_info)
            ks = await run_sdk(keystone._get_admin_ks_client)
            catalog = await run_sdk(identity_roles._trusted_catalog)
            effective = await run_sdk(project_service._assignment_rows, ks, project_id, effective=True)
            project_service._authorize(project_id, token_info, effective, catalog)
            direct = await run_sdk(project_service._assignment_rows, ks, project_id)
            by_user = defaultdict(list)
            for row in effective:
                by_user[project_service._principal(row, "user")].append(row)
            for row in direct:
                if uid := project_service._principal(row, "user"):
                    by_user.setdefault(uid, [])
            names = {role["id"]: role["name"] for role in catalog}
            members = []
            for uid in nsmallest(arguments.limit, by_user):
                role_ids = project_service._expanded_role_ids(by_user[uid], catalog, uid)
                user = await run_sdk(ks.users.get, uid)
                if identity_roles._field(user, "id") != uid:
                    raise ValueError("Keystone member identity cannot be verified")
                members.append(
                    ProjectMemberOutput(
                        user_id=uid,
                        username=identity_roles._field(user, "name"),
                        roles=sorted(set(current_names(names[rid] for rid in role_ids))),
                    )
                )
            return ProjectMemberListOutput(members=members)


def _credential_request(method, path):
    # Keep the original owner and resource ID; SDK resource loaders can merge
    # URI parameters into response fields. Never follow provider links.
    check_mutation_dispatch()
    response = method(
        path, redirect=False, allow_reauth=False, raise_exc=False, connect_retries=0, status_code_retries=0
    )
    if response.status_code in (401, 403):
        raise ValueError("Keystone policy does not permit this application credential operation")
    if response.status_code == 404:
        raise ValueError("Keystone application credential is unavailable")
    return response


def _credential_get_body(identity, path):
    response = _credential_request(identity.get, path)
    if response.status_code != 200:
        raise ValueError("Keystone application credential data is unavailable")
    try:
        body = response.json()
    except ValueError:
        raise ValueError("Keystone application credential data is malformed") from None
    if not isinstance(body, dict):
        raise ValueError("Keystone application credential data is malformed")
    return body


def _credential_project(resource, user_id):
    if not isinstance(resource, dict) or resource.get("user_id") != user_id:
        raise ValueError("Keystone application credential ownership cannot be verified")
    project_id = resource.get("project_id")
    if not isinstance(project_id, str) or not project_id:
        raise ValueError("Keystone application credential ownership cannot be verified")
    return project_id


def _credential_collection(user_id):
    return f"/users/{quote(user_id, safe='')}/application_credentials"


def _list_credentials(conn, user_id, project_id, limit):
    rows = _credential_get_body(conn.identity, _credential_collection(user_id)).get("application_credentials")
    if not isinstance(rows, list):
        raise ValueError("Keystone application credential data is malformed")
    credentials = []
    for row in rows:
        # Keystone lists credentials for the user across projects, not just the
        # token's project. Do not return the other projects' credentials.
        if _credential_project(row, user_id) != project_id:
            continue
        roles = row.get("roles")
        if not isinstance(roles, list) or any(not isinstance(role, dict) for role in roles):
            raise ValueError("Keystone application credential roles are malformed")
        credentials.append(
            CredentialOutput(
                id=row.get("id"),
                name=row.get("name"),
                description=row.get("description"),
                project_id=project_id,
                expires_at=row.get("expires_at"),
                roles=[
                    CredentialRoleOutput(id=role.get("id"), name=role.get("name")) for role in current_role_rows(roles)
                ],
                unrestricted=row.get("unrestricted") if row.get("unrestricted") is not None else False,
            )
        )
        if len(credentials) == limit:
            break
    return CredentialListOutput(credentials=credentials)


async def _credential_list(context: ConsumerCloudContext, arguments: IdentityListArguments) -> CredentialListOutput:
    with _identity_errors():
        async with context.openstack_connection() as conn:
            return await run_sdk(_list_credentials, conn, context.user_id, context.project_id, arguments.limit)


def _verify_credential(conn, user_id, project_id, credential_id):
    path = f"{_credential_collection(user_id)}/{credential_id}"
    row = _credential_get_body(conn.identity, path).get("application_credential")
    if _credential_project(row, user_id) != project_id or row.get("id") != credential_id:
        raise ValueError("Keystone application credential ownership cannot be verified")
    return path


async def _credential_delete_preview(
    context: ConsumerCloudContext, arguments: CredentialDeleteArguments
) -> McpMutationPreview:
    credential_id = arguments.credential_id.hex
    with _identity_errors():
        async with context.openstack_connection() as conn:
            await run_sdk(_verify_credential, conn, context.user_id, context.project_id, credential_id)
    fingerprint = sha256(
        json.dumps(
            {
                "credential_id": credential_id,
                "user_id": context.user_id,
                "project_id": context.project_id,
                "action": "delete",
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return McpMutationPreview(
        resource_identity=f"keystone-application-credential:{credential_id}",
        current_state=None,
        intended_transition="delete",
        dependent_resources=[],
        destructive=True,
        estimated_effect="Prevent new authentication using this application credential",
        fingerprint=fingerprint,
    )


def _delete_credential(conn, user_id, project_id, credential_id):
    path = _verify_credential(conn, user_id, project_id, credential_id)
    response = _credential_request(conn.identity.delete, path)
    if response.status_code != 204:
        raise ValueError("Keystone application credential deletion was not acknowledged")
    return CredentialDeleteOutput(id=credential_id, project_id=project_id, requested_action="delete")


async def _credential_delete(
    context: ConsumerCloudContext, arguments: CredentialDeleteArguments
) -> CredentialDeleteOutput:
    with _identity_errors():
        async with context.openstack_connection() as conn:
            return await run_sdk(
                _delete_credential, conn, context.user_id, context.project_id, arguments.credential_id.hex
            )


ENTRIES: tuple[RegistryEntry, ...] = (
    RegistryEntry(
        name="afterglow_identity_context_get",
        description="Read the caller's Keystone user, project, project domain, and delegated roles.",
        arguments=McpDomainArguments,
        output=IdentityContextOutput,
        minimum_scope="mcp:read",
        effect="read",
        service_flag=None,
        timeout_seconds=15,
        result_max_bytes=16 * 1024,
        handler=_context_get,
    ),
    RegistryEntry(
        name="afterglow_identity_project_member_list",
        description="List Keystone project members and their effective roles as a project owner or project admin.",
        arguments=IdentityListArguments,
        output=ProjectMemberListOutput,
        minimum_scope="mcp:read",
        effect="read",
        service_flag=None,
        timeout_seconds=15,
        result_max_bytes=128 * 1024,
        handler=_project_member_list,
        management_role_required=True,
    ),
    RegistryEntry(
        name="afterglow_identity_application_credential_list",
        description="List safe metadata for the caller's Keystone application credentials in this project.",
        arguments=IdentityListArguments,
        output=CredentialListOutput,
        minimum_scope="mcp:read",
        effect="read",
        service_flag=None,
        timeout_seconds=15,
        result_max_bytes=128 * 1024,
        handler=_credential_list,
    ),
    RegistryEntry(
        name="afterglow_identity_application_credential_delete",
        description="Delete one of the caller's Keystone application credentials in this project when native policy permits.",
        arguments=CredentialDeleteArguments,
        output=CredentialDeleteOutput,
        minimum_scope="mcp:write",
        effect="external_mutation",
        service_flag=None,
        timeout_seconds=30,
        result_max_bytes=64 * 1024,
        handler=_credential_delete,
        preview_builder=_credential_delete_preview,
        destructive=True,
    ),
)
