"""Every credential of every domain, for system administrators.

Keystone (2025.2) lists user credentials as a whole but application credentials only
per user. The application inventory is therefore read in batches of users: each batch
runs a bounded number of calls at once, and the browser shows how many users were read.

A list is never silently short. What could not be read is returned in ``failures``;
rows whose user or project is gone say so and keep the ID. Secrets, blobs and records
that hold internal data never leave this module: those are only counted by type.
"""

from __future__ import annotations

import hashlib
from collections import Counter

from fastapi import HTTPException
from keystoneauth1 import exceptions as auth_exc
from openstack import exceptions as sdk_exc

from app.services import admin_credentials as svc
from app.services import backup_system_account
from app.services.parallel import run_parallel

FANOUT = 8
USERS_PER_BATCH = 200
# Names that the directory did not return are read one by one, within this bound.
EXACT_LOOKUPS = 200
DIRECTORY_TTL, ITEMS_TTL = 60, 30
CACHE_PREFIX = "afterglow:admin:credential-inventory"
_MISSING = (sdk_exc.ResourceNotFound, auth_exc.NotFound)
_INTERNAL_MARKERS = (
    "totp",
    "mfa",
    "otp",
    "recovery",
    "passkey",
    "webauthn",
    "receipt",
    "api-key",
    "api_key",
    "afterglow",
)


class Incomplete(Exception):
    """Carries a partial result past the cache, which must keep complete results only."""

    def __init__(self, result):
        super().__init__("Partial inventory")
        self.result = result


def is_internal_type(kind) -> bool:
    """Types that hold data of the platform itself. Unnamed types are not trusted."""
    if not isinstance(kind, str) or not kind.strip():
        return True
    name = kind.casefold()
    return any(marker in name for marker in _INTERNAL_MARKERS)


def batch_key(user_ids) -> str:
    return f"{CACHE_PREFIX}:applications:{hashlib.sha256('|'.join(user_ids).encode()).hexdigest()}"


async def invalidate() -> None:
    """After any create, change or delete: no row of the old state may be shown again."""
    from app.services import cache

    await cache.invalidate(f"{CACHE_PREFIX}:*")


def _attempt(call):
    try:
        return call(), None
    except Exception as exc:
        return None, exc


def _collection(conn, path, key, params=None):
    """One native list. The raw body is needed for ``truncated``, which the SDK drops."""
    response = conn.identity.get(path, params=params or {})
    sdk_exc.raise_from_response(response)
    body = response.json()
    rows = body.get(key)
    if not isinstance(rows, list):
        raise ValueError("Native directory is malformed")
    return rows, bool(body.get("truncated"))


def _failure(kind, resource_id="", name="", reason="unavailable"):
    return {"kind": kind, "id": resource_id, "name": name, "reason": reason}


def directory(conn) -> dict:
    """Domains, users and projects by ID. Only names and IDs; no other user data is kept."""
    domains, truncated = _collection(conn, "/domains", "domains")
    names = {row["id"]: row.get("name") or "" for row in domains if row.get("id")}
    failures = [_failure("domains", reason="truncated")] if truncated else []
    result = {"domains": names, "users": {}, "projects": {}, "system_users": []}

    def users_of(domain_id):
        return lambda: _attempt(lambda: _collection(conn, "/users", "users", {"domain_id": domain_id}))

    ordered = sorted(names)
    projects, *per_domain = run_parallel(
        lambda: _attempt(lambda: _collection(conn, "/projects", "projects")),
        *map(users_of, ordered),
        max_workers=FANOUT,
    )
    found, error = projects
    if error is not None or found[1]:
        failures.append(_failure("projects", reason="unavailable" if error is not None else "truncated"))
    for row in found[0] if found else []:
        if row.get("id"):
            result["projects"][row["id"]] = [row.get("name") or "", row.get("domain_id")]
    for domain_id, (found, error) in zip(ordered, per_domain, strict=True):
        if error is not None:
            failures.append(_failure("domain", domain_id, names[domain_id]))
            continue
        rows, truncated = found
        if truncated:
            failures.append(_failure("domain", domain_id, names[domain_id], "truncated"))
        # The queried domain is the proof; a row of another domain is not placed here.
        placed = [row for row in rows if row.get("id") and row.get("domain_id") == domain_id]
        if len(placed) != len(rows):
            failures.append(_failure("domain", domain_id, names[domain_id], "inconsistent"))
        for row in placed:
            result["users"][row["id"]] = [row.get("name") or "", domain_id]
            if backup_system_account.system_account_marker({**row, "domain_name": names[domain_id]}):
                result["system_users"].append(row["id"])
    result["failures"] = failures
    if failures:
        raise Incomplete(result)
    return result


