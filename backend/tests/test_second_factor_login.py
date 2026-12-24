"""The TOTP second factor in the real password and provider login routes.

Keystone is a fake that behaves as measured on 29.1.0: with the user's rules a password
alone is refused with a receipt, password + totp of the current or previous step is
accepted, the next step is refused, nothing is protected against replay, and without
the ``totp`` method the rules silently require the password alone.
"""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import requests
from keystoneauth1.exceptions import MissingAuthMethods
from keystoneauth1.exceptions.http import Unauthorized

from app.api.deps import get_token_info
from app.database import get_session
from app.main import app
from app.models.second_factor_policy import SecondFactorPolicy
from app.models.totp import UserTotpFactor
from app.services import (
    account_recovery,
    backup_system_account,
    domain_iam,
    keystone,
    second_factor,
    session_store,
    totp,
)
from app.services import domain_auth as svc
from app.services import second_factor_enrolment as enrolment
from app.services import second_factor_login as login_step
from tests.ownership_journal import ownership_journal as ownership_journal
from tests.test_domain_projects import domain_native as domain_native
from tests.test_domain_projects import row
from tests.test_login_native_operation import native_login as native_login
from tests.test_second_factor_enrolment import FakeKeystone

NOW = 1_800_000_000
USER = "ordinary"
LOGIN = "/api/v1/auth/login"
CALLBACK = "/api/v1/auth/providers/callback"
STEP = "/api/v1/auth/providers/second-factor"
ENROL = STEP + "/enrolment"
PASSWORD = "valid"


def _receipt() -> MissingAuthMethods:
    response = requests.Response()
    response.status_code = 401
    response.headers["Openstack-Auth-Receipt"] = "receipt-value"
    response._content = json.dumps(
        {
            "receipt": {"methods": ["password"], "expires_at": "2030-01-01T00:00:00.000000Z"},
            "required_auth_methods": [["password", "totp"]],
        }
    ).encode()
    return MissingAuthMethods(response)


@pytest.fixture
async def sf(native_login, monkeypatch, ownership_journal):
    client, native = native_login
    async with ownership_journal() as sql:
        await (await sql.connection()).run_sync(UserTotpFactor.__table__.create)
        await (await sql.connection()).run_sync(SecondFactorPolicy.__table__.create)
        await sql.execute(
            SecondFactorPolicy.__table__.insert().values(
                id=1, scope="admins", revision=1, updated_at=datetime.now(UTC), updated_by_user_id="root"
            )
        )
        await sql.commit()
    state = SimpleNamespace(
        client=client,
        native=native,
        clock=NOW,
        keystone_behind=0,
        totp_loaded=True,
        admins=set(),
        ks=FakeKeystone(),
        passcodes=[],
        ended=[],
        redis_down=False,
        settings=SimpleNamespace(
            totp_enabled=True, frontend_base_url="http://test", public_api_base="http://test", os_auth_url="http://ks"
        ),
        revoked=AsyncMock(),
        activity=__import__("app.services.activity", fromlist=["record"]).record,
    )
    plain_password = keystone.v3.Password

    def enforced(user_id):
        rules = state.ks.options.get(user_id, {}).get("multi_factor_auth_rules")
        return bool(rules) and state.totp_loaded

    class Password(plain_password):
        def get_access(self, session):
            access = super().get_access(session)
            if enforced(access.user_id):
                raise _receipt()
            return access

    class MultiFactor(plain_password):
        def get_access(self, session):
            access = super().get_access(session)
            passcode = self.kwargs["passcode"]
            state.passcodes.append(passcode)
            step = totp.time_step(state.clock) - state.keystone_behind
            accepted = {
                totp.code_at_step(item.blob, candidate)
                for item in state.ks.items.values()
                if item.user_id == access.user_id
                for candidate in (step, step - 1)
            }
            if not state.totp_loaded or passcode not in accepted:
                raise Unauthorized()
            return access

    real_redis = svc._redis

    async def redis():
        if state.redis_down:
            raise ConnectionError("redis down")
        return await real_redis()

    async def probe():
        return state.totp_loaded

    async def managed_user_id():
        return "backup-account"

    revoke_sessions = session_store.revoke_user_sessions

    async def revoke_user_sessions(user_id, **kwargs):
        state.ended.append(user_id)
        return await revoke_sessions(user_id, revoke_keystone=False)

    monkeypatch.setattr(keystone.v3, "Password", Password)
    monkeypatch.setattr(keystone.v3, "MultiFactor", MultiFactor)
    monkeypatch.setattr(keystone, "_is_system_admin", lambda user_id, **kwargs: user_id in state.admins)
    monkeypatch.setattr(keystone, "service_user_id", lambda: "afterglow-service")
    monkeypatch.setattr(backup_system_account, "managed_user_id", managed_user_id)
    monkeypatch.setattr(svc, "get_settings", lambda: state.settings)
    monkeypatch.setattr(svc, "_factory", lambda: ownership_journal)
    monkeypatch.setattr(svc, "_redis", redis)
    monkeypatch.setattr(svc, "_revoke_quietly", state.revoked)
    monkeypatch.setattr(svc, "require_provider", AsyncMock(return_value=row(_organization=None)))
    monkeypatch.setattr(svc, "mark_provider_verified", AsyncMock())
    monkeypatch.setattr(
        svc,
        "complete_authorization",
        AsyncMock(
            return_value=svc.FederatedLogin(
                unscoped_token=f"native:{USER}:",
                user_id=USER,
                username=USER,
                domain_id="tenant-a",
                domain_name="tenant-a",
                provider_id="cfg:organization_sso",
                provider_revision=1,
                provider_kind="oidc",
                login_email="actual@example.test",
            )
        ),
    )
    monkeypatch.setattr(totp, "time", SimpleNamespace(time=lambda: state.clock))
    monkeypatch.setattr(enrolment, "_keystone", lambda: state.ks)
    monkeypatch.setattr(enrolment, "_probe", probe)
    monkeypatch.setattr(enrolment, "_ready_cache", None)
    monkeypatch.setattr(session_store, "revoke_user_sessions", revoke_user_sessions)
    _browser(state, "browser-a")
    yield state


