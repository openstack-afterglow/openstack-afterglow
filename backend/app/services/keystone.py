from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import threading
import time
from concurrent.futures import Future
from typing import TYPE_CHECKING

from drover_sdk.proxy import Proxy as DroverProxy
from fastapi import HTTPException
from keystoneauth1.exceptions.http import NotFound, Unauthorized
from keystoneauth1.identity import v3
from keystoneauth1.identity.base import BaseIdentityPlugin
from keystoneclient.exceptions import NotFound as KeystoneNotFound
from waygate_sdk.proxy import Proxy as WaygateProxy

from app.config import get_settings
from app.services import native_transport
from app.services.retired_project_roles import current_names
from app.utils.auth_diagnostics import authentication_step

if TYPE_CHECKING:
    import openstack

_logger = logging.getLogger(__name__)
_NATIVE_INVALID_TOKEN_MESSAGES = frozenset({"Failed to validate token", "Could not recognize Fernet token"})


def list_all_project_ids() -> set[str]:
    """admin 자격으로 전체 프로젝트 ID 셋 반환. 캐싱 없음 — orphan 스캔처럼 호출 빈도 낮은 경로용."""
    ks = _get_admin_ks_client()
    return {p.id for p in ks.projects.list()}


class _ServiceTokenCache:
    """Process-shared service-account token (never caller authority).

    Password authentication costs hundreds of milliseconds at Keystone. Callers
    still get independent Sessions/Clients; only this service AccessInfo is
    shared. Renewal is single-flight: concurrent callers wait for the one login
    in flight and share its result or its failure (no serial per-waiter retries).
    Renewal starts well before the keystoneauth stale window.
    """

    RENEW_BEFORE_SECONDS = 300

    def __init__(self, identity: tuple):
        self.identity = identity
        self._lock = threading.Lock()
        self._access = None
        self._pending: Future | None = None

    def _login(self):
        auth_url, username, password, project_name, user_domain, project_domain, verify = self.identity
        plugin = v3.Password(
            auth_url=auth_url,
            username=username,
            password=password,
            project_name=project_name,
            user_domain_name=user_domain,
            project_domain_name=project_domain,
        )
        session = native_transport.create_session(auth=plugin, timeout=15, verify=verify)
        try:
            return plugin.get_access(session)
        finally:
            session.session.close()

    def access(self):
        with self._lock:
            access = self._access
            if access is not None and not access.will_expire_soon(self.RENEW_BEFORE_SECONDS):
                return access
            pending = self._pending
            leader = pending is None
            if leader:
                pending = self._pending = Future()
        if not leader:
            return pending.result()
        try:
            access = self._login()
        except BaseException as exc:
            with self._lock:
                self._pending = None
            pending.set_exception(exc)
            raise
        with self._lock:
            self._access = access
            self._pending = None
        pending.set_result(access)
        return access

    def invalidate(self, access) -> None:
        """Drop only the token a caller saw rejected; a newer one stays shared."""
        with self._lock:
            if self._access is access:
                self._access = None


class _SharedServiceAuth(BaseIdentityPlugin):
    """Per-caller plugin whose service AccessInfo comes from the shared cache."""

    def __init__(self, cache: _ServiceTokenCache):
        super().__init__(auth_url=cache.identity[0], reauthenticate=True)
        self._cache = cache

    def get_auth_ref(self, session, **kwargs):
        return self._cache.access()

    def invalidate(self):
        if self.auth_ref is not None:
            self._cache.invalidate(self.auth_ref)
        return super().invalidate()


_service_cache_lock = threading.Lock()
_service_cache: _ServiceTokenCache | None = None


def _service_token_cache(settings) -> _ServiceTokenCache:
    global _service_cache
    identity = (
        settings.os_auth_url,
        settings.os_username,
        settings.os_password,
        settings.os_project_name,
        settings.os_user_domain_name,
        settings.os_project_domain_name,
        settings.ssl_verify,
    )
    with _service_cache_lock:
        if _service_cache is None or _service_cache.identity != identity:
            _service_cache = _ServiceTokenCache(identity)
        return _service_cache


def _get_admin_ks_client():
    """서비스 admin 크리덴셜로 Keystone v3 Client 생성.

    사용자 세션은 OpenStack policy 때문에 role_assignments 조회가 제한될 수 있으므로,
    시스템 admin 판별은 서비스 크리덴셜로 수행한다. Client/Session은 호출자 소유이고
    서비스 토큰만 프로세스 안에서 재사용한다. 사용자 권한 관측은 매번 live로 읽는다.
    """
    from keystoneclient.v3 import client as ks_client

    settings = get_settings()
    admin_auth = _SharedServiceAuth(_service_token_cache(settings))
    admin_sess = native_transport.create_session(auth=admin_auth, timeout=15, verify=settings.ssl_verify)
    return ks_client.Client(session=admin_sess, interface=settings.os_interface, region_name=settings.os_region_name)