def _owner_fields(kind, resource_id, known, states, domains):
    entry = known.get(resource_id)
    domain_id = entry[1] if entry else None
    return {
        f"{kind}_id": resource_id,
        f"{kind}_name": entry[0] if entry else "",
        f"{kind}_domain_id": domain_id,
        f"{kind}_domain_name": domains.get(domain_id, "") if domain_id else "",
        f"{kind}_state": None if resource_id is None else "ok" if entry else states.get(resource_id, "unknown"),
    }


def _resolve(conn, kind, ids, known):
    """Tell a deleted user or project from one that the directory did not return."""
    missing = sorted({value for value in ids if value and value not in known})
    getter = conn.identity.get_user if kind == "user" else conn.identity.get_project
    checked = missing[:EXACT_LOOKUPS]
    results = run_parallel(*(lambda i=i: _attempt(lambda: getter(i)) for i in checked), max_workers=FANOUT)
    states = {}
    for resource_id, (resource, error) in zip(checked, results, strict=True):
        if isinstance(error, _MISSING):
            states[resource_id] = "deleted"
        elif error is None and svc.value(resource, "id") == resource_id:
            known[resource_id] = [svc.value(resource, "name", "") or "", svc.value(resource, "domain_id")]
    return states


def _rows(conn, source, found, build):
    """Join owners to credentials. ``found`` is [(resource, user_id)]."""
    users, projects = dict(source["users"]), dict(source["projects"])
    user_states = _resolve(conn, "user", [user_id for _, user_id in found], users)
    project_states = _resolve(conn, "project", [svc.value(item, "project_id") for item, _ in found], projects)
    rows = []
    for resource, user_id in found:
        row = build(resource, user_id)
        project_id = svc.value(resource, "project_id")
        row.update(_owner_fields("user", user_id, users, user_states, source["domains"]))
        row.update(_owner_fields("project", project_id, projects, project_states, source["domains"]))
        row["domain_id"] = row["user_domain_id"]
        rows.append(row)
    return rows


def applications(conn, source, user_ids) -> dict:
    """The application credentials of these users, read a few users at a time."""
    results = run_parallel(
        *(lambda u=u: _attempt(lambda: list(conn.identity.application_credentials(u))) for u in user_ids),
        max_workers=FANOUT,
    )
    system, managed, failures, found = set(source["system_users"]), Counter(), [], []
    for user_id, (items, error) in zip(user_ids, results, strict=True):
        if isinstance(error, _MISSING):
            continue  # The user was deleted after the directory was read, with everything they owned.
        name = source["users"][user_id][0]
        if error is not None:
            failures.append(_failure("user", user_id, name))
            continue
        for item in items:
            if not svc.value(item, "id") or svc.value(item, "user_id", user_id) not in (user_id, None):
                failures.append(_failure("user", user_id, name, "inconsistent"))
            elif user_id in system:
                managed["system-account"] += 1
            else:
                found.append((item, user_id))
    result = {
        "items": _rows(conn, source, found, lambda item, user: svc.application_metadata(item, user, None)),
        "managed": dict(managed),
        "failures": failures,
    }
    if failures:
        raise Incomplete(result)
    return result


def user_credentials(conn, source) -> dict:
    system, managed, found = set(source["system_users"]), Counter(), []
    rows, truncated = _collection(conn, "/credentials", "credentials")
    for item in rows:
        if not item.get("id"):
            continue
        if item.get("user_id") in system:
            managed["system-account"] += 1
        elif is_internal_type(item.get("type")):
            managed[str(item.get("type") or "unknown")[:255]] += 1
        else:
            found.append((item, item.get("user_id")))
    failures = [_failure("credentials", reason="truncated")] if truncated else []
    result = {
        "items": _rows(conn, source, found, lambda item, _user: svc.user_metadata(item, None)),
        "managed": dict(managed),
        "failures": failures,
    }
    if failures:
        raise Incomplete(result)
    return result


def owners(source) -> dict:
    """The users and projects that a new row can name. Machine accounts are not offered."""
    system = set(source["system_users"])

    def rows(kind):
        found = [
            {"id": key, "name": name, "domain_id": domain_id, "domain_name": source["domains"].get(domain_id, "")}
            for key, (name, domain_id) in source[kind].items()
            if key not in system
        ]
        return sorted(found, key=lambda row: (row["name"].casefold(), row["domain_name"].casefold(), row["id"]))

    return {"users": rows("users"), "projects": rows("projects"), "failures": source["failures"]}