def _browser(sf, binding):
    """One browser: exactly this provider state cookie and nothing left of another."""
    sf.client.cookies.clear()
    sf.client.cookies.set(svc.STATE_COOKIE, binding)


async def _exhaust_budget():
    with pytest.raises(second_factor.SecondFactorLimited):
        for _ in range(second_factor.ATTEMPT_LIMIT + 1):
            await second_factor.spend_attempt(USER)


def _code(sf, secret, skew=0):
    return totp.code_at_step(secret, totp.time_step(sf.clock) + skew)


def _tick(sf, steps=2):
    sf.clock += steps * totp.PERIOD_SECONDS


async def _enrol(sf, user_id=USER):
    """Returns (secret, recovery codes); leaves the clock past the confirming code."""
    secret = (await enrolment.begin(user_id, "someone"))["secret"]
    codes = await enrolment.confirm(user_id, _code(sf, secret))
    _tick(sf)
    sf.ended.clear()
    return secret, codes


async def _password(sf, **fields):
    return await sf.client.post(LOGIN, json={"username": USER, "password": PASSWORD, **fields})


async def _callback(sf):
    return await sf.client.post(CALLBACK, json={"code": "provider-code", "state": "verified-state-" * 4})


async def _sessions(user_id=USER):
    return await session_store.list_user_sessions(user_id)


def _no_session(response):
    body = response.json()
    assert "token" not in body and "refresh_token" not in body
    assert "afterglow_refresh" not in response.cookies


def _revoked(sf):
    return [call.args[0] for call in sf.revoked.await_args_list]


# ── the switch ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("method", ["password", "provider"])
async def test_switched_off_logins_read_nothing_and_answer_as_before(sf, monkeypatch, method):
    sf.settings.totp_enabled = False
    secret, _ = await _enrol_while_on(sf)

    async def never(*args, **kwargs):
        raise AssertionError("the second factor must not be consulted")

    for name in ("requirement", "spend_attempt", "verify_code"):
        monkeypatch.setattr(second_factor, name, never)
    for name in ("ensure_enforced", "ready", "verify_login"):
        monkeypatch.setattr(enrolment, name, never)
    sf.ks.calls.clear()
    # The rules are not enforced by this fake Keystone when Afterglow is off: plain login.
    sf.totp_loaded = False
    response = await (_password(sf, code="123456") if method == "password" else _callback(sf))
    assert response.status_code == 200, response.text
    assert set(response.json()) >= {"token", "user_id", "project_id", "auth_method"}
    assert "second_factor_passed" not in response.json()
    assert sf.ks.calls == [] and sf.passcodes == []
    assert len(await _sessions()) == 1


async def _enrol_while_on(sf):
    sf.settings.totp_enabled = True
    result = await _enrol(sf)
    sf.settings.totp_enabled = False
    return result


async def test_switched_off_keystone_receipt_is_the_same_503_as_before(sf):
    await _enrol_while_on(sf)
    response = await _password(sf)
    assert response.status_code == 503
    assert response.json() == {"detail": "인증 서비스를 사용할 수 없습니다. 잠시 후 다시 시도해 주세요."}
    assert await _sessions() == []


async def test_user_without_a_factor_logs_in_unchanged_even_when_keystone_is_not_ready(sf):
    sf.totp_loaded = False
    response = await _password(sf)
    assert response.status_code == 200, response.text
    assert "second_factor_passed" not in response.json()
    assert (await _callback(sf)).status_code == 200
    assert sf.passcodes == []


# ── password login ──────────────────────────────────────────────────────────


