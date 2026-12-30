"""Complete cross-domain user, project and group listings for system administrators.

Cost model: one Keystone call per collection, one per identity provider and one per group that
holds a role. Nothing here is proportional to the number of users. Browsers receive the whole
listing, so search, filters, order and counts always cover every row.

A source that cannot be read completely is reported as such. A missing role, date or creation
path is only ever stated when every source that could contradict it was read.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from urllib.parse import parse_qsl, quote, urlsplit

from fastapi import HTTPException, Query

from app.api.common.errors import public_service_error
from app.config import get_settings
from app.services import activity, backup_system_account, identity_observations, keystone
from app.services.cache import cached_call
from app.services.retired_project_roles import current_name

_logger = logging.getLogger(__name__)

# Every key sits below afterglow:admin:users:*, which each identity mutation invalidates.
USERS_KEY = "afterglow:admin:users:directory"
ROLES_KEY = "afterglow:admin:users:roles"
FEDERATION_KEY = "afterglow:admin:users:federation"
PROJECTS_KEY = "afterglow:admin:projects:*all"
GROUPS_KEY = "afterglow:admin:groups:directory"
# Changes made outside Afterglow (Horizon, CLI) become visible after at most this long.
TTL_SECONDS = 60

SCOPES = ("system", "domain", "project")
_INHERITED = "OS-INHERIT:inherited_to"
_FANOUT = 8
_MAX_PAGES = 1000

_ENROLLMENT_PATHS = {
    "registration": "email_signup",
    "invitation": "invitation",
    "invitation_multi": "invitation",
    "managed_create": "administrator",
    "external": "oidc",
}


class _Partial(Exception):
    """Carries an incomplete result past the cache, which must never store it."""

    def __init__(self, value):
        super().__init__("incomplete identity listing")
        self.value = value


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _collection(conn, path: str, key: str, **query) -> tuple[list[dict], bool]:
    """Read one Keystone collection. The flag is False when Keystone says it cut the list."""
    params, rows, visited = dict(query), [], set()
    for _ in range(_MAX_PAGES):
        response = conn.identity.get(path, params=params)
        response.raise_for_status()
        payload = response.json()
        page = payload.get(key) if isinstance(payload, dict) else None
        if not isinstance(page, list) or any(not isinstance(row, dict) for row in page):
            raise ValueError(f"Keystone returned an invalid {key} collection")
        rows.extend(page)
        if payload.get("truncated"):
            return rows, False
        links = payload.get("links")
        following = links.get("next") if isinstance(links, dict) else None
        if not following:
            return rows, True
        if not isinstance(following, str) or following in visited:
            raise ValueError(f"Keystone returned an invalid {key} page link")
        visited.add(following)
        # Only the query is reused: the link may name a public endpoint this process cannot reach.
        params = {**query, **dict(parse_qsl(urlsplit(following).query))}
    raise ValueError(f"Keystone returned too many {key} pages")


def _identified(rows: list[dict], kind: str) -> list[dict]:
    result = {}
    for row in rows:
        if not _text(row.get("id")) or not _text(row.get("domain_id")):
            raise ValueError(f"Keystone returned a {kind} without an identity")
        result.setdefault(row["id"], row)
    return list(result.values())


# --------------------------------------------------------------------------- domains


def domain_name(row: dict) -> str:
    """The displayed name, or the ID when the stored name cannot be shown."""
    from app.services import domain_display

    try:
        return domain_display.display_name(row)
    except HTTPException:
        return row["id"]


def read_domains(conn) -> dict:
    """Domain names for the column, the filter and the create dialogs. Never blocks the listing."""
    from app.services import account_spaces

    try:
        rows, complete = _collection(conn, "/domains", "domains")
    except Exception as exc:
        _logger.warning("Domain names are unavailable (%s)", type(exc).__name__)
        return {"items": [], "complete": False}
    items = []
    for row in rows:
        if not _text(row.get("id")):
            complete = False
            continue
        items.append(
            {
                "id": row["id"],
                "name": domain_name(row),
                "enabled": row.get("enabled") is True,
                "kind": account_spaces.domain_kind(row),
            }
        )
    items.sort(key=lambda item: (item["name"].casefold(), item["id"]))
    return {"items": items, "complete": complete}


# --------------------------------------------------------------------------- users


def _parallel(call, values: list) -> list:
    if not values:
        return []
    with ThreadPoolExecutor(max_workers=min(_FANOUT, len(values)), thread_name_prefix="afterglow-identity") as pool:
        return list(pool.map(call, values))


def _every_domain(conn, path: str, key: str, kind: str) -> tuple[list[dict], bool, set[str]]:
    """One listing, plus one per domain it does not mention. The set names those separate domains.

    A Keystone with a separate identity driver per domain silently answers the unfiltered request
    with the caller's own domain. Domains without rows are therefore asked for by name.
    """
    rows, complete = _collection(conn, path, key)
    domains, domains_complete = _collection(conn, "/domains", "domains")
    covered = {row.get("domain_id") for row in rows}
    others = sorted({_text(row.get("id")) for row in domains} - covered - {""})
    separate = set()
    for domain_id, (extra, extra_complete) in zip(
        others,
        _parallel(lambda domain_id: _collection(conn, path, key, domain_id=domain_id), others),
        strict=True,
    ):
        complete = complete and extra_complete
        if any(row.get("domain_id") != domain_id for row in extra):
            raise ValueError(f"Keystone returned a {kind} of another domain")
        if extra:
            separate.add(domain_id)
            rows.extend(extra)
    return rows, complete and domains_complete, separate


def _read_users(conn) -> dict:
    rows, complete, separate = _every_domain(conn, "/users", "users", "user")
    users = []
    for row in _identified(rows, "user"):
        users.append(
            {
                "id": row["id"],
                "name": _text(row.get("name")),
                "email": _text(row.get("email")),
                "enabled": row.get("enabled") is not False,
                "domain_id": row["domain_id"],
                "default_project_id": row.get("default_project_id"),
                "marker": _text(row.get("afterglow_enrollment_id")) or None,
                "separate_directory": row["domain_id"] in separate,
                "local_login": row.get("afterglow_local_password") is True,
            }
        )
    return {"items": users, "complete": complete}


async def read_and_observe_users(run) -> dict:
    """``run`` executes the blocking read on a connection. Only a complete listing is evidence."""
    started = datetime.now(UTC)
    result = await run(_read_users)
    if result["complete"]:
        # From now on a new account gets a bounded creation window even without an Afterglow record.
        # A separate directory may have been connected just now, so its accounts are never called new.
        existing = {user["id"] for user in result["items"] if user["separate_directory"]}
        await identity_observations.observe([user["id"] for user in result["items"]], started, existing=existing)
    return result


async def _users(conn, *, refresh: bool) -> dict:
    async def load():
        result = await read_and_observe_users(lambda read: asyncio.to_thread(read, conn))
        if not result["complete"]:
            raise _Partial(result)
        return result

    try:
        return await cached_call(USERS_KEY, TTL_SECONDS, load, refresh=refresh)
    except _Partial as partial:
        return partial.value


# --------------------------------------------------------------------------- roles


def _principal(row: dict, kind: str) -> str:
    value = row.get(kind)
    return _text(value.get("id")) if isinstance(value, Mapping) else ""


def _assignment(row: dict) -> tuple | None:
    """(effect scope, target, inherited, role, user, group), or None for a row that proves nothing."""
    role, user, group = (_principal(row, kind) for kind in ("role", "user", "group"))
    scope = row.get("scope")
    if not role or bool(user) == bool(group) or not isinstance(scope, Mapping):
        return None
    kinds = [kind for kind in SCOPES if kind in scope]
    if len(kinds) != 1 or not isinstance(scope[kinds[0]], Mapping):
        return None
    kind = kinds[0]
    if kind == "system":
        if scope["system"].get("all") is not True or _INHERITED in scope:
            return None
        return ("system", "all", False, role, user, group)
    target = _text(scope[kind].get("id"))
    if not target or scope.get(_INHERITED, "projects") != "projects":
        return None
    # An inherited grant never applies to the domain or project that carries it, only to projects below.
    return (
        ("project", target, True, role, user, group)
        if _INHERITED in scope
        else (kind, target, False, role, user, group)
    )


def _role_names(conn, role_ids: set[str]) -> dict[str, str]:
    names = {}
    try:
        for row in _collection(conn, "/roles", "roles")[0]:
            if _text(row.get("id")) and _text(row.get("name")):
                names[row["id"]] = row["name"]
    except Exception as exc:
        _logger.warning("Role names are unavailable (%s)", type(exc).__name__)
        return names
    # The plain listing omits roles owned by a domain; those are few.
    for role_id in sorted(role_ids - set(names)):
        try:
            response = conn.identity.get(f"/roles/{quote(role_id, safe='')}")
            response.raise_for_status()
            names[role_id] = _text(response.json()["role"]["name"]) or role_id
        except Exception as exc:
            _logger.warning("One role name is unavailable (%s)", type(exc).__name__)
    return names


def _read_roles(conn) -> dict:
    """Every grant of every user, from two bulk listings plus one read per role-holding group."""
    incomplete: set[str] = set()
    grants: set[tuple] = set()

    def read(affected: tuple[str, ...], **query):
        try:
            rows, complete = _collection(conn, "/role_assignments", "role_assignments", **query)
        except Exception as exc:
            _logger.warning("Role assignments are unavailable (%s)", type(exc).__name__)
            incomplete.update(affected)
            return
        if not complete:
            incomplete.update(affected)
        for row in rows:
            grant = _assignment(row)
            if grant is None:
                incomplete.update(affected)
            else:
                grants.add(grant)

    read(("domain", "project"))
    # Asked for by name: the unfiltered listing is not guaranteed to carry system grants.
    read(("system",), **{"scope.system": "all"})

    groups = sorted({grant[5] for grant in grants if grant[5]})

    def members(group_id: str):
        try:
            rows, complete = _collection(conn, f"/groups/{quote(group_id, safe='')}/users", "users")
            return [_text(row.get("id")) for row in rows], complete and all(_text(row.get("id")) for row in rows)
        except Exception as exc:
            status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
            if status == 404:  # The group is gone, so its grants reach nobody.
                return [], True
            _logger.warning("Group members are unavailable (%s)", type(exc).__name__)
            return [], False

    membership = dict(zip(groups, _parallel(members, groups), strict=True))

    names = _role_names(conn, {grant[3] for grant in grants})
    users: dict[str, dict] = {}
    for scope, target, inherited, role_id, user_id, group_id in grants:
        if group_id:
            holders, complete = membership[group_id]
            if not complete:
                incomplete.add(scope)
        else:
            holders = [user_id]
        name = current_name(names.get(role_id, role_id))
        for holder in holders:
            if not holder:
                continue
            entry = (
                users.setdefault(holder, {})
                .setdefault(scope, {})
                .setdefault(name, {"targets": set(), "direct": False, "group": False, "inherited": False})
            )
            if inherited:
                entry["inherited"] = True
            else:
                entry["targets"].add(target)
            if group_id:
                entry["group"] = True
            elif not inherited:
                entry["direct"] = True
    return {
        "users": {
            user_id: {
                scope: [
                    {
                        "name": name,
                        "targets": len(entry["targets"]),
                        "direct": entry["direct"],
                        "group": entry["group"],
                        "inherited": entry["inherited"],
                    }
                    for name, entry in sorted(roles.items())
                ]
                for scope, roles in scopes.items()
            }
            for user_id, scopes in users.items()
        },
        "incomplete": sorted(incomplete),
    }


async def _roles(conn, *, refresh: bool) -> dict:
    def load():
        result = _read_roles(conn)
        if result["incomplete"]:
            raise _Partial(result)
        return result

    try:
        return await cached_call(ROLES_KEY, TTL_SECONDS, load, refresh=refresh)
    except _Partial as partial:
        return partial.value


# --------------------------------------------------------------------------- federation


def _read_federation(conn, separate: list[str]) -> dict:
    """Which users hold a federated identity, with one filtered listing per identity provider.

    ``separate`` names the domains the unfiltered user listing leaves out; they are asked for as well.
    """
    links: dict[str, str] = {}
    try:
        providers, complete = _collection(conn, "/OS-FEDERATION/identity_providers", "identity_providers")
        if providers:
            # A Keystone that ignores the filter would label everybody as federated.
            probe, _ = _collection(conn, "/users", "users", idp_id=f"afterglow-probe-{uuid.uuid4().hex}")
            if probe:
                raise ValueError("Keystone does not filter users by identity provider")
        for provider in providers:
            provider_id = _text(provider.get("id"))
            if not provider_id:
                complete = False
                continue
            for query in [{}, *({"domain_id": domain_id} for domain_id in separate)]:
                rows, page_complete = _collection(conn, "/users", "users", idp_id=provider_id, **query)
                complete = complete and page_complete
                for row in rows:
                    if _text(row.get("id")):
                        links.setdefault(row["id"], provider_id)
    except Exception as exc:
        _logger.warning("Federated identities are unavailable (%s)", type(exc).__name__)
        complete = False
    return {"links": links, "complete": complete}


async def _federation(conn, separate: list[str], *, refresh: bool) -> dict:
    def load():
        result = _read_federation(conn, separate)
        if not result["complete"]:
            raise _Partial(result)
        return result

    try:
        return await cached_call(FEDERATION_KEY, TTL_SECONDS, load, refresh=refresh)
    except _Partial as partial:
        return partial.value


# --------------------------------------------------------------------------- creation


def _iso(value) -> str | None:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="seconds")


def _holds_service_role(roles: dict) -> bool:
    return any(entry["name"] == "service" for entries in roles.values() for entry in entries)


def _creation_path(user, *, record, system_account, operational, roles, federation, evidence, incomplete):
    """(path, provider). Only a record or a native fact names a path; otherwise unknown or unchecked."""
    if system_account:
        return "service_account", None
    linked = federation["links"].get(user["id"])
    if record:
        return record["path"], linked if record["path"] == "oidc" else None
    if operational or _holds_service_role(roles):
        return "service_account", None
    if evidence is None:
        return "unchecked", None
    # A link that Afterglow attached later, or an account with its own local login, does not prove how it began.
    if linked and user["id"] not in evidence["linked_later"] and not user["local_login"]:
        return "federation", linked
    if not federation["complete"] or incomplete:
        return "unchecked", None
    seen = evidence["observed"].get(user["id"])
    # It appeared between two complete listings and neither Afterglow nor an identity provider made it.
    if seen and not seen["baseline"] and not user["marker"] and not linked:
        return "keystone", None
    return "unknown", None


def _creation_date(user_id, *, record, evidence, first_activity) -> dict:
    if record and record["at"]:
        return {"created_at": _iso(record["at"]), "created_at_source": "record", "created_after": None}
    seen = evidence["observed"].get(user_id) if evidence else None
    if seen and not seen["baseline"]:
        return {
            "created_at": _iso(seen["first_observed_at"]),
            "created_at_source": "observed",
            "created_after": _iso(seen["absent_at"]),
        }
    first = _iso(first_activity)
    return {"created_at": first, "created_at_source": "first_activity" if first else None, "created_after": None}


async def _evidence() -> dict | None:
    try:
        return await identity_observations.creation_evidence(_ENROLLMENT_PATHS)
    except Exception as exc:
        _logger.warning("Account creation records are unavailable (%s)", type(exc).__name__)
        return None


async def _first_activity(user_ids: list[str]) -> dict[str, str]:
    result = {}
    try:
        for start in range(0, len(user_ids), 1000):
            bounds = await activity.get_user_activity_bounds(user_ids[start : start + 1000])
            result.update({user_id: item.get("first_seen") for user_id, item in bounds.items()})
    except Exception as exc:
        _logger.warning("First activity is unavailable (%s)", type(exc).__name__)
    return result


async def user_directory(conn, *, refresh: bool = False) -> dict:
    try:
        listing = await _users(conn, refresh=refresh)
    except Exception as exc:
        _logger.warning("User directory is unavailable (%s)", type(exc).__name__)
        raise public_service_error(503, "identity_unavailable") from exc
    roles, federation, domains, evidence = await asyncio.gather(
        _roles(conn, refresh=refresh),
        _federation(
            conn,
            sorted({user["domain_id"] for user in listing["items"] if user["separate_directory"]}),
            refresh=refresh,
        ),
        asyncio.to_thread(read_domains, conn),
        _evidence(),
    )
    # Dates from activity are only needed where nothing better exists.
    records = evidence["records"] if evidence else {}
    markers = evidence["markers"] if evidence else {}

    def record_of(user):
        return records.get(user["id"]) or (markers.get(user["marker"]) if user["marker"] else None)

    def dated(user):
        record = record_of(user)
        return bool(record and record["at"])

    first_activity = await _first_activity([user["id"] for user in listing["items"] if not dated(user)])
    settings = get_settings()
    domain_names = {domain["id"]: domain["name"] for domain in domains["items"]}
    items = []
    for user in listing["items"]:
        record, held = record_of(user), roles["users"].get(user["id"], {})
        system_account = backup_system_account.system_account_marker(
            {**user, "domain_name": domain_names.get(user["domain_id"])}
        )
        operational = (
            user["name"] == settings.os_username
            and domain_names.get(user["domain_id"], "").casefold() == settings.os_user_domain_name.casefold()
        )
        path, provider = _creation_path(
            user,
            record=record,
            system_account=system_account,
            operational=operational,
            roles=held,
            federation=federation,
            evidence=evidence,
            incomplete=roles["incomplete"],
        )
        items.append(
            {
                "id": user["id"],
                "name": user["name"],
                "email": user["email"],
                "enabled": user["enabled"],
                "domain_id": user["domain_id"],
                "default_project_id": user["default_project_id"],
                "system_account": system_account,
                "roles": {scope: held.get(scope, []) for scope in SCOPES},
                "creation_path": path,
                "creation_provider": provider,
                **_creation_date(
                    user["id"], record=record, evidence=evidence, first_activity=first_activity.get(user["id"])
                ),
            }
        )
    items.sort(key=lambda item: (item["created_at"] or "", item["id"]), reverse=True)
    return {
        "items": items,
        "total": len(items),
        "complete": listing["complete"],
        "roles_unchecked": roles["incomplete"],
        "creation_unchecked": evidence is None or not federation["complete"],
        "domains": domains["items"],
        "domains_complete": domains["complete"],
    }


async def assert_home_domain(user_ids: list[str], domain_id: str) -> None:
    """Fresh native proof that a request names each user together with the user's own domain."""

    def verify():
        ks = keystone._get_admin_ks_client()
        for user_id in user_ids:
            try:
                user = ks.users.get(user_id)
            except Exception as exc:
                status = getattr(exc, "http_status", None) or getattr(exc, "status_code", None)
                if status == 404:
                    raise HTTPException(404, "identity_not_found") from exc
                raise public_service_error(503, "identity_unavailable") from exc
            if getattr(user, "id", None) != user_id:
                raise public_service_error(503, "identity_object_unverified")
            if getattr(user, "domain_id", None) != domain_id:
                raise HTTPException(403, "identity_domain_mismatch")

    await asyncio.to_thread(verify)


