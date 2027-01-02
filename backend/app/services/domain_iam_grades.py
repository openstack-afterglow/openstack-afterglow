"""Domain grades (reader / member / manager) and succession of the domain owner.

Reader and member are direct native assignments in the canonical Default project; manager is a
direct native grant on the domain itself. Any manager may move a non-manager between reader and
member; only the domain owner may add, remove or change a manager. The owner is a single SQL row per domain and changes hands only by explicit
succession to another current manager.
"""

from fastapi import HTTPException

from app.services import (
    activity,
    backup_system_account,
    domain_iam,
    domain_owner,
    domain_projects,
    identity_roles,
    keystone,
    project_service,
)
from app.services.project_service import _provider_call
from app.services.retired_project_roles import current_names

GRADES = ("reader", "member", "manager")


def _snapshot(ks, catalog, domain_id):
    project = domain_projects.default_project(domain_id, ks=ks)
    if project is None:
        raise HTTPException(409, "domain_default_bootstrap_required")
    managers = domain_projects._manager_users(ks, domain_id, catalog)
    direct_managers = domain_projects._direct_domain_managers(ks, domain_id, catalog)
    effective = project_service._assignment_rows(ks, project["id"], effective=True)
    direct = project_service._assignment_rows(ks, project["id"])
    return project, (managers, direct_managers), effective, direct


def _grade(catalog, rows, uid, managers, *, direct):
    """``managers`` is every domain manager, or only those with their own domain grant when ``direct``."""
    if uid in managers:
        return "manager"
    if direct:
        ids = project_service._direct_ids(rows, uid)
    else:
        ids = project_service._expanded_role_ids(rows, catalog, uid)
    names = set(current_names(role["name"] for role in catalog if role["id"] in ids))
    if "member" in names:
        return "member"
    return "reader" if "reader" in names or ids else None


async def _load(domain_id):
    ks = await _provider_call(keystone._get_admin_ks_client)
    catalog = await _provider_call(identity_roles._trusted_catalog)
    project, managers, effective, direct = await _provider_call(_snapshot, ks, catalog, domain_id)
    return ks, catalog, project, managers, effective, direct


async def list_users(token_info):
    result = await domain_iam.list_resources("users", token_info)
    domain_id = token_info["domain_id"]
    _, catalog, _, (managers, direct_managers), effective, direct = await _load(domain_id)
    owner_id = await domain_owner.get(domain_id)
    owner_id = owner_id if owner_id in managers else None
    caller = token_info["user_id"]
    for item in result["items"]:
        uid = item["id"]
        grade = _grade(catalog, effective, uid, managers, direct=False)
        item["grade"] = grade
        item["is_owner"] = uid == owner_id
        # `protected` guards credentials and already covers every manager; grade edits only
        # exclude privileged/service accounts, so re-check managers without the manager role.
        privileged = item["protected"] and (
            grade != "manager" or await domain_iam.protected_user(item, domain_id, credentials=False)
        )
        item["grade_editable"] = (
            grade is not None
            and grade == _grade(catalog, direct, uid, direct_managers, direct=True)
            and not privileged
            and "system_account" not in item
        )
    return {
        **result,
        "owner_user_id": owner_id,
        "caller_is_owner": caller == owner_id,
        "owner_required": owner_id is None,
    }


def _role_ids(catalog, direct, uid, grade):
    managed = project_service._managed_roles(catalog)
    by_name = {row["name"]: rid for rid, row in managed.items()}
    try:
        member_id, reader_id = by_name["member"], by_name["reader"]
    except KeyError as exc:
        raise HTTPException(409, "Apply the safe project role preset before assigning membership") from exc
    manager_id = domain_projects._canonical(catalog, "manager")["id"]
    keep = project_service.current_direct_ids(direct, uid, catalog) - {member_id, reader_id, manager_id}
    return sorted(keep | ({reader_id, member_id} if grade == "member" else {reader_id}))


