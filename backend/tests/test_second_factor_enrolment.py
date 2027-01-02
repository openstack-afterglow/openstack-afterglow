"""TOTP enrolment, removal and administrator reset: service crash points and the HTTP API."""

from __future__ import annotations

import asyncio
import itertools
import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import fakeredis.aioredis
import pytest
from httpx import ASGITransport, AsyncClient
from keystoneauth1.exceptions import NotFound
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api import deps
from app.api.identity import second_factor as api
from app.main import app
from app.models.second_factor_policy import SecondFactorPolicy
from app.models.totp import UserTotpFactor
from app.services import backup_system_account, second_factor, totp
from app.services import domain_auth as svc
from app.services import keystone as identity
from app.services import second_factor_enrolment as enrolment

NOW = 1_800_000_000
USER = "person"
BASE = "/api/v1/profile/second-factor"


class FakeKeystone:
    """The two Keystone APIs the feature uses, with a failure switch per call."""

    def __init__(self):
        self.options: dict[str, dict] = {}
        self.items: dict[str, SimpleNamespace] = {}
        self.fail: set[str] = set()
        self.calls: list[str] = []
        self._ids = itertools.count(1)
        self.users = SimpleNamespace(get=self._user, update=self._update)
        self.credentials = SimpleNamespace(list=self._list, create=self._create, get=self._get, delete=self._delete)

    def _call(self, name, detail=""):
        self.calls.append(name)
        if name in self.fail:
            # Like the real client, the error text repeats what was sent.
            raise RuntimeError(f"{name} failed: {detail}")

    def _user(self, user_id):
        self._call("users.get")
        return SimpleNamespace(id=user_id, options=dict(self.options.get(user_id, {})))

    def _update(self, user_id, *, options):
        self._call("users.update")
        merged = {**self.options.get(user_id, {}), **options}
        self.options[user_id] = {key: value for key, value in merged.items() if value is not None}

    def _list(self, *, user_id, type):
        self._call("credentials.list")
        return [item for item in self.items.values() if item.user_id == user_id and item.type == type]

    def _create(self, *, user, type, blob):
        self._call("credentials.create", blob)
        item = SimpleNamespace(id=f"cred-{next(self._ids)}", user_id=user, type=type, blob=blob)
        self.items[item.id] = item
        return item

    def _get(self, item_id):
        self._call("credentials.get")
        if item_id not in self.items:
            raise NotFound()
        return self.items[item_id]

    def _delete(self, item_id):
        self._call("credentials.delete")
        if self.items.pop(item_id, None) is None:
            raise NotFound()


