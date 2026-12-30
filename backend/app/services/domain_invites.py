"""System-administrator admission of an existing user from another domain.

Everything is validated before the first native write. Writes are additive and skipped when the
grant already exists, so a request that failed half way is completed by sending it again.
"""

import asyncio

from fastapi import HTTPException

from app.api.common.errors import public_service_error
from app.services import (
    account_spaces,
    backup_system_account,
    domain_iam,
    domain_projects,
    identity_roles,
    keystone,
    project_service,
)

PROJECT_ROLES = ("reader", "member", "project_admin")
_field = identity_roles._field


def _target(ks, domain_id):
    domain = domain_projects._exact(ks.domains, domain_id)
    if account_spaces.domain_kind(domain) in {"account", "personal"}:
        raise HTTPException(403, "shared_domain_is_managed")
    if not domain_projects._enabled(domain):
        raise HTTPException(403, "domain_disabled")
    return domain


async def options(domain_id):
    """People who have not joined yet and the projects they can be given."""
    ks = await asyncio.to_thread(keystone._get_admin_ks_client)
    await asyncio.to_thread(_target, ks, domain_id)
    joined = {_field(user, "id") for user in await domain_iam.directory_users(domain_id, ks=ks, skip_missing=True)}

    def read():
        domains = {_field(row, "id"): row for row in ks.domains.list()}
        users = [
            {
                "id": _field(user, "id"),
                "name": _field(user, "name", ""),
                "email": _field(user, "email", "") or "",
                "domain_id": _field(user, "domain_id"),
                "domain_name": _field(domains.get(_field(user, "domain_id")), "name", ""),
                "joined": _field(user, "id") in joined,
            }
            for user in ks.users.list()
            if _field(user, "enabled") is True
            and _field(user, "domain_id") != domain_id
            and not backup_system_account.system_account_marker(user)
        ]
        default = domain_projects.default_project(domain_id, ks=ks)
        projects = [
            {"id": _field(project, "id"), "name": _field(project, "name", "")}
            for project in ks.projects.list(domain=domain_id)
            if _field(project, "enabled") is True and (default is None or _field(project, "id") != default["id"])
        ]
        return {
            "domain_id": domain_id,
            "users": sorted(users, key=lambda row: (row["name"].casefold(), row["id"])),
            "projects": sorted(projects, key=lambda row: (row["name"].casefold(), row["id"])),
            "project_roles": list(PROJECT_ROLES),
            "default_available": default is not None,
        }

    return await asyncio.to_thread(read)


async def _access_role(lease, ks, catalog):
    def find(rows):
        return [r for r in rows if r["domain_id"] is None and r["name"].casefold() == domain_projects.ACCESS_ROLE]

    if not find(catalog):
        await identity_roles._write(lease, ks.roles.create, domain_projects.ACCESS_ROLE)
        catalog = await asyncio.to_thread(identity_roles._trusted_catalog)
    found = find(catalog)
    if len(found) != 1 or found[0]["name"] != domain_projects.ACCESS_ROLE:
        raise public_service_error(503, "domain_access_role_unavailable")
    # Someone adding an implication would turn "may enter" into real authority.
    if identity_roles._descendant_ids(catalog, found[0]["id"]):
        raise HTTPException(409, "domain_access_role_not_empty")
    return found[0]["id"], catalog


async def _grant_project(lease, ks, catalog, project_id, user_id, role_id):
    rows = await asyncio.to_thread(project_service._assignment_rows, ks, project_id)
    if role_id in project_service.current_direct_ids(rows, user_id, catalog):
        return
    await identity_roles._write(lease, ks.roles.grant, role_id, user=user_id, project=project_id)
    rows = await asyncio.to_thread(project_service._assignment_rows, ks, project_id)
    if role_id not in project_service._direct_ids(rows, user_id):
        raise public_service_error(503, "domain_invite_incomplete")


@identity_roles._complete_mutation
async def invite(domain_id, user_id, *, access, projects):
    """``access`` is ``default_reader`` or ``domain_only``; ``projects`` maps project ID to a role name."""
    async with domain_projects._mutation() as (lease, ks, catalog):
        await asyncio.to_thread(_target, ks, domain_id)
        user = await asyncio.to_thread(domain_projects._active_user, ks, user_id)
        if user is None:
            raise HTTPException(403, "domain_user_disabled")
        if _field(user, "domain_id") == domain_id:
            raise HTTPException(409, "domain_user_is_home")
        await backup_system_account.assert_not_system_account(user_id, conn=ks, user=user)
        default = await asyncio.to_thread(domain_projects.default_project, domain_id, ks=ks)
        if access == "default_reader" and default is None:
            raise HTTPException(409, "domain_default_bootstrap_required")
        grants = []
        for project_id, name in projects.items():
            if name not in PROJECT_ROLES:
                raise HTTPException(422, "domain_invite_role_invalid")
            role = project_service._required_project_role(catalog, name, require_hierarchy=True)
            project = await asyncio.to_thread(domain_projects._exact, ks.projects, project_id)
            if _field(project, "domain_id") != domain_id or not domain_projects._enabled(project):
                raise HTTPException(422, "domain_invite_project_invalid")
            if default is not None and project_id == default["id"]:
                raise HTTPException(422, "domain_invite_project_invalid")
            grants.append((project_id, role["id"]))
        await identity_roles._session_ready({user_id})
        try:
            if access == "default_reader":
                await domain_projects._ensure_reader(lease, ks, catalog, default["id"], user_id)
            else:
                role_id, catalog = await _access_role(lease, ks, catalog)
                if user_id not in await asyncio.to_thread(domain_projects._access_users, ks, domain_id, catalog):
                    await identity_roles._write(lease, ks.roles.grant, role_id, user=user_id, domain=domain_id)
            for project_id, role_id in grants:
                await _grant_project(lease, ks, catalog, project_id, user_id, role_id)
            await asyncio.to_thread(domain_projects.assert_membership, user_id, domain_id, ks=ks)
        finally:
            await domain_projects._invalidate(domain_id, {user_id})
    return {"domain_id": domain_id, "user_id": user_id, "access": access, "projects": projects}
