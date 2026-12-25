"""Self-service issuing over real SDK calls to a loopback Keystone, with real SQL and Redis code."""

import asyncio
import hashlib
import json
import logging
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import Integer, MetaData, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.deps import get_os_conn, get_token_info, require_admin
from app.api.identity.self_credentials import admin_router, router
from app.models.activity import ActivityLog
from app.models.db import RuntimeSetting
from app.services import activity, domain_auth, keystone, mail_delivery, second_factor_login
from app.services import self_credentials as service
from app.services.cache import _get_redis
from tests.admin_gate import synthetic_verified_admin
from tests.fake_credential_keystone import two_domains

BASE = "/api/v1/profile/credentials"
APPS, KEYS = f"{BASE}/applications", f"{BASE}/access-keys"
SWITCH = "/api/v1/admin/self-service-credentials"
APP_BODY = {"name": "ci", "role_ids": ["member-id"]}
PUBLIC = "https://keystone.cloud.example.com/v3"


@pytest.fixture
async def world(monkeypatch):
    fake = two_domains()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    log_table = ActivityLog.__table__.to_metadata(MetaData())
    log_table.c.id.type = Integer()
    async with engine.begin() as connection:
        await connection.run_sync(log_table.create)
        await connection.run_sync(RuntimeSetting.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    for module in (service, activity):
        monkeypatch.setattr(module, "is_db_available", lambda: True)
        monkeypatch.setattr(module, "get_session_factory", lambda: factory)
    fake.mails = []

    async def mail(**values):
        fake.mails.append(values)

    monkeypatch.setattr(mail_delivery, "enqueue_notification", mail)
    with fake.serve():
        fake.conn = fake.connect("kim-token")
        fake.caller = {
            "user_id": "kim-default",
            "username": "kim",
            "identity_domain_id": "default",
            "domain_id": "default",
            "project_id": "lab-default",
            "connection_project_id": "lab-default",
            "auth_method": "password",
            "started_at": time.time() - 5,
        }
        app = FastAPI()
        app.include_router(router, prefix=BASE)
        app.include_router(admin_router, prefix="/api/v1/admin")
        app.dependency_overrides[get_os_conn] = lambda: fake.conn
        app.dependency_overrides[get_token_info] = lambda: fake.caller
        app.dependency_overrides[require_admin] = synthetic_verified_admin
        fake.app = app

        async def rows():
            async with factory() as session:
                return list((await session.execute(select(ActivityLog))).scalars())

        fake.records = rows
        fake.factory = factory
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            fake.client = client
            try:
                yield fake
            finally:
                fake.conn.close()
    await engine.dispose()


def sign_in_as(world, token):
    world.conn.close()
    world.conn = world.connect(token)


def old_sign_in(world, **changes):
    world.caller = {**world.caller, "started_at": time.time() - 7200, **changes}


def web_key(world, user="kim-default", project="lab-default", name="n", suffix="1"):
    access = "agw" + suffix * 29
    row_id = hashlib.sha256(access.encode()).hexdigest()
    world.credential(row_id, user, project, "ec2", json.dumps({"access": access, "secret": "HIDDEN", "name": name}))
    return row_id


# ── application credentials ─────────────────────────────────────────────────


async def test_an_application_credential_is_issued_listed_viewed_and_deleted(world):
    created = await world.client.post(APPS, json={**APP_BODY, "description": "build"})
    assert created.status_code == 201, created.text
    assert "no-store" in created.headers["Cache-Control"]
    row = created.json()
    assert row["secret"] and row["project_id"] == "lab-default" and row["unrestricted"] is False
    # Keystone adds the implied role, and the answer says so.
    assert {role["name"] for role in row["roles"]} == {"member", "reader"}
    # No expiry was named: 90 days, not "for ever".
    left = datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00")) - datetime.now(UTC)
    assert timedelta(days=89) < left <= timedelta(days=90)

    listed = await world.client.get(APPS)
    viewed = await world.client.get(f"{APPS}/{row['id']}")
    assert [item["id"] for item in listed.json()["items"]] == [row["id"]] and viewed.json()["description"] == "build"
    for response in (listed, viewed):
        assert "no-store" in response.headers["Cache-Control"]
        assert row["secret"] not in response.text and "secret" not in response.json()
    assert (await world.client.delete(f"{APPS}/{row['id']}")).status_code == 204
    assert (await world.client.get(APPS)).json() == {"items": []}
    assert [(r.resource_type, r.action, r.resource_id, r.user_id) for r in await world.records()] == [
        ("application_credential", "create", row["id"], "kim-default"),
        ("application_credential", "delete", row["id"], "kim-default"),
    ]
    assert [mail["user_id"] for mail in world.mails] == ["kim-default"] * 2


async def test_no_expiry_unrestricted_and_access_rules_are_explicit_choices(world):
    rule = {"service": "compute", "method": "GET", "path": "/v2.1/servers"}
    forever = await world.client.post(APPS, json={**APP_BODY, "never_expires": True, "access_rules": [rule]})
    assert forever.status_code == 201 and forever.json()["expires_at"] is None
    assert forever.json()["access_rules"] == [rule]
    wide = await world.client.post(APPS, json={**APP_BODY, "name": "wide", "unrestricted": True})
    assert wide.status_code == 201 and wide.json()["unrestricted"] is True
    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    soon = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    for wrong in (
        {"expires_at": past},
        {"expires_at": soon, "never_expires": True},
        {"unrestricted": True, "access_rules": [rule]},
        {"access_rules": [{**rule, "path": "servers"}]},
        {"access_rules": [rule] * 21},
        {"role_ids": []},
        # Nobody can name an owner or a project.
        {"user_id": "kim-tenant"},
        {"project_id": "lab-tenant"},
    ):
        refused = await world.client.post(APPS, json={**APP_BODY, "name": "x", **wrong})
        assert (refused.status_code, refused.json()) == (422, {"detail": "credential_invalid_input"}), wrong
    assert len(world.applications["kim-default"]) == 2


async def test_only_roles_that_the_person_holds_can_be_passed_on(world):
    refused = await world.client.post(APPS, json={**APP_BODY, "role_ids": ["member-id", "admin-id"]})
    assert (refused.status_code, refused.json()["detail"]) == (403, "credential_scope_denied")
    assert "POST" not in {method for method, _, _ in world.calls}


async def test_an_answer_wider_than_the_request_is_taken_back(world, monkeypatch):
    real = world.app_routes

    def widened(method, user_id, rest, body, token):
        if method == "POST":
            body["application_credential"]["unrestricted"] = True
        return real(method, user_id, rest, body, token)

    monkeypatch.setattr(world, "app_routes", widened)
    refused = await world.client.post(APPS, json=APP_BODY)
    assert (refused.status_code, refused.json()["detail"]) == (502, "credential_scope_denied")
    assert world.applications["kim-default"] == {} and await world.records() == []


async def test_foreign_and_other_project_rows_do_not_exist(world):
    world.application("mine-elsewhere", "kim-default", "lab-tenant")
    world.application("theirs", "kim-tenant", "lab-default")
    assert (await world.client.get(APPS)).json() == {"items": []}
    absent = await world.client.get(f"{APPS}/absent")
    assert absent.status_code == 404
    for item in ("mine-elsewhere", "theirs"):
        for method in ("GET", "DELETE"):
            response = await world.client.request(method, f"{APPS}/{item}")
            assert (response.status_code, response.json()) == (404, absent.json())
    assert world.applications["kim-default"] and world.applications["kim-tenant"]
    assert await world.records() == []


@pytest.mark.parametrize("source", ["application_credential", "trust", "oauth1"])
async def test_a_delegated_sign_in_is_told_why_and_never_replaced_by_an_administrator(world, source, monkeypatch):
    def no_admin(*_args, **_kwargs):
        raise AssertionError("an administrator identity was used")

    for name in ("_get_admin_ks_client", "get_admin_connection"):
        if hasattr(keystone, name):
            monkeypatch.setattr(keystone, name, no_admin)
    world.tokens["bot"] = {**world.tokens["kim-token"], "methods": [source]}
    sign_in_as(world, "bot")
    assert (await world.client.get(f"{BASE}/options")).json()["blocked"] == "credential_delegated_sign_in"
    for path, body in ((APPS, APP_BODY), (KEYS, {"name": "s3"})):
        refused = await world.client.post(path, json=body)
        assert (refused.status_code, refused.json()["detail"]) == (403, "credential_delegated_sign_in")
    assert world.applications == {} and world.credentials == {}


@pytest.mark.parametrize(
    ("status", "code", "detail"),
    [
        (403, 403, "credential_sign_in_refused"),  # federated or rescoped token that Keystone refuses
        (404, 409, "credential_roles_not_assigned"),  # roles that exist only in a federated token
        (409, 409, "credential_conflict"),
        (400, 400, "credential_native_invalid"),
        (401, 401, "credential_sign_in_expired"),
        (500, 503, "credential_unavailable"),
    ],
)
async def test_every_refusal_of_keystone_has_its_own_reason(world, status, code, detail):
    world.fail = {"POST /users/kim-default/application_credentials": status}
    response = await world.client.post(APPS, json=APP_BODY)
    assert (response.status_code, response.json()["detail"]) == (code, detail)
    assert "UPSTREAM" not in response.text and await world.records() == []


async def test_expired_native_session_asks_for_a_new_sign_in(world):
    world.tokens["kim-token"]["expired"] = True
    for method, path, body in (
        ("GET", f"{BASE}/options", None),
        ("GET", APPS, None),
        ("GET", KEYS, None),
        ("POST", APPS, APP_BODY),
        ("DELETE", f"{KEYS}/x", None),
    ):
        response = await world.client.request(method, path, json=body)
        assert (response.status_code, response.json()["detail"]) == (401, "credential_sign_in_expired"), path


async def test_without_a_session_nothing_is_answered(world):
    world.app.dependency_overrides.pop(get_token_info)
    world.app.dependency_overrides.pop(get_os_conn)
    for method, path in (
        ("GET", APPS),
        ("GET", KEYS),
        ("POST", APPS),
        ("DELETE", f"{APPS}/x"),
        ("GET", f"{BASE}/options"),
    ):
        response = await world.client.request(method, path, json=APP_BODY if method == "POST" else None)
        assert response.status_code == 401, path
        forged = await world.client.request(method, path, headers={"Authorization": "Bearer not.a.token"})
        assert forged.status_code in (401, 422), path
    assert world.calls == []


# ── access keys ─────────────────────────────────────────────────────────────


async def test_an_access_key_is_issued_listed_and_deleted(world):
    created = await world.client.post(KEYS, json={"name": "backup"})
    assert created.status_code == 201, created.text
    row = created.json()
    stored = json.loads(world.credentials[row["id"]]["blob"])
    assert (stored["access"], stored["secret"]) == (row["access"], row["secret"]) and len(row["access"]) == 32
    listed = await world.client.get(KEYS)
    assert row["secret"] not in listed.text and "blob" not in listed.text
    assert [(item["name"], item["deletable"]) for item in listed.json()["items"]] == [("backup", True)]
    assert (await world.client.delete(f"{KEYS}/{row['id']}")).status_code == 204
    assert world.credentials == {}
    assert [(r.resource_type, r.action) for r in await world.records()] == [
        ("access_key", "create"),
        ("access_key", "delete"),
    ]


async def test_internal_types_and_foreign_keys_do_not_exist(world):
    internal = ("totp", "totp-recovery", "mfa", "cert", "afterglow-service")
    for kind in internal:
        world.credential(f"row-{kind}", "kim-default", "lab-default", kind, '{"access":"agwx","secret":"SEED"}')
    foreign = web_key(world, user="kim-tenant", suffix="2")
    elsewhere = web_key(world, project="lab-tenant", suffix="3")
    # The fake ignores policies, so the refusal is this service's own.
    listed = await world.client.get(KEYS)
    assert listed.json() == {"items": []} and "SEED" not in listed.text
    before = dict(world.credentials)
    for item in [f"row-{kind}" for kind in internal] + [foreign, elsewhere, "absent"]:
        response = await world.client.delete(f"{KEYS}/{item}")
        assert (response.status_code, response.json()) == (404, {"detail": "credential_not_found"}), item
    refused = await world.client.post(KEYS, json={"name": "x", "type": "totp"})
    assert refused.status_code == 422
    assert world.credentials == before and await world.records() == []


async def test_keys_that_afterglow_manages_are_shown_but_never_deleted(world):
    managed = "a" * 64
    world.credential(managed, "kim-default", "lab-default", "ec2", '{"access":"0f0f","secret":"MANAGED"}')
    listed = await world.client.get(KEYS)
    assert [(i["access"], i["deletable"]) for i in listed.json()["items"]] == [("0f0f", False)]
    assert "MANAGED" not in listed.text
    refused = await world.client.delete(f"{KEYS}/{managed}")
    assert (refused.status_code, refused.json()["detail"]) == (409, "credential_key_in_use")
    assert managed in world.credentials


async def test_browser_uploads_never_depend_on_a_key_that_a_person_can_delete(world, monkeypatch):
    monkeypatch.setenv("OS_AUTH_URL", world.endpoint + "/v3")
    from app.config import get_settings

    get_settings.cache_clear()
    web_key(world)
    first = await asyncio.to_thread(keystone.ensure_ec2_credentials, "kim-token", "kim-default", "lab-default")
    assert not first["access"].startswith("agw") and len(world.credentials) == 2
    again = await asyncio.to_thread(keystone.ensure_ec2_credentials, "kim-token", "kim-default", "lab-default")
    assert again == first and len(world.credentials) == 2


# ── presence, limits, switch ────────────────────────────────────────────────


async def test_a_stolen_older_session_cannot_issue(world, monkeypatch):
    seen, revoked = [], []

    def authenticate(name, password, _project, domain_id, **_kwargs):
        seen.append((name, domain_id))
        if password != "right":
            from keystoneauth1.exceptions import Unauthorized

            raise Unauthorized("no")
        return {"token": "proof", "user_id": "kim-default", "identity_domain_id": domain_id}

    async def revoke(token):
        revoked.append(token)

    monkeypatch.setattr(keystone, "authenticate", authenticate)
    monkeypatch.setattr(second_factor_login, "enabled", lambda: False)
    monkeypatch.setattr(domain_auth, "_revoke_quietly", revoke)
    old_sign_in(world)
    options = (await world.client.get(f"{BASE}/options")).json()
    assert options["confirmation"]["recent"] is False and options["confirmation"]["method"] == "password"
    missing = await world.client.post(APPS, json=APP_BODY)
    assert (missing.status_code, missing.json()["detail"]) == (403, "credential_confirmation_required")
    wrong = await world.client.post(APPS, json={**APP_BODY, "confirmation": {"password": "wrong-PW"}})
    assert (wrong.status_code, wrong.json()["detail"]) == (403, "credential_confirmation_failed")
    assert world.applications == {} and "wrong-PW" not in wrong.text
    right = await world.client.post(APPS, json={**APP_BODY, "confirmation": {"password": "right"}})
    assert right.status_code == 201
    # The proof belongs to the signed-in account and does not live on.
    assert set(seen) == {("kim", "default")} and revoked == ["proof"]
    records = await world.records()
    assert [r.extra["confirmed_by"] for r in records] == ["password"] and "right" not in str(records[0].extra)


async def test_a_second_factor_and_a_foreign_proof_are_told_apart(world, monkeypatch):
    old_sign_in(world)
    answers = {}

    async def reauthenticate(account, password, code):
        if code is None:
            raise second_factor_login.SecondFactorRequired("ticket")
        if code == "000000":
            raise domain_auth.DomainAuthUnauthenticated("x")
        return answers

    async def revoke(_token):
        pass

    monkeypatch.setattr(second_factor_login, "reauthenticate", reauthenticate)
    monkeypatch.setattr(domain_auth, "_revoke_quietly", revoke)

    async def attempt(**confirmation):
        response = await world.client.post(KEYS, json={"name": "k", "confirmation": confirmation})
        return response.status_code, response.json().get("detail")

    assert await attempt(password="p") == (403, "credential_code_required")
    assert await attempt(password="p", code="000000") == (403, "credential_confirmation_failed")
    answers.update(token="t", user_id="kim-tenant", identity_domain_id="tenant")
    assert await attempt(password="p", code="123456") == (403, "credential_confirmation_failed")
    assert world.credentials == {}
    answers.update(user_id="kim-default", identity_domain_id="default")
    assert (await attempt(password="p", code="123456"))[0] == 201


async def test_a_federated_account_signs_in_again_instead_of_typing_a_password(world):
    old_sign_in(world, auth_method="federated")
    assert (await world.client.get(f"{BASE}/options")).json()["confirmation"]["method"] == "sign_in"
    refused = await world.client.post(APPS, json={**APP_BODY, "confirmation": {"password": "anything"}})
    assert (refused.status_code, refused.json()["detail"]) == (403, "credential_sign_in_again")
    world.caller = {**world.caller, "started_at": time.time() - 30}
    assert (await world.client.post(APPS, json=APP_BODY)).status_code == 201


# Fixed names: a time in the name differs between parallel test processes, which then refuse to run.
@pytest.mark.parametrize(
    "started_at", [None, "nan", float("inf"), time.time() + 86400 * 365], ids=["none", "nan", "inf", "future"]
)
async def test_an_unusable_session_start_is_not_recent(world, started_at):
    old_sign_in(world, started_at=started_at)
    refused = await world.client.post(APPS, json=APP_BODY)
    assert (refused.status_code, refused.json()["detail"]) == (403, "credential_confirmation_required")


async def test_attempts_are_counted_and_need_redis(world, monkeypatch):
    for index in range(service.ATTEMPT_LIMIT):
        assert (await world.client.post(KEYS, json={"name": f"k{index}"})).status_code == 201
    refused = await world.client.post(KEYS, json={"name": "more"})
    assert (refused.status_code, refused.json()["detail"]) == (429, "credential_too_many_attempts")
    redis = await _get_redis()
    keys = [key async for key in redis.scan_iter("afterglow:self_credentials:attempts:*")]
    assert len(keys) == 1 and 0 < await redis.ttl(keys[0]) <= service.ATTEMPT_WINDOW_SECONDS

    async def down():
        raise ConnectionError

    monkeypatch.setattr(domain_auth, "_redis", down)
    closed = await world.client.post(KEYS, json={"name": "more"})
    assert (closed.status_code, closed.json()["detail"]) == (503, "credential_limit_unavailable")


async def test_the_number_per_person_is_limited_across_projects(world):
    for index in range(service.MAX_APPLICATIONS):
        world.application(f"a{index}", "kim-default", "lab-tenant" if index % 2 else "lab-default")
    refused = await world.client.post(APPS, json=APP_BODY)
    assert (refused.status_code, refused.json()["detail"]) == (409, "credential_limit_reached")
    for index in range(service.MAX_ACCESS_KEYS):
        web_key(world, project="lab-tenant", suffix="0123456789"[index])
    refused = await world.client.post(KEYS, json={"name": "k"})
    assert (refused.status_code, refused.json()["detail"]) == (409, "credential_limit_reached")
    # A lower limit of Keystone itself is named as such.
    world.applications["kim-default"].clear()
    world.app_limit = 0
    refused = await world.client.post(APPS, json=APP_BODY)
    assert (refused.status_code, refused.json()["detail"]) == (409, "credential_provider_limit")


async def test_parallel_requests_cannot_pass_the_limit(world):
    for index in range(service.MAX_ACCESS_KEYS - 1):
        web_key(world, suffix="0123456789"[index])
    world.delay = 0.05
    answers = await asyncio.gather(*(world.client.post(KEYS, json={"name": f"p{i}"}) for i in range(4)))
    assert sorted(answer.status_code for answer in answers) == [201, 409, 409, 409]
    assert len(world.credentials) == service.MAX_ACCESS_KEYS


async def test_an_administrator_turns_issuing_off_but_never_the_deletion(world):
    row_id = web_key(world)
    member, administrator = world.caller, {**world.caller, "is_system_admin": True}
    assert (await world.client.get(SWITCH)).status_code == 403
    world.caller = administrator
    assert (await world.client.get(SWITCH)).json() == {"applications": True, "access_keys": True}
    changed = await world.client.put(SWITCH, json={"access_keys": False})
    # Only the named kind changes; naming none is refused instead of meaning something.
    assert (changed.status_code, changed.json()) == (200, {"applications": True, "access_keys": False})
    assert (await world.client.put(SWITCH, json={"applications": True})).json()["access_keys"] is False
    assert (await world.client.put(SWITCH, json={})).status_code == 422
    world.caller = member
    assert (await world.client.get(f"{BASE}/options")).json()["enabled"] == {"applications": True, "access_keys": False}
    refused = await world.client.post(KEYS, json={"name": "k"})
    assert (refused.status_code, refused.json()["detail"]) == (403, "credential_issuing_disabled")
    assert (await world.client.post(APPS, json=APP_BODY)).status_code == 201
    assert (await world.client.delete(f"{KEYS}/{row_id}")).status_code == 204
    assert (await world.records())[0].extra["access_keys"] is False


async def test_only_administrators_change_the_switch_and_an_unreadable_one_closes_issuing(world, monkeypatch):
    body = {"applications": False, "access_keys": False}
    assert (await world.client.put(SWITCH, json=body)).status_code == 403
    monkeypatch.setattr(service, "is_db_available", lambda: False)
    refused = await world.client.post(APPS, json=APP_BODY)
    assert (refused.status_code, refused.json()["detail"]) == (503, "credential_switch_unavailable")
    assert world.applications == {}


# ── secrets, addresses, notices ─────────────────────────────────────────────


async def test_secrets_reach_no_log_record_notice_or_cache(world, caplog):
    for name in ("", "openstack", "keystoneauth", "keystoneauth.session", "keystoneauth.identity", "urllib3", "app"):
        caplog.set_level(logging.DEBUG, logger=name or None)
    application = (await world.client.post(APPS, json=APP_BODY)).json()
    key = (await world.client.post(KEYS, json={"name": "s3"})).json()
    await world.client.get(KEYS)
    world.fail = {"POST /credentials": 500}
    assert (await world.client.post(KEYS, json={"name": "fails"})).status_code == 503
    sent = [
        json.loads(json.loads(raw)["credential"]["blob"])
        for m, p, raw in world.calls
        if (m, p) == ("POST", "/credentials")
    ]
    secrets = [application["secret"], key["secret"], *(blob["secret"] for blob in sent)]
    assert len(set(secrets)) == 3
    assert "keystoneauth" in {record.name.partition(".")[0] for record in caplog.records}  # The logger was on.
    redis = await _get_redis()
    cached = []
    async for name in redis.scan_iter("*"):
        cached.append(str(name) + str(await redis.dump(name)))
    haystack = "\n".join(
        [caplog.text]
        + [f"{record.getMessage()} {record.args}" for record in caplog.records]
        + [json.dumps([r.resource_name, r.extra, r.error_message]) for r in await world.records()]
        + [json.dumps(mail) for mail in world.mails]
        + cached
    )
    for secret in secrets:
        assert secret not in haystack


async def test_a_mail_problem_does_not_lose_the_one_time_secret(world, monkeypatch, caplog):
    async def broken(**_values):
        raise RuntimeError("mail is down")

    monkeypatch.setattr(mail_delivery, "enqueue_notification", broken)
    created = await world.client.post(KEYS, json={"name": "k"})
    assert created.status_code == 201 and created.json()["secret"]
    assert "Account notice could not be queued" in caplog.text


async def test_a_lost_answer_is_not_called_a_failure(world, monkeypatch):
    def lost(*_args, **_kwargs):
        raise ConnectionError("SECRET-IN-ERROR")

    monkeypatch.setattr(world.conn.identity, "post", lost)
    response = await world.client.post(KEYS, json={"name": "k"})
    assert (response.status_code, response.json()) == (502, {"detail": "credential_outcome_unknown"})


def identity(url, interface="public", region="RegionOne"):
    return {"type": "identity", "endpoints": [{"interface": interface, "region_id": region, "url": url}]}


async def test_only_reachable_addresses_are_handed_out(world, monkeypatch):
    from app.config import get_settings

    async def endpoints(catalog=(), **env):
        for name in ("OS_PUBLIC_AUTH_URL", "OS_PUBLIC_S3_ENDPOINT", "OS_S3_ENDPOINT"):
            monkeypatch.setenv(name, env.get(name, ""))
        monkeypatch.setenv("OS_AUTH_URL", "http://10.0.0.5:5000/v3")
        monkeypatch.setenv("OS_REGION_NAME", "RegionOne")
        get_settings.cache_clear()
        world.tokens["kim-token"]["catalog"] = list(catalog)
        sign_in_as(world, "kim-token")
        return (await world.client.get(f"{BASE}/options")).json()["endpoints"]

    nothing = {"auth_url": None, "region": "RegionOne", "s3_url": None}
    assert await endpoints() == nothing
    for hidden in (
        "http://10.0.0.5:5000/v3",
        "http://keystone:5000/v3",
        "http://keystone.openstack.svc.cluster.local:5000",
        "http://127.0.0.1:5000",
        "https://user:pw@keystone.example.com",
        "ftp://keystone.example.com",
        "https://keystone.example.com/v3?x=1",
    ):
        assert await endpoints([identity(hidden)]) == nothing, hidden
    assert await endpoints([identity(PUBLIC, "internal")]) == nothing
    assert await endpoints([identity(PUBLIC, region="Other")]) == nothing
    assert (await endpoints([identity(PUBLIC)]))["auth_url"] == PUBLIC
    assert (await endpoints([identity(PUBLIC.removesuffix("/v3"))]))["auth_url"] == PUBLIC
    # The operator's own word counts, also for an address inside a campus network.
    configured = await endpoints(
        OS_PUBLIC_AUTH_URL="https://10.1.2.3:5000", OS_PUBLIC_S3_ENDPOINT="https://s3.campus.lan/"
    )
    assert (configured["auth_url"], configured["s3_url"]) == ("https://10.1.2.3:5000/v3", "https://s3.campus.lan")
    assert (await endpoints(OS_S3_ENDPOINT="http://10.0.0.9:8080"))["s3_url"] is None
    assert (await endpoints(OS_S3_ENDPOINT="https://s3.example.com"))["s3_url"] == "https://s3.example.com"


async def test_a_project_of_another_token_is_not_used(world):
    world.caller = {**world.caller, "project_id": "lab-tenant"}
    options = (await world.client.get(f"{BASE}/options")).json()
    assert options["blocked"] == "credential_project_required" and options["context"] is None
    refused = await world.client.post(APPS, json=APP_BODY)
    assert (refused.status_code, refused.json()["detail"]) == (409, "credential_project_required")
