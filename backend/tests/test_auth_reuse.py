"""Seconds-long reuse of one read-only request authentication (app.services.auth_reuse)."""

import asyncio
from types import SimpleNamespace

import pytest
from starlette.requests import Request

from app.api import deps
from app.services import auth_reuse


def _request(method="GET", path="/api/v1/chat/models", *, ip="203.0.113.7", agent="browser-a") -> Request:
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [(b"user-agent", agent.encode())],
        "query_string": b"",
        "client": (ip, 40000),
    }
    return Request(scope)


def _principal(**extra) -> dict:
    return {
        "token": "native",
        "user_id": "user-1",
        "project_id": "project-1",
        "domain_id": "domain-1",
        "refresh_jti": "jti-1",
        "is_system_admin": False,
        "roles": ["member"],
        **extra,
    }


@pytest.fixture
def fresh(monkeypatch):
    """Count fresh authentications and keep the live session checks controllable."""
    calls = []
    session = {"user_id": "user-1", "project_id": "project-1", "domain_id": "domain-1"}

    async def resolve(request, bearer, x_project_id, *, operation=None, preserve_original=False):
        calls.append((request.method, request.url.path, x_project_id))
        await asyncio.sleep(0.01)
        request.state._auth_policy_identity = {"user_id": "user-1", "identity_domain_id": "domain-1", "email": "u@x"}
        return _principal(**({"is_system_admin": True} if bearer == "admin-jwt" else {}))

    async def get_session(jti):
        return dict(session) if session is not None else None

    monkeypatch.setattr(deps, "_resolve_jwt_token_info", resolve)
    monkeypatch.setattr(
        "app.services.jwt_service.verify_access",
        lambda bearer: {"rjti": "jti-1", "sub": "user-1", "project_id": "project-1"},
    )
    monkeypatch.setattr("app.services.session_store.get_session", get_session)

    async def policy(sess, identity):
        if session.get("password_disabled"):
            raise deps.HTTPException(403, "password login disabled")

    monkeypatch.setattr("app.api.identity.auth._enforce_session_policy", policy)
    return calls, session


async def _resolve(request, bearer="jwt", project="project-1"):
    return await deps._resolve_with_reuse(request, bearer, project, None)


@pytest.mark.asyncio
async def test_reads_reuse_one_authentication_and_cannot_change_each_other(fresh):
    calls, _ = fresh
    first, reused_first = await _resolve(_request())
    first["roles"].append("admin")
    second, reused_second = await _resolve(_request(path="/api/v1/chat/usage"))
    assert (reused_first, reused_second) == (False, True)
    assert len(calls) == 1
    assert second["roles"] == ["member"]


@pytest.mark.asyncio
async def test_concurrent_reads_share_the_leader_authentication(fresh):
    calls, _ = fresh
    results = await asyncio.gather(*(_resolve(_request()) for _ in range(5)))
    assert len(calls) == 1
    assert [reused for _, reused in results].count(False) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/v1/chat/runs"),
        ("GET", "/api/v1/auth/me"),
        ("GET", "/api/v1/admin/users"),
        ("GET", "/api/v1/chat/admin/models"),
        ("GET", "/api/v1/instances/usage-extension-requests"),
    ],
)
async def test_mutations_and_identity_or_admin_routes_always_authenticate(fresh, method, path):
    calls, _ = fresh
    await _resolve(_request(method, path))
    await _resolve(_request(method, path))
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_another_project_origin_or_session_never_shares(fresh):
    calls, _ = fresh
    await _resolve(_request())
    await _resolve(_request(), project="project-2")
    await _resolve(_request(ip="198.51.100.9"))
    await _resolve(_request(agent="browser-b"))
    await _resolve(_request(), bearer="other-jwt")
    assert len(calls) == 5


@pytest.mark.asyncio
async def test_system_administrators_are_never_reused(fresh):
    calls, _ = fresh
    await _resolve(_request(), bearer="admin-jwt")
    await _resolve(_request(), bearer="admin-jwt")
    assert len(calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["logout", "blacklist", "project"])