def _resolve_admin_role_id() -> str:
    """Resolve the unique canonical global admin role, independent of any project."""
    from fastapi import HTTPException

    from app.services.identity_roles import _field

    roles = list(_get_admin_ks_client().roles.list(name="admin"))
    roles = [r for r in roles if _field(r, "domain_id") is None and _field(r, "name", "").casefold() == "admin"]
    if len(roles) != 1 or _field(roles[0], "name") != "admin" or not _field(roles[0], "id"):
        raise HTTPException(status_code=503, detail="Canonical system admin role is unavailable")
    return _field(roles[0], "id")


def validate_system_principal_id(subject: str) -> str:
    """Accept an opaque native ID, never a URL path, query or encoded alias."""
    if not isinstance(subject, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", subject) is None:
        raise ValueError("System grant principal is invalid")
    return subject


def direct_system_assignments(ks, *, user=None, group=None) -> list[dict]:
    """Read exact native system grants, bypassing computed-assignment caching.

    Keystoneclient maps this to /system/{users,groups}/{id}/roles, not
    /role_assignments. Normalize only the scope and principal proven by that
    endpoint so existing role-ID graph checks retain their validation.
    """
    from app.services.identity_roles import _field

    if (user is None) == (group is None):
        raise ValueError("Exactly one system grant principal is required")
    principal, subject = ("user", user) if user is not None else ("group", group)
    validate_system_principal_id(subject)
    rows = []
    for role in ks.roles.list(system="all", **{principal: subject}):
        role_id = _field(role, "id")
        if not isinstance(role_id, str) or not role_id or role_id != role_id.strip():
            raise ValueError("System grant role is invalid")
        rows.append({principal: {"id": subject}, "role": {"id": role_id}, "scope": {"system": {"all": True}}})
    return rows


_RECENT_SYSTEM_ADMIN_TTL = 660


def _recent_system_admin_key() -> str:
    settings = get_settings()
    provider = json.dumps([settings.os_auth_url.rstrip("/"), settings.os_region_name, settings.os_interface])
    return "afterglow:identity:recent-system-admins:" + hashlib.sha256(provider.encode()).hexdigest()


async def recent_system_admin_ids() -> set[str]:
    """Shared discovery hints only; every candidate still needs a native read."""
    from app.api.common.errors import public_service_error
    from app.services import session_store

    try:
        redis = await session_store._get_redis()
        key = _recent_system_admin_key()
        seconds, microseconds = await redis.time()
        now = seconds + microseconds / 1_000_000
        async with redis.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(key, "-inf", now)
            pipe.zrangebyscore(key, f"({now}", "+inf")
            _, values = await pipe.execute()
        ids = {value.decode() if isinstance(value, bytes) else value for value in values}
        for uid in ids:
            validate_system_principal_id(uid)
        return ids
    except Exception as exc:
        raise public_service_error(503, "system_admin_authority_unavailable") from exc


async def remember_system_admin(user_id: str, *, remove=False) -> None:
    """Atomically retain each grant for longer than Keystone's computed TTL.

    A pre-write hint also covers a committed grant whose reply is lost. It
    never conveys authority, and successful grants refresh their own expiry.
    """
    from app.api.common.errors import public_service_error
    from app.services import session_store

    validate_system_principal_id(user_id)

    try:
        redis = await session_store._get_redis()
        key = _recent_system_admin_key()
        if remove:
            await redis.zrem(key, user_id)
            return
        seconds, microseconds = await redis.time()
        expires = seconds + microseconds / 1_000_000 + _RECENT_SYSTEM_ADMIN_TTL
        async with redis.pipeline(transaction=True) as pipe:
            pipe.zadd(key, {user_id: expires})
            pipe.expire(key, _RECENT_SYSTEM_ADMIN_TTL)
            await pipe.execute()
    except Exception as exc:
        raise public_service_error(503, "system_admin_authority_unavailable") from exc


async def system_admin_user_ids(ks, admin_role_id: str, recent_user_ids, *, effective=False) -> set[str]:
    """Verify discovery off-loop and retire only missing hint-only candidates."""
    result, missing = await asyncio.to_thread(
        _system_admin_user_ids, ks, admin_role_id, recent_user_ids, effective=effective
    )
    for uid in missing:
        await remember_system_admin(uid, remove=True)
    return result


def _system_admin_user_ids(ks, admin_role_id: str, recent_user_ids, *, effective=False) -> tuple[set[str], set[str]]:
    """Use computed assignments for discovery, never for current authority."""
    from collections.abc import Mapping

    from app.services import identity_roles

    field = identity_roles._field
    users, groups = set(recent_user_ids), set()
    computed_users = set()
    for row in ks.role_assignments.list(system="all"):
        user, group = field(row, "user"), field(row, "group")
        scope, role = field(row, "scope"), field(row, "role")
        system = field(scope, "system")
        if (
            (user is None) == (group is None)
            or not isinstance(scope, Mapping)
            or set(scope) != {"system"}
            or not isinstance(system, Mapping)
            or set(system) != {"all"}
            or system["all"] is not True
            or not isinstance(role, Mapping)
            or not isinstance(role.get("id"), str)
            or not role["id"]
        ):
            raise ValueError("System assignment discovery metadata is invalid")
        subject = user if user is not None else group
        uid = field(subject, "id")
        validate_system_principal_id(uid)
        (users if user is not None else groups).add(uid)
        if user is not None:
            computed_users.add(uid)

    catalog = None

    def grants_admin(rows):
        nonlocal catalog
        for row in rows:
            rid = row["role"]["id"]
            if rid == admin_role_id:
                return True
            if effective:
                if catalog is None:
                    catalog = {item["id"]: item for item in identity_roles._trusted_catalog()}
                if rid not in catalog:
                    raise ValueError("System assignment role is unresolved")
                expanded = {rid, *catalog[rid]["inherited_role_ids"]}
                if any(catalog[item]["domain_id"] is not None for item in expanded):
                    raise ValueError("System assignment role graph crosses its authority domain")
                if admin_role_id in expanded:
                    return True
        return False

    result, missing = set(), set()
    for uid in users:
        try:
            rows = direct_system_assignments(ks, user=uid)
        except (NotFound, KeystoneNotFound):
            if uid in computed_users:
                raise
            # A hint can outlive its native account. It cannot assert authority
            # or turn a deleted, hint-only user into a directory-wide outage.
            missing.add(uid)
            continue
        if grants_admin(rows):
            result.add(uid)
    if effective:
        for gid in groups:
            if grants_admin(direct_system_assignments(ks, group=gid)):
                for member in ks.users.list(group=gid):
                    uid = field(member, "id")
                    if not isinstance(uid, str) or not uid:
                        raise ValueError("System assignment group membership is unresolved")
                    result.add(uid)
    return result, missing


def _has_system_admin_role(user_id: str, *, operation=None) -> bool:
    """Only a live exact system:all effective canonical admin grant authorizes."""
    from app.services.domain_scope import has_scope_authority

    return has_scope_authority(user_id, operation=operation) if operation is not None else has_scope_authority(user_id)


def _is_system_admin(user_id: str, *, operation=None) -> bool:
    return (
        _has_system_admin_role(user_id, operation=operation)
        if operation is not None
        else _has_system_admin_role(user_id)
    )


def get_identity_user(user_id: str, *, operation=None) -> dict:
    """Read the real identity domain/email, not a username-shaped email guess."""
    from app.services.identity_roles import _field
    from app.services.native_operation import NativeOperation

    if operation is None:
        with NativeOperation() as operation:
            return get_identity_user(user_id, operation=operation)
    user = operation.get("users", user_id)
    if _field(user, "id") != user_id or _field(user, "enabled") is not True:
        raise Unauthorized(message="User is disabled or unavailable")
    domain_id = _field(user, "domain_id")
    if not isinstance(domain_id, str) or not domain_id:
        raise Unauthorized(message="User domain is unavailable")
    email = _field(user, "email") or ""
    return {
        "id": user_id,
        "domain_id": domain_id,
        "email": email if isinstance(email, str) else "",
        "default_project_id": _field(user, "default_project_id") or "",
    }


def _access_info(access, *, operation=None, prove_manager: bool = True) -> dict:
    from app.services.domain_scope import assert_domain_resource, domain_context, resolve_domain

    with authentication_step("native_identity_subject"):
        user = get_identity_user(access.user_id, operation=operation)
        assert_domain_resource(user["domain_id"], access.user_domain_id)
    project_id = access.project_id or ""
    working_domain = access.project_domain_id if project_id else user["domain_id"]
    with authentication_step("native_domain_authority"):
        home = resolve_domain(user["domain_id"], operation=operation)
        if not project_id and home.get("kind") == "account":
            # An unscoped identity proof may originate in account; it is never a workspace grant.
            context = {
                "identity_domain_id": home["id"],
                "identity_domain_name": home["name"],
                "domain_id": home["id"],
                "domain_name": home["name"],
                "domain_kind": "account",
            }
            if prove_manager:
                context["is_domain_manager"] = False
        else:
            context = domain_context(access.user_id, working_domain, operation=operation, prove_manager=prove_manager)
    if project_id:
        from app.services.domain_projects import assert_project_membership

        with authentication_step("native_project_authority"):
            assert_project_membership(access.user_id, project_id, operation=operation)
        from app.services.identity_roles import _field
        from app.services.project_display import display_name

        if operation is None:
            from app.services.native_operation import NativeOperation

            with NativeOperation() as directory:
                project = directory.get("projects", project_id)
        else:
            project = operation.get("projects", project_id)
        assert_domain_resource(access.project_domain_id, _field(project, "domain_id"))
        project_label = display_name(project, operation=operation)
    with authentication_step("native_system_authority"):
        is_system_admin = _is_system_admin(access.user_id, operation=operation)
    return {
        "token": access.auth_token,
        "project_id": project_id,
        "project_name": project_label if project_id else "",
        "user_id": access.user_id,
        "username": access.username or "",
        "expires_at": access.expires.isoformat() if access.expires else "",
        # An unscoped subject must never inherit domain roles as project roles.
        "roles": current_names(access.role_names or []) if project_id else [],
        "is_system_admin": is_system_admin,
        "email": user["email"],
        "default_project_id": user["default_project_id"],
        "project_domain_id": access.project_domain_id if project_id else "",
        **context,
    }


class PasswordRejected(Unauthorized):
    """Only the password authentication stage rejected the supplied credential."""


def authenticate(
    username: str,
    password: str,
    project_name: str,
    domain_name: str,
    *,
    operation=None,
    unscoped_only: bool = False,
    passcode: str | None = None,
) -> dict:
    """Verify a password; login may defer scope selection until Default is ready.

    Other callers retain the historical initial-project selection contract.
    ``passcode`` adds the ``totp`` method, so Keystone itself checks both factors.
    """
    from app.services.domain_scope import assert_domain_resource, assert_token_context, resolve_domain
    from app.services.native_operation import NativeOperation

    if operation is None:
        with NativeOperation() as operation:
            return authenticate(
                username,
                password,
                project_name,
                domain_name,
                operation=operation,
                unscoped_only=unscoped_only,
                passcode=passcode,
            )
    with authentication_step("native_domain_resolution"):
        domain = resolve_domain(domain_name, operation=operation)
    settings = get_settings()
    identity = {"username": username, "password": password, "user_domain_id": domain["id"]}
    if passcode is None:
        auth = v3.Password(auth_url=settings.os_auth_url, unscoped=True, **identity)
    else:
        auth = v3.MultiFactor(
            auth_url=settings.os_auth_url,
            auth_methods=["v3password", "v3totp"],
            passcode=passcode,
            unscoped=True,
            **identity,
        )
    sess = operation.own_session(native_transport.create_session(auth=auth, timeout=30, verify=settings.ssl_verify))
    try:
        with authentication_step("native_password_exchange"):
            access = auth.get_access(sess)
    except Unauthorized as exc:
        raise PasswordRejected(message="Password authentication failed") from exc
    with authentication_step("native_password_subject"):
        user = get_identity_user(access.user_id, operation=operation)
        assert_domain_resource(domain["id"], user["domain_id"])
        assert_domain_resource(domain["id"], access.user_domain_id)
        if access.project_id:
            raise Unauthorized(message="Password authentication did not return an unscoped subject")
    operation.subjects[access.auth_token] = (access, sess)
    if unscoped_only:
        return _access_info(access, operation=operation)
    projects = list_projects(access.auth_token, domain["id"], operation=operation)
    if project_name:
        # Labels are deliberately nonunique and never native scope selectors.
        from app.services.identity_roles import _field

        matches = [p for p in projects if _field(operation.get("projects", p["id"]), "name") == project_name]
        if len(matches) != 1:
            raise Unauthorized(message="Project is not accessible in the chosen domain")
        target = matches[0]
    else:
        target = next((p for p in projects if p["id"] == user["default_project_id"]), projects[0] if projects else None)
    if target:
        data = validate_token(access.auth_token, target["id"], operation=operation)
    else:
        data = _access_info(access, operation=operation)
    assert_token_context(
        data,
        user_id=access.user_id,
        domain_id=domain["id"],
        identity_domain_id=user["domain_id"],
        project_id=target["id"] if target else "",
        operation=operation,
    )
    if data["default_project_id"] not in {p["id"] for p in projects}:
        data["default_project_id"] = ""
    return data


def validate_token(token: str, project_id: str = "", *, operation=None, prove_manager: bool = True) -> dict:
    """
    토큰 유효성 검증. 유효하면 토큰 정보 반환, 아니면 예외 발생.

    ``prove_manager=False`` leaves ``is_domain_manager`` out of the result (see ``domain_scope.domain_context``).
    """
    from app.services.native_operation import NativeOperation

    if operation is None:
        with NativeOperation() as operation:
            return validate_token(token, project_id, operation=operation, prove_manager=prove_manager)
    settings = get_settings()

    kwargs = {"auth_url": settings.os_auth_url, "token": token}
    if project_id:
        kwargs["project_id"] = project_id
    else:
        kwargs["unscoped"] = True

    auth_plugin = v3.Token(**kwargs)
    sess = operation.own_session(
        native_transport.create_session(auth=auth_plugin, timeout=30, verify=settings.ssl_verify)
    )
    try:
        with authentication_step("native_session_exchange"):
            access = auth_plugin.get_access(sess)
    except NotFound as exc:
        # TokenNotFound also covers unreadable/expired Fernet tokens. Do not
        # mistake an arbitrary endpoint/proxy 404 for invalid credentials.
        if exc.message.partition(" (HTTP ")[0] in _NATIVE_INVALID_TOKEN_MESSAGES:
            raise Unauthorized(message="Invalid Keystone token", request_id=exc.request_id) from exc
        raise

    operation.subjects[access.auth_token] = (access, sess)
    return _access_info(access, operation=operation, prove_manager=prove_manager)


class ProjectAccessDenied(HTTPException):
    """The login remains valid but the requested project's authority is gone."""

    def __init__(self):
        super().__init__(403, "Native project access was rejected")


def validate_session(token: str, project_id: str = "", *, operation=None, prove_manager: bool = True) -> dict:
    """Verify/renew caller-owned login proof before deriving any project token.

    A scoped legacy credential is converted before its project authority can be
    changed. Only a rejected login proof is Unauthorized; a rejected project is
    an authorization failure and must not destroy the browser login.
    """
    from app.services.native_operation import NativeOperation

    if operation is None:
        with NativeOperation() as operation:
            return validate_session(token, project_id, operation=operation, prove_manager=prove_manager)
    subject = operation.subjects.get(token)
    root = (
        _access_info(subject[0], operation=operation, prove_manager=prove_manager)
        if subject is not None and not subject[0].project_id and not getattr(subject[0], "scoped", False)
        else validate_token(token, operation=operation, prove_manager=prove_manager)
    )
    root_subject = operation.subjects.get(root.get("token"))
    if root_subject is not None and getattr(root_subject[0], "scoped", False):
        raise Unauthorized(message="Native login proof is not unscoped")
    if root.get("project_id") or not root.get("token") or not root.get("user_id"):
        raise Unauthorized(message="Native login proof is not unscoped")
    if not project_id:
        return {**root, "session_token": root["token"], "session_expires_at": root.get("expires_at", "")}
    from app.services.domain_projects import assert_project_membership

    try:
        assert_project_membership(root["user_id"], project_id, operation=operation)
    except HTTPException as exc:
        if exc.status_code == 403:
            raise ProjectAccessDenied() from exc
        raise
    try:
        scoped = validate_token(root["token"], project_id, operation=operation, prove_manager=prove_manager)
    except Unauthorized as exc:
        # A concurrent user/native-login revocation must not be downgraded to
        # project denial merely because it reached the scoped exchange first.
        operation.invalidate()
        fresh = validate_session(root["token"], operation=operation, prove_manager=prove_manager)
        if fresh["user_id"] != root["user_id"] or fresh["identity_domain_id"] != root["identity_domain_id"]:
            raise HTTPException(403, "Native login identity changed") from exc
        raise ProjectAccessDenied() from exc
    if (
        scoped.get("user_id") != root["user_id"]
        or scoped.get("identity_domain_id") != root.get("identity_domain_id")
        or scoped.get("project_id") != project_id
    ):
        raise HTTPException(403, "Keystone token subject or project does not match")
    return {**scoped, "session_token": root["token"], "session_expires_at": root.get("expires_at", "")}


_OWN_SERVICE_ENDPOINT_FIELDS: dict[str, str] = {
    "waygate": "service_waygate_internal_url",
    "drover": "service_drover_internal_url",
    "lumen": "service_lumen_internal_url",
    "palimpsest": "service_palimpsest_internal_url",
}


class _OwnedWaygateProxy(WaygateProxy):
    def request(self, url, method, *args, **kwargs):
        endpoint = self.endpoint_override or self.get_endpoint()
        if endpoint and endpoint.rstrip("/").endswith("/v1") and url.startswith("/v1/"):
            url = url[3:]
        return super().request(url, method, *args, **kwargs)


def _owned_service_connection_options(settings) -> dict[str, str]:
    """Build OpenStack SDK options for trusted, configured sibling-service endpoints."""
    options: dict[str, str] = {}
    for service_type, field_name in _OWN_SERVICE_ENDPOINT_FIELDS.items():
        endpoint = getattr(settings, field_name, "")
        if not isinstance(endpoint, str) or not (endpoint := endpoint.strip()):
            continue
        options[f"{service_type}_endpoint_override"] = endpoint
    return options


def get_drover_proxy(conn: openstack.connection.Connection) -> DroverProxy:
    """Use the caller's authenticated session without probing version discovery."""
    return DroverProxy(
        session=conn.session,
        service_type="drover",
        interface=conn.config.get_interface("drover"),
        region_name=conn.config.get_region_name("drover"),
        endpoint_override=conn.config.get_endpoint("drover"),
    )


def get_waygate_proxy(conn: openstack.connection.Connection) -> WaygateProxy:
    """Use the same scoped session for root or versioned Waygate endpoints."""
    return _OwnedWaygateProxy(
        session=conn.session,
        service_type="waygate",
        interface=conn.config.get_interface("waygate"),
        region_name=conn.config.get_region_name("waygate"),
        endpoint_override=conn.config.get_endpoint("waygate"),
    )


def get_openstack_connection(
    token: str, project_id: str, *, system_scope: bool = False, native_access=None, api_timeout: float = 30
) -> openstack.connection.Connection:
    """
    검증된 토큰으로 openstacksdk Connection 객체 반환.
    load_envvars=False 로 OS_* 환경변수를 무시해 v3.Token에 불필요한 인자가
    전달되는 오류를 방지한다.
    """
    import openstack

    settings = get_settings()
    if system_scope and project_id:
        raise ValueError("System scope cannot be combined with a project")
    if native_access is not None:
        from keystoneauth1.identity.access import AccessInfoPlugin

        if (
            system_scope
            or not project_id
            or native_access.auth_token != token
            or native_access.project_id != project_id
            or native_access.project_scoped is not True
            or native_access.system_scoped is not False
        ):
            raise ValueError("Verified native access does not match the requested project token")
        # The caller supplies proof from this request's live validation only.
        # Own new auth/session state; only sockets are shared. Never reauthenticate
        # an already scoped token merely to recover its identical service catalog.
        session = native_transport.create_session(
            auth=AccessInfoPlugin(native_access, auth_url=settings.os_auth_url),
            timeout=api_timeout,
            verify=settings.ssl_verify,
        )
        try:
            return openstack.connection.Connection(
                session=session,
                region_name=settings.os_region_name,
                interface=settings.os_interface,
                api_timeout=api_timeout,
                verify=settings.ssl_verify,
                **_owned_service_connection_options(settings),
            )
        except BaseException:
            session.session.close()
            raise
    auth_scope = (
        {"system_scope": "all"}
        if system_scope
        else {"project_id": project_id or None, "unscoped": not bool(project_id)}
    )

    return native_transport.connect(
        load_envvars=False,
        load_yaml_config=False,
        auth_url=settings.os_auth_url,
        auth_type="token",
        token=token,
        **auth_scope,
        region_name=settings.os_region_name,
        interface=settings.os_interface,
        api_timeout=api_timeout,
        verify=settings.ssl_verify,
        **_owned_service_connection_options(settings),
    )


def get_admin_connection_for_project(project_id: str) -> openstack.connection.Connection:
    """관리자 크리덴셜로 특정 프로젝트에 스코프된 OpenStack 연결 반환.

    콜백 등 사용자 토큰이 없는 상황에서 프로젝트 리소스를 조작할 때 사용.
    """
    settings = get_settings()
    return native_transport.connect(
        load_envvars=False,
        load_yaml_config=False,
        auth_url=settings.os_auth_url,
        auth_type="password",
        username=settings.os_username,
        password=settings.os_password,
        project_id=project_id,
        user_domain_name=settings.os_user_domain_name,
        project_domain_name=settings.os_project_domain_name,
        region_name=settings.os_region_name,
        interface=settings.os_interface,
        api_timeout=30,
        verify=settings.ssl_verify,
        **_owned_service_connection_options(settings),
    )


def service_user_id() -> str:
    """Keystone user ID of the configured Afterglow service account (the trustee of delegated work)."""
    settings = get_settings()
    session = native_transport.create_session(
        auth=_SharedServiceAuth(_service_token_cache(settings)), timeout=15, verify=settings.ssl_verify
    )
    try:
        user_id = session.get_user_id()
    finally:
        session.session.close()
    if not isinstance(user_id, str) or not user_id:
        raise RuntimeError("service account user ID is unavailable")
    return user_id


def get_trust_connection(trust_id: str) -> openstack.connection.Connection:
    """Service-account connection scoped by a Keystone trust.

    The trust carries the trustor's project and the roles they delegated, so background work runs in a tenant
    project without the service account ever becoming a member of it.
    """
    settings = get_settings()
    return native_transport.connect(
        load_envvars=False,
        load_yaml_config=False,
        auth_url=settings.os_auth_url,
        auth_type="password",
        username=settings.os_username,
        password=settings.os_password,
        user_domain_name=settings.os_user_domain_name,
        trust_id=trust_id,
        region_name=settings.os_region_name,
        interface=settings.os_interface,
        api_timeout=30,
        verify=settings.ssl_verify,
        **_owned_service_connection_options(settings),
    )


def get_admin_project_connection(*, shared_token: bool = False) -> openstack.connection.Connection:
    """afterglow admin 크리덴셜로 admin 프로젝트에 스코프된 연결.

    Barbican project-quotas 등 admin 프로젝트 스코프가 필요한 cross-project 관리 API에 사용.
    사용자의 현재 프로젝트 선택과 무관하게 항상 admin 프로젝트로 스코프됨.

    ``shared_token`` reuses the process-wide service AccessInfo (the one ``_get_admin_ks_client``
    renews single-flight) instead of a new password login, which costs Keystone hundreds of
    milliseconds per call. It is the same service credential and scope, never a user's.
    """
    settings = get_settings()
    if shared_token:
        import openstack

        session = native_transport.create_session(
            auth=_SharedServiceAuth(_service_token_cache(settings)), timeout=30, verify=settings.ssl_verify
        )
        try:
            return openstack.connection.Connection(
                session=session,
                region_name=settings.os_region_name,
                interface=settings.os_interface,
                api_timeout=30,
                verify=settings.ssl_verify,
                **_owned_service_connection_options(settings),
            )
        except BaseException:
            session.session.close()
            raise
    return native_transport.connect(
        load_envvars=False,
        load_yaml_config=False,
        auth_url=settings.os_auth_url,
        auth_type="password",
        username=settings.os_username,
        password=settings.os_password,
        project_name=settings.os_project_name,
        user_domain_name=settings.os_user_domain_name,
        project_domain_name=settings.os_project_domain_name,
        region_name=settings.os_region_name,
        interface=settings.os_interface,
        api_timeout=30,
        verify=settings.ssl_verify,
        **_owned_service_connection_options(settings),
    )


def get_service_project_connection() -> openstack.connection.Connection:
    """Union Mount 전용 service 프로젝트로 스코프된 admin 자격 conn.

    os_service_project_id가 미설정이면 RuntimeError로 fail-fast.
    admin 프로젝트로 조용히 fallback하지 않는다.
    """
    settings = get_settings()
    if not settings.os_service_project_id:
        raise RuntimeError(
            "os_service_project_id 설정이 없습니다. "
            "afterglow.conf [openstack] service_project_id 또는 OS_SERVICE_PROJECT_ID 환경변수를 설정하세요."
        )
    return get_admin_connection_for_project(settings.os_service_project_id)


def revoke_token(token: str) -> None:
    """Revoke the exact subject token with authenticated operator authority.

    Password resets may already invalidate the subject credential, so it cannot
    authenticate its own revocation. Never substitute this admin token in a user
    login/session. Authorization and directory failures remain visible to callers.
    """
    from app.services.native_operation import NativeOperation

    with NativeOperation() as operation:
        try:
            operation.ks.tokens.revoke_token(token)
        except NotFound as exc:
            # Exact native TokenNotFound means reset/expiry already invalidated
            # this captured credential. Generic proxy/directory 404 is not proof.
            if exc.message.partition(" (HTTP ")[0] not in _NATIVE_INVALID_TOKEN_MESSAGES:
                raise


def get_user(conn: openstack.connection.Connection, user_id: str) -> dict:
    """user_id로 사용자 상세 정보 조회 (이름, 이메일 등)."""
    u = conn.identity.get_user(user_id)
    return {
        "id": u.id,
        "name": u.name or "",
        "email": getattr(u, "email", None) or "",
    }


def list_user_groups(token: str, user_id: str) -> list[dict]:
    """사용자가 속한 keystone 그룹 목록.

    keystone policy 거부, API 오류, SDK 예외 등 어떤 실패도 PermissionError 로
    변환해 호출부가 graceful 빈 리스트로 응답할 수 있게 한다. 정확한 원인은
    서버 로그(traceback)에 남긴다.
    """
    settings = get_settings()
    auth_plugin = v3.Token(auth_url=settings.os_auth_url, token=token)
    sess = native_transport.create_session(auth=auth_plugin, verify=settings.ssl_verify)
    from keystoneclient.v3 import client as ks_client

    ks = ks_client.Client(session=sess, interface=settings.os_interface, region_name=settings.os_region_name)
    try:
        groups = ks.groups.list(user=user_id)
    except Exception as e:
        _logger.exception("list_user_groups 실패 (user_id=%s)", user_id)
        raise PermissionError(str(e)) from e
    return [
        {
            "id": g.id,
            "name": g.name,
            "description": getattr(g, "description", None),
            "domain_id": g.domain_id,
        }
        for g in groups
    ]


class UploadKeyUnavailable(RuntimeError):
    """No S3 key can be chosen for a browser upload right now."""


_UPLOAD_KEY_WAITS, _UPLOAD_KEY_WAIT_SECONDS = 20, 0.5


def ensure_ec2_credentials(token: str, user_id: str, project_id: str, web_issued) -> dict:
    """The S3 key for this person's browser uploads, made on first use.

    A key that the person issued on the web is theirs to delete at any time, so it is never
    chosen. ``web_issued`` is the result of ``own_access_keys.reader``; older web keys are
    known by their prefix. When the records cannot be read nothing is chosen or created.

    Returns: {"access": str, "secret": str}
    """
    import httpx

    from app.models.self_credentials import WEB_ACCESS_KEY_PREFIX

    settings = get_settings()
    url = f"{settings.os_auth_url.rstrip('/')}/users/{user_id}/credentials/OS-EC2"
    options = {"headers": {"X-Auth-Token": token}, "verify": settings.ssl_verify, "timeout": 15}
    made = None
    for _ in range(_UPLOAD_KEY_WAITS):
        try:
            if made is None:
                response = httpx.get(url, **options)
                response.raise_for_status()
                keys = response.json()["credentials"]
            # After the keys: one that was listed while it was being issued is now recorded or still open.
            recorded, still_issuing = web_issued()
        except Exception as e:
            _logger.warning("S3 key for uploads could not be chosen (%s)", type(e).__name__)
            raise UploadKeyUnavailable("S3 keys or their records cannot be read") from None
        if still_issuing:
            time.sleep(_UPLOAD_KEY_WAIT_SECONDS)
            continue
        for key in keys:
            access = str(key.get("access") or "")
            if (
                key.get("tenant_id") == project_id
                and access
                and access not in recorded
                and not access.startswith(WEB_ACCESS_KEY_PREFIX)
            ):
                return {"access": access, "secret": key["secret"]}
        if made is not None:
            break
        try:
            response = httpx.post(url, json={"tenant_id": project_id}, **options)
            response.raise_for_status()
            made = response.json()["credential"]
        except Exception as e:
            _logger.exception("EC2 credential 발급 실패: user=%s project=%s", user_id, project_id)
            raise RuntimeError(f"EC2 credential 발급 실패: {e}") from e
        # Read the records again: an issuing whose answer was lost could have taken this key for its own.
        keys = [made]
    raise UploadKeyUnavailable("An S3 key is being issued")


def list_projects(token: str, domain_id: str | None = None, *, operation=None) -> list[dict]:
    """List native memberships without exchanging an already verified subject again."""
    from keystoneclient.v3 import client as ks_client

    from app.services.domain_scope import domain_context
    from app.services.native_operation import NativeOperation

    if operation is None:
        with NativeOperation() as operation:
            return list_projects(token, domain_id, operation=operation)
    settings = get_settings()
    subject = operation.subjects.get(token)
    if subject is None:
        auth_plugin = v3.Token(auth_url=settings.os_auth_url, token=token, unscoped=True)
        sess = operation.own_session(
            native_transport.create_session(auth=auth_plugin, timeout=30, verify=settings.ssl_verify)
        )
        access = auth_plugin.get_access(sess)
        operation.subjects[token] = (access, sess)
    else:
        access, sess = subject
    ks = ks_client.Client(session=sess, interface=settings.os_interface, region_name=settings.os_region_name)
    user_id = access.user_id
    projects = operation.read(("native_projects", token), lambda: list(ks.projects.list(user=user_id)))
    user = get_identity_user(user_id, operation=operation)
    from app.services.domain_scope import assert_domain_resource

    assert_domain_resource(user["domain_id"], access.user_domain_id)
    selected = domain_id or (access.project_domain_id if access.project_id else user["domain_id"])
    context = domain_context(user_id, selected, operation=operation)
    from app.services.identity_roles import _field
    from app.services.project_display import display_name

    result = []
    for project in projects:
        if _field(project, "enabled") is not True or _field(project, "domain_id") != context["domain_id"]:
            continue
        if context.get("domain_kind") == "personal":
            from app.services.domain_projects import assert_project_membership

            try:
                assert_project_membership(user_id, _field(project, "id"), operation=operation)
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
                continue
        result.append(
            {
                "id": _field(project, "id"),
                "name": display_name(project, operation=operation),
                "description": _field(project, "description") or "",
                "domain_id": _field(project, "domain_id"),
                "domain_name": context["domain_name"],
                "enabled": True,
            }
        )
    return result


def list_system_projects(token: str) -> list[dict]:
    """Whole-cloud inventory only from the caller's real system:all admin token.

    Unlike tenant project selection this explicitly exchanges the caller's native
    subject for system scope. Service-account impersonation is never used.
    """
    from fastapi import HTTPException
    from keystoneclient.v3 import client as ks_client

    settings = get_settings()
    auth = v3.Token(auth_url=settings.os_auth_url, token=token, system_scope="all")
    sess = native_transport.create_session(auth=auth, timeout=30, verify=settings.ssl_verify)
    access = auth.get_access(sess)
    if access.system_scoped is not True or not access.user_id or not _is_system_admin(access.user_id):
        raise HTTPException(status_code=403, detail="Current system:all administrator authority is required")
    user = get_identity_user(access.user_id)
    from app.services.domain_scope import resolve_domain

    resolve_domain(user["domain_id"])
    ks = ks_client.Client(session=sess, interface=settings.os_interface, region_name=settings.os_region_name)
    from app.services.domain_display import display_name
    from app.services.project_display import display_name as project_display_name

    domains = {d.id: display_name(d) for d in ks.domains.list()}
    projects = []
    for project in ks.projects.list():
        if not project.id or not project.domain_id or project.domain_id not in domains:
            raise HTTPException(status_code=503, detail="System project domain metadata is unavailable")
        projects.append(
            {
                "id": project.id,
                "name": project_display_name(project),
                "description": project.description or "",
                "domain_id": project.domain_id,
                "domain_name": domains[project.domain_id],
                "enabled": project.enabled,
            }
        )
    return projects