async def test_password_alone_gets_a_challenge_and_no_session(sf):
    await _enrol(sf)
    response = await _password(sf)
    assert response.status_code == 401
    assert response.json()["code"] == "second_factor_required"
    assert set(response.json()) == {"detail", "code"}
    _no_session(response)
    assert await _sessions() == [] and sf.passcodes == []
    sf.native.failures.assert_not_awaited()


async def test_wrong_password_answers_the_same_with_and_without_a_factor(sf, monkeypatch):
    plain = await _password(sf, password="wrong", code="123456")
    await _enrol(sf)
    asked = AsyncMock(side_effect=AssertionError("policy read before the password was proven"))
    monkeypatch.setattr(second_factor, "requirement", asked)
    enrolled = await _password(sf, password="wrong", code="123456")
    assert (
        (enrolled.status_code, enrolled.json()) == (plain.status_code, plain.json()) == (401, {"detail": "인증 실패"})
    )
    assert set(enrolled.headers) == set(plain.headers) and "set-cookie" not in enrolled.headers
    assert sf.native.failures.await_count == 2
    asked.assert_not_awaited()


async def test_password_and_code_reach_keystone_together_and_open_a_session(sf, monkeypatch):
    secret, _ = await _enrol(sf)
    enforce = AsyncMock(wraps=enrolment.ensure_enforced)
    monkeypatch.setattr(enrolment, "ensure_enforced", enforce)
    code = _code(sf, secret)
    response = await _password(sf, code=code)
    assert response.status_code == 200, response.text
    assert sf.passcodes == [code]
    assert len(await _sessions()) == 1
    enforce.assert_awaited_once_with(USER)
    assert "second_factor_passed" not in response.json()

    # Keystone would take the same code again; Afterglow does not.
    replay = await _password(sf, code=code)
    assert (replay.status_code, replay.json()["code"]) == (403, "second_factor_invalid")
    _no_session(replay)
    assert sf.passcodes == [code]


async def test_next_step_code_is_accepted_although_keystone_refuses_it(sf):
    secret, _ = await _enrol(sf)
    ahead = _code(sf, secret, skew=1)
    response = await _password(sf, code=ahead)
    assert response.status_code == 200, response.text
    # Keystone got the code of its own current step, not the one the person typed.
    assert sf.passcodes == [_code(sf, secret)] and ahead not in sf.passcodes


async def test_keystone_clock_one_step_behind_is_retried_with_the_previous_step(sf):
    secret, _ = await _enrol(sf)
    sf.keystone_behind = 1
    response = await _password(sf, code=_code(sf, secret))
    assert response.status_code == 200, response.text
    assert sf.passcodes == [_code(sf, secret), _code(sf, secret, skew=-1)]


async def test_keystone_refusing_the_factor_is_unavailable_not_a_wrong_password(sf):
    secret, _ = await _enrol(sf)
    sf.keystone_behind = 5
    response = await _password(sf, code=_code(sf, secret))
    assert (response.status_code, response.json()["code"]) == (503, "second_factor_unavailable")
    _no_session(response)
    assert await _sessions() == []
    sf.native.failures.assert_not_awaited()


async def test_recovery_code_logs_in_once_through_a_computed_passcode(sf):
    secret, codes = await _enrol(sf)
    response = await _password(sf, code=codes[0])
    assert response.status_code == 200, response.text
    assert sf.passcodes == [_code(sf, secret)]
    again = await _password(sf, code=codes[0])
    assert (again.status_code, again.json()["code"]) == (403, "second_factor_invalid")
    assert len(sf.passcodes) == 1


async def test_wrong_codes_use_the_shared_budget(sf):
    secret, _ = await _enrol(sf)
    wrong = await _password(sf, code="000000" if _code(sf, secret) != "000000" else "111111")
    assert (wrong.status_code, wrong.json()["code"]) == (403, "second_factor_invalid")
    await _exhaust_budget()
    limited = await _password(sf, code=_code(sf, secret))
    assert (limited.status_code, limited.json()["code"]) == (429, "second_factor_limited")
    _no_session(limited)
    assert sf.passcodes == [] and await _sessions() == []


async def test_keystone_without_totp_refuses_the_login_and_revokes_the_password_token(sf):
    secret, _ = await _enrol(sf)
    sf.totp_loaded = False
    response = await _password(sf, code=_code(sf, secret))
    assert (response.status_code, response.json()["code"]) == (503, "second_factor_not_ready")
    _no_session(response)
    assert _revoked(sf) == [f"native:{USER}:"]
    assert await _sessions() == [] and sf.passcodes == []


async def test_stale_ready_answer_is_not_trusted_when_the_password_alone_got_a_token(sf):
    secret, _ = await _enrol(sf)
    assert await enrolment.ready() is True
    sf.totp_loaded = False
    response = await _password(sf, code=_code(sf, secret))
    assert (response.status_code, response.json()["code"]) == (503, "second_factor_not_ready")