@pytest.fixture
async def env(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'totp.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(UserTotpFactor.__table__.create)
        await conn.run_sync(SecondFactorPolicy.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    state = SimpleNamespace(
        factory=factory,
        clock=NOW,
        settings=SimpleNamespace(totp_enabled=True),
        admins={"root", "root2"},
        ks=FakeKeystone(),
        records=[],
        live_user=USER,
        ready=True,
        ended=[],
    )

    async def get_redis():
        return redis

    async def managed_user_id():
        return "backup-account"

    async def record(**fields):
        state.records.append(fields)

    def validate_token(token, project_id=""):
        if state.live_user is None:
            raise RuntimeError("token revoked")
        return {"user_id": state.live_user}

    async def probe():
        return state.ready

    async def revoke_user_sessions(user_id, **kwargs):
        state.ended.append(user_id)
        return 1

    monkeypatch.setattr(enrolment, "_probe", probe)
    monkeypatch.setattr(enrolment, "_ready_cache", None)
    monkeypatch.setattr("app.services.session_store.revoke_user_sessions", revoke_user_sessions)
    monkeypatch.setattr(svc, "_factory", lambda: factory)
    monkeypatch.setattr(svc, "_redis", get_redis)
    monkeypatch.setattr(svc, "get_settings", lambda: state.settings)
    monkeypatch.setattr(totp, "time", SimpleNamespace(time=lambda: state.clock))
    monkeypatch.setattr(identity, "service_user_id", lambda: "afterglow-service")
    monkeypatch.setattr(identity, "_is_system_admin", lambda user_id: user_id in state.admins)
    monkeypatch.setattr(identity, "validate_token", validate_token)
    monkeypatch.setattr(backup_system_account, "managed_user_id", managed_user_id)
    monkeypatch.setattr(enrolment, "_keystone", lambda: state.ks)
    monkeypatch.setattr(api.activity, "record", record)
    yield state
    await engine.dispose()


async def _set_policy(env, scope):
    async with env.factory.begin() as session:
        session.add(
            SecondFactorPolicy(id=1, scope=scope, revision=1, updated_by_user_id="root", updated_at=datetime.now(UTC))
        )


def _code(env, secret, skew=0):
    return totp.code_at_step(secret, totp.time_step(env.clock) + skew)


def _tick(env, steps=2):
    env.clock += steps * totp.PERIOD_SECONDS


async def _row(env, user_id=USER):
    async with env.factory() as session:
        return (
            await session.execute(select(UserTotpFactor).where(UserTotpFactor.user_id == user_id))
        ).scalar_one_or_none()


async def _enrol(env, user_id=USER):
    secret = (await enrolment.begin(user_id, "someone"))["secret"]
    codes = await enrolment.confirm(user_id, _code(env, secret))
    _tick(env)
    return secret, codes


async def _code_error(awaitable) -> str:
    with pytest.raises(svc.DomainAuthError) as caught:
        await awaitable
    return caught.value.code


# ── service: success and the stores ─────────────────────────────────────────


async def test_enrolment_writes_credential_row_and_rules_and_keeps_other_options(env):
    env.ks.options[USER] = {"ignore_lockout_failure_attempts": True}
    started = await enrolment.begin(USER, "someone")
    assert started["otpauth_uri"].startswith("otpauth://totp/Afterglow:someone?secret=" + started["secret"])
    assert (await enrolment.status(USER))["state"] == "pending"
    assert env.ks.items == {} and "users.update" not in env.ks.calls

    codes = await enrolment.confirm(USER, _code(env, started["secret"]))

    row = await _row(env)
    assert len(codes) == totp.RECOVERY_CODE_COUNT and row.state == "active" and row.sealed_secret is None
    assert [(item.id, item.blob) for item in env.ks.items.values()] == [(row.credential_id, started["secret"])]
    assert env.ks.options[USER] == {
        "ignore_lockout_failure_attempts": True,
        "multi_factor_auth_enabled": True,
        "multi_factor_auth_rules": [["password", "totp"], ["mapped"], ["openid"], ["application_credential"]],
    }
    assert await enrolment.status(USER) == {
        "state": "active",
        "required": False,
        "ready": True,
        "enforced": True,
        "operator_rules": False,
        "stray_credentials": 0,
        "recovery_codes_remaining": 10,
    }
    assert await enrolment.active_secret(USER) == started["secret"]
    assert await second_factor.requirement(USER, "password") == "required"


async def test_switch_off_refuses_everything_and_writes_nothing(env):
    env.settings.totp_enabled = False
    for call in (
        enrolment.status(USER),
        enrolment.begin(USER, "someone"),
        enrolment.confirm(USER, "123456"),
        enrolment.disable(USER, "123456"),
        enrolment.regenerate_recovery_codes(USER, "123456"),
        enrolment.ensure_enforced(USER),
        enrolment.admin_reset("root", USER),
    ):
        assert await _code_error(call) == "second_factor_disabled"
    assert await _row(env) is None and env.ks.calls == []


async def test_wrong_and_replayed_codes_change_nothing(env):
    secret = (await enrolment.begin(USER, "someone"))["secret"]
    assert await _code_error(enrolment.confirm(USER, "000000")) == "second_factor_invalid"
    assert env.ks.items == {} and (await _row(env)).state == "pending"

    used = _code(env, secret)
    await enrolment.confirm(USER, used)
    # The confirming code is spent: it cannot also remove the factor or mint recovery codes.
    assert await _code_error(enrolment.disable(USER, used)) == "second_factor_invalid"
    assert await _code_error(enrolment.regenerate_recovery_codes(USER, used)) == "second_factor_invalid"
    assert (await _row(env)).state == "active" and len(env.ks.items) == 1


async def test_expired_setup_is_refused_before_keystone_is_touched(env):
    secret = (await enrolment.begin(USER, "someone"))["secret"]
    async with env.factory() as session:
        await session.execute(
            update(UserTotpFactor).values(created_at=datetime.now(UTC) - second_factor.PENDING_TTL - timedelta(1))
        )
        await session.commit()
    assert await _code_error(enrolment.confirm(USER, _code(env, secret))) == "second_factor_setup_expired"
    assert env.ks.items == {} and USER not in env.ks.options


async def test_attempt_budget_limits_confirm_and_fails_closed(env, monkeypatch):
    await enrolment.begin(USER, "someone")
    for _ in range(second_factor.ATTEMPT_LIMIT):
        assert await _code_error(enrolment.confirm(USER, "000000")) == "second_factor_invalid"
    assert await _code_error(enrolment.confirm(USER, "000000")) == "second_factor_limited"

    async def no_redis():
        raise ConnectionError("redis is down")

    monkeypatch.setattr(svc, "_redis", no_redis)
    assert await _code_error(enrolment.confirm(USER, "000000")) == "second_factor_unavailable"


async def test_concurrent_confirms_leave_one_factor_and_one_credential(env):
    secret = (await enrolment.begin(USER, "someone"))["secret"]
    code = _code(env, secret)
    results = await asyncio.gather(*(enrolment.confirm(USER, code) for _ in range(4)), return_exceptions=True)

    winners = [result for result in results if isinstance(result, list)]
    losers = [result for result in results if not isinstance(result, list)]
    assert len(winners) == 1
    assert {type(loser) for loser in losers} == {svc.DomainAuthConflict}
    assert list(env.ks.items) == [(await _row(env)).credential_id]
    assert (await enrolment.status(USER))["enforced"] is True


async def test_losing_confirm_keeps_the_credential_the_winner_activated(env, monkeypatch):
    secret = (await enrolment.begin(USER, "someone"))["secret"]
    code = _code(env, secret)
    activate = second_factor.activate

    async def overtaken(user_id, confirmed, credential_id):
        # Another confirm finds the credential this call created and activates it first.
        await activate(user_id, confirmed, credential_id)
        return await activate(user_id, confirmed, credential_id)

    monkeypatch.setattr(second_factor, "activate", overtaken)
    with pytest.raises(svc.DomainAuthConflict):
        await enrolment.confirm(USER, code)
    assert list(env.ks.items) == [(await _row(env)).credential_id]


async def test_service_accounts_cannot_enrol(env):
    assert await _code_error(enrolment.begin("afterglow-service", "svc")) == "second_factor_exempt"
    assert await _code_error(enrolment.begin("backup-account", "svc")) == "second_factor_exempt"
    assert await _row(env, "afterglow-service") is None


# ── service: crash points of confirm ────────────────────────────────────────


async def test_crash_while_creating_the_credential_leaves_a_retryable_setup(env):
    secret = (await enrolment.begin(USER, "someone"))["secret"]
    env.ks.fail = {"credentials.create"}
    with pytest.raises(svc.DomainAuthUnavailable) as caught:
        await enrolment.confirm(USER, _code(env, secret))
    assert secret not in str(caught.value) and caught.value.__cause__ is None
    assert (await _row(env)).state == "pending" and env.ks.items == {} and USER not in env.ks.options

    env.ks.fail = set()
    assert len(await enrolment.confirm(USER, _code(env, secret))) == 10
    assert (await enrolment.status(USER))["enforced"] is True


async def test_crash_after_the_credential_reuses_it_and_a_new_setup_removes_it(env, monkeypatch):
    secret = (await enrolment.begin(USER, "someone"))["secret"]
    activate = second_factor.activate

    async def sql_down(*args):
        raise svc.DomainAuthUnavailable("storage", code="unavailable")

    monkeypatch.setattr(second_factor, "activate", sql_down)
    assert await _code_error(enrolment.confirm(USER, _code(env, secret))) == "unavailable"
    # Not locked out: no rules. Not silently active: the row is pending and the orphan is reported.
    orphan = next(iter(env.ks.items))
    assert USER not in env.ks.options and (await _row(env)).state == "pending"
    assert (await enrolment.status(USER))["stray_credentials"] == 1
    assert await second_factor.requirement(USER, "password") == "not_required"

    monkeypatch.setattr(second_factor, "activate", activate)
    await enrolment.confirm(USER, _code(env, secret))
    assert list(env.ks.items) == [orphan] and (await _row(env)).credential_id == orphan

    # The same orphan under a restarted setup (new secret) is deleted once that one is active.
    await enrolment.admin_reset("root", USER)
    env.ks.items["old"] = SimpleNamespace(id="old", user_id=USER, type="totp", blob=secret)
    _tick(env)
    await _enrol(env)
    assert list(env.ks.items) == [(await _row(env)).credential_id] and "old" not in env.ks.items


async def test_crash_before_the_rules_is_visible_and_repaired_by_confirming_again(env):
    secret = (await enrolment.begin(USER, "someone"))["secret"]
    env.ks.fail = {"users.update"}
    assert await _code_error(enrolment.confirm(USER, _code(env, secret))) == "second_factor_unavailable"

    # Active and asked for by Afterglow, but Keystone does not enforce it: visible.
    observed = await enrolment.status(USER)
    assert observed["state"] == "active" and observed["enforced"] is False
    assert await second_factor.requirement(USER, "password") == "required"
    first_hashes = (await _row(env)).recovery_code_hashes

    env.ks.fail = set()
    # The first code was spent by the interrupted attempt; the next one finishes the job.
    assert await _code_error(enrolment.confirm(USER, _code(env, secret))) == "second_factor_invalid"
    _tick(env)
    codes = await enrolment.confirm(USER, _code(env, secret))
    assert (await enrolment.status(USER))["enforced"] is True
    # The codes of the interrupted attempt were never shown and no longer work.
    row = await _row(env)
    assert row.recovery_code_hashes != first_hashes
    assert totp.match_recovery_code(USER, codes[0], row.recovery_code_hashes) is not None

    _tick(env)
    assert await _code_error(enrolment.confirm(USER, _code(env, secret))) == "second_factor_already_active"


async def test_login_path_repair_enforces_without_a_code_and_is_idempotent(env):
    secret = (await enrolment.begin(USER, "someone"))["secret"]
    env.ks.fail = {"users.update"}
    await _code_error(enrolment.confirm(USER, _code(env, secret)))
    env.ks.fail = set()

    await enrolment.ensure_enforced(USER)
    await enrolment.ensure_enforced(USER)
    assert (await enrolment.status(USER))["enforced"] is True
    assert env.ks.calls.count("users.update") == 2  # the failed one and one repair
    await enrolment.ensure_enforced("nobody")
    assert "nobody" not in env.ks.options


async def test_rules_are_never_written_when_the_recorded_credential_is_gone(env):
    secret = (await enrolment.begin(USER, "someone"))["secret"]
    env.ks.fail = {"users.update"}
    await _code_error(enrolment.confirm(USER, _code(env, secret)))
    env.ks.fail = set()
    env.ks.items.clear()
    assert await _code_error(enrolment.ensure_enforced(USER)) == "second_factor_credential_missing"
    assert USER not in env.ks.options


# ── service: operator rules ─────────────────────────────────────────────────


async def test_operator_rules_are_refused_and_left_alone(env):
    foreign = {"multi_factor_auth_enabled": True, "multi_factor_auth_rules": [["password", "custom"]]}
    env.ks.options[USER] = dict(foreign)
    assert await _code_error(enrolment.begin(USER, "someone")) == "second_factor_rules_conflict"
    assert await _row(env) is None

    # Rules that appear between begin and confirm stop the confirm before any write.
    env.ks.options[USER] = {}
    secret = (await enrolment.begin(USER, "someone"))["secret"]
    env.ks.options[USER] = dict(foreign)
    assert await _code_error(enrolment.confirm(USER, _code(env, secret))) == "second_factor_rules_conflict"
    assert env.ks.items == {} and (await _row(env)).state == "pending"
    assert (await enrolment.status(USER))["operator_rules"] is True

    assert await _code_error(enrolment.admin_reset("root", USER)) == "second_factor_rules_conflict"
    assert env.ks.options[USER] == foreign and await _row(env) is not None


# ── service: disable, recovery codes, reset ─────────────────────────────────


async def test_disable_needs_a_valid_code_and_removes_everything(env):
    env.ks.options[USER] = {"lock_password": False}
    secret, codes = await _enrol(env)
    assert await _code_error(enrolment.disable(USER, "000000")) == "second_factor_invalid"
    assert await _code_error(enrolment.disable(USER, "AAAA-AAAA-AAAA-AAAA")) == "second_factor_invalid"
    assert (await enrolment.status(USER))["enforced"] is True

    await enrolment.disable(USER, _code(env, secret))
    assert await _row(env) is None and env.ks.items == {} and env.ks.options[USER] == {"lock_password": False}

    _tick(env)
    _, codes = await _enrol(env)
    await enrolment.disable(USER, codes[3])
    assert await _row(env) is None and env.ks.items == {}
    assert await _code_error(enrolment.disable(USER, codes[3])) == "second_factor_not_enrolled"


@pytest.mark.parametrize("scope", ["none", "admins", "all"])
@pytest.mark.parametrize("user_id", ["root", USER])
async def test_disable_and_status_follow_the_policy(env, scope, user_id):
    await _set_policy(env, scope)
    secret, _ = await _enrol(env, user_id)
    required = scope == "all" or (scope == "admins" and user_id == "root")
    assert (await enrolment.status(user_id))["required"] is required
    if required:
        assert await _code_error(enrolment.disable(user_id, _code(env, secret))) == "second_factor_required_by_policy"
        assert (await enrolment.status(user_id))["state"] == "active"
    else:
        await enrolment.disable(user_id, _code(env, secret))
        assert (await enrolment.status(user_id))["state"] == "none"


async def test_service_accounts_are_not_marked_required(env):
    await _set_policy(env, "all")
    assert (await enrolment.status("backup-account"))["required"] is False


async def test_recovery_codes_are_replaced_only_for_a_valid_code(env):
    secret, old = await _enrol(env)
    assert await _code_error(enrolment.regenerate_recovery_codes(USER, "000000")) == "second_factor_invalid"
    new = await enrolment.regenerate_recovery_codes(USER, _code(env, secret))
    assert len(new) == 10 and not set(new) & set(old)
    assert await _code_error(second_factor.redeem_recovery_code(USER, old[0])) == "second_factor_invalid"
    assert await second_factor.redeem_recovery_code(USER, new[0]) == 9


async def test_removal_crash_points_never_leave_rules_without_a_credential(env, monkeypatch):
    secret, _ = await _enrol(env)

    # 1. Keystone refuses the rule change: nothing happened.
    env.ks.fail = {"users.update"}
    assert await _code_error(enrolment.admin_reset("root", USER)) == "second_factor_unavailable"
    assert (await _row(env)).state == "active" and len(env.ks.items) == 1
    env.ks.fail = set()
    assert (await enrolment.status(USER))["enforced"] is True

    # 2. Rules gone, SQL fails: still active and usable, visibly not enforced.
    storage = second_factor._storage
    calls = itertools.count()

    def flaky():
        if next(calls) == 0:
            raise svc.DomainAuthUnavailable("storage", code="unavailable")
        return storage()

    monkeypatch.setattr(second_factor, "_storage", flaky)
    assert await _code_error(enrolment.admin_reset("root", USER)) == "unavailable"
    observed = await enrolment.status(USER)
    assert observed["state"] == "active" and observed["enforced"] is False and len(env.ks.items) == 1
    await second_factor.verify_code(USER, await enrolment.active_secret(USER), _code(env, secret))

    # 3. Row gone, credential delete fails: an orphan that is reported and removable.
    env.ks.fail = {"credentials.delete"}
    assert await _code_error(enrolment.admin_reset("root", USER)) == "second_factor_unavailable"
    observed = await enrolment.status(USER)
    assert observed["state"] == "none" and observed["stray_credentials"] == 1
    assert "multi_factor_auth_rules" not in env.ks.options[USER]
    env.ks.fail = set()
    await enrolment.admin_reset("root", USER)
    assert env.ks.items == {} and (await enrolment.status(USER))["stray_credentials"] == 0


async def test_admin_reset_refuses_the_actor_and_does_not_touch_other_users(env):
    await _set_policy(env, "admins")
    await _enrol(env, "root")
    _tick(env)
    await _enrol(env, "root2")
    assert await _code_error(enrolment.admin_reset("root", "root")) == "second_factor_self_reset"
    assert await _code_error(enrolment.admin_reset("", "root")) == "second_factor_self_reset"
    assert (await enrolment.status("root"))["enforced"] is True

    await enrolment.admin_reset("root2", "root")
    assert await _row(env, "root") is None and "multi_factor_auth_rules" not in env.ks.options["root"]
    assert (await enrolment.status("root2"))["enforced"] is True
    assert [item.user_id for item in env.ks.items.values()] == ["root2"]
    assert await second_factor.requirement("root", "password") == "must_enrol"


# ── HTTP ────────────────────────────────────────────────────────────────────


@pytest.fixture
async def http(env):
    env.actor = {
        "user_id": USER,
        "username": "someone",
        "project_id": "p1",
        "token": "native",
        "is_system_admin": False,
    }

    async def token_info():
        return dict(env.actor)

    async def verified_admin():
        return dict(env.actor)

    app.dependency_overrides[deps.get_token_info] = token_info
    env.admin_gate = lambda: app.dependency_overrides.__setitem__(deps.require_admin, verified_admin)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


def _as(env, user_id):
    env.actor = {**env.actor, "user_id": user_id, "is_system_admin": user_id in env.admins}
    env.live_user = user_id


async def test_http_enrolment_flow_is_no_store_and_leaks_nothing(env, http, caplog):
    caplog.set_level(logging.DEBUG)
    assert (await http.get(BASE)).json()["state"] == "none"

    started = await http.post(f"{BASE}/enrolment")
    assert started.status_code == 200 and "no-store" in started.headers["cache-control"]
    secret = started.json()["secret"]

    wrong = await http.post(f"{BASE}/enrolment/confirm", json={"code": "000000"})
    assert (wrong.status_code, wrong.json()["code"]) == (403, "second_factor_invalid")
    malformed = await http.post(f"{BASE}/enrolment/confirm", json={"code": "1", "extra": secret})
    assert malformed.status_code == 422 and secret not in malformed.text

    confirmed = await http.post(f"{BASE}/enrolment/confirm", json={"code": _code(env, secret)})
    assert confirmed.status_code == 200 and "no-store" in confirmed.headers["cache-control"]
    codes = confirmed.json()["recovery_codes"]
    assert len(codes) == 10

    observed = await http.get(BASE)
    assert observed.json()["enforced"] is True and "no-store" in observed.headers["cache-control"]
    assert secret not in observed.text and not any(code in observed.text for code in codes)
    again = await http.post(f"{BASE}/enrolment")
    assert (again.status_code, again.json()["code"]) == (409, "second_factor_already_active")

    _tick(env)
    fresh = await http.post(f"{BASE}/recovery-codes", json={"code": _code(env, secret)})
    assert fresh.status_code == 200 and "no-store" in fresh.headers["cache-control"]
    _tick(env)
    env.ks.fail = {"credentials.get"}
    broken = await http.post(f"{BASE}/disable", json={"code": _code(env, secret)})
    assert (broken.status_code, broken.json()["code"]) == (503, "second_factor_unavailable")
    env.ks.fail = set()
    removed = await http.post(f"{BASE}/disable", json={"code": fresh.json()["recovery_codes"][0]})
    assert removed.status_code == 200 and removed.json() == {"state": "none"}

    assert [record["action"] for record in env.records] == [
        "second_factor_enrol",
        "second_factor_recovery_codes",
        "second_factor_disable",
    ]
    sensitive = [secret, *codes, *fresh.json()["recovery_codes"]]
    logged = caplog.text + repr(env.records)
    assert not [value for value in sensitive if value in logged]


async def test_http_switch_off_and_dead_session_refuse_without_writing(env, http):
    env.live_user = None
    dead = await http.post(f"{BASE}/enrolment")
    assert (dead.status_code, dead.json()["code"]) == (401, "second_factor_session_required")
    env.live_user = "somebody-else"
    assert (await http.post(f"{BASE}/enrolment")).status_code == 401

    env.live_user, env.settings.totp_enabled = USER, False
    env.admin_gate()
    for method, path, body in (
        ("GET", BASE, None),
        ("POST", f"{BASE}/enrolment", None),
        ("POST", f"{BASE}/enrolment/confirm", {"code": "123456"}),
        ("POST", f"{BASE}/disable", {"code": "123456"}),
        ("POST", f"{BASE}/recovery-codes", {"code": "123456"}),
        ("GET", "/api/v1/admin/users/other/second-factor", None),
        ("POST", "/api/v1/admin/users/other/second-factor/reset", None),
    ):
        response = await http.request(method, path, json=body)
        assert (response.status_code, response.json()["code"]) == (403, "second_factor_disabled"), path
        assert "no-store" in response.headers["cache-control"]
    assert await _row(env) is None and env.ks.calls == [] and env.records == []


async def test_http_administrator_cannot_disable(env, http):
    await _set_policy(env, "admins")
    _as(env, "root")
    secret = (await http.post(f"{BASE}/enrolment")).json()["secret"]
    assert (await http.post(f"{BASE}/enrolment/confirm", json={"code": _code(env, secret)})).status_code == 200
    _tick(env)
    refused = await http.post(f"{BASE}/disable", json={"code": _code(env, secret)})
    assert (refused.status_code, refused.json()["code"]) == (403, "second_factor_required_by_policy")
    assert (await http.get(BASE)).json() == {
        "state": "active",
        "required": True,
        "ready": True,
        "enforced": True,
        "operator_rules": False,
        "stray_credentials": 0,
        "recovery_codes_remaining": 10,
    }


async def test_http_admin_reset_is_admin_only_audited_and_not_for_oneself(env, http):
    await _enrol(env, "root")
    _tick(env)
    await _enrol(env, USER)
    reset = "/api/v1/admin/users/{}/second-factor/reset"

    # The real administrator gate refuses an ordinary session.
    refused = await http.post(reset.format("root"))
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "system_admin_required"
    assert (await http.get("/api/v1/admin/users/root/second-factor")).status_code == 403
    assert (await _row(env, "root")).state == "active" and env.records == []

    env.admin_gate()
    _as(env, "root")
    own = await http.post(reset.format("root"))
    assert (own.status_code, own.json()["code"]) == (403, "second_factor_self_reset")
    assert (await _row(env, "root")).state == "active" and env.records == []

    assert (await http.get(f"/api/v1/admin/users/{USER}/second-factor")).json()["state"] == "active"
    done = await http.post(reset.format(USER))
    assert done.status_code == 200 and "no-store" in done.headers["cache-control"]
    assert await _row(env, USER) is None and "multi_factor_auth_rules" not in env.ks.options[USER]
    assert [item.user_id for item in env.ks.items.values()] == ["root"]
    assert env.records == [
        {
            "project_id": "p1",
            "user_id": "root",
            "username": "someone",
            "resource_type": "identity",
            "action": "admin_second_factor_reset",
            "status": "success",
            "resource_id": USER,
        }
    ]
    # Repeating it (for example after a partial failure) is harmless.
    assert (await http.post(reset.format(USER))).status_code == 200


POLICY = "/api/v1/admin/second-factor-policy"


@pytest.mark.parametrize("method", ["GET", "PUT"])
async def test_policy_endpoint_is_for_system_administrators_only(env, http, method):
    response = await http.request(method, POLICY, json={"scope": "none", "revision": 0} if method == "PUT" else None)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "system_admin_required"


async def test_policy_endpoint_revision_guard_and_audit(env, http):
    _as(env, "root")
    env.admin_gate()
    initial = await http.get(POLICY)
    assert initial.json() == {"scope": "none", "revision": 0, "enabled": True}
    assert "no-store" in initial.headers["cache-control"]

    async def put(scope, revision):
        return await http.put(POLICY, json={"scope": scope, "revision": revision})

    await enrolment.begin("root", "root")  # Pending is not active.
    guarded = await put("admins", 0)
    assert (guarded.status_code, guarded.json()["code"]) == (409, "second_factor_policy_enrolment_required")
    assert (await http.get(POLICY)).json() == initial.json()
    await _enrol(env, "root")
    before = list(env.ended)
    assert (await put("admins", 0)).json() == {"scope": "admins", "revision": 1, "enabled": True}
    for revision in (0, 2):
        stale = await put("none", revision)
        assert (stale.status_code, stale.json()["code"]) == (409, "second_factor_policy_revision_conflict")
    _as(env, "root2")  # No active factor, but lowering is always permitted.
    guarded = await put("all", 1)
    assert (guarded.status_code, guarded.json()["code"]) == (409, "second_factor_policy_enrolment_required")
    _as(env, "root")
    assert (await put("all", 1)).json() == {"scope": "all", "revision": 2, "enabled": True}
    _as(env, "root2")
    assert (await put("none", 2)).json() == {"scope": "none", "revision": 3, "enabled": True}
    assert env.ended == before
    assert [r["action"] for r in env.records] == ["second_factor_policy.update"] * 3
    assert env.records[-1]["extra"] == {"previous_scope": "all", "scope": "none", "revision": 3}
    async with env.factory() as session:
        row = await session.get(SecondFactorPolicy, 1)
        assert row.updated_by_user_id == "root2" and row.updated_at is not None


async def test_policy_endpoint_when_feature_off(env, http):
    _as(env, "root")
    env.admin_gate()
    await _set_policy(env, "all")
    env.settings.totp_enabled = False
    assert (await http.get(POLICY)).json() == {"scope": "all", "revision": 1, "enabled": False}
    refused = await http.put(POLICY, json={"scope": "none", "revision": 1})
    assert (refused.status_code, refused.json()["code"]) == (403, "second_factor_disabled")
    assert env.records == []


async def test_policy_endpoint_reports_unavailable_storage(env, http, monkeypatch):
    _as(env, "root")
    env.admin_gate()

    def unavailable():
        raise svc.DomainAuthUnavailable("not a public error message")

    monkeypatch.setattr(svc, "_factory", unavailable)
    result = await http.get(POLICY)
    assert (result.status_code, result.json()["detail"]) == (503, "second_factor_unavailable")


@pytest.mark.parametrize(
    "body", [{"scope": "users", "revision": 0}, {"scope": "all"}, {"scope": "none", "revision": True}]
)
async def test_policy_endpoint_validates_scope_and_revision(env, http, body):
    _as(env, "root")
    env.admin_gate()
    assert (await http.put(POLICY, json=body)).status_code == 422


async def test_self_disable_checks_policy_again_after_code_verification(env, monkeypatch):
    secret, _ = await _enrol(env, "root")
    verify = enrolment._verify

    async def verify_then_raise_policy(user_id, code):
        verified = await verify(user_id, code)
        await _set_policy(env, "admins")
        return verified

    monkeypatch.setattr(enrolment, "_verify", verify_then_raise_policy)
    assert await _code_error(enrolment.disable("root", _code(env, secret))) == "second_factor_required_by_policy"
    result = await enrolment.status("root")
    assert result["enforced"] and result["required"]