async def set_grade(user_id, grade, token_info):
    if grade not in GRADES:
        raise HTTPException(422, "domain_grade_invalid")
    ctx = await domain_iam.context(token_info)
    domain_id = ctx["domain_id"]
    caller = token_info["user_id"]
    async with domain_owner.locked(domain_id) as (_, owner_id):
        ctx = await domain_iam.context(token_info)
        user = await domain_iam.assert_joined_user(domain_id, user_id)
        await backup_system_account.assert_not_system_account(user_id, user=user)
        if await domain_iam.protected_user(user, domain_id, credentials=False):
            raise HTTPException(403, "Privileged or service account is read-only in domain IAM")
        ks, catalog, project, (managers, direct_managers), effective, direct = await _load(domain_id)
        manager_id = domain_projects._canonical(catalog, "manager")["id"]
        owner_id = owner_id if owner_id in managers else None
        current = _grade(catalog, effective, user_id, managers, direct=False)
        if current is None or current != _grade(catalog, direct, user_id, direct_managers, direct=True):
            raise HTTPException(409, "domain_grade_not_direct")
        if user_id == owner_id:
            raise HTTPException(409, "domain_owner_transfer_required")
        if grade == current:
            return {"user_id": user_id, "grade": grade}
        if "manager" in {grade, current}:
            if owner_id is None:
                raise HTTPException(409, "domain_owner_required")
            if caller != owner_id:
                raise HTTPException(403, "domain_owner_required")
        if grade == "manager":
            await domain_projects.change_manager(domain_id, user_id, manager_id, remove=False, actor=token_info)
        else:
            if current == "manager":
                await domain_projects.change_manager(domain_id, user_id, manager_id, remove=True, actor=token_info)
                direct = await _provider_call(project_service._assignment_rows, ks, project["id"])
            await project_service.replace_member_roles(
                project["id"],
                user_id,
                _role_ids(catalog, direct, user_id, grade),
                token_info,
                domain_management=True,
            )
        await _record(token_info, domain_id, "domain.grade.set", user_id, grade=grade, previous=current)
    return {"user_id": user_id, "grade": grade}


async def transfer_ownership(user_id, token_info):
    ctx = await domain_iam.context(token_info)
    domain_id = ctx["domain_id"]
    caller = token_info["user_id"]
    async with domain_owner.locked(domain_id) as (db, owner_id):
        ctx = await domain_iam.context(token_info)
        if owner_id != caller:
            raise HTTPException(403, "domain_owner_required")
        if user_id == caller:
            raise HTTPException(409, "domain_owner_already")
        ks, catalog, project, (managers, _), effective, direct = await _load(domain_id)
        if user_id not in managers:
            raise HTTPException(409, "domain_owner_target_must_be_manager")
        await backup_system_account.assert_not_system_account(user_id, conn=ks)
        await domain_owner.assign(db, domain_id, user_id, caller)
        await _record(token_info, domain_id, "domain.owner.transfer", user_id, previous_owner=caller)
    return {"owner_user_id": user_id}


async def designate_owner(domain_id, user_id, token_info):
    """System-administrator bootstrap or recovery; the target must already be a domain manager."""
    # Match set_grade's owner -> graph lock order. In particular there is no
    # owner row to lock on first designation: serialize the native check and
    # SQL commit with change_manager's check and grant removal.
    async with (
        domain_owner.locked(domain_id) as (db, previous_owner),
        domain_projects._mutation() as (lease, ks, catalog),
    ):
        _, (managers, _), _, _ = await _provider_call(_snapshot, ks, catalog, domain_id)
        if user_id not in managers:
            raise HTTPException(409, "domain_owner_target_must_be_manager")
        await backup_system_account.assert_not_system_account(user_id, conn=ks)
        await lease.assert_owned()
        await domain_owner.assign(db, domain_id, user_id, token_info["user_id"])
    await _record(token_info, domain_id, "domain.owner.designate", user_id, previous_owner=previous_owner)
    return {"domain_id": domain_id, "owner_user_id": user_id}


async def _record(token_info, domain_id, action, target_user_id, **extra):
    await activity.record(
        project_id=token_info.get("project_id") or "",
        user_id=token_info["user_id"],
        username=token_info.get("username", ""),
        resource_type="domain",
        action=action,
        status="success",
        resource_id=domain_id,
        service="keystone",
        extra={"domain_id": domain_id, "target_user_id": target_user_id, **extra},
    )


__all__ = ["GRADES", "designate_owner", "list_users", "set_grade", "transfer_ownership"]