async def home_domain_guard(user_id: str, domain_id: str | None = Query(None, min_length=1, max_length=64)) -> None:
    """Route dependency for user actions that were addressed by user ID alone. Mount after require_admin."""
    if domain_id is not None:
        await assert_home_domain([user_id], domain_id)


# --------------------------------------------------------------------------- projects and groups


def _read_projects(conn) -> dict:
    rows, complete = _collection(conn, "/projects", "projects")
    return {
        "items": [
            {
                "id": row["id"],
                "name": _text(row.get("name")),
                "description": _text(row.get("description")),
                "enabled": row.get("enabled") is not False,
                "domain_id": row["domain_id"],
                "created_at": row.get("created_at"),
            }
            for row in _identified(rows, "project")
        ],
        "complete": complete,
    }


def _read_groups(conn) -> dict:
    rows, complete, _ = _every_domain(conn, "/groups", "groups", "group")
    return {
        "items": [
            {
                "id": row["id"],
                "name": _text(row.get("name")),
                "description": _text(row.get("description")),
                "domain_id": row["domain_id"],
                "created_at": row.get("created_at"),
            }
            for row in _identified(rows, "group")
        ],
        "complete": complete,
    }


async def _inventory(conn, key: str, read, *, refresh: bool) -> dict:
    """The cached listing. An incomplete one is returned but never stored."""

    def load():
        result = read(conn)
        if not result["complete"]:
            raise _Partial(result)
        return result

    try:
        return await cached_call(key, TTL_SECONDS, load, refresh=refresh)
    except _Partial as partial:
        return partial.value


async def _directory(conn, key: str, read, *, refresh: bool, keep=None) -> dict:
    try:
        listing, domains = await asyncio.gather(
            _inventory(conn, key, read, refresh=refresh), asyncio.to_thread(read_domains, conn)
        )
        items = [item for item in listing["items"] if keep is None or keep(item)]
    except Exception as exc:
        _logger.warning("Identity directory %s is unavailable (%s)", key, type(exc).__name__)
        raise public_service_error(503, "identity_unavailable") from exc
    return {
        "items": items,
        "total": len(items),
        "complete": listing["complete"],
        "domains": domains["items"],
        "domains_complete": domains["complete"],
    }


async def project_directory(conn, *, refresh: bool = False) -> dict:
    return await _directory(conn, PROJECTS_KEY, _read_projects, refresh=refresh)


async def group_directory(conn, *, refresh: bool = False) -> dict:
    """Every group of every domain except the internal manager projections."""
    from app.services import domain_projects

    # Filtered after the cache as well: the marker decides, not the age of the snapshot.
    return await _directory(
        conn,
        GROUPS_KEY,
        _read_groups,
        refresh=refresh,
        keep=lambda group: not domain_projects._is_projection_group(group),
    )