# ── one exact row ───────────────────────────────────────────────────────────


def _verify_owner(conn, kind, resource_id, domain_id):
    """The named user or project is in the named domain, or is really gone when none is named."""
    getter = conn.identity.get_user if kind == "user" else conn.identity.get_project
    try:
        resource = getter(resource_id)
    except _MISSING:
        if domain_id is None:
            return None
        raise svc.ScopeDenied from None
    if domain_id is None or svc.value(resource, "id") != resource_id or svc.value(resource, "domain_id") != domain_id:
        raise svc.ScopeDenied
    return resource


def exact(conn, kind, item_id, owner):
    """Read one row again and prove that it is the row the administrator chose."""
    if _verify_owner(conn, "user", owner["user_id"], owner["user_domain_id"]) is not None:
        backup_system_account.assert_not_system_account_sync(owner["user_id"], conn=conn)
    if owner["project_id"] is not None:
        _verify_owner(conn, "project", owner["project_id"], owner["project_domain_id"])
    if kind == "application":
        resource = conn.identity.get_application_credential(owner["user_id"], item_id)
        found_user = svc.value(resource, "user_id") or owner["user_id"]
    else:
        resource = conn.identity.get_credential(item_id)
        found_user = svc.value(resource, "user_id")
    if (
        svc.value(resource, "id") != item_id
        or found_user != owner["user_id"]
        or svc.value(resource, "project_id") != owner["project_id"]
    ):
        raise svc.ScopeDenied
    if kind == "user":
        require_public_type(svc.value(resource, "type"))
    return resource


def public_row(kind, resource, owner):
    row = (
        svc.application_metadata(resource, owner["user_id"], owner["user_domain_id"])
        if kind == "application"
        else svc.user_metadata(resource, owner["user_domain_id"])
    )
    return {**row, "user_domain_id": owner["user_domain_id"], "project_domain_id": owner["project_domain_id"]}


def delete(conn, kind, item_id, owner):
    exact(conn, kind, item_id, owner)
    if kind == "application":
        conn.identity.delete_application_credential(owner["user_id"], item_id, ignore_missing=False)
    else:
        conn.identity.delete_credential(item_id, ignore_missing=False)


def require_public_type(kind):
    if is_internal_type(kind):
        raise HTTPException(403, "credential_managed")


def _target(conn, user_id, project_id):
    """Any existing user and project may be named; their domains are read, never assumed."""
    user = conn.identity.get_user(user_id)
    project = conn.identity.get_project(project_id) if project_id else None
    if svc.value(user, "id") != user_id or (project_id and svc.value(project, "id") != project_id):
        raise svc.ScopeDenied
    backup_system_account.assert_not_system_account_sync(user_id, conn=conn)
    return {
        "user_id": user_id,
        "user_domain_id": svc.value(user, "domain_id"),
        "project_id": project_id,
        "project_domain_id": svc.value(project, "domain_id") if project_id else None,
    }


def create_user_credential(conn, body):
    require_public_type(body.type)
    owner = _target(conn, body.user_id, body.project_id)
    resource = conn.identity.create_credential(**body.model_dump(exclude_none=True))
    created_id = svc.value(resource, "id")
    if (
        not created_id
        or svc.value(resource, "user_id") != body.user_id
        or svc.value(resource, "project_id") != body.project_id
    ):
        if created_id:
            svc.revoke_created(lambda: conn.identity.delete_credential(created_id, ignore_missing=False))
        raise svc.ScopeDenied
    return public_row("user", resource, owner)


def update_user_credential(conn, item_id, owner, body):
    resource = exact(conn, "user", item_id, owner)
    attrs = body.model_dump(exclude_unset=True, exclude_none=True)
    if not attrs:
        raise HTTPException(422, "credential_invalid_input")
    if "type" in attrs:
        require_public_type(attrs["type"])
    target = _target(
        conn,
        attrs.get("user_id", svc.value(resource, "user_id")),
        attrs.get("project_id", svc.value(resource, "project_id")),
    )
    updated = conn.identity.update_credential(item_id, **attrs)
    if (
        svc.value(updated, "id") != item_id
        or svc.value(updated, "user_id") != target["user_id"]
        or svc.value(updated, "project_id") != target["project_id"]
    ):
        raise svc.ScopeDenied
    return public_row("user", updated, target)