async def test_missing_rules_are_repaired_at_login_and_the_token_is_revoked(sf):
    secret, _ = await _enrol(sf)
    sf.ks.options[USER] = {}
    response = await _password(sf)
    assert (response.status_code, response.json()["code"]) == (401, "second_factor_required")
    assert _revoked(sf) == [f"native:{USER}:"]
    assert (await enrolment.status(USER))["enforced"] is True
    assert (await _password(sf, code=_code(sf, secret))).status_code == 200


@pytest.mark.parametrize("broken", ["redis", "sql", "keystone"])
async def test_storage_failures_refuse_the_login(sf, monkeypatch, broken):
    secret, _ = await _enrol(sf)
    if broken == "redis":
        sf.redis_down = True
    elif broken == "sql":

        def no_storage():
            raise svc.DomainAuthUnavailable("Login policy storage is unavailable")

        monkeypatch.setattr(svc, "_factory", no_storage)
    else:
        sf.ks.fail = {"users.get", "credentials.get"}
    response = await _password(sf, code=_code(sf, secret))
    assert response.status_code == 503, response.text
    _no_session(response)
    assert sf.passcodes == [] and await _sessions() == []


async def test_foreign_keystone_rules_never_become_a_session(sf):
    sf.ks.options[USER] = {"multi_factor_auth_enabled": True, "multi_factor_auth_rules": [["password", "custom"]]}
    response = await _password(sf, code="123456")
    assert (response.status_code, response.json()["code"]) == (503, "second_factor_unavailable")
    assert await _sessions() == []


# ── system administrator without a factor ───────────────────────────────────


async def test_administrator_without_a_factor_gets_only_an_enrolment_ticket(sf):
    sf.admins = {USER}
    wrong = await _password(sf, password="wrong")
    assert (wrong.status_code, wrong.json()) == (401, {"detail": "인증 실패"})

    sf.client.cookies.clear()
    response = await _password(sf)
    assert (response.status_code, response.json()["code"]) == (403, "second_factor_enrolment_required")
    _no_session(response)
    assert await _sessions() == [] and _revoked(sf) == [f"native:{USER}:"]
    ticket = response.json()["enrolment_ticket"]
    cookie = response.headers["set-cookie"]
    assert svc.STATE_COOKIE in cookie and "HttpOnly" in cookie and f"Path={svc.STATE_COOKIE_PATH}" in cookie
    binding = response.cookies[svc.STATE_COOKIE]

    # The ticket is no login ticket and no other browser can use it.
    _browser(sf, binding)
    as_login = await sf.client.post(STEP, json={"ticket": ticket, "code": "123456"})
    assert (as_login.status_code, as_login.json()["code"]) == (401, "second_factor_ticket_invalid")
    _browser(sf, "other-browser")
    stolen = await sf.client.post(ENROL, json={"ticket": ticket})
    assert (stolen.status_code, stolen.json()["code"]) == (401, "second_factor_ticket_invalid")

    _browser(sf, binding)
    begun = await sf.client.post(ENROL, json={"ticket": ticket})
    assert begun.status_code == 200, begun.text
    secret = begun.json()["secret"]
    bad = await sf.client.post(ENROL + "/confirm", json={"ticket": ticket, "code": "000000"})
    assert (bad.status_code, bad.json()["code"]) == (403, "second_factor_invalid")
    done = await sf.client.post(ENROL + "/confirm", json={"ticket": ticket, "code": _code(sf, secret)})
    assert done.status_code == 200, done.text
    assert len(done.json()["recovery_codes"]) == 10 and done.json()["login_required"] is True
    _no_session(done)
    assert await _sessions() == [] and sf.ended == [USER]

    _browser(sf, binding)
    spent = await sf.client.post(ENROL, json={"ticket": ticket})
    assert (spent.status_code, spent.json()["code"]) == (401, "second_factor_ticket_invalid")

    _tick(sf)
    assert (await _password(sf)).json()["code"] == "second_factor_required"
    assert (await _password(sf, code=_code(sf, secret))).status_code == 200


async def test_administrator_from_a_provider_gets_only_an_enrolment_ticket(sf):
    sf.admins = {USER}
    response = await _callback(sf)
    assert (response.status_code, response.json()["code"]) == (403, "second_factor_enrolment_required")
    _no_session(response)
    assert await _sessions() == [] and _revoked(sf) == [f"native:{USER}:"]
    begun = await sf.client.post(ENROL, json={"ticket": response.json()["enrolment_ticket"]})
    assert begun.status_code == 200 and begun.json()["secret"]


async def test_enrolment_ticket_cannot_be_issued_without_redis(sf):
    sf.admins = {USER}
    sf.redis_down = True
    response = await _password(sf)
    assert (response.status_code, response.json()["code"]) == (503, "second_factor_unavailable")
    assert await _sessions() == [] and _revoked(sf) == [f"native:{USER}:"]


# ── provider login ──────────────────────────────────────────────────────────


async def _challenge(sf):
    response = await _callback(sf)
    assert (response.status_code, response.json()["code"]) == (401, "second_factor_required"), response.text
    _no_session(response)
    assert response.json()["expires_in"] == login_step.LOGIN_TICKET_TTL_SECONDS
    return response.json()["second_factor_ticket"]


