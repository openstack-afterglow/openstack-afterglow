"""Administrator-approved OIDC signup: signed wire, fakeredis, real SQL and a scripted Keystone.

No live GitLab, Keystone or mailbox is contacted; addresses use reserved example domains.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import re
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select, text

from app.config import AuthSettings
from app.models.enrollment_policy import NativeMappingRule, SignupRequest
from app.services import (
    account_spaces,
    email_service,
    enrollment_policy,
    identity_roles,
    mail_settings,
    native_signup,
)
from app.services import domain_auth as svc
from tests.test_domain_auth import ISSUER, configure_file_auth, oidc_fields, start
from tests.test_domain_auth import api as api
from tests.test_domain_auth import db as db
from tests.test_domain_auth import env as env
from tests.test_domain_auth import keystone_admin as keystone_admin
from tests.test_domain_auth import public_dns as public_dns
from tests.test_domain_auth import settings as settings
from tests.test_domain_auth import wire as wire
from tests.test_native_oidc import REFERENCE_MAPPING, configure_native
from tests.test_project_membership_roles import rid

CHOSEN = "-".join(["correct", "horse", "battery", "staple"])
ACTOR = {"user_id": "reviewer", "username": "Admin", "project_id": "admin-project"}
EMAIL = "dev@corp.example"
GITLAB_SCOPES = ["openid", "email", "profile", "read_user"]
ACCOUNT_API = "/api/v4/user"


def gitlab_account(**overrides):
    account = {
        "id": 4242,
        "username": "dev",
        "state": "active",
        "confirmed_at": "2026-01-02T03:04:05.000Z",
        "email": "Dev@Corp.Example",
    }
    account.update(overrides)
    return account


def without(field):
    return {key: value for key, value in gitlab_account().items() if key != field}


@pytest.fixture
def signup(env, monkeypatch):
    """Native provider with account_status=gitlab and no account for the signed identity."""
    mapping = copy.deepcopy(REFERENCE_MAPPING)
    local = mapping["rules"][0]["local"]
    local[0]["user"]["domain"]["id"] = "dom-accounts"
    local[0]["projects"][0]["domain"]["id"] = "dom-personal"
    local[0]["projects"][1]["domain"]["id"] = "dom-a"
    local[1]["domain"]["id"] = "dom-a"
    fixture = configure_native(env, mapping=mapping)
    configure_file_auth(
        env.settings,
        providers={"native": oidc_fields(native_mapping=fixture.config, scopes=GITLAB_SCOPES, account_status="gitlab")},
        default=["native"],
    )
    env.settings.os_username = "afterglow-admin"
    env.settings.service_manila_enabled = False
    ks, idp = env.keystone, env.wire.idp
    del ks.user_rows[fixture.user.id], ks.project_rows[fixture.project.id]
    ks.assignments = []
    idp.claims.update(sub="4242", preferred_username="dev")
    idp.gitlab_user = gitlab_account()
    fixture.mapping_writes = []

    def update(mapping_id, **attrs):
        assert mapping_id == fixture.config["mapping_id"]
        fixture.mapping.update(copy.deepcopy(attrs))
        fixture.mapping_writes.append(copy.deepcopy(attrs))

    ks.federation.mappings.update = update
    fixture.operator_rules = copy.deepcopy(mapping["rules"])
    fixture.sent = []
    fixture.deliver = True

    async def send_email(to, subject, html_body, text_body):
        fixture.sent.append(SimpleNamespace(to=to, subject=subject, text=text_body))
        return fixture.deliver

    monkeypatch.setattr(email_service, "send_email", send_email)
    monkeypatch.setattr(mail_settings, "smtp_ready", AsyncMock(return_value=True))
    lease = SimpleNamespace(assert_owned=AsyncMock())

    @asynccontextmanager
    async def graph(_conn, **_):
        yield lease

    monkeypatch.setattr(identity_roles, "_graph_lock", graph)
    monkeypatch.setattr(identity_roles, "load_catalog", lambda _conn: ks.catalog)
    monkeypatch.setattr(enrollment_policy, "initialize_personal_quotas", AsyncMock())
    monkeypatch.setattr(account_spaces, "_quota_matches", AsyncMock(return_value=True))
    monkeypatch.setattr(enrollment_policy.activity, "record", AsyncMock())
    monkeypatch.setattr(enrollment_policy, "get_settings", lambda: env.settings)
    monkeypatch.setattr(enrollment_policy, "get_session_factory", lambda: env.db)
    return fixture


def restore_account(fixture):
    """Put the pre-existing federated account back (the ordinary login case)."""
    ks = fixture.env.keystone
    ks.user_rows[fixture.user.id] = fixture.user
    ks.project_rows[fixture.project.id] = fixture.project
    ks.roles.grant(rid("member"), user=fixture.user.id, project=fixture.project.id)
    fixture.user.afterglow_external_identities = [{"issuer": ISSUER, "subject": "4242"}]


async def callback(fixture):
    state, binding = await start(fixture.env.wire.idp, "cfg:native")
    try:
        return await svc.complete_authorization("good-code", state, binding), binding
    except svc.DomainAuthError as exc:
        return exc, binding


async def offered(fixture):
    result, binding = await callback(fixture)
    assert isinstance(result, svc.AccountSignupRequired), result
    assert fixture.env.wire.federation.calls == []
    return result.signup_ticket, binding


def mailed_code(fixture):
    return re.search(r"\b([0-9]{6})\b", fixture.sent[-1].text)[1]


async def verified(fixture):
    ticket, binding = await offered(fixture)
    assert (await native_signup.send_code(ticket, binding))["sent"] is True
    assert await native_signup.verify_code(ticket, binding, mailed_code(fixture)) == {"verified": True}
    return ticket, binding


async def the_request(fixture):
    async with fixture.env.db() as session:
        return (await session.execute(select(SignupRequest))).scalar_one()


async def submitted(fixture):
    ticket, binding = await verified(fixture)
    result = await native_signup.submit(ticket, binding, CHOSEN, CHOSEN)
    assert result == {"status": "pending", "email": EMAIL, "username": "dev"}
    return await the_request(fixture)


async def review(request_id, decision):
    return await enrollment_policy.review_request(None, request_id, decision, token_info=ACTOR)


async def recorded(fixture):
    async with fixture.env.db() as session:
        return list((await session.execute(select(NativeMappingRule).order_by(NativeMappingRule.id))).scalars())


def as_approved_local_account(fixture):
    """Keystone answers the approved account through the exact local rule (no federation block)."""
    federation = fixture.env.wire.federation
    federation.user_id, federation.federation_block = "new-user", False


def account_api_calls(fixture):
    return [request for request in fixture.env.wire.idp.requests if request.url.path == ACCOUNT_API]


async def set_allowed(entries, revision=0, mode="auto"):
    return await enrollment_policy.update_policy(
        None,
        {
            "revision": revision,
            "public_signup_enabled": True,
            "public_signup_button_visible": True,
            "approval_mode": mode,
            "personal_quotas": {"instances": 1},
            "allowed_signup_emails": entries,
        },
        token_info=ACTOR,
    )


# ── 1. provider account state ───────────────────────────────────────────────


def test_account_status_requires_the_read_user_scope_at_config_load():
    def load(**fields):
        return AuthSettings.model_validate({"providers": {"corp": oidc_fields(**fields)}}).providers["corp"]

    for invalid in (
        {"account_status": "gitlab"},
        {"account_status": "gitlab", "scopes": ["openid", "email", "profile"]},
        {"account_status": "other", "scopes": GITLAB_SCOPES},
        {"kind": "github", "account_status": "gitlab", "scopes": ["user:email", "read_user"]},
    ):
        with pytest.raises(ValidationError):
            load(**invalid)
    assert load(account_status="gitlab", scopes=GITLAB_SCOPES).account_status == "gitlab"
    assert load().account_status is None


@pytest.mark.parametrize(
    "account",
    [
        gitlab_account(state="blocked"),
        gitlab_account(state="blocked_pending_approval"),
        gitlab_account(state="deactivated"),
        gitlab_account(state="banned"),
        gitlab_account(confirmed_at=None),
        gitlab_account(confirmed_at=" "),
        gitlab_account(id=4243),
        gitlab_account(id="4242"),
        gitlab_account(email="other@corp.example"),
        without("state"),
        without("confirmed_at"),
        without("email"),
        [gitlab_account()],
        "api-error",
        "api-forbidden",
    ],
    ids=[
        "blocked",
        "blocked_pending_approval",
        "deactivated",
        "banned",
        "unconfirmed",
        "blank-confirmation",
        "sub-mismatch",
        "sub-not-integer",
        "email-mismatch",
        "no-state",
        "no-confirmed-at",
        "no-email",
        "malformed",
        "api-error",
        "api-forbidden",
    ],
)
@pytest.mark.parametrize("registered", [True, False], ids=["login", "signup"])
async def test_inactive_provider_account_is_refused_before_any_exchange(signup, account, registered):
    fixture = signup
    ks, idp = fixture.env.keystone, fixture.env.wire.idp
    if registered:
        restore_account(fixture)
    if account == "api-error":
        idp.gitlab_status = 500
    elif account == "api-forbidden":
        idp.gitlab_status = 403
    else:
        idp.gitlab_user = account
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthDenied) and result.code == "provider_account_not_active"
    assert len(account_api_calls(fixture)) == 1
    assert fixture.env.wire.federation.calls == [] and ks.user_writes == [] and fixture.mapping_writes == []
    async with fixture.env.db() as session:
        assert (await session.execute(select(SignupRequest))).scalars().all() == []


@pytest.mark.parametrize("registered", [True, False], ids=["login", "signup"])
@pytest.mark.parametrize("flag", [False, None, "true"])
async def test_unverified_email_claim_is_still_refused(signup, registered, flag):
    fixture = signup
    if registered:
        restore_account(fixture)
    fixture.env.wire.idp.claims["email_verified"] = flag
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthDenied) and result.code == "email_not_verified"
    assert fixture.env.wire.federation.calls == [] and account_api_calls(fixture) == []


async def test_existing_user_login_is_unchanged_with_and_without_the_setting(signup):
    fixture = signup
    restore_account(fixture)
    login, _ = await callback(fixture)
    assert login.user_id == fixture.user.id and len(fixture.env.wire.federation.calls) == 1
    assert len(account_api_calls(fixture)) == 1
    assert fixture.mapping_writes == [] and await recorded(fixture) == []
    assert [write[0] for write in fixture.env.keystone.user_writes] == []
    # 8. Without the setting the account API is never called and the result is the same.
    fixture.env.wire.idp.requests.clear()
    with_status = (await svc._load_provider("dom-a", "cfg:native")).revision
    configure_file_auth(
        fixture.env.settings, providers={"native": oidc_fields(native_mapping=fixture.config)}, default=["native"]
    )
    assert (await svc._load_provider("dom-a", "cfg:native")).revision != with_status
    login, _ = await callback(fixture)
    assert login.user_id == fixture.user.id and account_api_calls(fixture) == []


async def test_provider_without_native_mapping_keeps_its_account_entry_flow(signup):
    fixture = signup
    restore_account(fixture)
    fixture.user.afterglow_external_identities = []
    fixture.user.federated = []
    configure_file_auth(fixture.env.settings, providers={"native": oidc_fields()}, default=["native"])
    fixture.env.keystone.federation.mappings.get = lambda _: SimpleNamespace(rules=fixture.env.keystone.mapping_rules)
    result, _ = await callback(fixture)
    assert isinstance(result, svc.AccountEntryRequired) and result.action == "connect"
    assert account_api_calls(fixture) == [] and fixture.mapping_writes == []


# ── 2. account match ────────────────────────────────────────────────────────


async def test_unknown_identity_gets_a_signup_ticket_and_no_account(signup):
    fixture = signup
    result, _ = await callback(fixture)
    assert isinstance(result, svc.AccountSignupRequired)
    assert (result.email, result.username, result.provider_name) == (EMAIL, "dev", "Corp SSO")
    response = svc.domain_auth_error_response(result)
    assert response.status_code == 409 and b"account_signup_required" in response.body
    assert fixture.env.wire.federation.calls == [] and fixture.env.keystone.user_writes == []
    assert fixture.mapping_writes == []


@pytest.mark.parametrize(
    ("overlap", "code"),
    [
        ("email", "account_email_conflict"),
        ("name", "native_binding_conflict"),
        ("project", "native_binding_conflict"),
        ("disabled", "account_disabled"),
        ("reused-username", "native_binding_conflict"),
    ],
)
async def test_collisions_and_disabled_accounts_are_refused_never_offered_signup(signup, overlap, code):
    fixture = signup
    ks, user = fixture.env.keystone, fixture.user
    restore_account(fixture)
    if overlap == "disabled":
        user.enabled = False
    elif overlap == "reused-username":
        user.email = "other@corp.example"
    else:
        user.federated, user.afterglow_external_identities = [], []
        user.name = "DEV" if overlap == "name" else "someone"
        if overlap != "email":
            user.email = "other@corp.example"
        if overlap != "project":
            del ks.project_rows[fixture.project.id]
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthError) and not isinstance(result, svc.AccountSignupRequired)
    assert result.code == code and fixture.env.wire.federation.calls == []


@pytest.mark.parametrize("username", ["", "bad name", "-dash", "a/b", "x" * 256])
async def test_unusable_provider_username_is_refused(signup, username):
    fixture = signup
    fixture.env.wire.idp.claims["preferred_username"] = username
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthError) and not isinstance(result, svc.AccountSignupRequired)
    assert fixture.env.wire.federation.calls == []


# ── 3. mailbox code ─────────────────────────────────────────────────────────


async def test_code_is_hashed_at_rest_single_use_and_bound_to_ticket_and_browser(signup):
    fixture = signup
    redis = await svc._redis()
    ticket, binding = await offered(fixture)
    with pytest.raises(svc.DomainAuthError) as denied:
        await native_signup.submit(ticket, binding, CHOSEN, CHOSEN)
    assert denied.value.code == "signup_email_unverified"
    sent = await native_signup.send_code(ticket, binding)
    assert sent == {"sent": True, "verified": False, "expires_in": 600, "resends_remaining": 2}
    assert fixture.sent[-1].to == "Dev@corp.example"
    code = mailed_code(fixture)
    for key in await redis.keys("*"):
        value = await redis.get(key) if await redis.type(key) == "string" else ""
        assert code not in str(value) and ticket not in key and ticket not in str(value)
        assert EMAIL not in str(value).casefold() and EMAIL not in key.casefold()
    for other in ("other-browser-binding", ""):
        with pytest.raises(svc.DomainAuthError) as denied:
            await native_signup.verify_code(ticket, other, code)
        assert denied.value.code == "invalid_signup_ticket"
    with pytest.raises(svc.DomainAuthError) as denied:
        await native_signup.verify_code("another-ticket-value-000000", binding, code)
    assert denied.value.code == "invalid_signup_ticket"
    wrong = "000000" if code != "000000" else "111111"
    for bad in (wrong, "12345", "abcdef", None):
        with pytest.raises(svc.DomainAuthError) as denied:
            await native_signup.verify_code(ticket, binding, bad)
        assert denied.value.code == "signup_code_invalid"
    assert await native_signup.verify_code(ticket, binding, code) == {"verified": True}
    with pytest.raises(svc.DomainAuthError) as denied:
        await native_signup.verify_code(ticket, binding, code)
    assert denied.value.code in {"signup_code_expired", "signup_code_attempts_exceeded"}
    assert (await native_signup.send_code(ticket, binding))["verified"] is True and len(fixture.sent) == 1


async def test_code_and_ticket_expire(signup):
    fixture = signup
    redis = await svc._redis()
    ticket, binding = await offered(fixture)
    await native_signup.send_code(ticket, binding)
    digest = svc._digest(ticket)
    assert 0 < await redis.ttl(native_signup._key("c", digest)) <= native_signup.CODE_TTL_SECONDS
    assert 0 < await redis.ttl(native_signup._key("t", digest)) <= native_signup.SIGNUP_TTL_SECONDS
    await redis.delete(native_signup._key("c", digest))
    with pytest.raises(svc.DomainAuthError) as denied:
        await native_signup.verify_code(ticket, binding, mailed_code(fixture))
    assert denied.value.code == "signup_code_expired"
    await redis.delete(native_signup._key("t", digest))
    for call in (
        native_signup.send_code(ticket, binding),
        native_signup.verify_code(ticket, binding, "123456"),
        native_signup.submit(ticket, binding, CHOSEN, CHOSEN),
    ):
        with pytest.raises(svc.DomainAuthError) as denied:
            await call
        assert denied.value.code == "invalid_signup_ticket"
    assert fixture.env.keystone.user_writes == []


async def test_attempt_budget_is_shared_by_every_ticket_of_one_mailbox_and_identity(signup):
    fixture = signup
    spent = 0
    while spent < native_signup.SHARED_CODE_ATTEMPTS:
        # A fresh provider login mints a fresh ticket with a fresh per-ticket counter.
        ticket, binding = await offered(fixture)
        for _ in range(native_signup.CODE_ATTEMPTS):
            with pytest.raises(svc.DomainAuthError) as denied:
                await native_signup.verify_code(ticket, binding, "000000")
            assert denied.value.code in {"signup_code_expired", "signup_code_invalid"}
            spent += 1
    ticket, binding = await offered(fixture)
    redis = await svc._redis()
    await native_signup.send_code(ticket, binding)
    with pytest.raises(native_signup.SignupLimited) as limited:
        await native_signup.verify_code(ticket, binding, mailed_code(fixture))
    assert limited.value.code == "signup_code_attempts_exceeded"
    budgets = [key async for key in redis.scan_iter(native_signup._PREFIX + "attempts:*")]
    assert len(budgets) == 2
    for key in budgets:
        assert 0 < await redis.ttl(key) <= native_signup.SHARED_CODE_WINDOW_SECONDS


async def test_a_code_is_consumed_by_exactly_one_of_two_concurrent_presentations(signup):
    fixture = signup
    ticket, binding = await offered(fixture)
    await native_signup.send_code(ticket, binding)
    code = mailed_code(fixture)
    results = await asyncio.gather(
        native_signup.verify_code(ticket, binding, code),
        native_signup.verify_code(ticket, binding, code),
        return_exceptions=True,
    )
    assert sum(result == {"verified": True} for result in results) == 1
    refused = [result for result in results if isinstance(result, svc.DomainAuthError)]
    assert [result.code for result in refused] == ["signup_code_expired"]


async def test_code_attempts_are_limited_even_for_the_right_code(signup):
    fixture = signup
    ticket, binding = await offered(fixture)
    await native_signup.send_code(ticket, binding)
    code = mailed_code(fixture)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(native_signup.CODE_ATTEMPTS):
        with pytest.raises(svc.DomainAuthError) as denied:
            await native_signup.verify_code(ticket, binding, wrong)
        assert denied.value.code == "signup_code_invalid"
    with pytest.raises(native_signup.SignupLimited) as limited:
        await native_signup.verify_code(ticket, binding, code)
    assert limited.value.code == "signup_code_attempts_exceeded" and limited.value.status_code == 429
    with pytest.raises(svc.DomainAuthError):
        await native_signup.submit(ticket, binding, CHOSEN, CHOSEN)
    assert fixture.env.keystone.user_writes == []


async def test_resend_has_a_cooldown_and_a_limit(signup):
    fixture = signup
    redis = await svc._redis()
    ticket, binding = await offered(fixture)
    await native_signup.send_code(ticket, binding)
    first = mailed_code(fixture)
    with pytest.raises(native_signup.SignupLimited) as limited:
        await native_signup.send_code(ticket, binding)
    assert limited.value.code == "signup_code_cooldown" and len(fixture.sent) == 1
    cooldown = native_signup._PREFIX + "addr:" + svc._digest(EMAIL)
    for remaining in (1, 0):
        await redis.delete(cooldown)
        assert (await native_signup.send_code(ticket, binding))["resends_remaining"] == remaining
    await redis.delete(cooldown)
    with pytest.raises(native_signup.SignupLimited) as limited:
        await native_signup.send_code(ticket, binding)
    assert limited.value.code == "signup_code_resend_limit" and len(fixture.sent) == native_signup.CODE_SENDS
    latest = mailed_code(fixture)
    if first != latest:
        with pytest.raises(svc.DomainAuthError):
            await native_signup.verify_code(ticket, binding, first)
    assert await native_signup.verify_code(ticket, binding, latest) == {"verified": True}


async def test_undelivered_code_is_not_redeemable(signup):
    fixture = signup
    fixture.deliver = False
    ticket, binding = await offered(fixture)
    with pytest.raises(svc.DomainAuthUnavailable) as failed:
        await native_signup.send_code(ticket, binding)
    assert failed.value.code == "signup_code_delivery_failed"
    assert await (await svc._redis()).get(native_signup._key("c", svc._digest(ticket))) is None


# ── 3/4. submit ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("chosen", "confirmation", "code"),
    [
        ("elevenchars", "elevenchars", "invalid"),
        ("x" * 1025, "x" * 1025, "invalid"),
        ("contains\x00control!", "contains\x00control!", "invalid"),
        (None, None, "invalid"),
        (CHOSEN, CHOSEN + "x", "mismatch"),
    ],
    ids=["11-chars", "1025-chars", "control", "missing", "mismatch"],
)
async def test_weak_or_unconfirmed_secret_is_refused_without_side_effects(signup, chosen, confirmation, code):
    fixture = signup
    ticket, binding = await verified(fixture)
    with pytest.raises(svc.DomainAuthInvalid) as invalid:
        await native_signup.submit(ticket, binding, chosen, confirmation)
    assert invalid.value.code.endswith("_" + code) and fixture.env.keystone.user_writes == []
    async with fixture.env.db() as session:
        assert (await session.execute(select(SignupRequest))).scalars().all() == []
    # The ticket survives a correctable mistake; exactly 12 and 1024 characters are accepted.
    assert (await native_signup.submit(ticket, binding, "x" * 12, "x" * 12))["status"] == "pending"


async def test_longest_allowed_secret_is_accepted(signup):
    ticket, binding = await verified(signup)
    assert (await native_signup.submit(ticket, binding, "y" * 1024, "y" * 1024))["status"] == "pending"


async def scan_stores_for(fixture, needle):
    """The plaintext must be nowhere in Redis or in any SQL table."""
    redis = await svc._redis()
    for key in await redis.keys("*"):
        kind = await redis.type(key)
        value = await redis.get(key) if kind == "string" else await redis.hgetall(key) if kind == "hash" else kind
        assert needle not in str(key) and needle not in str(value)
    async with fixture.env.db() as session:
        tables = (await session.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))).scalars().all()
        for table in tables:
            for row in (await session.execute(text(f'SELECT * FROM "{table}"'))).all():
                assert needle not in repr(tuple(row))
    return set(tables)


async def test_submit_records_a_request_only_and_never_signs_in(signup):
    fixture = signup
    ks = fixture.env.keystone
    request = await submitted(fixture)
    # No Keystone user, project, role or mapping rule exists for a waiting request.
    assert ks.user_writes == [] and ks.user_rows == {} and ks.project_writes == [] and ks.assignments == []
    assert fixture.mapping_writes == [] and await recorded(fixture) == []
    assert fixture.env.wire.federation.calls == []
    assert (request.status, request.account_state, request.user_id, request.username) == (
        "pending",
        "requested",
        None,
        "dev",
    )
    assert request.mailbox_verified_at is not None and request.source == "oidc"
    assert request.sealed_credential and CHOSEN not in request.sealed_credential
    lifetime = (request.expires_at - request.created_at).total_seconds()
    assert lifetime == native_signup.REQUEST_TTL_SECONDS
    listed = (await enrollment_policy.list_requests())["items"]
    assert [(r["email"], r["username"], r["provider_id"], r["status"]) for r in listed] == [
        (EMAIL, "dev", "cfg:native", "pending")
    ]
    assert listed[0]["mailbox_verified_at"] and listed[0]["created_at"]
    # Reviewers never receive the sealed material.
    assert not any("sealed" in key or "marker" in key for key in listed[0])


async def test_chosen_secret_is_only_ever_stored_sealed_and_never_logged(signup, caplog):
    fixture = signup
    caplog.set_level(logging.DEBUG)
    request = await submitted(fixture)
    # Waiting: only bound ciphertext exists, and Keystone has not been told anything.
    tables = await scan_stores_for(fixture, CHOSEN)
    assert {"signup_requests", "native_mapping_rules"} <= tables
    assert fixture.env.keystone.user_writes == []
    await review(request.id, "approved")
    as_approved_local_account(fixture)
    login, _ = await callback(fixture)
    assert login.user_id == "new-user"
    assert CHOSEN not in caplog.text
    assert "personal_project_intents" in await scan_stores_for(fixture, CHOSEN)
    assert (await the_request(fixture)).sealed_credential is None
    assert not any(column.name.startswith("pass") for column in SignupRequest.__table__.columns)
    # Keystone alone received it, exactly once, at approval.
    creates = [write for write in fixture.env.keystone.user_writes if write[0] == "create"]
    assert len(creates) == 1 and CHOSEN in creates[0][2].values()


async def test_sealed_secret_opens_only_for_its_own_unexpired_request(signup):
    fixture = signup
    ks = fixture.env.keystone
    request = await submitted(fixture)
    assert native_signup._unseal(request)["secret"] == CHOSEN
    for change in (
        {"id": "00000000-0000-4000-8000-00000000000f"},
        {"identity_hash": native_signup._identity_hash(ISSUER, "9999")},
        {"account_marker": "0" * 64},
        {"sealed_credential": request.sealed_credential[:-4] + "AAAA"},
        {"sealed_credential": None},
        {"expires_at": request.created_at},
    ):
        moved = SimpleNamespace(
            **{
                name: getattr(request, name)
                for name in ("id", "identity_hash", "account_marker", "sealed_credential", "expires_at")
            }
        )
        vars(moved).update(change)
        with pytest.raises(HTTPException) as gone:
            native_signup._unseal(moved)
        assert (gone.value.status_code, gone.value.detail) == (409, "signup_request_expired")
    # Ciphertext damaged in SQL: approval refuses and creates nothing.
    async with fixture.env.db() as session:
        row = await session.get(SignupRequest, request.id)
        row.sealed_credential = request.sealed_credential[:-4] + "AAAA"
        await session.commit()
    with pytest.raises(HTTPException) as refused:
        await review(request.id, "approved")
    assert (refused.value.status_code, refused.value.detail) == (409, "signup_request_expired")
    assert ks.user_writes == [] and fixture.mapping_writes == []


async def test_unreviewed_request_expires_with_its_sealed_secret(signup):
    fixture = signup
    ks = fixture.env.keystone
    request = await submitted(fixture)

    async def lapse():
        async with fixture.env.db() as session:
            row = await session.get(SignupRequest, request.id)
            row.expires_at = row.created_at
            await session.commit()

    await lapse()
    # An administrator can no longer approve it; the row and its ciphertext are erased.
    with pytest.raises(HTTPException) as late:
        await review(request.id, "approved")
    assert (late.value.status_code, late.value.detail) == (409, "signup_request_expired")
    async with fixture.env.db() as session:
        assert (await session.execute(select(SignupRequest))).scalars().all() == []
    assert ks.user_writes == [] and fixture.mapping_writes == []
    # The person is offered the form again, and a new request can be approved normally.
    await (await svc._redis()).delete(native_signup._PREFIX + "addr:" + svc._digest(EMAIL))
    request = await submitted(fixture)
    await lapse()
    assert (await enrollment_policy.list_requests())["items"] == []
    result, _ = await callback(fixture)
    assert isinstance(result, svc.AccountSignupRequired)
    await (await svc._redis()).delete(native_signup._PREFIX + "addr:" + svc._digest(EMAIL))
    request = await submitted(fixture)
    await lapse()
    assert await native_signup.purge_expired_requests() == 1
    assert await native_signup.purge_expired_requests() == 0
    assert ks.user_writes == []


async def test_duplicate_submit_is_idempotent(signup):
    fixture = signup
    first, first_binding = await verified(fixture)
    # A second tab obtained its own ticket before the first one was submitted.
    await (await svc._redis()).delete(native_signup._PREFIX + "addr:" + svc._digest(EMAIL))
    second, second_binding = await verified(fixture)
    assert (await native_signup.submit(first, first_binding, CHOSEN, CHOSEN))["status"] == "pending"
    with pytest.raises(svc.DomainAuthError) as used:
        await native_signup.submit(first, first_binding, CHOSEN, CHOSEN)
    assert used.value.code == "invalid_signup_ticket"
    assert await native_signup.submit(second, second_binding, "another-" + CHOSEN, "another-" + CHOSEN) == {
        "status": "pending",
        "email": EMAIL,
        "username": "dev",
    }
    async with fixture.env.db() as session:
        assert len((await session.execute(select(SignupRequest))).scalars().all()) == 1
    assert fixture.env.keystone.user_writes == []
    # The first request's secret stands; the replayed form could not swap it.
    await review((await the_request(fixture)).id, "approved")
    creates = [write for write in fixture.env.keystone.user_writes if write[0] == "create"]
    assert len(creates) == 1 and CHOSEN in creates[0][2].values()


@pytest.mark.parametrize("landed", [True, False], ids=["created-in-keystone", "never-created"])
async def test_unknown_create_outcome_at_approval_is_settled_by_the_marker(signup, landed):
    fixture = signup
    ks = fixture.env.keystone
    create = ks.users.create

    def interrupted(name, domain, **kwargs):
        if landed:
            create(name, domain, **kwargs)
        raise ConnectionError("reply lost")

    request = await submitted(fixture)
    ks.users.create = interrupted
    with pytest.raises(HTTPException) as unknown:
        await review(request.id, "approved")
    assert (unknown.value.status_code, unknown.value.detail) == (503, "signup_account_outcome_unknown")
    stored = await the_request(fixture)
    assert (stored.status, stored.account_state, stored.user_id) == ("pending", "creating", None)
    assert stored.sealed_credential and fixture.mapping_writes == []
    ks.users.create = create
    # Still unapproved: the person gets no exchange and no second form.
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthDenied) and result.code == "signup_approval_pending"
    assert fixture.env.wire.federation.calls == []
    stored = await the_request(fixture)
    if landed:
        # The exact marked account was adopted instead of creating a second one.
        assert (stored.account_state, stored.user_id, stored.sealed_credential) == ("created", "new-user", None)
        assert ks.user_rows["new-user"].enabled is False
    else:
        assert stored.account_state == "creating" and ks.user_rows == {}
    assert (await review(request.id, "approved"))["status"] == "approved"
    assert [user.name for user in ks.user_rows.values()] == ["dev"] and ks.user_rows["new-user"].enabled is True
    assert (await the_request(fixture)).sealed_credential is None


async def test_account_that_appeared_before_submit_is_never_overwritten(signup):
    fixture = signup
    ticket, binding = await verified(fixture)
    restore_account(fixture)
    with pytest.raises(svc.DomainAuthConflict) as changed:
        await native_signup.submit(ticket, binding, CHOSEN, CHOSEN)
    assert changed.value.code == "account_changed" and fixture.env.keystone.user_writes == []


async def test_ticket_is_bound_to_the_provider_revision_and_pin(signup):
    fixture = signup
    ticket, binding = await verified(fixture)
    configure_file_auth(
        fixture.env.settings,
        providers={"native": oidc_fields(native_mapping=fixture.config, scopes=[*GITLAB_SCOPES, "api"])},
        default=["native"],
    )
    with pytest.raises(svc.DomainAuthConflict) as changed:
        await native_signup.submit(ticket, binding, CHOSEN, CHOSEN)
    assert changed.value.code == "provider_changed" and fixture.env.keystone.user_writes == []


# ── API surface ─────────────────────────────────────────────────────────────


async def test_api_signup_ignores_a_client_supplied_email_and_never_returns_a_session(api, signup):
    fixture = signup
    async with api.client as client:
        begun = await client.post("/api/v1/auth/domains/dom-a/providers/cfg:native/authorize")
        state = fixture.env.wire.idp.remember(begun.json()["authorize_url"])
        offer = await client.post("/api/v1/auth/providers/callback", json={"code": "good-code", "state": state})
        assert offer.status_code == 409, offer.text
        body = offer.json()
        assert body["code"] == "account_signup_required" and body["email"] == EMAIL and body["username"] == "dev"
        assert "token" not in body and offer.headers["cache-control"].startswith("no-store")
        ticket = body["signup_ticket"]
        for path, extra in (("code", {}), ("verify", {"code": "123456"})):
            forged = await client.post(
                f"/api/v1/auth/providers/signup/{path}",
                json={"signup_ticket": ticket, "email": "attacker@evil.example", **extra},
            )
            assert forged.status_code == 422 and fixture.sent == []
        sent = await client.post("/api/v1/auth/providers/signup/code", json={"signup_ticket": ticket})
        assert sent.status_code == 200 and sent.json()["sent"] is True
        assert [mail.to for mail in fixture.sent] == ["Dev@corp.example"]
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=api.app),
            base_url="https://api.example.com",
            headers={"Origin": "https://cloud.example.com", "Sec-Fetch-Site": "same-site"},
            cookies={svc.STATE_COOKIE: "someone-elses-browser"},
        ) as other_browser:
            stranger = await other_browser.post(
                "/api/v1/auth/providers/signup/verify",
                json={"signup_ticket": ticket, "code": mailed_code(fixture)},
            )
        assert stranger.status_code == 401 and stranger.json()["code"] == "invalid_signup_ticket"
        proven = await client.post(
            "/api/v1/auth/providers/signup/verify", json={"signup_ticket": ticket, "code": mailed_code(fixture)}
        )
        assert proven.status_code == 200, proven.text
        fields = {"signup_ticket": ticket, "pass" + "word": "short", "pass" + "word_confirm": "short"}
        weak = await client.post("/api/v1/auth/providers/signup", json=fields)
        assert weak.status_code == 422 and weak.json()["code"].endswith("_invalid")
        fields.update({"pass" + "word": CHOSEN, "pass" + "word_confirm": CHOSEN})
        done = await client.post(
            "/api/v1/auth/providers/signup",
            json={**fields, "email": "attacker@evil.example", "username": "root", "enabled": True},
        )
        assert done.status_code == 200, done.text
        assert done.json() == {"status": "pending", "email": EMAIL, "username": "dev"}
        assert "set-cookie" not in done.headers or "afterglow_refresh" not in done.headers["set-cookie"]
        assert CHOSEN not in done.text
        # The submitted ticket is spent: replaying the same form is refused.
        replay = await client.post("/api/v1/auth/providers/signup", json=fields)
        assert replay.status_code == 401 and replay.json()["code"] == "invalid_signup_ticket"
    assert fixture.env.keystone.user_writes == [] and fixture.env.keystone.user_rows == {}
    assert [mail.to for mail in fixture.sent] == ["Dev@corp.example"]
    request = await the_request(fixture)
    assert (request.email, request.username, request.account_state) == (EMAIL, "dev", "requested")
    assert fixture.env.wire.federation.calls == []
    request = await the_request(fixture)
    assert (request.email, request.username) == (EMAIL, "dev")
    assert fixture.env.wire.federation.calls == []


async def test_late_landing_create_is_adopted_after_a_second_approval_attempt(signup):
    fixture = signup
    ks = fixture.env.keystone
    create, late = ks.users.create, []

    def lost(name, domain, **kwargs):
        late.append((name, domain, kwargs))
        raise ConnectionError("reply lost")

    request = await submitted(fixture)
    ks.users.create = lost
    for _ in range(2):
        with pytest.raises(HTTPException) as unknown:
            await review(request.id, "approved")
        assert unknown.value.detail == "signup_account_outcome_unknown"
    # Both attempts carried the same creation marker; the first one now lands in Keystone.
    assert late[0][2]["afterglow_enrollment_id"] == late[1][2]["afterglow_enrollment_id"]
    ks.users.create = create
    create(late[0][0], late[0][1], **late[0][2])
    assert (await review(request.id, "approved"))["status"] == "approved"
    stored = await the_request(fixture)
    assert (stored.account_state, stored.user_id) == ("active", "new-user")
    assert [user.name for user in ks.user_rows.values()] == ["dev"]


async def test_an_earlier_rejection_of_the_same_identity_stands(signup):
    fixture = signup
    async with fixture.env.db() as session:
        session.add(
            SignupRequest(
                id="00000000-0000-4000-8000-000000000001",
                source="oidc",
                identity_hash=native_signup._identity_hash(ISSUER, "4242"),
                binding_hash="legacy",
                email=EMAIL,
                domain_id="dom-a",
                provider_id="cfg:native",
                status="rejected",
            )
        )
        await session.commit()
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthDenied) and result.code == "signup_approval_rejected"
    assert fixture.env.keystone.user_writes == [] and fixture.env.wire.federation.calls == []


async def test_missing_schema_refuses_instead_of_guessing(signup):
    fixture = signup
    async with fixture.env.db() as session:
        await session.execute(text("DROP TABLE signup_requests"))
        await session.commit()
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthUnavailable) and fixture.env.wire.federation.calls == []
    async with fixture.env.db() as session:
        await session.execute(text("DROP TABLE native_mapping_rules"))
        await session.commit()
    restore_account(fixture)
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthUnavailable) and result.code == "native_mapping_unsafe"
    assert fixture.env.wire.federation.calls == []


async def test_signup_is_closed_when_the_provider_cannot_prove_the_account_state(signup):
    fixture = signup
    # Same native provider, but without the GitLab account-state lookup.
    configure_file_auth(
        fixture.env.settings, providers={"native": oidc_fields(native_mapping=fixture.config)}, default=["native"]
    )
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthDenied) and result.code == "provider_account_status_required"
    assert not isinstance(result, svc.AccountSignupRequired) and account_api_calls(fixture) == []
    assert fixture.env.wire.federation.calls == [] and fixture.env.keystone.user_writes == []
    assert await (await svc._redis()).keys(native_signup._PREFIX + "t:*") == []
