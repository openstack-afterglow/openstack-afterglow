"""Second-factor policy, attempt budget, replay protection and enrolment state."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import fakeredis.aioredis
import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.second_factor_policy import SecondFactorPolicy
from app.models.totp import UserTotpFactor
from app.services import backup_system_account, second_factor, totp
from app.services import domain_auth as svc
from app.services import keystone as identity

NOW = 1_800_000_000
USER = "person"


@pytest.fixture
async def env(tmp_path, monkeypatch):
    """Switch on, one administrator, a real SQL table and a real (fake-server) Redis."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'totp.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(UserTotpFactor.__table__.create)
        await conn.run_sync(SecondFactorPolicy.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    state = SimpleNamespace(
        factory=factory,
        redis=redis,
        clock=NOW,
        settings=SimpleNamespace(totp_enabled=True),
        admins={"root"},
        admin_checks=[],
    )

    async def get_redis():
        return state.redis

    async def managed_user_id():
        return "backup-account"

    def is_system_admin(user_id):
        state.admin_checks.append(user_id)
        return user_id in state.admins

    monkeypatch.setattr(svc, "_factory", lambda: factory)
    monkeypatch.setattr(svc, "_redis", get_redis)
    monkeypatch.setattr(svc, "get_settings", lambda: state.settings)
    monkeypatch.setattr(totp, "time", SimpleNamespace(time=lambda: state.clock))
    monkeypatch.setattr(identity, "service_user_id", lambda: "afterglow-service")
    monkeypatch.setattr(identity, "_is_system_admin", is_system_admin)
    monkeypatch.setattr(backup_system_account, "managed_user_id", managed_user_id)
    yield state
    await engine.dispose()


async def _set_policy(env, scope):
    async with env.factory.begin() as session:
        session.add(
            SecondFactorPolicy(id=1, scope=scope, revision=1, updated_by_user_id="root", updated_at=datetime.now(UTC))
        )


async def _row(env, user_id=USER):
    async with env.factory() as session:
        return (
            await session.execute(select(UserTotpFactor).where(UserTotpFactor.user_id == user_id))
        ).scalar_one_or_none()


async def _enrol(env, user_id=USER):
    """A finished enrolment; the clock moves on so that the next code is a new step."""
    secret = await second_factor.begin_enrolment(user_id)
    confirmed = await second_factor.confirm_enrolment(user_id, _code(env, secret))
    codes = await second_factor.activate(user_id, confirmed, "keystone-totp-id")
    env.clock += 10 * totp.PERIOD_SECONDS
    await env.redis.flushall()
    return secret, codes


def _code(env, secret, skew=0):
    return totp.code_at_step(secret, totp.time_step(env.clock) + skew)


def _broken_redis():
    async def refuse():
        raise ConnectionError("redis is down")

    return refuse


# ── policy ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("scope", [None, "none", "admins", "all"])
@pytest.mark.parametrize("method", ["password", "federated", "a-method-added-later"])
@pytest.mark.parametrize(
    ("user_id", "enrolled"),
    [
        ("root", False),
        ("root", True),
        (USER, False),
        (USER, True),
        ("afterglow-service", True),
        ("backup-account", True),
    ],
)
async def test_policy_for_interactive_logins(env, scope, method, user_id, enrolled):
    env.admins |= {"afterglow-service", "backup-account"}
    if scope is not None:
        await _set_policy(env, scope)
    if enrolled:
        await _enrol(env, user_id)
    expected = "not_required"
    if user_id in {"root", USER}:
        if enrolled:
            expected = "required"
        elif scope == "all" or (scope == "admins" and user_id == "root"):
            expected = "must_enrol"
    assert await second_factor.requirement(user_id, method) == expected


@pytest.mark.parametrize("scope", ["none", "admins", "all"])
@pytest.mark.parametrize("method", ["application_credential", "trust", "service", "automation"])
async def test_non_interactive_methods_are_exempt_even_for_enrolled_administrators(env, scope, method):
    await _set_policy(env, scope)
    await _enrol(env, "root")
    assert await second_factor.requirement("root", method) == "not_required"
    assert env.admin_checks == []


@pytest.mark.parametrize("user_id", ["root", USER])
async def test_a_pending_enrolment_does_not_satisfy_policy(env, user_id):
    await _set_policy(env, "all")
    await second_factor.begin_enrolment(user_id)
    assert await second_factor.requirement(user_id, "password") == "must_enrol"


async def test_the_administrator_check_is_live(env):
    await _set_policy(env, "admins")
    assert await second_factor.requirement(USER, "federated") == "not_required"
    env.admins.add(USER)
    assert await second_factor.requirement(USER, "federated") == "must_enrol"


async def test_missing_policy_table_is_not_an_absent_policy_row(env, monkeypatch):
    monkeypatch.setattr(svc.database, "mark_db_unhealthy", lambda _exc: True)
    async with env.factory.begin() as session:
        await (await session.connection()).run_sync(SecondFactorPolicy.__table__.drop)
    with pytest.raises(svc.DomainAuthUnavailable) as refused:
        await second_factor.requirement(USER, "federated")
    assert refused.value.code == "second_factor_unavailable"


async def test_switched_off_touches_nothing(env, monkeypatch):
    env.settings.totp_enabled = False

    def untouchable(*_args, **_kwargs):
        raise AssertionError("the disabled policy must not read anything")

    monkeypatch.setattr(svc, "_factory", untouchable)
    monkeypatch.setattr(svc, "_redis", untouchable)
    monkeypatch.setattr(identity, "service_user_id", untouchable)
    monkeypatch.setattr(identity, "_is_system_admin", untouchable)
    assert await second_factor.requirement("root", "password") == "not_required"


@pytest.mark.parametrize("broken", ["service_user_id", "_is_system_admin"])
async def test_policy_fails_closed_when_keystone_is_unavailable(env, monkeypatch, broken):
    await _set_policy(env, "admins")

    def refuse(*_args):
        raise RuntimeError("keystone is down")

    monkeypatch.setattr(identity, broken, refuse)
    with pytest.raises(svc.DomainAuthUnavailable) as refused:
        await second_factor.requirement(USER, "password")
    assert (refused.value.status_code, refused.value.code) == (503, "second_factor_unavailable")


async def test_policy_and_verification_fail_closed_when_sql_is_unavailable(env, monkeypatch):
    class BrokenSession:
        async def __aenter__(self):
            raise OperationalError("select", {}, Exception("gone"))

        async def __aexit__(self, *_exc):
            return False

    monkeypatch.setattr(svc.database, "mark_db_unhealthy", lambda _exc: True)
    monkeypatch.setattr(svc, "_factory", lambda: BrokenSession)
    with pytest.raises(svc.DomainAuthUnavailable):
        await second_factor.requirement("root", "password")
    with pytest.raises(svc.DomainAuthUnavailable):
        await second_factor.verify_code(USER, totp.generate_secret(), "000000")


# ── verification and replay ─────────────────────────────────────────────────


async def test_a_code_is_accepted_once_and_never_an_older_one(env):
    secret, _ = await _enrol(env)
    now = totp.time_step(env.clock)
    await second_factor.verify_code(USER, secret, _code(env, secret))
    assert (await _row(env)).last_step == now
    for skew in (0, -1):
        with pytest.raises(svc.DomainAuthDenied) as refused:
            await second_factor.verify_code(USER, secret, _code(env, secret, skew))
        assert refused.value.code == "second_factor_invalid"
    env.clock += totp.PERIOD_SECONDS
    await second_factor.verify_code(USER, secret, _code(env, secret))


@pytest.mark.parametrize(("skew", "accepted"), [(-2, False), (-1, True), (1, True), (2, False)])
async def test_clock_skew_through_the_service(env, skew, accepted):
    secret, _ = await _enrol(env)
    if accepted:
        await second_factor.verify_code(USER, secret, _code(env, secret, skew))
    else:
        with pytest.raises(svc.DomainAuthDenied):
            await second_factor.verify_code(USER, secret, _code(env, secret, skew))


async def test_concurrent_presentations_of_one_code_have_one_winner(env, monkeypatch):
    secret, _ = await _enrol(env)
    stale = await _row(env)
    await second_factor.verify_code(USER, secret, _code(env, secret))

    async def stale_read(*_args):
        return stale

    # The loser read the row before the winner committed: only the conditional update stops it.
    monkeypatch.setattr(second_factor, "_load", stale_read)
    with pytest.raises(svc.DomainAuthDenied):
        await second_factor.verify_code(USER, secret, _code(env, secret))


async def test_users_do_not_share_replay_state_or_factors(env):
    secret, _ = await _enrol(env)
    other, _ = await _enrol(env, "other")
    await second_factor.verify_code(USER, secret, _code(env, secret))
    await second_factor.verify_code("other", other, _code(env, other))
    with pytest.raises(svc.DomainAuthDenied):
        await second_factor.verify_code("nobody", secret, _code(env, secret))


async def test_an_unreadable_stored_secret_is_an_outage_not_a_wrong_code(env):
    await _enrol(env)
    with pytest.raises(svc.DomainAuthUnavailable):
        await second_factor.verify_code(USER, "not base32!", "000000")


# ── attempt budget ──────────────────────────────────────────────────────────


async def test_the_budget_is_shared_by_every_kind_of_code_and_blocks_a_correct_one(env):
    secret, codes = await _enrol(env)
    guesses = [
        lambda: second_factor.verify_code(USER, secret, "wrong"),
        lambda: second_factor.redeem_recovery_code(USER, "wrong"),
    ]
    for attempt in range(second_factor.ATTEMPT_LIMIT):
        with pytest.raises(svc.DomainAuthDenied):
            await guesses[attempt % 2]()
    for correct in (
        lambda: second_factor.verify_code(USER, secret, _code(env, secret)),
        lambda: second_factor.redeem_recovery_code(USER, codes[0]),
    ):
        with pytest.raises(second_factor.SecondFactorLimited) as refused:
            await correct()
        assert (refused.value.status_code, refused.value.code) == (429, "second_factor_limited")
    row = await _row(env)
    assert len(row.recovery_code_hashes) == totp.RECOVERY_CODE_COUNT
    # Another person is not affected, and the budget comes back with its window.
    await second_factor.spend_attempt("other")
    [key] = [key async for key in env.redis.scan_iter() if not key.endswith(svc._digest("other"))]
    assert USER not in key
    assert 0 < await env.redis.ttl(key) <= second_factor.ATTEMPT_WINDOW_SECONDS
    await env.redis.delete(key)
    await second_factor.verify_code(USER, secret, _code(env, secret))


async def test_later_attempts_do_not_extend_the_window(env):
    await second_factor.spend_attempt(USER)
    [key] = [key async for key in env.redis.scan_iter()]
    await env.redis.expire(key, 100)
    await second_factor.spend_attempt(USER)
    assert await env.redis.get(key) == "2"
    assert await env.redis.ttl(key) <= 100


async def test_no_redis_means_no_verification(env, monkeypatch):
    secret, codes = await _enrol(env)
    await second_factor.begin_enrolment("other")
    monkeypatch.setattr(svc, "_redis", _broken_redis())
    for attempt in (
        second_factor.verify_code(USER, secret, _code(env, secret)),
        second_factor.redeem_recovery_code(USER, codes[0]),
        second_factor.confirm_enrolment("other", "000000"),
    ):
        with pytest.raises(svc.DomainAuthUnavailable) as refused:
            await attempt
        assert refused.value.code == "second_factor_unavailable"
    row = await _row(env)
    assert row.last_step < totp.time_step(env.clock) and len(row.recovery_code_hashes) == totp.RECOVERY_CODE_COUNT


# ── recovery codes ──────────────────────────────────────────────────────────


async def test_each_recovery_code_works_once(env):
    _, codes = await _enrol(env)
    assert await second_factor.redeem_recovery_code(USER, codes[3].lower()) == 9
    with pytest.raises(svc.DomainAuthDenied):
        await second_factor.redeem_recovery_code(USER, codes[3])
    assert await second_factor.redeem_recovery_code(USER, codes[4]) == 8
    with pytest.raises(svc.DomainAuthDenied):
        await second_factor.redeem_recovery_code("other", codes[5])


async def test_concurrent_uses_of_one_recovery_code_have_one_winner(env, monkeypatch):
    _, codes = await _enrol(env)
    stale = await _row(env)
    assert await second_factor.redeem_recovery_code(USER, codes[0]) == 9

    async def stale_read(*_args):
        return stale

    monkeypatch.setattr(second_factor, "_load", stale_read)
    with pytest.raises(svc.DomainAuthDenied):
        await second_factor.redeem_recovery_code(USER, codes[0])


# ── enrolment ───────────────────────────────────────────────────────────────


async def test_the_secret_is_sealed_while_pending_and_gone_once_active(env):
    secret = await second_factor.begin_enrolment(USER)
    pending = await _row(env)
    assert pending.state == "pending" and secret not in pending.sealed_secret and pending.credential_id is None
    confirmed = await second_factor.confirm_enrolment(USER, _code(env, secret))
    assert confirmed.secret == secret and secret not in repr(confirmed)
    assert (await _row(env)).state == "pending"
    codes = await second_factor.activate(USER, confirmed, "keystone-totp-id")
    active = await _row(env)
    assert (active.state, active.sealed_secret, active.credential_id) == ("active", None, "keystone-totp-id")
    assert active.activated_at is not None and active.last_step == totp.time_step(env.clock)
    stored = " ".join(active.recovery_code_hashes)
    assert len(codes) == 10 and not any(code.replace("-", "") in stored for code in codes)
    # The code that confirmed the setup is already used.
    with pytest.raises(svc.DomainAuthDenied):
        await second_factor.verify_code(USER, secret, _code(env, secret))


async def test_restarting_replaces_the_pending_secret_and_voids_the_old_confirmation(env):
    old = await second_factor.begin_enrolment(USER)
    confirmed = await second_factor.confirm_enrolment(USER, _code(env, old))
    new = await second_factor.begin_enrolment(USER)
    assert new != old
    with pytest.raises(svc.DomainAuthConflict):
        await second_factor.activate(USER, confirmed, "keystone-totp-id")
    with pytest.raises(svc.DomainAuthDenied):
        await second_factor.confirm_enrolment(USER, _code(env, old))


async def test_an_active_factor_cannot_be_replaced_or_activated_again(env):
    secret, _ = await _enrol(env)
    before = await _row(env)
    with pytest.raises(svc.DomainAuthConflict) as refused:
        await second_factor.begin_enrolment(USER)
    assert refused.value.code == "second_factor_already_active"
    again = second_factor.ConfirmedFactor(factor_id=before.factor_id, step=1, secret=secret)
    with pytest.raises(svc.DomainAuthConflict):
        await second_factor.activate(USER, again, "another-id")
    after = await _row(env)
    assert (after.credential_id, after.last_step) == (before.credential_id, before.last_step)


async def test_a_pending_secret_lapses(env):
    secret = await second_factor.begin_enrolment(USER)
    async with env.factory() as session:
        await session.execute(
            update(UserTotpFactor).values(
                created_at=datetime.now(UTC) - second_factor.PENDING_TTL - timedelta(seconds=1)
            )
        )
        await session.commit()
    with pytest.raises(svc.DomainAuthConflict) as refused:
        await second_factor.confirm_enrolment(USER, _code(env, secret))
    assert refused.value.code == "second_factor_setup_expired"


@pytest.mark.parametrize("moved", ["user_id", "factor_id"])
async def test_a_sealed_secret_cannot_be_moved_to_another_row(env, moved):
    secret = await second_factor.begin_enrolment(USER)
    async with env.factory() as session:
        await session.execute(update(UserTotpFactor).values({moved: "victim"}))
        await session.commit()
    with pytest.raises(svc.DomainAuthConflict):
        await second_factor.confirm_enrolment("victim" if moved == "user_id" else USER, _code(env, secret))


async def test_activation_requires_the_keystone_credential(env):
    secret = await second_factor.begin_enrolment(USER)
    confirmed = await second_factor.confirm_enrolment(USER, _code(env, secret))
    with pytest.raises(ValueError, match="Keystone"):
        await second_factor.activate(USER, confirmed, "")
    assert (await _row(env)).state == "pending"