async def test_provider_login_waits_for_the_code_behind_a_one_use_ticket(sf, monkeypatch):
    secret, _ = await _enrol(sf)
    enforce = AsyncMock(wraps=enrolment.ensure_enforced)
    monkeypatch.setattr(enrolment, "ensure_enforced", enforce)
    ticket = await _challenge(sf)
    enforce.assert_awaited_once_with(USER)
    assert await _sessions() == [] and _revoked(sf) == []
    redis = await svc._redis()
    keys = [key async for key in redis.scan_iter("afterglow:second_factor:ticket:*")]
    assert len(keys) == 1 and 0 < await redis.ttl(keys[0]) <= login_step.LOGIN_TICKET_TTL_SECONDS
    assert f"native:{USER}:" not in await redis.get(keys[0]) and ticket not in keys[0]

    code = _code(sf, secret)
    response = await sf.client.post(STEP, json={"ticket": ticket, "code": code})
    assert response.status_code == 200, response.text
    assert response.json()["auth_method"] == "federated" and len(await _sessions()) == 1

    replay = await sf.client.post(STEP, json={"ticket": ticket, "code": code})
    assert (replay.status_code, replay.json()["code"]) == (401, "second_factor_ticket_invalid")
    # A new login cannot reuse the code either.
    _browser(sf, "browser-a")
    reused = await sf.client.post(STEP, json={"ticket": await _challenge(sf), "code": code})
    assert (reused.status_code, reused.json()["code"]) == (403, "second_factor_invalid")
    assert len(await _sessions()) == 1


async def test_wrong_code_spends_the_ticket_and_returns_the_next_one(sf):
    secret, codes = await _enrol(sf)
    first = await _challenge(sf)
    wrong = await sf.client.post(STEP, json={"ticket": first, "code": "000000"})
    assert (wrong.status_code, wrong.json()["code"]) == (403, "second_factor_invalid")
    _no_session(wrong)
    second = wrong.json()["second_factor_ticket"]
    assert second != first and _revoked(sf) == []
    dead = await sf.client.post(STEP, json={"ticket": first, "code": _code(sf, secret)})
    assert dead.json()["code"] == "second_factor_ticket_invalid"
    _browser(sf, "browser-a")
    # A recovery code is redeemed directly on this path.
    response = await sf.client.post(STEP, json={"ticket": second, "code": codes[3]})
    assert response.status_code == 200, response.text
    assert sf.passcodes == []


async def test_another_browser_cannot_use_the_ticket_and_ends_the_login(sf):
    secret, _ = await _enrol(sf)
    ticket = await _challenge(sf)
    _browser(sf, "browser-b")
    stolen = await sf.client.post(STEP, json={"ticket": ticket, "code": _code(sf, secret)})
    assert (stolen.status_code, stolen.json()["code"]) == (401, "second_factor_ticket_invalid")
    assert _revoked(sf) == [f"native:{USER}:"]
    _browser(sf, "browser-a")
    owner = await sf.client.post(STEP, json={"ticket": ticket, "code": _code(sf, secret)})
    assert owner.json()["code"] == "second_factor_ticket_invalid"
    assert await _sessions() == []


async def test_expired_ticket_is_refused(sf):
    secret, _ = await _enrol(sf)
    ticket = await _challenge(sf)
    redis = await svc._redis()
    for key in [key async for key in redis.scan_iter("afterglow:second_factor:ticket:*")]:
        await redis.delete(key)  # what Redis does when the five minutes are over
    response = await sf.client.post(STEP, json={"ticket": ticket, "code": _code(sf, secret)})
    assert (response.status_code, response.json()["code"]) == (401, "second_factor_ticket_invalid")
    assert await _sessions() == []


async def test_concurrent_use_of_one_ticket_opens_one_session(sf):
    secret, _ = await _enrol(sf)
    ticket = await _challenge(sf)
    body = {"ticket": ticket, "code": _code(sf, secret)}
    responses = await asyncio.gather(*(sf.client.post(STEP, json=body) for _ in range(4)))
    assert sorted(response.status_code for response in responses) == [200, 401, 401, 401]
    assert len(await _sessions()) == 1


async def test_budget_failure_ends_the_provider_login(sf):
    secret, _ = await _enrol(sf)
    ticket = await _challenge(sf)
    await _exhaust_budget()
    response = await sf.client.post(STEP, json={"ticket": ticket, "code": _code(sf, secret)})
    assert (response.status_code, response.json()["code"]) == (429, "second_factor_limited")
    assert "second_factor_ticket" not in response.json()
    assert _revoked(sf) == [f"native:{USER}:"] and await _sessions() == []