async def test_a_reused_result_still_honours_logout_and_session_changes(fresh, change):
    calls, session = fresh
    await _resolve(_request())
    if change == "logout":
        session.clear()
    elif change == "blacklist":
        session["blacklisted"] = True
    else:
        session["project_id"] = "project-2"
    await _resolve(_request())
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_results_expire_after_a_few_seconds(fresh, monkeypatch):
    calls, _ = fresh
    now = [1000.0]
    monkeypatch.setattr(auth_reuse, "_clock", lambda: now[0])
    await _resolve(_request())
    now[0] += auth_reuse.TTL_SECONDS - 0.1
    await _resolve(_request())
    now[0] += 0.2
    await _resolve(_request())
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_a_failed_leader_makes_followers_authenticate_themselves(fresh, monkeypatch):
    calls = []

    async def resolve(request, bearer, x_project_id, *, operation=None, preserve_original=False):
        calls.append(1)
        await asyncio.sleep(0.01)
        if len(calls) == 1:
            raise deps.HTTPException(503, "native unavailable")
        request.state._auth_policy_identity = {"user_id": "user-1", "identity_domain_id": "domain-1", "email": "u@x"}
        return _principal()

    monkeypatch.setattr(deps, "_resolve_jwt_token_info", resolve)
    results = await asyncio.gather(*(_resolve(_request()) for _ in range(3)), return_exceptions=True)
    assert sum(isinstance(result, deps.HTTPException) for result in results) == 1
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_a_revoked_login_policy_refuses_a_reused_result(fresh):
    calls, session = fresh
    await _resolve(_request())
    session["password_disabled"] = True
    with pytest.raises(deps.HTTPException) as denied:
        await _resolve(_request())
    assert denied.value.status_code == 403
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_the_cached_policy_identity_satisfies_the_real_login_policy(monkeypatch):
    """A reused read reruns the real policy with the cached identity; it must hold every field read."""
    from app.api.identity.auth import _enforce_session_policy

    info = {
        "user_id": "user-1",
        "username": "member",
        "identity_domain_id": "accounts",
        "email": "m@example.test",
        "token": "native-scoped",
        "project_id": "project-1",
    }
    context = {"domain_id": "domain-1", "identity_domain_id": "accounts"}
    checked = []

    async def get_policy(domain_id):
        checked.append(domain_id)
        return SimpleNamespace(allowed_email_domains=[])

    async def ok(*args, **kwargs):
        return None

    monkeypatch.setattr("app.services.backup_system_account.assert_login_allowed", ok)
    monkeypatch.setattr("app.services.domain_auth.require_password", ok)
    monkeypatch.setattr("app.services.domain_auth.get_policy", get_policy)
    identity = auth_reuse.policy_identity(info, context)
    await _enforce_session_policy({"auth_method": "password", "identity_domain_id": "accounts"}, identity)
    assert checked == ["domain-1"]
    assert not any("token" in key for key in identity)


@pytest.mark.asyncio
async def test_administrator_requests_do_not_wait_for_each_other(fresh, monkeypatch):
    """A result that is never shared: whoever waited for it had to read everything again afterwards."""
    running, most, known = 0, [], asyncio.Event()

    async def resolve(request, bearer, x_project_id, *, operation=None, **_):
        nonlocal running
        running += 1
        most.append(running)
        # What the real resolution does as soon as it knows the administrator.
        auth_reuse.step_aside(getattr(request.state, "_auth_reuse_key", None))
        if running == 4:
            known.set()
        await asyncio.wait_for(known.wait(), 2)
        running -= 1
        return _principal(is_system_admin=True)

    monkeypatch.setattr(deps, "_resolve_jwt_token_info", resolve)
    results = await asyncio.gather(*(_resolve(_request(), bearer="admin-jwt") for _ in range(4)))
    assert max(most) == 4
    assert [reused for _, reused in results] == [False] * 4


@pytest.mark.asyncio
async def test_a_session_is_shared_again_after_a_minute(fresh, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(auth_reuse, "_clock", lambda: now[0])
    auth_reuse.step_aside("key")
    assert auth_reuse.unshared("key")
    now[0] += 61
    assert not auth_reuse.unshared("key")


@pytest.mark.asyncio
@pytest.mark.parametrize("bearer", ["jwt", "admin-jwt"])
async def test_the_clock_uses_an_older_result_and_no_other_route_does(fresh, monkeypatch, bearer):
    calls, session = fresh
    now = [1000.0]
    monkeypatch.setattr(auth_reuse, "_clock", lambda: now[0])
    await _resolve(_request(path="/api/v1/gpu-reservations"), bearer=bearer)
    now[0] += 30
    clock = _request(path=auth_reuse.CLOCK_PATH)
    assert (await _resolve(clock, bearer=bearer))[1] is True
    assert len(calls) == 1
    assert (await _resolve(_request(path="/api/v1/gpu-reservations"), bearer=bearer))[1] is False
    assert len(calls) == 2
    now[0] += auth_reuse.CLOCK_TTL_SECONDS + 1
    assert (await _resolve(clock, bearer=bearer))[1] is False
    # Logging out still takes effect at once.
    session.clear()
    await _resolve(clock, bearer=bearer)
    assert len(calls) == 4
