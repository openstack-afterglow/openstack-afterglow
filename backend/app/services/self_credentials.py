"""API credentials that people issue for themselves, in the project they are signed in to.

Everything runs with the person's own token. The owner and the project come from that
token, never from the request, and no administrator identity steps in when Keystone
refuses. A row of another user, another project or an internal type is "not found".

Secrets exist only in the one answer to a creation: calls that carry them are kept out
of the HTTP debug log, and no list, record, cache or error contains them.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import secrets
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit

from fastapi import HTTPException
from openstack import exceptions as sdk_exc

from app.config import get_settings
from app.database import get_session_factory, is_db_available
from app.models.db import RuntimeSetting
from app.models.self_credentials import WEB_ACCESS_KEY_PREFIX, OwnApplicationCreate
from app.services import admin_credentials as svc
from app.services import domain_auth

_logger = logging.getLogger(__name__)

SWITCH_KEY = "identity.self_service_credentials"
MAX_APPLICATIONS = 20
MAX_ACCESS_KEYS = 10
# Attempts to create, per person: passwords can be guessed through the confirmation too.
ATTEMPT_LIMIT, ATTEMPT_WINDOW_SECONDS = 10, 3600
LOCK_SECONDS = 60
_REDIS_PREFIX = "afterglow:self_credentials"
_DELEGATED_METHODS = {"application_credential", "trust", "oauth1"}
_LOCAL_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".svc", ".home.arpa")

NOT_FOUND = "credential_not_found"


# ── administrator switch ────────────────────────────────────────────────────


def _choice(stored: dict) -> dict:
    return {kind: stored.get(kind, True) is True for kind in ("applications", "access_keys")}


async def read_switch() -> dict:
    """Both kinds are on until an administrator turns them off; an unreadable choice is an error."""
    if not is_db_available():
        raise HTTPException(503, "credential_switch_unavailable")
    try:
        async with get_session_factory()() as session:
            row = await session.get(RuntimeSetting, SWITCH_KEY)
            stored = row.value_json if row is not None else {}
    except Exception:
        raise HTTPException(503, "credential_switch_unavailable") from None
    if not isinstance(stored, dict):
        raise HTTPException(503, "credential_switch_unavailable")
    return _choice(stored)


async def write_switch(changes: dict, *, user_id: str) -> dict:
    """Store the named kinds and return the whole choice as it is now."""
    if not is_db_available():
        raise HTTPException(503, "credential_switch_unavailable")
    try:
        async with get_session_factory()() as session, session.begin():
            row = await session.get(RuntimeSetting, SWITCH_KEY, with_for_update=True)
            if row is None:
                value = _choice(changes)
                session.add(RuntimeSetting(setting_key=SWITCH_KEY, value_json=value, updated_by_user_id=user_id))
            else:
                stored = row.value_json if isinstance(row.value_json, dict) else {}
                value = _choice({**stored, **changes})
                row.value_json, row.updated_by_user_id = value, user_id
    except Exception:
        raise HTTPException(503, "credential_switch_unavailable") from None
    return value


async def require_enabled(kind: str) -> None:
    if not (await read_switch())[kind]:
        raise HTTPException(403, "credential_issuing_disabled")


# ── limits ──────────────────────────────────────────────────────────────────


async def spend_attempt(user_id: str) -> None:
    """Count one attempt before anything is checked. Without Redis nothing is issued."""
    key = f"{_REDIS_PREFIX}:attempts:{domain_auth._digest(user_id)}"
    try:
        redis = await domain_auth._redis()
        async with redis.pipeline(transaction=True) as pipe:
            pipe.set(key, 0, ex=ATTEMPT_WINDOW_SECONDS, nx=True)
            pipe.incr(key)
            used = int((await pipe.execute())[1])
    except Exception:
        raise HTTPException(503, "credential_limit_unavailable") from None
    if used > ATTEMPT_LIMIT:
        raise HTTPException(429, "credential_too_many_attempts")


class issuing:
    """One creation at a time per person, so parallel requests cannot pass the count limit."""

    def __init__(self, user_id: str):
        self.key = f"{_REDIS_PREFIX}:issuing:{domain_auth._digest(user_id)}"
        self.owner = secrets.token_hex(16)

    async def __aenter__(self):
        try:
            self.redis = await domain_auth._redis()
            taken = await self.redis.set(self.key, self.owner, nx=True, ex=LOCK_SECONDS)
        except Exception:
            raise HTTPException(503, "credential_limit_unavailable") from None
        if not taken:
            raise HTTPException(409, "credential_issuing_busy")
        return self

    async def __aexit__(self, *_exc):
        try:
            held = await self.redis.get(self.key)
            if held in (self.owner, self.owner.encode()):
                await self.redis.delete(self.key)
        except Exception:
            _logger.warning("Issuing lock was not released; it ends by itself")


# ── the caller ──────────────────────────────────────────────────────────────


def _access(conn):
    return conn.session.auth.get_access(conn.session)


def _delegated(access) -> bool:
    token = (getattr(access, "_data", None) or {}).get("token") or {}
    return bool(
        _DELEGATED_METHODS & set(token.get("methods") or [])
        or token.get("application_credential")
        or token.get("OS-TRUST:trust")
        or token.get("OS-OAUTH1")
    )


def caller(conn, token_info) -> dict:
    """User, project and roles, proven by the token that will be used."""
    try:
        return svc.creation_context(conn, token_info)
    except svc.ScopeDenied:
        raise HTTPException(409, "credential_project_required") from None


def options(conn, token_info) -> dict:
    """What this sign-in can issue, and why not when it cannot."""
    try:
        context, blocked = caller(conn, token_info), None
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        context, blocked = None, exc.detail
    access = _access(conn)
    if blocked is None and _delegated(access):
        blocked = "credential_delegated_sign_in"
    catalog = getattr(access.service_catalog, "catalog", None) or []
    return {
        "blocked": blocked,
        "context": context,
        "services": sorted({str(row.get("type")) for row in catalog if row.get("type")}),
        "endpoints": public_endpoints(catalog),
    }


def _require_direct(conn) -> None:
    if _delegated(_access(conn)):
        raise HTTPException(403, "credential_delegated_sign_in")


# ── endpoints people can reach ──────────────────────────────────────────────


def _web_url(url) -> str | None:
    """An absolute URL without user information, query or fragment."""
    try:
        parts = urlsplit(url if isinstance(url, str) else "")
        parts.port  # noqa: B018 - raises for an invalid port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        return None
    if parts.query or parts.fragment:
        return None
    return url.rstrip("/")


def looks_public(url) -> bool:
    """Whether the host can exist outside the installation. It cannot prove that it answers."""
    if _web_url(url) is None:
        return False
    host = urlsplit(url).hostname.casefold().rstrip(".")
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith(_LOCAL_SUFFIXES)


def public_endpoints(catalog) -> dict:
    """Addresses for downloaded files. Null means that no usable public address is known.

    A configured public address is trusted. Otherwise only the ``public`` catalogue entry
    counts, and only if its host is not an internal one; ``auth_url`` of the server itself
    is an internal address and is never handed out.
    """
    settings = get_settings()
    region = settings.os_region_name
    auth_url = _web_url(settings.os_public_auth_url)
    if auth_url is None:
        for service in catalog:
            if service.get("type") != "identity":
                continue
            for row in service.get("endpoints") or []:
                if row.get("interface") == "public" and (row.get("region_id") or row.get("region")) in (region, None):
                    auth_url = _web_url(row.get("url")) if looks_public(row.get("url")) else None
                    break
    if auth_url is not None and not auth_url.endswith("/v3"):
        auth_url = auth_url.removesuffix("/v2.0") + "/v3"
    s3_url = _web_url(settings.os_public_s3_endpoint)
    if s3_url is None and looks_public(settings.os_s3_endpoint):
        s3_url = _web_url(settings.os_s3_endpoint)
    return {"auth_url": auth_url, "region": region, "s3_url": s3_url}


# ── application kind ────────────────────────────────────────────────────────


def _application(resource, context) -> dict:
    row = svc.application_metadata(resource, context["user_id"], context["domain_id"])
    row.pop("user_id"), row.pop("domain_id")
    row["access_rules"] = [
        {key: rule.get(key, "") for key in ("service", "method", "path")}
        for rule in svc.value(resource, "access_rules") or []
    ]
    return row


def list_applications(conn, token_info) -> list[dict]:
    context = caller(conn, token_info)
    rows = conn.identity.application_credentials(context["user_id"])
    return [_application(row, context) for row in rows if svc.value(row, "project_id") == context["project_id"]]


def _own_application(conn, context, item_id):
    try:
        resource = conn.identity.get_application_credential(context["user_id"], item_id)
    except (sdk_exc.ResourceNotFound, sdk_exc.ForbiddenException):
        raise HTTPException(404, NOT_FOUND) from None
    if svc.value(resource, "id") != item_id or svc.value(resource, "project_id") != context["project_id"]:
        raise HTTPException(404, NOT_FOUND)
    return resource


def get_application(conn, token_info, item_id) -> dict:
    context = caller(conn, token_info)
    return _application(_own_application(conn, context, item_id), context)


def delete_application(conn, token_info, item_id) -> dict:
    context = caller(conn, token_info)
    row = _application(_own_application(conn, context, item_id), context)
    conn.identity.delete_application_credential(context["user_id"], item_id, ignore_missing=False)
    return row


def _refused(exc: sdk_exc.HttpException, kind: str) -> HTTPException:
    """Keystone's refusal of a creation as a reason that the page explains."""
    status, text = exc.status_code, str(getattr(exc, "details", "") or exc).casefold()
    if status == 403 and ("exceeded" in text or "maximum" in text):
        return HTTPException(409, "credential_provider_limit")
    if status == 403:
        return HTTPException(403, "credential_sign_in_refused")
    if status == 409:
        return HTTPException(409, "credential_conflict")
    if kind == "application" and (status == 404 or (status == 400 and "role" in text)):
        # Keystone re-reads the assignments: roles that exist only in this sign-in do not count.
        return HTTPException(409, "credential_roles_not_assigned")
    if status in (400, 404):
        return HTTPException(400, "credential_native_invalid")
    if status == 401:
        return HTTPException(401, "credential_sign_in_expired")
    return HTTPException(503, "credential_unavailable")