@pytest.mark.parametrize("broken", ["redis", "not_ready", "keystone"])
async def test_provider_login_fails_closed_and_revokes_the_token(sf, broken):
    await _enrol(sf)
    if broken == "redis":
        sf.redis_down = True
    elif broken == "not_ready":
        sf.totp_loaded = False
        enrolment._ready_cache = None
    else:
        sf.ks.fail = {"users.get"}
    response = await _callback(sf)
    assert response.status_code == 503, response.text
    assert response.json()["code"] == (
        "second_factor_not_ready" if broken == "not_ready" else "second_factor_unavailable"
    )
    _no_session(response)
    assert _revoked(sf) == [f"native:{USER}:"] and await _sessions() == []


async def test_factor_removed_while_the_ticket_waits_restarts_the_login(sf):
    secret, _ = await _enrol(sf)
    ticket = await _challenge(sf)
    await enrolment.admin_reset("root", USER)
    response = await sf.client.post(STEP, json={"ticket": ticket, "code": _code(sf, secret)})
    assert (response.status_code, response.json()["code"]) == (401, "second_factor_ticket_invalid")
    assert _revoked(sf) == [f"native:{USER}:"] and await _sessions() == []


# ── sessions, logs, readiness, recovery ─────────────────────────────────────


async def test_factor_changes_end_every_session_of_the_user(sf):
    assert (await _password(sf)).status_code == 200
    assert len(await _sessions()) == 1
    secret = (await enrolment.begin(USER, "someone"))["secret"]
    await enrolment.confirm(USER, _code(sf, secret))
    assert sf.ended == [USER] and await _sessions() == []

    _tick(sf)
    assert (await _password(sf, code=_code(sf, secret))).status_code == 200
    _tick(sf)
    await enrolment.disable(USER, _code(sf, secret))
    assert sf.ended == [USER, USER] and await _sessions() == []

    assert (await _password(sf)).status_code == 200
    await enrolment.admin_reset("root", USER)
    assert sf.ended == [USER, USER, USER] and await _sessions() == []


async def test_session_store_failure_does_not_lose_the_recovery_codes(sf, monkeypatch):
    monkeypatch.setattr(session_store, "revoke_user_sessions", AsyncMock(side_effect=ConnectionError("down")))
    secret = (await enrolment.begin(USER, "someone"))["secret"]
    assert len(await enrolment.confirm(USER, _code(sf, secret))) == 10


async def test_nothing_secret_reaches_logs_or_activity_records(sf, caplog):
    caplog.set_level(logging.DEBUG)
    secret, codes = await _enrol(sf)
    used = [_code(sf, secret), codes[0], "000000"]
    ticket = await _challenge(sf)
    wrong = await sf.client.post(STEP, json={"ticket": ticket, "code": used[2]})
    next_ticket = wrong.json()["second_factor_ticket"]
    assert (await sf.client.post(STEP, json={"ticket": next_ticket, "code": used[0]})).status_code == 200
    assert (await _password(sf, code=used[1])).status_code == 200
    sf.keystone_behind = 9
    _tick(sf)
    used.append(_code(sf, secret))
    assert (await _password(sf, code=used[3])).status_code == 503
    recorded = caplog.text + repr(sf.activity.await_args_list)
    for value in [secret, ticket, next_ticket, *used, *codes, *sf.passcodes, "receipt-value"]:
        assert value not in recorded
    assert f'"password": "{PASSWORD}"' not in recorded and f"password='{PASSWORD}'" not in recorded


class _Client:
    def __init__(self, answer):
        self.answer = answer
        self.posts = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, json):
        self.posts.append((url, json))
        if isinstance(self.answer, Exception):
            raise self.answer
        status, message = self.answer
        return SimpleNamespace(status_code=status, json=lambda: {"error": {"code": status, "message": message}})


@pytest.mark.parametrize(
    "answer,expected",
    [
        ((400, "Invalid input for field 'user'"), True),
        ((401, "The request you have made requires authentication."), True),
        ((401, "Attempted to authenticate with an unsupported method."), False),
        ((401, ""), False),
        ((500, "error"), False),
        ((201, "created"), False),
        (ConnectionError("down"), False),
    ],
)
async def test_readiness_probe_and_its_short_cache(monkeypatch, answer, expected):
    client = _Client(answer)
    monkeypatch.setattr(svc, "_keystone_client", lambda: client)
    monkeypatch.setattr(svc, "get_settings", lambda: SimpleNamespace(os_auth_url="http://ks/v3", totp_enabled=True))
    monkeypatch.setattr(enrolment, "_ready_cache", None)
    assert await enrolment.ready() is expected
    assert await enrolment.ready() is expected
    assert client.posts == [("http://ks/v3/auth/tokens", {"auth": {"identity": {"methods": ["totp"], "totp": {}}}})]
    assert await enrolment.ready(fresh=True) is expected and len(client.posts) == 2
    if not expected:
        with pytest.raises(svc.DomainAuthUnavailable) as refused:
            await enrolment.require_ready()
        assert (refused.value.status_code, refused.value.code) == (503, "second_factor_not_ready")


