"""Seconds-long, per-worker reuse of one read-only request authentication.

Every authenticated request rebuilds its native authority from Keystone (about 20 calls,
0.5-0.7 s alone and several times that when a page opens a burst of them). A page's
first-paint burst repeats the same authentication for the same browser session many times.

Scope of the reuse, and what stays fresh:

- Only ``GET``/``HEAD`` on ordinary project routes. Mutations, ``/api/v1/auth/*``,
  ``/api/v1/admin/*``, service administration, account MCP management and the
  context routes that may run without a selected project always authenticate fresh.
- Only a principal that is not a system administrator; administrator guards stay fresh.
- The key is the exact access JWT, selected project header and client origin (IP and
  device fingerprint), so another session, project or origin never shares a result.
- A hit still verifies the JWT signature/expiry and re-reads the Redis session, so logout,
  blacklisting, rotation, an expired login and a revoked domain login policy take effect
  immediately. Only native role
  and membership changes may take up to ``TTL_SECONDS`` to reach a read.
- Results live only in this worker's memory (never Redis: they carry native tokens) and
  are copied in and out, so no request can change another request's principal.
- The one exception is the reservation clock (``CLOCK_PATH``): it returns nothing but the UTC time, so it
  may use a result of up to ``CLOCK_TTL_SECONDS``, also of a system administrator. No other route reads it.
- Concurrent misses for one key share the leader's authentication; a failed leader
  makes each follower authenticate on its own.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import re
import time

TTL_SECONDS = 3.0
# The reservation clock answers with the UTC time only, so it may use an older result of any GET of the same session.
# The session, its login policy and the space rule are still checked on every call.
CLOCK_PATH = "/api/v1/gpu-reservations/server-time"
CLOCK_TTL_SECONDS = 60.0
# How long requests of a session whose result is never shared (a system administrator) do not wait for each other.
_UNSHARED_SECONDS = 60.0
_MAX_ENTRIES = 2048

_entries: dict[str, tuple[float, tuple[dict, dict]]] = {}
_leaders: dict[str, asyncio.Future] = {}
_unshared: dict[str, float] = {}
# Own reference so tests can move this module's clock without moving the event loop's.
_clock = time.monotonic

# Routes whose principal depends on more than the selected project, or that must not
# observe a reused result. Matched against the request path.
_FRESH_PATH = re.compile(
    r"/api/v1/(?:auth|admin)(?:/|$)"
    r"|/api/v1/(?:chat|k3s|waygate|palimpsest)/admin(?:/|$)"
    r"|/api/v1/instances/usage-extension-(?:policy|requests)$"
)


def eligible(request) -> bool:
    from app.api.deps import _account_mcp_management_request

    if request.method not in ("GET", "HEAD"):
        return False
    path = request.url.path
    return path.startswith("/api/v1/") and not _FRESH_PATH.match(path) and not _account_mcp_management_request(request)


def key_for(request, bearer: str, x_project_id: str | None) -> str:
    from app.services.token_binding import get_origin

    ip, fingerprint = get_origin(request)
    material = json.dumps([bearer, x_project_id, ip, fingerprint])
    return hashlib.sha256(material.encode()).hexdigest()


def reusable(principal: dict) -> bool:
    return (
        principal.get("is_system_admin") is not True
        and "_live_system_admin" not in principal
        and "_authenticated_domain_metadata" not in principal
    )


def clock_key(key: str) -> str:
    """Results under this key are read by ``CLOCK_PATH`` alone."""
    return f"clock:{key}"


def clock_usable(principal: dict) -> bool:
    return not any(name.startswith("_") for name in principal)


def unshared(key: str) -> bool:
    """Whether waiting for another request of this key is known to be of no use."""
    until = _unshared.get(key)
    if until is None:
        return False
    if until <= _clock():
        _unshared.pop(key, None)
        return False
    return True


def step_aside(key: str | None) -> None:
    """This result will not be shared: let the requests that wait for it start at once, and later ones not wait.

    Waiting first and then reading everything again made them take twice as long as necessary.
    """
    if key is None:
        return
    if len(_unshared) >= _MAX_ENTRIES:
        del _unshared[next(iter(_unshared))]
    _unshared[key] = _clock() + _UNSHARED_SECONDS
    finish(key, False)


def policy_identity(info: dict, context: dict) -> dict:
    """The identity a fresh request gave the login policy, minus native tokens.

    A reused result rechecks the same policy with it, so it keeps every field the policy reads.
    """
    return {key: value for key, value in {**info, **context}.items() if "token" not in key}


def lookup(key: str) -> tuple[dict, dict] | None:
    """A private copy of ``(principal, policy identity)`` stored for ``key`` in the last few seconds."""
    entry = _entries.get(key)
    if entry is None:
        return None
    expires_at, result = entry
    if expires_at <= _clock():
        _entries.pop(key, None)
        return None
    return copy.deepcopy(result)


def store(key: str, principal: dict, identity: dict, ttl: float | None = None) -> None:
    now = _clock()
    if len(_entries) >= _MAX_ENTRIES:
        for stale in [k for k, (expires_at, _) in _entries.items() if expires_at <= now]:
            del _entries[stale]
        while len(_entries) >= _MAX_ENTRIES:
            del _entries[next(iter(_entries))]
    _entries[key] = (now + (TTL_SECONDS if ttl is None else ttl), copy.deepcopy((principal, identity)))


def leader(key: str) -> asyncio.Future | None:
    """The in-flight authentication for ``key``, or None after registering this request as leader."""
    current = _leaders.get(key)
    if current is not None and not current.done():
        return current
    _leaders[key] = asyncio.get_running_loop().create_future()
    return None


def finish(key: str, published: bool) -> None:
    """Release followers; they read the stored copy, or authenticate themselves when none was published."""
    future = _leaders.pop(key, None)
    if future is not None and not future.done():
        future.set_result(published)


async def session_still_valid(bearer: str, principal: dict, identity: dict) -> bool:
    """The live checks a reused result still needs: JWT validity, the current session record
    and the domain login policy. A policy that now refuses the session raises, like a fresh check."""
    from fastapi import HTTPException

    from app.api.identity.auth import _enforce_session_policy
    from app.services import jwt_service
    from app.services.domain_auth import DomainAuthError
    from app.services.session_store import get_session

    try:
        payload = jwt_service.verify_access(bearer)
    except Exception:
        return False
    refresh_jti = payload.get("rjti")
    if not refresh_jti or refresh_jti != principal.get("refresh_jti"):
        return False
    sess = await get_session(refresh_jti)
    if not (
        sess
        and not sess.get("blacklisted")
        and sess.get("user_id") == payload.get("sub") == principal.get("user_id")
        and sess.get("project_id", "") == payload.get("project_id", "")
        and sess.get("domain_id") == principal.get("domain_id")
    ):
        return False
    try:
        await _enforce_session_policy(sess, identity)
    except DomainAuthError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    return True


def clear() -> None:
    _entries.clear()
    _unshared.clear()
    for future in _leaders.values():
        if not future.done():
            future.set_result(False)
    _leaders.clear()