def _post_secret(conn, path, body, kind):
    """A creation whose answer carries a secret: never logged, never sent twice."""
    try:
        response = conn.identity.post(path, json=body, log=False, connect_retries=0, status_code_retries=0)
        sdk_exc.raise_from_response(response)
    except sdk_exc.HttpException as exc:
        raise _refused(exc, kind) from None
    except Exception:
        # The request may have been committed before the answer was lost.
        raise HTTPException(502, "credential_outcome_unknown") from None
    return response.json()


def create_application(conn, token_info, body: OwnApplicationCreate) -> dict:
    context = caller(conn, token_info)
    _require_direct(conn)
    held = {role["id"] for role in context["roles"]}
    chosen = list(dict.fromkeys(body.role_ids))
    if not set(chosen) <= held:
        raise HTTPException(403, "credential_scope_denied")
    if len(list(conn.identity.application_credentials(context["user_id"]))) >= MAX_APPLICATIONS:
        raise HTTPException(409, "credential_limit_reached")
    rules = [rule.model_dump() for rule in body.access_rules]
    values = {
        "name": body.name,
        "description": body.description,
        "roles": [{"id": role_id} for role_id in chosen],
        "unrestricted": body.unrestricted,
    }
    if body.expires_at is not None:
        values["expires_at"] = body.expires_at.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    if rules:
        values["access_rules"] = rules
    # The project is not sent: Keystone takes it from this token.
    base = f"/users/{quote(context['user_id'], safe='')}/application_credentials"
    created = _post_secret(conn, base, {"application_credential": values}, "application")
    resource = created.get("application_credential") if isinstance(created, dict) else None
    if not isinstance(resource, dict) or not resource.get("id"):
        raise HTTPException(502, "credential_outcome_unknown")
    row = _application(resource, context)
    roles = {role["id"] for role in row["roles"]}
    # Keystone adds the roles that a chosen role contains. They are shown in the result and
    # can only be roles this person holds; anything wider than asked for is taken back.
    if (
        row["project_id"] != context["project_id"]
        or not set(chosen) <= roles <= held
        or row["unrestricted"] is not body.unrestricted
        or bool(row["expires_at"]) != (body.expires_at is not None)
        or sorted(map(str, row["access_rules"])) != sorted(map(str, _rules_in_order(rules)))
        or not isinstance(resource.get("secret"), str)
        or not resource["secret"]
    ):
        svc.revoke_created(
            lambda: conn.identity.delete_application_credential(context["user_id"], row["id"], ignore_missing=False)
        )
        raise HTTPException(502, "credential_scope_denied")
    return {**row, "secret": resource["secret"]}