async def test_enrolment_is_refused_until_keystone_is_ready(sf):
    sf.totp_loaded = False
    for attempt in (enrolment.begin(USER, "someone"), enrolment.confirm(USER, "123456")):
        with pytest.raises(svc.DomainAuthUnavailable) as refused:
            await attempt
        assert refused.value.code == "second_factor_not_ready"
    assert sf.ks.calls == []
    assert (await enrolment.status(USER))["ready"] is False


async def test_host_recovery_script_removes_one_factor(sf, monkeypatch, capsys):
    from scripts import reset_second_factor as script

    secret, _ = await _enrol(sf)
    assert (await _password(sf, code=_code(sf, secret))).status_code == 200
    monkeypatch.setattr("app.database.init_db", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.database.close_db", AsyncMock())
    monkeypatch.setattr("app.config.get_settings", lambda: SimpleNamespace(database_url="sqlite://"))
    sf.settings.totp_enabled = False
    await script.reset(USER)
    sf.settings.totp_enabled = True
    assert await second_factor.requirement(USER, "password") == "not_required"
    assert sf.ks.options[USER] == {} and sf.ks.items == {} and await _sessions() == []
    assert (await _password(sf)).status_code == 200

    def failing(coroutine):
        coroutine.close()
        raise RuntimeError(f"keystone said {secret}")

    monkeypatch.setattr(script.asyncio, "run", failing)
    monkeypatch.setattr(script.sys, "argv", ["reset_second_factor.py", "--user-id", USER])
    assert script.main() == 1
    assert secret not in capsys.readouterr().out


# ── authenticated account changes ──────────────────────────────────────────


@pytest.fixture(params=["password", "email"])
def change(sf, monkeypatch, request):
    method = request.param
    is_password = method == "password"
    path = "/api/v1/profile/password" if is_password else "/api/v1/auth/email/changes"
    body = {"current_password": PASSWORD} | (
        {"new_password": "replacement-123"} if is_password else {"email": "new@example.test"}
    )
    user = sf.native.user_rows[USER]
    actor = {"user_id": USER, "username": USER, "identity_domain_id": user.domain_id}
    post = Mock(return_value=SimpleNamespace(status_code=204))
    issue = AsyncMock()
    factory = keystone.native_transport.create_session

    def session(**kwargs):
        result = factory(**kwargs)
        result.post = post
        return result

    @asynccontextmanager
    async def iam_write():
        yield SimpleNamespace(assert_owned=AsyncMock()), row(users=row(get=lambda uid: sf.native.user_rows[uid])), None

    async def send(**fields):
        return await sf.client.post(path, json=body | fields)

    monkeypatch.setitem(app.dependency_overrides, get_token_info, lambda: actor)
    monkeypatch.setitem(app.dependency_overrides, get_session, lambda: SimpleNamespace(rollback=AsyncMock()))
    monkeypatch.setattr(keystone.native_transport, "create_session", session)
    monkeypatch.setattr(keystone, "revoke_token", Mock())
    monkeypatch.setattr(domain_iam, "_iam_write", iam_write)
    monkeypatch.setattr(domain_iam, "password_policy", AsyncMock(side_effect=lambda home, email, **kwargs: email))
    for name in ("recovery_enabled", "_eligible", "_address_allowed"):
        monkeypatch.setattr(account_recovery, name, AsyncMock(return_value=True))
    monkeypatch.setattr(account_recovery, "_unique", AsyncMock())
    monkeypatch.setattr(account_recovery, "_issue", issue)
    return SimpleNamespace(
        send=send,
        success=200 if is_password else 202,
        rejected={"detail": "password_current_invalid"} if is_password else {"detail": {"code": "password_rejected"}},
        write=post if is_password else issue,
        revoked=lambda: _revoked(sf) + [call.args[0] for call in keystone.revoke_token.call_args_list],
    )


async def test_change_challenge_wrong_valid_and_replayed_code(sf, change):
    secret, _ = await _enrol(sf)
    code = _code(sf, secret)
    response = await change.send()
    assert (response.status_code, response.json()["code"]) == (401, "second_factor_required")
    assert set(response.json()) == {"detail", "code"}
    response = await change.send(code="xxxxxx")
    assert (response.status_code, response.json()["code"]) == (403, "second_factor_invalid")
    change.write.assert_not_called()
    assert sf.passcodes == [] and change.revoked() == []
    assert (await change.send(code=code)).status_code == change.success
    assert sf.passcodes == [code] and change.revoked() == [f"native:{USER}:"]
    response = await change.send(code=code)
    assert (response.status_code, response.json()["code"]) == (403, "second_factor_invalid")
    change.write.assert_called_once()
    assert sf.passcodes == [code]


async def test_change_recovery_code_is_single_use(sf, change):
    secret, codes = await _enrol(sf)
    assert (await change.send(code=codes[0])).status_code == change.success
    assert sf.passcodes == [_code(sf, secret)]
    assert change.revoked() == [f"native:{USER}:"]
    response = await change.send(code=codes[0])
    assert (response.status_code, response.json()["code"]) == (403, "second_factor_invalid")
    change.write.assert_called_once()


async def test_change_wrong_password_does_not_consult_second_factor(sf, change, monkeypatch):
    await _enrol(sf)
    requirement = AsyncMock(side_effect=AssertionError("first factor was not proven"))
    spend = AsyncMock(side_effect=AssertionError("must not spend a code"))
    monkeypatch.setattr(second_factor, "requirement", requirement)
    monkeypatch.setattr(second_factor, "spend_attempt", spend)
    response = await change.send(current_password="wrong", code="123456")
    assert (response.status_code, response.json()) == (401, change.rejected)
    requirement.assert_not_awaited()
    spend.assert_not_awaited()
    change.write.assert_not_called()


async def test_change_attempt_budget(sf, change):
    secret, _ = await _enrol(sf)
    await _exhaust_budget()
    response = await change.send(code=_code(sf, secret))
    assert (response.status_code, response.json()["code"]) == (429, "second_factor_limited")
    assert sf.passcodes == []
    change.write.assert_not_called()


@pytest.mark.parametrize("outage", ["redis", "native", "policy", "implicit_first_factor"])
async def test_change_outages_fail_closed(sf, change, monkeypatch, outage):
    secret, _ = await _enrol(sf)
    code = _code(sf, secret)
    if outage == "redis":
        sf.redis_down = True
    elif outage == "native":
        # The native provider rejects both steps after the locally valid code.
        sf.keystone_behind = 8
    elif outage == "policy":
        sf.totp_loaded = False  # Keystone issued a first-factor-only proof.
        monkeypatch.setattr(second_factor, "requirement", AsyncMock(side_effect=ConnectionError("policy unavailable")))
    else:
        sf.totp_loaded = False
    response = await change.send(code=code)
    expected = "second_factor_not_ready" if outage == "implicit_first_factor" else "second_factor_unavailable"
    assert (response.status_code, response.json()["code"]) == (503, expected)
    assert change.revoked() == ([f"native:{USER}:"] if outage in {"policy", "implicit_first_factor"} else [])
    change.write.assert_not_called()


async def test_change_admin_must_enrol_without_issuing_a_ticket(sf, change):
    sf.admins.add(USER)
    response = await change.send()
    assert (response.status_code, response.json()["code"]) == (403, "second_factor_enrolment_required")
    assert set(response.json()) == {"detail", "code"}
    assert change.revoked() == [f"native:{USER}:"]
    change.write.assert_not_called()


async def test_change_unexpected_first_factor_proof_is_revoked_before_challenge(sf, change, monkeypatch):
    await _enrol(sf)
    # The method is loaded, but Keystone fails to enforce the user's rule for this exchange.
    wrong_proof = keystone.v3.Password.__bases__[0]
    monkeypatch.setattr(keystone.v3, "Password", wrong_proof)
    response = await change.send()
    assert (response.status_code, response.json()["code"]) == (401, "second_factor_required")
    assert change.revoked() == [f"native:{USER}:"]
    change.write.assert_not_called()


async def test_change_feature_off_retains_native_behavior(sf, change, monkeypatch):
    await _enrol_while_on(sf)
    requirement = AsyncMock(side_effect=AssertionError("feature is disabled"))
    monkeypatch.setattr(second_factor, "requirement", requirement)
    response = await change.send(code="123456")
    assert response.status_code == 503  # Native receipt is not a browser challenge when disabled.
    assert "second_factor" not in response.text
    change.write.assert_not_called()
    sf.totp_loaded = False
    assert (await change.send(code="123456")).status_code == change.success
    assert sf.passcodes == []
    requirement.assert_not_awaited()
    change.write.assert_called_once()
    assert change.revoked() == ([] if change.success == 200 else [f"native:{USER}:"])


@pytest.mark.parametrize("code", ["zxqv", "x" * 65])
async def test_change_code_length_does_not_echo_input(change, code):
    current = "sensitive-input-test-value"
    response = await change.send(current_password=current, code=code)
    assert response.status_code == 422
    assert code not in response.text and current not in response.text
    change.write.assert_not_called()


async def test_provider_second_factor_disabled_hides_ticket_errors(sf):
    sf.settings.totp_enabled = False
    sf.redis_down = True
    response = await sf.client.post(STEP, json={"ticket": "expired-ticket-" * 2, "code": "123456"})
    assert (response.status_code, response.json()["code"]) == (403, "second_factor_disabled")
    _no_session(response)


async def test_provider_second_factor_disabled_revokes_an_outstanding_proof(sf):
    secret, _ = await _enrol(sf)
    ticket = await _challenge(sf)
    sf.settings.totp_enabled = False
    response = await sf.client.post(STEP, json={"ticket": ticket, "code": _code(sf, secret)})
    assert (response.status_code, response.json()["code"]) == (403, "second_factor_disabled")
    assert _revoked(sf) == [f"native:{USER}:"]
    _no_session(response)
