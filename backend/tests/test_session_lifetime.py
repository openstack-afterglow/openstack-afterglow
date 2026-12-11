"""Original-login browser deadlines, operator limits and native expiry caps."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from http.cookies import SimpleCookie
from unittest.mock import AsyncMock, patch

import jwt
import pytest
from fastapi import HTTPException

from app import config
from app.api import deps
from app.api.identity import auth
from app.services import domain_auth, jwt_service
from tests.test_auth_rotation_security import _password_login, _refresh
from tests.test_auth_rotation_security import security_client as security_client

SEVEN_DAYS = 604800
THIRTY_DAYS = 2_592_000
NOW = 2_000_000_000


class FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls.fromtimestamp(NOW, tz=tz)


def _settings(**overrides):
    return config.Settings(
        _env_file=None,
        secret_key="session-lifetime-test-secret-key-32-characters",
        jwt_access_ttl=3600,
        jwt_refresh_ttl=SEVEN_DAYS,
        session_timeout_seconds=overrides.pop("session_timeout_seconds", THIRTY_DAYS),
        **overrides,
    )


def test_session_defaults_are_one_hour_access_seven_days_idle_and_thirty_days_absolute(monkeypatch):
    for key in ("JWT_ACCESS_TTL", "JWT_REFRESH_TTL", "SESSION_TIMEOUT_SECONDS"):
        monkeypatch.delenv(key, raising=False)
    settings = config.Settings(_env_file=None, secret_key="session-lifetime-test-secret-key-32-characters")
    assert settings.jwt_access_ttl == 3600
    assert settings.jwt_refresh_ttl == SEVEN_DAYS
    assert settings.session_timeout_seconds == THIRTY_DAYS
    monkeypatch.setattr(config, "load_raw_toml", lambda: {"session": {}})
    flattened = config._load_toml()
    assert flattened["jwt_access_ttl"] == 3600
    assert flattened["jwt_refresh_ttl"] == SEVEN_DAYS
    assert flattened["session_timeout_seconds"] == THIRTY_DAYS


@pytest.mark.parametrize(
    "configured,expected",
    [
        (3600, 3600),
        (86400, 86400),
        (SEVEN_DAYS, SEVEN_DAYS),
        (THIRTY_DAYS, THIRTY_DAYS),
        (THIRTY_DAYS + 1, THIRTY_DAYS),
    ],
)
def test_absolute_lifetime_preserves_shorter_operator_policy(configured, expected):
    assert _settings(session_timeout_seconds=configured).session_timeout_seconds == expected


@pytest.fixture
def frozen_issuer(monkeypatch):
    settings = _settings()
    monkeypatch.setattr(auth, "get_settings", lambda: settings)
    monkeypatch.setattr(jwt_service, "get_settings", lambda: settings)
    monkeypatch.setattr(auth, "datetime", FrozenDatetime)
    monkeypatch.setattr(jwt_service, "datetime", FrozenDatetime)
    monkeypatch.setattr(
        auth, "_domain_metadata", AsyncMock(return_value={"available_domains": [], "can_create_domain": False})
    )
    monkeypatch.setattr(auth, "visible_role_names", AsyncMock(return_value=["member"]))
    store = AsyncMock(return_value=True)
    monkeypatch.setattr(auth.session_store, "store_session", store)
    return settings, store


async def _issue(**overrides):
    return await auth._build_token_response(
        keystone_token="synthetic-native-root",
        project_id="project-1",
        project_name="Project",
        user_id="user-1",
        username="alice",
        roles=["member"],
        is_system_admin=False,
        domain_id="domain-1",
        domain_name="Domain",
        is_domain_manager=False,
        identity_domain_id="accounts",
        identity_domain_name="Accounts",
        **overrides,
    )


def _claims(token):
    return jwt.decode(token, options={"verify_signature": False, "verify_exp": False})


@pytest.mark.asyncio
async def test_initial_tokens_use_one_hour_access_and_seven_day_refresh(frozen_issuer):
    result = await _issue(native_expires_at=datetime.fromtimestamp(NOW + SEVEN_DAYS, UTC).isoformat())
    assert _claims(result.token)["exp"] == NOW + 3600
    assert _claims(result.refresh_token)["exp"] == NOW + SEVEN_DAYS


@pytest.mark.asyncio
@pytest.mark.parametrize("previous_jti", [None, "previous-refresh"])
async def test_rotation_and_scope_publication_keep_original_login_deadline(frozen_issuer, previous_jti):
    started_at = NOW - THIRTY_DAYS + 90
    result = await _issue(
        started_at=started_at,
        previous_jti=previous_jti,
        native_expires_at=datetime.fromtimestamp(NOW + SEVEN_DAYS, UTC).isoformat(),
    )
    assert _claims(result.token)["exp"] == NOW + 90
    assert _claims(result.refresh_token)["exp"] == NOW + 90
    store = frozen_issuer[1]
    assert store.await_args.kwargs["started_at"] == started_at
    assert store.await_args.kwargs["previous_jti"] == previous_jti


@pytest.mark.asyncio
async def test_rotation_slides_previous_refresh_deadline_without_exceeding_absolute_cap(frozen_issuer):
    started_at = NOW - THIRTY_DAYS + 120
    previous_exp = NOW + 45
    result = await _issue(
        started_at=started_at,
        previous_jti="previous-refresh",
        previous_refresh_exp=previous_exp,
        native_expires_at=datetime.fromtimestamp(NOW + SEVEN_DAYS, UTC).isoformat(),
    )
    assert previous_exp < _claims(result.refresh_token)["exp"] == started_at + THIRTY_DAYS
    assert _claims(result.token)["exp"] == started_at + THIRTY_DAYS
    assert frozen_issuer[1].await_args.kwargs["previous_refresh_exp"] == previous_exp


@pytest.mark.asyncio
async def test_native_expiry_caps_both_tokens(frozen_issuer):
    result = await _issue(native_expires_at=datetime.fromtimestamp(NOW + 30, UTC).isoformat())
    assert _claims(result.token)["exp"] == _claims(result.refresh_token)["exp"] == NOW + 30


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "overrides",
    [
        {"started_at": NOW - THIRTY_DAYS},
        {"native_expires_at": datetime.fromtimestamp(NOW, UTC).isoformat()},
    ],
)
async def test_exact_deadline_rejects_publication_without_writing_session(frozen_issuer, overrides):
    with pytest.raises(HTTPException) as exc:
        await _issue(**overrides)
    assert exc.value.status_code == 401
    frozen_issuer[1].assert_not_awaited()


@pytest.mark.asyncio
async def test_shorter_operator_timeout_caps_both_tokens(frozen_issuer):
    frozen_issuer[0].session_timeout_seconds = 120
    result = await _issue(started_at=NOW - 30)
    assert _claims(result.token)["exp"] == _claims(result.refresh_token)["exp"] == NOW + 90


@pytest.fixture
def browser_clock(security_client, monkeypatch):
    settings = auth.get_settings().model_copy(
        update={
            "jwt_access_ttl": 3600,
            "jwt_refresh_ttl": SEVEN_DAYS,
            "session_timeout_seconds": THIRTY_DAYS,
            "public_api_base": "",
            # Same host as the test client (http://test), as in a same-host deployment.
            "frontend_base_url": "http://test:3080",
        }
    )
    for module in (auth, deps, domain_auth, jwt_service):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    monkeypatch.setenv("AFTERGLOW_ENV", "development")
    now = int(time.time())

    class BrowserDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(now, tz=tz)

    for module in (auth, jwt_service, jwt.api_jwt):
        monkeypatch.setattr(module, "datetime", BrowserDatetime)
    monkeypatch.setattr(time, "time", lambda: now)

    def advance(seconds):
        nonlocal now
        now += seconds
        return now

    return advance


@pytest.mark.asyncio
async def test_login_sets_http_only_refresh_cookie(security_client, browser_clock):
    response = await _password_login(security_client)
    refresh = SimpleCookie(response.headers["set-cookie"])["afterglow_refresh"]
    assert response.json()["refresh_token"] is None
    assert refresh["httponly"]
    assert refresh["samesite"].lower() == "strict"
    assert refresh["path"] == "/api/v1/auth"
    assert not refresh["secure"]
    assert int(refresh["max-age"]) == SEVEN_DAYS
    assert jwt_service.verify_refresh(refresh.value)["exp"] == browser_clock(0) + SEVEN_DAYS


@pytest.mark.asyncio
async def test_refresh_without_cookie_returns_401(security_client):
    response = await security_client.post("/api/v1/auth/refresh")
    assert response.status_code == 401
    assert "set-cookie" not in response.headers


@pytest.mark.asyncio
async def test_refresh_rotates_cookie_and_slides_idle_deadline(security_client, browser_clock):
    login = await _password_login(security_client)
    original = login.cookies["afterglow_refresh"]
    old_exp = jwt_service.verify_refresh(original)["exp"]
    now = browser_clock(600)

    rotated = await _refresh(security_client)
    assert rotated.status_code == 200, rotated.text
    refresh = rotated.cookies["afterglow_refresh"]
    assert refresh != original
    assert rotated.json()["refresh_token"] is None
    assert old_exp < jwt_service.verify_refresh(refresh)["exp"] == now + SEVEN_DAYS

    replay = await _refresh(security_client, login)
    assert replay.status_code == 200, replay.text
    assert replay.cookies["afterglow_refresh"] == refresh


@pytest.mark.asyncio
async def test_refresh_stops_sliding_at_absolute_cap_and_then_expires(security_client, browser_clock):
    await _password_login(security_client)
    deadline = browser_clock(0) + THIRTY_DAYS
    for days in (6, 6, 6, 6, 5):
        browser_clock(days * 86400)
        refreshed = await _refresh(security_client)
        assert refreshed.status_code == 200, refreshed.text
    assert jwt_service.verify_refresh(refreshed.cookies["afterglow_refresh"])["exp"] == deadline

    assert browser_clock(86401) > deadline
    assert (await _refresh(security_client, refreshed)).status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["logout", "logout-all"])
async def test_logout_clears_refresh_cookie(security_client, browser_clock, path):
    login = await _password_login(security_client)
    assert security_client.cookies.get("afterglow_refresh")
    with patch.object(auth.keystone, "revoke_token"):
        response = await security_client.post(
            f"/api/v1/auth/{path}", headers={"Authorization": f"Bearer {login.json()['token']}"}
        )
    assert response.status_code == 200, response.text
    cleared = SimpleCookie(response.headers["set-cookie"])["afterglow_refresh"]
    assert cleared["path"] == "/api/v1/auth"
    assert cleared["max-age"] == "0"
    assert security_client.cookies.get("afterglow_refresh") is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("headers", "status", "code"),
    [
        ({"Origin": "http://sibling.test:3080", "Sec-Fetch-Site": "same-site"}, 403, "origin_mismatch"),
        ({"Origin": "http://test:4000", "Sec-Fetch-Site": "same-site"}, 403, "origin_mismatch"),
        ({"Sec-Fetch-Site": "cross-site"}, 503, "cross_site_callback_unsupported"),
    ],
    ids=["sibling-host", "other-port", "cross-site"],
)
async def test_cookie_refresh_rejects_foreign_browser_origins_without_rotating(
    security_client, browser_clock, headers, status, code
):
    login = await _password_login(security_client)
    original = login.cookies["afterglow_refresh"]

    rejected = await security_client.post("/api/v1/auth/refresh", headers=headers)
    assert (rejected.status_code, rejected.json()["code"]) == (status, code), rejected.text
    assert "token" not in rejected.json()
    assert "set-cookie" not in rejected.headers

    # The rejected request did not consume the session: the real frontend still rotates it.
    browser_clock(60)
    rotated = await security_client.post("/api/v1/auth/refresh", headers={"Origin": "http://test:3080"})
    assert rotated.status_code == 200, rotated.text
    assert rotated.cookies["afterglow_refresh"] != original


@pytest.mark.asyncio
async def test_split_host_cookie_refresh_requires_exact_origin_and_same_site_fetch(security_client, browser_clock):
    auth.get_settings().frontend_base_url = "http://app.test:3080"
    await _password_login(security_client)

    missing = await security_client.post("/api/v1/auth/refresh")
    assert missing.status_code == 503
    assert missing.json()["code"] == "cross_site_callback_unsupported"
    no_metadata = await security_client.post("/api/v1/auth/refresh", headers={"Origin": "http://app.test:3080"})
    assert no_metadata.status_code == 503

    browser_clock(60)
    allowed = await security_client.post(
        "/api/v1/auth/refresh", headers={"Origin": "http://app.test:3080", "Sec-Fetch-Site": "same-site"}
    )
    assert allowed.status_code == 200, allowed.text