def _rules_in_order(rules):
    return [{key: rule[key] for key in ("service", "method", "path")} for rule in rules]


# ── S3 / EC2 access keys ────────────────────────────────────────────────────


def _blob(resource) -> dict:
    try:
        blob = json.loads(resource.get("blob") or "")
    except (TypeError, ValueError, RecursionError):
        return {}
    return blob if isinstance(blob, dict) else {}


def _access_key(resource) -> dict:
    """The public half only. A key that was not issued here is shown but cannot be deleted."""
    blob = _blob(resource)
    access = blob.get("access") if isinstance(blob.get("access"), str) else ""
    web = access.startswith(WEB_ACCESS_KEY_PREFIX)
    return {
        "id": resource["id"],
        "project_id": resource.get("project_id"),
        "access": access,
        "name": str(blob.get("name") or "")[:100] if web else "",
        "created_at": str(blob.get("created_at") or "")[:40] if web else None,
        "deletable": web,
    }


def _own_keys(conn, context) -> list[dict]:
    query = {"user_id": context["user_id"], "type": "ec2"}
    response = conn.identity.get("/credentials", params=query, log=False)
    sdk_exc.raise_from_response(response)
    rows = response.json().get("credentials")
    if not isinstance(rows, list):
        raise ValueError("Native list is malformed")
    # The filters are repeated here: a server that ignores them must not widen the list.
    return [row for row in rows if row.get("id") and _is_own_key(row, context)]


def _is_own_key(row, context) -> bool:
    return row.get("user_id") == context["user_id"] and row.get("type") == "ec2"


def list_access_keys(conn, token_info) -> list[dict]:
    context = caller(conn, token_info)
    return [_access_key(row) for row in _own_keys(conn, context) if row.get("project_id") == context["project_id"]]


def delete_access_key(conn, token_info, item_id) -> dict:
    context = caller(conn, token_info)
    path = f"/credentials/{quote(item_id, safe='')}"
    response = conn.identity.get(path, log=False)
    if response.status_code in (403, 404):
        raise HTTPException(404, NOT_FOUND)
    sdk_exc.raise_from_response(response)
    row = response.json().get("credential") or {}
    if row.get("id") != item_id or not _is_own_key(row, context) or row.get("project_id") != context["project_id"]:
        raise HTTPException(404, NOT_FOUND)
    key = _access_key(row)
    if not key["deletable"]:
        raise HTTPException(409, "credential_key_in_use")
    sdk_exc.raise_from_response(conn.identity.delete(path, log=False))
    return key


def create_access_key(conn, token_info, name: str) -> dict:
    context = caller(conn, token_info)
    _require_direct(conn)
    if sum(_access_key(row)["deletable"] for row in _own_keys(conn, context)) >= MAX_ACCESS_KEYS:
        raise HTTPException(409, "credential_limit_reached")
    access = WEB_ACCESS_KEY_PREFIX + secrets.token_hex(16)[: 32 - len(WEB_ACCESS_KEY_PREFIX)]
    secret = secrets.token_hex(20)
    created_at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    values = {
        "type": "ec2",
        "user_id": context["user_id"],
        "project_id": context["project_id"],
        "blob": json.dumps({"access": access, "secret": secret, "name": name, "created_at": created_at}),
    }
    created = _post_secret(conn, "/credentials", {"credential": values}, "access_key")
    row = created.get("credential") if isinstance(created, dict) else None
    if not isinstance(row, dict) or not row.get("id"):
        raise HTTPException(502, "credential_outcome_unknown")
    blob = _blob(row)
    if (
        not _is_own_key(row, context)
        or row.get("project_id") != context["project_id"]
        or (blob.get("access"), blob.get("secret")) != (access, secret)
    ):
        path = f"/credentials/{quote(row['id'], safe='')}"
        svc.revoke_created(lambda: sdk_exc.raise_from_response(conn.identity.delete(path, log=False)))
        raise HTTPException(502, "credential_scope_denied")
    return {**_access_key(row), "secret": secret}
