"""Canonical linking consumers with signed IdP wire, native directory doubles,
real endpoints/JWT/Redis; no live native attachment capability is asserted."""

import re
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import quote

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from app.models.auth_settings import AuthSettings
from app.models.domain_iam import DomainEnrollment
from app.models.enrollment_policy import EnrollmentPolicy, SignupRequest
from app.services import domain_auth as svc
from app.services import jwt_service, keystone, session_store
from tests.test_domain_auth import CLIENT_ID, ISSUER, SECRET, oidc_fields, start
from tests.test_domain_auth import api as api
from tests.test_domain_auth import db as db
from tests.test_domain_auth import env as env
from tests.test_domain_auth import keystone_admin as keystone_admin
from tests.test_domain_auth import public_dns as public_dns
from tests.test_domain_auth import settings as settings
from tests.test_domain_auth import wire as wire


@pytest.fixture
async def external_env(env, monkeypatch):
    """Real enrollment/approval SQL and native grant readback; quota wire isolated."""
    from app.services import (
        account_spaces,
        domain_iam,
        domain_scope,
        enrollment_policy,
        identity_roles,
        project_service,
        quota_native,
    )
    from tests.test_project_membership_roles import Membership

    env.keystone.user_rows.clear()
    env.keystone.catalog = Membership().catalog
    for did, pid in (("dom-a", "default-a"), ("dom-b", "default-b")):
        env.keystone.project_rows[pid] = SimpleNamespace(
            id=pid, name="Default", domain_id=did, enabled=True, parent_id=None
        )
    env.settings.os_username = "operational-admin"
    env.settings.service_manila_enabled = False
    env.settings.smtp_from_address = "cloud@example.test"
    env.settings.auth = AuthSettings.model_validate({"default": {"auto_join_email_domains": {}}})
    monkeypatch.setattr(domain_iam, "get_settings", lambda: env.settings)
    monkeypatch.setattr(enrollment_policy, "get_settings", lambda: env.settings)
    monkeypatch.setattr(enrollment_policy, "get_session_factory", lambda: env.db)
    monkeypatch.setattr(account_spaces, "get_session_factory", lambda: env.db)
    monkeypatch.setattr(keystone, "get_admin_project_connection", lambda: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(identity_roles, "_applied", AsyncMock())
    monkeypatch.setattr(project_service, "invalidate_project_lists", AsyncMock())
    monkeypatch.setattr(domain_scope, "invalidate_authority", AsyncMock())
    monkeypatch.setattr(
        project_service,
        "inspect_project_empty",
        AsyncMock(return_value={"can_delete": False, "resources": [{"status": "unavailable", "count": None}]}),
    )
    async with env.db() as session:
        session.add(
            EnrollmentPolicy(
                id=1,
                revision=1,
                public_signup_enabled=False,
                approval_mode="auto",
                personal_quotas={"instances": 0},
                updated_by_user_id="reviewer",
                updated_at=datetime.now(UTC),
            )
        )
        await session.commit()

    # OIDC never creates an account without an administrator decision, even in auto mode.
    # These account-shape tests stand in for that administrator: while the policy is "auto"
    # the pending OIDC request is approved exactly as the review endpoint records it.
    real_approval = enrollment_policy.require_signup_approval
    env.administrator_approves_oidc = True

    async def reviewed_approval(session, **identity):
        try:
            return await real_approval(session, **identity)
        except HTTPException as exc:
            if identity.get("source") != "oidc" or exc.detail != "signup_approval_pending":
                raise
            async with env.db() as sql:
                policy = await sql.get(EnrollmentPolicy, 1)
                if not env.administrator_approves_oidc or policy.approval_mode != "auto":
                    raise
                for request in (
                    await sql.execute(select(SignupRequest).where(SignupRequest.status == "pending"))
                ).scalars():
                    request.status = "approved"
                    request.reviewed_at = datetime.now(UTC)
                    request.reviewed_by_user_id = "reviewer"
                await sql.commit()
            return await real_approval(session, **identity)

    monkeypatch.setattr(enrollment_policy, "require_signup_approval", reviewed_approval)

    env.quota_applications = []
    limits = {}

    def read_quota(conn, pid, section):
        values = limits.setdefault((pid, section), {key: 100 for key in quota_native.QUOTA_FIELDS[section].values()})
        return {key: {"limit": value, "in_use": 0} for key, value in values.items()}

    def write_quota(conn, pid, section, values):
        assert env.keystone.projects.get(pid).enabled is False
        assert env.keystone.users.get("new-user").enabled is False
        limits[(pid, section)].update(values)
        env.quota_applications.append((pid, section, dict(values)))

    monkeypatch.setattr(quota_native, "get_section", read_quota)
    monkeypatch.setattr(quota_native, "update_section", write_quota)
    env.wire.federation.user_id = "new-user"
    env.wire.federation.native_users = env.keystone.user_rows
    return env


async def external_provider(env, kind="oidc", domain_id="dom-a"):
    fields = (
        oidc_fields()
        if kind == "oidc"
        else {
            "name": "GitHub",
            "kind": "github",
            "client_id": CLIENT_ID,
            "client_secret": SECRET,
            "keystone_idp_id": "idp-a",
            "keystone_protocol_id": "github",
        }
    )
    provider = await svc.create_provider(domain_id, actor_user_id="manager", fields=fields)
    env.settings.auth.default.auto_join_email_domains[provider["id"]] = ["corp.example"]
    return provider


async def set_approval_mode(env, mode):
    async with env.db() as session:
        policy = await session.get(EnrollmentPolicy, 1)
        policy.approval_mode = mode
        await session.commit()


@pytest.fixture
def external_api(external_env, monkeypatch):
    from app.api.identity import domain_auth as routes
    from app.rate_limit import limiter

    app = FastAPI()
    app.state.limiter = limiter
    app.include_router(routes.public_router, prefix="/api/v1/auth")
    validate = Mock(side_effect=AssertionError("Unfinished enrollment must not validate native tokens"))
    monkeypatch.setattr(keystone, "validate_token", validate)
    return SimpleNamespace(
        client=httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://api.example.com",
            headers={"Origin": "https://cloud.example.com", "Sec-Fetch-Site": "same-site"},
        ),
        validate=validate,
    )


async def external_callback(client, env, provider):
    begun = await client.post(f"/api/v1/auth/domains/dom-a/providers/{provider['id']}/authorize")
    assert begun.status_code == 200, begun.text
    state = env.wire.idp.remember(begun.json()["authorize_url"])
    return await client.post("/api/v1/auth/providers/callback", json={"code": "good-code", "state": state})


@pytest.mark.parametrize("kind", ["oidc", "github"])
@pytest.mark.parametrize("visible", [True, False])
async def test_external_account_home_and_personal_project_preserve_reader_only_org_grants(external_env, kind, visible):
    from app.services import account_spaces, domain_projects, project_service
    from tests.test_project_membership_roles import rid

    env = external_env
    async with env.db() as session:
        policy = await session.get(EnrollmentPolicy, 1)
        policy.public_signup_button_visible = visible
        await session.commit()
        assert policy.public_signup_enabled is False
    provider = await external_provider(env, kind)
    state, browser = await start(env.wire.idp, provider["id"])
    first = await svc.complete_authorization("good-code", state, browser)
    user = env.keystone.users.get(first.user_id)
    home = user.domain_id
    assert first.domain_id == "dom-a" and home not in {"dom-a", "dom-b"}
    assert user.enabled is True and user.afterglow_local_password is False
    assert not hasattr(user, "password")
    assert all("password" not in fields for _, _, fields in env.keystone.user_writes)
    personal = account_spaces.personal_project(user.id, ks=env.keystone)
    assert personal["enabled"] is True
    assert project_service._direct_ids(env.keystone.role_assignments.list(project=personal["id"]), user.id) == {
        rid("member"),
    }
    assert project_service._direct_ids(env.keystone.role_assignments.list(project="default-a"), user.id) == {
        rid("project_reader"),
    }
    domain_projects.assert_membership(user.id, "dom-a", ks=env.keystone)
    assert env.keystone.domains.get(home).name == "Accounts" and home == "dom-accounts"
    assert personal["domain_id"] == "dom-personal" != home
    primary = env.keystone.projects.get(personal["id"])
    assert primary.afterglow_personal_user_id == user.id and primary.afterglow_personal_primary is True
    assert vars(env.keystone.domains.get(personal["domain_id"])) == {
        "id": "dom-personal",
        "name": "Personal",
        "enabled": True,
    }
    assert domain_projects.default_project(personal["domain_id"], ks=env.keystone) is None
    assert not domain_projects.has_manager(user.id, "dom-a", ks=env.keystone)
    assert env.quota_applications == [
        (personal["id"], "compute", {"instances": 0}),
        (personal["id"], "volume", {"backup_gigabytes": 300}),
    ]

    # Approval and admission changes cannot reapprove or move an existing link.
    await set_approval_mode(env, "admin")
    env.settings.auth.default.auto_join_email_domains.clear()
    state, browser = await start(env.wire.idp, provider["id"])
    again = await svc.complete_authorization("good-code", state, browser)
    assert again.user_id == first.user_id and again.domain_id == "dom-a"
    assert user.domain_id == home and not env.keystone.domain_writes

    # The account's personal workspace is not authority to enter another organization.
    other = await external_provider(env, kind, "dom-b")
    env.settings.auth.default.auto_join_email_domains.clear()
    state, browser = await start(env.wire.idp, other["id"], "dom-b")
    exchanges = len(env.wire.federation.calls)
    with pytest.raises(svc.DomainAuthDenied) as denied:
        await svc.complete_authorization("good-code", state, browser)
    assert denied.value.code == "invitation_required"
    assert len(env.wire.federation.calls) == exchanges
    # Model separately accepted invitation authority with an actual native grant.
    env.keystone.roles.grant(rid("project_reader"), user=user.id, project="default-b")
    state, browser = await start(env.wire.idp, other["id"], "dom-b")
    joined = await svc.complete_authorization("good-code", state, browser)
    assert joined.user_id == first.user_id and joined.domain_id == "dom-b"
    assert user.domain_id == home and len(env.keystone.user_rows) == 1
    async with env.db() as session:
        enrollment = (await session.execute(select(DomainEnrollment))).scalar_one()
        assert enrollment.status == "accepted" and enrollment.identity_domain_id == home
        assert enrollment.personal_quotas == {"instances": 0}
        # Auto mode queues nothing for GitHub; OIDC always consumes one administrator decision.
        requests = (await session.execute(select(SignupRequest))).scalars().all()
        assert [r.status for r in requests] == (["consumed"] if kind == "oidc" else [])


@pytest.mark.parametrize("origin", ["sql", "config"])
@pytest.mark.parametrize(
    "admission", ["absent", "disabled", "different_signup_host", "different_login_host", "allowed"]
)
async def test_new_oidc_organization_admission_intersects_file_rules_and_saved_manager_policy(
    external_env, origin, admission
):
    from app.services import account_spaces, project_service
    from tests.test_domain_auth import configure_file_auth
    from tests.test_project_membership_roles import rid

    env = external_env
    if origin == "config":
        configure_file_auth(env.settings, default=["corp"])
        env.settings.auth.default.auto_join_email_domains = {"corp": ["corp.example"]}
        provider_id = "cfg:corp"
    else:
        provider_id = (await external_provider(env))["id"]
    env.settings.auth.public_signup_button_visible = False
    async with env.db() as session:
        policy = await session.get(EnrollmentPolicy, 1)
        policy.public_signup_button_visible = False
        await session.commit()
    if admission != "absent":
        env.settings.smtp_enabled, env.settings.smtp_host = True, "smtp.example"
        await svc.update_policy(
            "dom-a",
            actor_user_id="manager",
            password_enabled=True,
            allowed_email_domains=["other.example"] if admission == "different_login_host" else [],
            signup_enabled=admission != "disabled",
            signup_email_domains=["other.example"]
            if admission in {"different_signup_host", "different_login_host"}
            else ["corp.example"],
            expected_revision=0,
        )

    async def finish():
        if origin == "config" and admission != "different_login_host":
            with pytest.raises(svc.AccountEntryRequired) as proposal:
                await svc.complete_authorization("good-code", state, browser)
            return await svc.complete_account_entry(proposal.value.entry_token, browser, action="create")
        return await svc.complete_authorization("good-code", state, browser)

    state, browser = await start(env.wire.idp, provider_id)
    if admission in {"disabled", "different_signup_host", "different_login_host"}:
        with pytest.raises(svc.DomainAuthDenied) as denied:
            await finish()
        assert denied.value.code == ("signup_disabled" if admission == "disabled" else "email_domain_not_allowed")
        assert not env.keystone.user_rows and not env.keystone.user_writes
        assert not env.keystone.assignments and not env.keystone.project_writes
        assert not env.wire.federation.calls and not env.quota_applications
        return
    first = await finish()
    user = env.keystone.users.get(first.user_id)
    assert user.domain_id == "dom-accounts"
    assert account_spaces.personal_project(user.id, ks=env.keystone)["domain_id"] == "dom-personal"
    assert project_service._direct_ids(env.keystone.role_assignments.list(project="default-a"), user.id) == {
        rid("project_reader")
    }
    env.settings.smtp_enabled, env.settings.smtp_host = True, "smtp.example"
    current = await svc.get_policy("dom-a")
    saved = await svc.update_policy(
        "dom-a",
        actor_user_id="manager",
        password_enabled=True,
        allowed_email_domains=["corp.example"],
        signup_enabled=False,
        signup_email_domains=[],
        expected_revision=current.revision,
    )
    writes = list(env.keystone.user_writes)
    state, browser = await start(env.wire.idp, provider_id)
    assert (await svc.complete_authorization("good-code", state, browser)).user_id == first.user_id
    assert env.keystone.user_writes == writes
    await svc.update_policy(
        "dom-a",
        actor_user_id="manager",
        password_enabled=True,
        allowed_email_domains=["other.example"],
        signup_enabled=False,
        signup_email_domains=[],
        expected_revision=saved["revision"],
    )
    state, browser = await start(env.wire.idp, provider_id)
    with pytest.raises(svc.DomainAuthDenied) as denied:
        await svc.complete_authorization("good-code", state, browser)
    assert denied.value.code == "email_domain_not_allowed"
    assert env.keystone.user_writes == writes


async def test_manager_signup_permission_does_not_replace_required_operator_autojoin(external_env):
    env = external_env
    provider = await external_provider(env)
    env.settings.auth.default.auto_join_email_domains = {}
    env.settings.smtp_enabled, env.settings.smtp_host = True, "smtp.example"
    await svc.update_policy(
        "dom-a",
        actor_user_id="manager",
        password_enabled=True,
        allowed_email_domains=["corp.example"],
        signup_enabled=True,
        signup_email_domains=["corp.example"],
        expected_revision=0,
    )
    state, browser = await start(env.wire.idp, provider["id"])
    with pytest.raises(svc.DomainAuthDenied) as denied:
        await svc.complete_authorization("good-code", state, browser)
    assert denied.value.code == "invitation_required"
    assert not env.keystone.user_rows and not env.keystone.assignments
    assert not env.keystone.user_writes and not env.wire.federation.calls


@pytest.mark.parametrize("origin", ["sql", "config"])
@pytest.mark.parametrize("admission", ["disabled", "different_signup_host"])
async def test_saved_manager_policy_blocks_bound_nonmember_readmission_without_grant(
    external_env, monkeypatch, origin, admission
):
    from app.services import domain_projects
    from tests.test_domain_auth import configure_file_auth
    from tests.test_project_membership_roles import rid

    env = external_env
    if origin == "config":
        configure_file_auth(env.settings, default=["corp"])
        env.settings.auth.default.auto_join_email_domains = {"corp": ["corp.example"]}
        provider_id = "cfg:corp"
    else:
        provider_id = (await external_provider(env))["id"]
    state, browser = await start(env.wire.idp, provider_id)
    if origin == "config":
        with pytest.raises(svc.AccountEntryRequired) as required:
            await svc.complete_authorization("good-code", state, browser)
        first = await svc.complete_account_entry(required.value.entry_token, browser, action="create")
    else:
        first = await svc.complete_authorization("good-code", state, browser)
    env.keystone.roles.revoke(rid("project_reader"), user=first.user_id, project="default-a")
    assert env.keystone.role_assignments.list(project="default-a", user=first.user_id) == []
    env.settings.smtp_enabled, env.settings.smtp_host = True, "smtp.example"
    await svc.update_policy(
        "dom-a",
        actor_user_id="manager",
        password_enabled=True,
        allowed_email_domains=[],
        signup_enabled=admission != "disabled",
        signup_email_domains=["other.example"] if admission == "different_signup_host" else [],
        expected_revision=0,
    )
    reader = AsyncMock(side_effect=AssertionError("Denied nonmember must not receive a reader grant"))
    monkeypatch.setattr(domain_projects, "_ensure_reader", reader)
    assignments = list(env.keystone.assignments)
    writes = list(env.keystone.user_writes)
    exchanges = len(env.wire.federation.calls)
    state, browser = await start(env.wire.idp, provider_id)
    with pytest.raises(svc.DomainAuthDenied) as denied:
        await svc.complete_authorization("good-code", state, browser)
    assert denied.value.code == ("signup_disabled" if admission == "disabled" else "email_domain_not_allowed")
    reader.assert_not_awaited()
    assert env.keystone.assignments == assignments and env.keystone.user_writes == writes
    assert len(env.wire.federation.calls) == exchanges


@pytest.mark.parametrize("kind", ["oidc", "github"])
@pytest.mark.parametrize("decision", ["pending", "rejected"])
async def test_external_approval_denial_has_no_account_exchange_or_session(external_env, external_api, kind, decision):
    env = external_env
    provider = await external_provider(env, kind)
    await set_approval_mode(env, "admin")
    async with external_api.client as client:
        pending = await external_callback(client, env, provider)
        assert pending.status_code == 403 and pending.json()["code"] == "signup_approval_pending"
        async with env.db() as session:
            request = (await session.execute(select(SignupRequest))).scalar_one()
            assert request.source == kind and request.domain_id == "dom-a" and request.provider_id == provider["id"]
            request.status = decision
            if decision == "rejected":
                request.reviewed_at = datetime.now(UTC)
                request.reviewed_by_user_id = "reviewer"
            await session.commit()
        denied = await external_callback(client, env, provider)
        assert denied.status_code == 403 and denied.json()["code"] == "signup_approval_" + decision
        assert not {"access_token", "refresh_token", "user_id"} & denied.json().keys()
        assert client.cookies.get(svc.STATE_COOKIE) is None
    assert env.keystone.user_rows == {} and env.keystone.user_writes == []
    assert env.keystone.domain_writes == [] and env.keystone.project_writes == []
    assert env.wire.federation.calls == [] and env.quota_applications == []
    external_api.validate.assert_not_called()
    assert await (await svc._redis()).keys("afterglow:refresh:*") == []
    async with env.db() as session:
        assert (await session.execute(select(DomainEnrollment))).scalars().all() == []
        assert len((await session.execute(select(SignupRequest))).scalars().all()) == 1


@pytest.mark.parametrize("kind", ["oidc", "github"])
async def test_approved_external_fresh_auth_consumes_exact_request_after_personal_creation(external_env, kind):
    env = external_env
    provider = await external_provider(env, kind)
    await set_approval_mode(env, "admin")
    state, browser = await start(env.wire.idp, provider["id"])
    with pytest.raises(svc.DomainAuthDenied) as pending:
        await svc.complete_authorization("good-code", state, browser)
    assert pending.value.code == "signup_approval_pending"
    async with env.db() as session:
        request = (await session.execute(select(SignupRequest))).scalar_one()
        request.status = "approved"
        request.reviewed_at = datetime.now(UTC)
        request.reviewed_by_user_id = "reviewer"
        request_id = request.id
        await session.commit()
    state, browser = await start(env.wire.idp, provider["id"])
    login = await svc.complete_authorization("good-code", state, browser)
    assert env.keystone.users.get(login.user_id).domain_id != "dom-a"
    async with env.db() as session:
        request = await session.get(SignupRequest, request_id)
        assert request.status == "consumed" and request.consumed_by_user_id == login.user_id
    state, browser = await start(env.wire.idp, provider["id"])
    again = await svc.complete_authorization("good-code", state, browser)
    assert again.user_id == login.user_id and not env.keystone.domain_writes


async def test_external_quota_uncertainty_cannot_exchange_or_issue_session(external_env, external_api, monkeypatch):
    from app.services import quota_native

    env = external_env
    provider = await external_provider(env)

    def unavailable(*args, **kwargs):
        raise HTTPException(503, "synthetic quota application unconfirmed")

    monkeypatch.setattr(quota_native, "update_section", unavailable)
    async with external_api.client as client:
        failed = await external_callback(client, env, provider)
        assert failed.status_code == 503
        assert not {"access_token", "refresh_token", "user_id"} & failed.json().keys()
    assert env.wire.federation.calls == []
    external_api.validate.assert_not_called()
    assert await (await svc._redis()).keys("afterglow:refresh:*") == []
    assert all(not user.enabled for user in env.keystone.user_rows.values())
    async with env.db() as session:
        enrollment = (await session.execute(select(DomainEnrollment))).scalar_one()
        assert enrollment.status in {"failed", "recovery_required"}


@pytest.mark.parametrize("kind", ["oidc", "github"])
async def test_active_external_recovery_identity_cannot_bypass_finalization_on_fresh_auth(
    external_env, external_api, monkeypatch, kind
):
    from app.services import domain_iam, identity_roles

    env = external_env
    provider = await external_provider(env, kind)
    # Fail after user activation and all confirmed grants, then leave those
    # effects unresolved. Native enabled=True is not the SQL commit boundary.
    monkeypatch.setattr(identity_roles, "_applied", AsyncMock(side_effect=RuntimeError("late finalization failed")))
    compensate = AsyncMock(return_value=False)
    monkeypatch.setattr(domain_iam, "_compensate", compensate)
    async with external_api.client as client:
        failed = await external_callback(client, env, provider)
        assert failed.status_code == 503
        compensate.assert_awaited_once()
        user = env.keystone.users.get("new-user")
        assert user.enabled is True and user.afterglow_local_password is False
        async with env.db() as session:
            enrollment = (await session.execute(select(DomainEnrollment))).scalar_one()
            assert enrollment.status == "recovery_required"
            assert enrollment.user_id == user.id and enrollment.identity_domain_id == user.domain_id
            assert enrollment.token_hash == user.afterglow_enrollment_id
        # A fresh provider proof resolves this same active, stable native link.
        # It must still stop before admission, attachment or native federation.
        retried = await external_callback(client, env, provider)
        assert retried.status_code == 503
        assert retried.json()["code"] == "external_enrollment_unconfirmed"
        assert not {"access_token", "refresh_token", "user_id"} & retried.json().keys()
        assert client.cookies.get(svc.STATE_COOKIE) is None
    assert not env.keystone.domain_writes
    assert len([write for write in env.keystone.user_writes if write[0] == "create"]) == 1
    assert env.wire.federation.calls == []
    external_api.validate.assert_not_called()
    assert await (await svc._redis()).keys("afterglow:refresh:*") == []


@pytest.mark.parametrize("mutation", ["native_response", "directory_home"])
async def test_existing_external_canonical_home_is_immutable_during_exchange(external_env, monkeypatch, mutation):
    env = external_env
    provider = await external_provider(env)
    state, browser = await start(env.wire.idp, provider["id"])
    login = await svc.complete_authorization("good-code", state, browser)
    user = env.keystone.users.get(login.user_id)
    home = user.domain_id
    original = svc.keystone_federate

    async def changed_home(row, bearer):
        token, native = await original(row, bearer)
        if mutation == "native_response":
            native["domain"] = {"id": "dom-a"}
        else:
            user.domain_id = "dom-a"
        return token, native

    monkeypatch.setattr(svc, "keystone_federate", changed_home)
    state, browser = await start(env.wire.idp, provider["id"])
    with pytest.raises(svc.DomainAuthDenied) as denied:
        await svc.complete_authorization("good-code", state, browser)
    assert denied.value.code == "canonical_subject_mismatch"
    assert env.keystone.revoked == ["unscoped-fed"]
    if mutation == "native_response":
        assert user.domain_id == home


def unbound(env):
    user = env.keystone.user_rows["fed-user"]
    user.afterglow_external_identities = []
    user.federated = []
    user.default_project_id = "saved-native-preference"
    return user


def proof(**overrides):
    return {
        "token": "password-proof",
        "user_id": "fed-user",
        "username": "dev",
        "identity_domain_id": "dom-a",
        "domain_id": "dom-a",
        "email": "Dev@corp.example",
        **overrides,
    }


async def authenticated_session(env, auth_method="password"):
    from time import time

    env.settings.session_timeout_seconds = 3600
    await session_store.store_session(
        "link-origin",
        "authenticated-native",
        "",
        "fed-user",
        int(time()) + 1800,
        auth_method=auth_method,
        domain_id="dom-a",
        identity_domain_id="dom-a",
    )
    return {
        "user_id": "fed-user",
        "identity_domain_id": "dom-a",
        "token": "authenticated-native",
        "refresh_jti": "link-origin",
    }


async def collision(env):
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    state, browser = await start(env.wire.idp, provider["id"])
    with pytest.raises(svc.AccountLinkRequired) as caught:
        await svc.complete_authorization("good-code", state, browser)
    return provider, caught.value.link_token, browser


async def test_admission_configuration_is_exact_inherited_and_provider_selected(env):
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    env.settings.auth = AuthSettings.model_validate(
        {
            "default": {
                "allow_providers": [provider["id"]],
                "auto_join_email_domains": {provider["id"]: ["CORP.example.", "bücher.example"]},
            },
            "domain": {"dom-b": {"auto_join_email_domains": {}}},
            "public_signup_enabled": True,
            "signup_email_domains": ["CORP.example"],
        }
    )
    assert env.settings.auth.signup_email_domains == ["corp.example"]
    assert await svc.provider_auto_join_allowed("dom-a", provider["id"], "a@CORP.example")
    assert await svc.provider_auto_join_allowed("dom-a", provider["id"], "a@bücher.example")
    for email in ("a@sub.corp.example", "a@corp.example.evil", "a@other.example"):
        assert not await svc.provider_auto_join_allowed("dom-a", provider["id"], email)
    assert not await svc.provider_auto_join_allowed("dom-b", provider["id"], "a@corp.example")
    env.settings.auth.default.allow_providers = []
    assert not await svc.provider_auto_join_allowed("dom-a", provider["id"], "a@corp.example")


@pytest.mark.parametrize("domains", [["*.example.com"], ["@example.com"], ["localhost"]])
def test_invalid_admission_domains_are_rejected_without_network(domains):
    with pytest.raises(ValidationError):
        AuthSettings.model_validate({"default": {"auto_join_email_domains": {"unknown": domains}}})


async def test_link_confirms_attachment_without_login_then_fresh_callback_issues_session(api, env, monkeypatch):
    user = unbound(env)
    authenticate = Mock(return_value=proof())
    monkeypatch.setattr(keystone, "authenticate", authenticate)
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    async with api.client as client:
        begun = await client.post(f"/api/v1/auth/domains/dom-a/providers/{provider['id']}/authorize")
        state = env.wire.idp.remember(begun.json()["authorize_url"])
        browser = client.cookies.get(svc.STATE_COOKIE)
        result = await client.post("/api/v1/auth/providers/callback", json={"code": "good-code", "state": state})
        assert result.status_code == 409
        assert result.json()["code"] == "account_link_required" and result.json()["domain_id"] == "dom-a"
        ticket = result.json()["link_token"]
        assert client.cookies.get(svc.STATE_COOKIE) == browser
        assert result.headers["referrer-policy"] == "no-referrer"
        assert env.wire.federation.calls == [] and env.keystone.user_writes == []
        raw = await (await svc._redis()).get("afterglow:domain_auth:link:" + svc._digest(ticket))
        assert "bearer" not in raw and "subject-1" not in raw
        # A saved association must not depend on the subsequent native login exchange.
        env.wire.federation.status = 503
        linked = await client.post(
            "/api/v1/auth/providers/link",
            json={"link_token": ticket, "username": "dev", "password": "original-password"},
        )
        assert linked.status_code == 200, linked.text
        assert linked.json() == {
            "linked": True,
            "domain_id": "dom-a",
            "domain_name": "Alpha",
            "provider_id": provider["id"],
        }
        assert env.wire.federation.calls == []
        assert api.native_validations == [] and api.native_preparations == []
        assert await (await svc._redis()).keys("afterglow:refresh:*") == []
        assert (await svc.list_providers("dom-a"))[0]["verified"] is False
        assert client.cookies.get(svc.STATE_COOKIE) is None
        authenticate.assert_called_once()
        assert {
            key: authenticate.call_args.kwargs[key] for key in ("username", "password", "project_name", "domain_name")
        } == {"username": "dev", "password": "original-password", "project_name": "", "domain_name": "dom-a"}
        assert user.afterglow_local_password is True
        assert user.default_project_id == "saved-native-preference"
        assert len(env.keystone.user_rows) == 1
        fields = env.keystone.user_writes[-1][2]
        assert not {"password", "name", "domain", "email", "default_project_id"} & fields.keys()
        assert fields["federated"][0]["protocols"] == [{"protocol_id": "openid", "unique_id": "subject-1"}]
        assert "password-proof" in env.keystone.revoked
        replay = await client.post(
            "/api/v1/auth/providers/link",
            json={"link_token": ticket, "username": "dev", "password": "original-password"},
        )
        assert replay.status_code == 401 and replay.json()["code"] == "invalid_link_token"
        env.wire.federation.status = 201
        begun = await client.post(f"/api/v1/auth/domains/dom-a/providers/{provider['id']}/authorize")
        fresh_state = env.wire.idp.remember(begun.json()["authorize_url"])
        signed_in = await client.post(
            "/api/v1/auth/providers/callback", json={"code": "good-code", "state": fresh_state}
        )
        assert signed_in.status_code == 200, signed_in.text
        assert signed_in.json()["user_id"] == "fed-user"
        assert signed_in.json()["identity_domain_id"] == "dom-a"
        assert signed_in.json()["domain_id"] == api.personal["domain_id"]
        assert signed_in.json()["project_id"] == signed_in.json()["default_project_id"] == api.personal["id"]
        assert user.domain_id == "dom-a" and user.default_project_id == "saved-native-preference"
        assert signed_in.json()["refresh_token"] is None
        claims = jwt_service.verify_refresh(signed_in.cookies["afterglow_refresh"])
        saved = await session_store.get_session(claims["jti"])
        assert saved["provider_domain_id"] == "dom-a"
        assert saved["domain_id"] == api.personal["domain_id"] and saved["identity_domain_id"] == "dom-a"
        assert saved["project_id"] == api.personal["id"]
        assert (await svc.list_providers("dom-a"))[0]["verified"] is True


async def test_link_does_not_confirm_an_attachment_that_native_readback_did_not_persist(api, env, monkeypatch):
    user = unbound(env)
    monkeypatch.setattr(keystone, "authenticate", Mock(return_value=proof()))
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    # Native accepted the request but did not persist the external association.
    monkeypatch.setattr(env.keystone.users, "update", lambda uid, **fields: env.keystone.user_rows[uid])
    async with api.client as client:
        begun = await client.post(f"/api/v1/auth/domains/dom-a/providers/{provider['id']}/authorize")
        state = env.wire.idp.remember(begun.json()["authorize_url"])
        pending = await client.post("/api/v1/auth/providers/callback", json={"code": "good-code", "state": state})
        linked = await client.post(
            "/api/v1/auth/providers/link",
            json={"link_token": pending.json()["link_token"], "username": "dev", "password": "original-password"},
        )
        assert linked.status_code == 503 and linked.json()["code"] == "native_attachment_unconfirmed"
        assert "linked" not in linked.json() and client.cookies.get(svc.STATE_COOKIE) is None
        assert user.federated == [] and user.afterglow_external_identities == []
        assert env.wire.federation.calls == [] and api.native_validations == []
        assert await (await svc._redis()).keys("afterglow:refresh:*") == []


@pytest.mark.parametrize("failure", ["browser", "subject", "revision"])
async def test_link_proof_binding_fails_before_any_native_write(env, monkeypatch, failure):
    unbound(env)
    provider, ticket, browser = await collision(env)
    authenticate = Mock(return_value=proof(user_id="unrelated" if failure == "subject" else "fed-user"))
    monkeypatch.setattr(keystone, "authenticate", authenticate)
    if failure == "revision":
        await svc.update_provider("dom-a", provider["id"], actor_user_id="manager", fields={"client_id": "changed"})
    with pytest.raises(svc.DomainAuthError) as caught:
        await svc.complete_account_link(
            ticket, "wrong-browser" if failure == "browser" else browser, username="dev", password="original-password"
        )
    assert (
        caught.value.code
        == {"browser": "invalid_link_token", "subject": "account_proof_mismatch", "revision": "provider_changed"}[
            failure
        ]
    )
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []
    if failure != "subject":
        authenticate.assert_not_called()


async def test_expired_link_ticket_is_not_an_email_login_fallback(env, monkeypatch):
    unbound(env)
    _, ticket, browser = await collision(env)
    await (await svc._redis()).delete("afterglow:domain_auth:link:" + svc._digest(ticket))
    authenticate = Mock()
    monkeypatch.setattr(keystone, "authenticate", authenticate)
    with pytest.raises(svc.DomainAuthUnauthenticated) as caught:
        await svc.complete_account_link(ticket, browser, username="dev", password="original-password")
    assert caught.value.code == "invalid_link_token"
    authenticate.assert_not_called()
    assert env.keystone.user_writes == []


async def test_authenticated_external_only_proof_endpoint(api, env, monkeypatch):
    from app.api.deps import get_token_info

    user = unbound(env)
    user.afterglow_local_password = False
    original_validate = keystone.validate_token
    monkeypatch.setattr(
        keystone,
        "validate_token",
        lambda token, *args, **kwargs: (
            proof(token="authenticated-native")
            if token == "authenticated-native"
            else original_validate(token, *args, **kwargs)
        ),
    )
    origin = await authenticated_session(env, "oidc")
    api.app.dependency_overrides[get_token_info] = lambda: origin
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    async with api.client as client:
        begun = await client.post(f"/api/v1/auth/domains/dom-a/providers/{provider['id']}/authorize")
        state = env.wire.idp.remember(begun.json()["authorize_url"])
        pending = await client.post("/api/v1/auth/providers/callback", json={"code": "good-code", "state": state})
        linked = await client.post(
            "/api/v1/auth/providers/link/authenticated", json={"link_token": pending.json()["link_token"]}
        )
        assert linked.status_code == 200, linked.text
        assert linked.json() == {
            "linked": True,
            "domain_id": "dom-a",
            "domain_name": "Alpha",
            "provider_id": provider["id"],
        }
        assert user.afterglow_local_password is False and env.wire.federation.calls == []
        assert "authenticated-native" not in env.keystone.revoked


async def test_duplicate_email_is_ambiguous_before_native_provisioning(env):
    user = unbound(env)
    env.keystone.user_rows["duplicate"] = SimpleNamespace(
        id="duplicate", name="copy", email=user.email.lower(), domain_id="dom-b", enabled=True
    )
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    state, browser = await start(env.wire.idp, provider["id"])
    with pytest.raises(svc.DomainAuthConflict) as caught:
        await svc.complete_authorization("good-code", state, browser)
    assert caught.value.code == "account_ambiguous"
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


@pytest.mark.parametrize("admit", [False, True])
async def test_new_external_native_creation_requires_explicit_admission(external_env, admit):
    env = external_env
    provider = await external_provider(env)
    if not admit:
        env.settings.auth.default.auto_join_email_domains.clear()
    state, browser = await start(env.wire.idp, provider["id"])
    if not admit:
        with pytest.raises(svc.DomainAuthDenied) as caught:
            await svc.complete_authorization("good-code", state, browser)
        assert caught.value.code == "invitation_required"
        assert env.keystone.user_writes == [] and env.wire.federation.calls == []
    else:
        result = await svc.complete_authorization("good-code", state, browser)
        assert result.user_id == "new-user"
        user = env.keystone.user_rows["new-user"]
        assert user.afterglow_local_password is False
        assert user.afterglow_external_identities == [{"issuer": ISSUER, "subject": "subject-1"}]
        assert "password" not in env.keystone.user_writes[0][2]
        assert user.domain_id != "dom-a"
        assert env.quota_applications


@pytest.mark.parametrize(
    "mapped_user",
    [
        {"name": "{0}"},
        {"id": "{0}", "email": "{1}"},
        {"id": "{0}", "type": "local"},
    ],
)
async def test_unsafe_native_mapping_is_rejected_before_any_provisioning(env, mapped_user):
    env.keystone.mapping_rules = [{"local": [{"user": mapped_user}], "remote": [{"type": "OIDC-preferred_username"}]}]
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    state, browser = await start(env.wire.idp, provider["id"])
    with pytest.raises(svc.DomainAuthUnavailable) as caught:
        await svc.complete_authorization("good-code", state, browser)
    assert caught.value.code == "native_mapping_unsafe"
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


async def test_explicit_proof_migrates_legacy_tuple_using_exact_native_quoted_subject(env, monkeypatch):
    user = unbound(env)
    user.federated = [{"idp_id": "idp-a", "protocols": [{"protocol_id": "openid", "unique_id": "old-username"}]}]
    env.wire.idp.claims["sub"] = "stable:subject /한글"
    _, ticket, browser = await collision(env)
    monkeypatch.setattr(keystone, "authenticate", Mock(return_value=proof()))
    result = await svc.complete_account_link(ticket, browser, username="dev", password="original-password")
    assert result["linked"] is True and result["domain_id"] == "dom-a"
    assert user.federated[0]["protocols"][0]["unique_id"] == quote("stable:subject /한글")
    assert user.afterglow_external_identities == [{"issuer": ISSUER, "subject": "stable:subject /한글"}]


async def test_fresh_native_login_after_link_keeps_subject_authoritative_and_revokes_mismatch(env, monkeypatch):
    unbound(env)
    _, ticket, browser = await collision(env)
    monkeypatch.setattr(keystone, "authenticate", Mock(return_value=proof()))
    await svc.complete_account_link(ticket, browser, username="dev", password="original-password")
    provider = (await svc.list_providers("dom-a"))[0]
    state, browser = await start(env.wire.idp, provider["id"])
    env.wire.federation.user_id = "unexpected-shadow"
    with pytest.raises(svc.DomainAuthDenied) as caught:
        await svc.complete_authorization("good-code", state, browser)
    assert caught.value.code == "canonical_subject_mismatch"
    assert "unscoped-fed" in env.keystone.revoked
    assert not any(kind == "create" for kind, _, _ in env.keystone.user_writes)


async def test_email_change_in_native_mapper_is_rejected_and_token_revoked(env, monkeypatch):
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    original_federate = svc.keystone_federate

    async def unsafe_native(row, bearer):
        result = await original_federate(row, bearer)
        env.keystone.user_rows["fed-user"].email = "unexpected@corp.example"
        return result

    monkeypatch.setattr(svc, "keystone_federate", unsafe_native)
    state, browser = await start(env.wire.idp, provider["id"])
    with pytest.raises(svc.DomainAuthDenied) as caught:
        await svc.complete_authorization("good-code", state, browser)
    assert caught.value.code == "canonical_email_mismatch"
    assert env.keystone.revoked == ["unscoped-fed"]


async def test_autojoin_does_not_bootstrap_owner_for_unprepared_existing_domain(env):
    env.keystone.user_rows.clear()
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    env.settings.auth = AuthSettings.model_validate(
        {"default": {"auto_join_email_domains": {provider["id"]: ["corp.example"]}}}
    )
    state, browser = await start(env.wire.idp, provider["id"])
    with pytest.raises(svc.DomainAuthConflict) as caught:
        await svc.complete_authorization("good-code", state, browser)
    assert caught.value.code == "domain_default_required"
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


async def test_configured_auto_admission_adds_only_default_reader_after_canonical_proof(env, monkeypatch):
    from fastapi import HTTPException

    from app.services import domain_projects

    user = unbound(env)
    user.domain_id = "dom-b"
    env.wire.federation.domain_id = "dom-b"
    provider, ticket, browser = await collision(env)
    env.settings.auth = AuthSettings.model_validate(
        {"default": {"auto_join_email_domains": {provider["id"]: ["corp.example"]}}}
    )
    granted = []

    def membership(uid, did, **kwargs):
        if not granted:
            raise HTTPException(403, "domain_membership_denied")

    async def reader(lease, ks, catalog, pid, uid):
        granted.append((pid, uid))

    async def sync(*args, **kwargs):
        return None

    monkeypatch.setattr(domain_projects, "assert_membership", membership)
    monkeypatch.setattr(domain_projects, "default_project", lambda did, **_: {"id": "prepared-default"})
    monkeypatch.setattr(domain_projects, "_ensure_reader", reader)
    monkeypatch.setattr(domain_projects, "_sync", sync)
    monkeypatch.setattr(
        keystone, "authenticate", Mock(return_value=proof(identity_domain_id="dom-b", domain_id="dom-b"))
    )
    result = await svc.complete_account_link(ticket, browser, username="dev", password="original-password")
    assert result["linked"] is True and result["domain_id"] == "dom-a" and user.domain_id == "dom-b"
    assert granted == [("prepared-default", "fed-user")]
    assert not any(kind == "create" for kind, _, _ in env.keystone.user_writes)


async def test_password_link_honors_existing_canonical_account_lock(api, env, monkeypatch):
    import time

    from app.services import login_guard

    unbound(env)
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    authenticate = Mock()
    monkeypatch.setattr(keystone, "authenticate", authenticate)
    redis = await svc._redis()
    await redis.set(login_guard._lock_key("dev", "dom-a"), str(time.time() + 60), ex=60)
    async with api.client as client:
        begun = await client.post(f"/api/v1/auth/domains/dom-a/providers/{provider['id']}/authorize")
        state = env.wire.idp.remember(begun.json()["authorize_url"])
        collision_result = await client.post(
            "/api/v1/auth/providers/callback", json={"code": "good-code", "state": state}
        )
        linked = await client.post(
            "/api/v1/auth/providers/link",
            json={
                "link_token": collision_result.json()["link_token"],
                "username": "dev",
                "password": "original-password",
            },
        )
        assert linked.status_code == 429 and "Retry-After" in linked.headers
    authenticate.assert_not_called()
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


@pytest.mark.parametrize("rejection", ["password", "authorization", "transport"])
async def test_password_link_counts_only_real_native_password_rejections(env, monkeypatch, rejection):
    from fastapi import HTTPException
    from keystoneauth1.exceptions.http import Unauthorized

    from app.services import login_guard

    unbound(env)
    _, ticket, browser = await collision(env)
    error = {
        "password": keystone.PasswordRejected(message="Rejected password"),
        "authorization": Unauthorized(message="Disabled account"),
        "transport": HTTPException(503, "Native transport unavailable"),
    }[rejection]
    monkeypatch.setattr(keystone, "authenticate", Mock(side_effect=error))
    with pytest.raises((svc.DomainAuthUnauthenticated, HTTPException)):
        await svc.complete_account_link(ticket, browser, username="dev", password="incorrect")
    count = await (await svc._redis()).get(login_guard._fail_key("dev", "dom-a"))
    assert (int(count) if count else 0) == (1 if rejection == "password" else 0)


async def test_password_link_clears_guard_only_after_exact_canonical_proof(env, monkeypatch):
    from app.services import login_guard

    unbound(env)
    provider, ticket, browser = await collision(env)
    redis = await svc._redis()
    fail_key = login_guard._fail_key("dev", "dom-a")
    await redis.set(fail_key, 1, ex=60)
    authenticate = Mock(return_value=proof(user_id="unrelated"))
    monkeypatch.setattr(keystone, "authenticate", authenticate)
    with pytest.raises(svc.DomainAuthDenied):
        await svc.complete_account_link(ticket, browser, username="dev", password="original-password")
    assert int(await redis.get(fail_key)) == 1
    state, browser = await start(env.wire.idp, provider["id"])
    with pytest.raises(svc.AccountLinkRequired) as pending:
        await svc.complete_authorization("good-code", state, browser)
    authenticate.return_value = proof()
    await svc.complete_account_link(pending.value.link_token, browser, username="dev", password="original-password")
    assert await redis.get(fail_key) is None


@pytest.mark.parametrize(
    "extra_local",
    [
        {"group": {"id": "privileged-native-group"}},
        {"projects": [{"name": "Default", "roles": [{"name": "admin"}]}]},
    ],
)
async def test_native_mapping_cannot_grant_roles_outside_configured_admission(env, extra_local):
    env.keystone.mapping_rules = [{"local": [{"user": {"id": "{0}"}}, extra_local], "remote": [{"type": "OIDC-sub"}]}]
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    state, browser = await start(env.wire.idp, provider["id"])
    with pytest.raises(svc.DomainAuthUnavailable) as caught:
        await svc.complete_authorization("good-code", state, browser)
    assert caught.value.code == "native_mapping_unsafe"
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


@pytest.mark.parametrize(
    "incomplete",
    [
        {"links": {"next": "https://native.test/v3/users?marker=more"}},
        {"links": {"next": None}, "truncated": True},
        {"links": {"next": None}, "limited": True},
        {"links": None},
    ],
)
async def test_federation_incomplete_native_inventory_cannot_provision_or_link(env, incomplete):
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    unbound(env)
    # SDK list() normally discards these collection-level completeness signals.
    env.keystone.users.client = SimpleNamespace(
        get=lambda url: (None, {"users": [{"id": "fed-user", "domain_id": "dom-a"}], **incomplete})
    )
    state, browser = await start(env.wire.idp, provider["id"])
    with pytest.raises(svc.DomainAuthUnavailable) as caught:
        await svc.complete_authorization("good-code", state, browser)
    assert caught.value.status_code == 503
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


@pytest.mark.parametrize(
    "incomplete",
    [
        {"links": {"next": "/users?marker=more"}},
        {"links": {}, "truncated": True},
        {"links": {}, "limited": True},
    ],
)
async def test_link_rechecks_inventory_completeness_after_password_proof(env, monkeypatch, incomplete):
    unbound(env)
    _, ticket, browser = await collision(env)
    authenticate = Mock(return_value=proof())
    monkeypatch.setattr(keystone, "authenticate", authenticate)
    env.keystone.users.client = SimpleNamespace(get=lambda url: (None, {"users": [], **incomplete}))
    with pytest.raises(svc.DomainAuthUnavailable) as caught:
        await svc.complete_account_link(ticket, browser, username="dev", password="original-password")
    assert caught.value.status_code == 503
    authenticate.assert_called_once()
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


async def test_native_list_projection_is_hydrated_before_email_and_stable_subject_resolution(env):
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    # Collection omits email, native federated tuples, and custom issuer metadata;
    # exact GET still owns all three, so this must neither create nor issue a link.
    env.keystone.users.client = SimpleNamespace(
        get=lambda url: (None, {"users": [{"id": "fed-user", "domain_id": "dom-a"}], "links": {"next": None}})
    )
    state, browser = await start(env.wire.idp, provider["id"])
    result = await svc.complete_authorization("good-code", state, browser)
    assert result.user_id == "fed-user"
    assert env.keystone.user_writes == []
    assert len(env.wire.federation.calls) == 1


async def test_hydrated_duplicate_email_blocks_provisioning_when_lists_omit_email(env):
    user = unbound(env)
    env.keystone.user_rows["duplicate"] = SimpleNamespace(
        id="duplicate", domain_id="dom-b", name="duplicate", enabled=True, email=user.email.lower()
    )
    env.keystone.users.client = SimpleNamespace(
        get=lambda url: (
            None,
            {
                "users": [{"id": uid, "domain_id": user.domain_id} for uid, user in env.keystone.user_rows.items()],
                "links": {"next": None},
            },
        )
    )
    provider = await svc.create_provider("dom-a", actor_user_id="manager", fields=oidc_fields())
    state, browser = await start(env.wire.idp, provider["id"])
    with pytest.raises(svc.DomainAuthConflict) as caught:
        await svc.complete_authorization("good-code", state, browser)
    assert caught.value.code == "account_ambiguous"
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


@pytest.mark.parametrize("incomplete", ["next", "truncated", "limited", "missing_links"])
def test_password_selection_refuses_partial_inventory_before_native_attempt(keystone_admin, incomplete):
    from app.services.account_identity import password_account
    from app.services.native_operation import NativeOperation

    calls = []

    def collection(url):
        calls.append(url)
        body = {"users": [{"id": "fed-user", "domain_id": "dom-a"}], "links": {"next": None}}
        if incomplete == "next":
            body["links"]["next"] = "/users?marker=hidden-duplicate"
        elif incomplete == "missing_links":
            del body["links"]
        else:
            body[incomplete] = True
        return None, body

    keystone_admin.users.client = SimpleNamespace(get=collection)
    operation = NativeOperation()
    operation._ks = keystone_admin
    with pytest.raises(svc.DomainAuthUnavailable):
        password_account("dev", operation=operation)
    assert calls == ["/users?domain_id=dom-accounts"]
    assert keystone_admin.user_writes == []


@pytest.mark.parametrize("revoked", ["password", "native", "application"])
async def test_recovery_before_link_lease_prevents_persistent_attachment(env, monkeypatch, revoked):
    from contextlib import asynccontextmanager

    from keystoneauth1.exceptions.http import Unauthorized

    from app.services import domain_iam

    unbound(env)
    _, ticket, browser = await collision(env)
    origin = await authenticated_session(env)
    live = True

    def native_proof(*args, **kwargs):
        if not live:
            raise keystone.PasswordRejected(message="Recovered credential")
        return proof(token="authenticated-native")

    monkeypatch.setattr(keystone, "authenticate", native_proof)
    monkeypatch.setattr(keystone, "validate_token", native_proof)
    guard = domain_iam._iam_write

    @asynccontextmanager
    async def recovered_first():
        nonlocal live
        async with guard() as resources:
            if revoked == "application":
                await session_store.delete_session("link-origin")
            else:
                live = False
            yield resources

    monkeypatch.setattr(domain_iam, "_iam_write", recovered_first)
    values = (
        {"username": "dev", "password": "original-password"} if revoked == "password" else {"authenticated": origin}
    )
    with pytest.raises((svc.DomainAuthUnauthenticated, Unauthorized)):
        await svc.complete_account_link(ticket, browser, **values)
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


@pytest.mark.parametrize("admission", [None, "dom-a"])
async def test_external_enrollment_has_no_implicit_provider_origin_membership(external_env, admission):
    from app.services import account_spaces, domain_iam, project_service
    from tests.test_project_membership_roles import rid

    env = external_env
    provider = SimpleNamespace(
        id="verified-provider", kind="oidc", domain_id="dom-a", keystone_idp_id="idp-a", keystone_protocol_id="openid"
    )
    identity = svc.VerifiedIdentity(
        email="new@corp.example", bearer="verified-token", issuer=ISSUER, subject="stable-sub"
    )
    async with domain_iam._iam_write() as (lease, ks, catalog):
        user = await domain_iam.enroll_external(
            provider, identity, lease=lease, ks=ks, catalog=catalog, admission_domain_id=admission
        )
    assert env.keystone.domains.get(user.domain_id).name == "Accounts" and user.domain_id == "dom-accounts"
    assert user is env.keystone.users.get(user.id)
    assert user.enabled is True and user.afterglow_local_password is False
    personal = account_spaces.personal_project(user.id, ks=env.keystone)
    assert personal["enabled"] and personal["domain_id"] == "dom-personal"
    assert env.keystone.domains.get(personal["domain_id"]).name == "Personal"
    assert not env.keystone.domain_writes
    assert re.fullmatch(rf"{re.escape(user.name[:47])}-[a-z]{{8}}[0-9]{{8}}", personal["name"])
    direct = env.keystone.role_assignments.list(project=personal["id"])
    assert project_service._direct_ids(direct, user.id) == {rid("member")}
    assert not any(p.domain_id == user.domain_id for p in env.keystone.projects.list())
    assert user.afterglow_external_identities == [{"issuer": ISSUER, "subject": "stable-sub"}]
    roles_a = project_service._direct_ids(env.keystone.role_assignments.list(project="default-a"), user.id)
    assert roles_a == ({rid("project_reader")} if admission == "dom-a" else set())
    assert not project_service._direct_ids(env.keystone.role_assignments.list(project="default-b"), user.id)


@pytest.mark.parametrize("kind", ["account", "personal"])
@pytest.mark.parametrize("fault", ["missing", "disabled", "wrong_kind", "ambiguous"])
async def test_external_enrollment_rejects_invalid_operator_domain_before_native_creation(external_env, kind, fault):
    from app.services import domain_iam

    env = external_env
    did = "dom-accounts" if kind == "account" else "dom-personal"
    domain = env.keystone.domain_rows[did]
    if fault == "missing":
        del env.keystone.domain_rows[did]
    elif fault == "disabled":
        domain.enabled = False
    elif fault == "wrong_kind":
        domain.afterglow_domain_kind = "organization"
    else:
        env.keystone.domain_rows["duplicate"] = SimpleNamespace(id="duplicate", name=domain.name, enabled=True)
    original_domains = {key: vars(value).copy() for key, value in env.keystone.domain_rows.items()}
    original_projects = {key: vars(value).copy() for key, value in env.keystone.project_rows.items()}
    provider = SimpleNamespace(
        id="verified-provider", kind="oidc", domain_id="dom-a", keystone_idp_id="idp-a", keystone_protocol_id="openid"
    )
    identity = svc.VerifiedIdentity(
        email="new@corp.example", bearer="verified-token", issuer=ISSUER, subject="stable-sub"
    )
    with pytest.raises(HTTPException) as rejected:
        async with domain_iam._iam_write() as (lease, ks, catalog):
            await domain_iam.enroll_external(provider, identity, lease=lease, ks=ks, catalog=catalog)
    assert rejected.value.status_code == 503
    assert not env.keystone.user_rows and not env.keystone.user_writes
    assert not env.keystone.domain_writes and not env.keystone.project_writes
    assert not env.keystone.assignments and not env.quota_applications
    assert {key: vars(value) for key, value in env.keystone.domain_rows.items()} == original_domains
    assert {key: vars(value) for key, value in env.keystone.project_rows.items()} == original_projects


def accounts_human(env):
    from tests.test_domain_auth import configure_file_auth

    configure_file_auth(env.settings, default=["corp"])
    user = unbound(env)
    user.domain_id = "dom-accounts"
    user.email = "DEV@CORP.EXAMPLE."
    user.password = "unchanged-native-password"
    user.afterglow_local_password = True
    env.wire.federation.native_users = env.keystone.user_rows
    return user


@pytest.mark.parametrize("legacy_twin", [False, True])
@pytest.mark.parametrize("local_password", [False, True])
async def test_oidc_verified_email_confirms_unique_accounts_human(env, legacy_twin, local_password):
    import copy

    user = accounts_human(env)
    user.afterglow_local_password = local_password
    user.federated = [{"idp_id": "other-idp", "protocols": [{"protocol_id": "openid", "unique_id": "old-sub"}]}]
    user.afterglow_external_identities = [{"issuer": "https://other.example.com", "subject": "old-sub"}]
    user.afterglow_profile_image = {"kind": "generated", "seed": "preserved"}
    original = copy.deepcopy(vars(user))
    if legacy_twin:
        env.keystone.user_rows["legacy"] = SimpleNamespace(
            id="legacy", name="legacy", email="dev@corp.example", domain_id="dom-b", enabled=True
        )
    state, browser = await start(env.wire.idp, "cfg:corp")
    with pytest.raises(svc.AccountEntryRequired) as required:
        await svc.complete_authorization("good-code", state, browser)
    assert required.value.action == "connect"
    assert required.value.email == "dev@corp.example" and required.value.username == user.name
    assert vars(user) == original
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []
    assert env.keystone.assignments == [] and env.keystone.project_writes == []
    login = await svc.complete_account_entry(required.value.entry_token, browser, action="connect")
    assert (login.user_id, user.domain_id) == (user.id, "dom-accounts")
    assert len(env.keystone.user_rows) == (2 if legacy_twin else 1)
    assert all(
        vars(user)[key] == value
        for key, value in original.items()
        if key not in {"federated", "afterglow_external_identities"}
    )
    assert user.federated == original["federated"] + [
        {"idp_id": "idp-a", "protocols": [{"protocol_id": "openid", "unique_id": "subject-1"}]}
    ]
    assert user.afterglow_external_identities == original["afterglow_external_identities"] + [
        {"issuer": ISSUER, "subject": "subject-1"}
    ]
    assert env.keystone.assignments == [] and env.keystone.project_writes == []
    assert len(env.keystone.user_writes) == 1
    assert set(env.keystone.user_writes[0][2]) == {"federated", "afterglow_external_identities"}
    state, browser = await start(env.wire.idp, "cfg:corp")
    repeated = await svc.complete_authorization("good-code", state, browser)
    assert repeated.user_id == user.id and len(env.keystone.user_writes) == 1
    assert len(env.wire.federation.calls) == 2


@pytest.mark.parametrize("failure", ["duplicate", "disabled", "stable-owner", "native-owner", "different-subject"])
async def test_oidc_accounts_email_does_not_override_conflicting_or_disabled_identity(env, failure):
    import copy

    user = accounts_human(env)
    expected = "native_binding_conflict"
    if failure == "disabled":
        user.enabled = False
        expected = "account_disabled"
    elif failure == "different-subject":
        user.federated = [{"idp_id": "idp-a", "protocols": [{"protocol_id": "openid", "unique_id": "old-sub"}]}]
    else:
        other = SimpleNamespace(id="other", name="other", domain_id="dom-b", email="other@corp.example", enabled=True)
        env.keystone.user_rows[other.id] = other
        if failure == "duplicate":
            other.domain_id = "dom-accounts"
            other.email = "dev@corp.example"
            expected = "account_ambiguous"
        elif failure == "stable-owner":
            other.afterglow_external_identities = [{"issuer": ISSUER, "subject": "subject-1"}]
            expected = "account_email_conflict"
        else:
            other.federated = [{"idp_id": "idp-a", "protocols": [{"protocol_id": "openid", "unique_id": "subject-1"}]}]
    originals = {uid: copy.deepcopy(vars(value)) for uid, value in env.keystone.user_rows.items()}
    state, browser = await start(env.wire.idp, "cfg:corp")
    with pytest.raises(svc.DomainAuthError) as denied:
        await svc.complete_authorization("good-code", state, browser)
    assert denied.value.code == expected
    assert {uid: vars(value) for uid, value in env.keystone.user_rows.items()} == originals
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


@pytest.mark.parametrize("verified", [False, None, "true"])
async def test_oidc_accounts_email_requires_verified_boolean_before_confirmation(env, verified):
    accounts_human(env)
    env.wire.idp.claims["email_verified"] = verified
    state, browser = await start(env.wire.idp, "cfg:corp")
    with pytest.raises(svc.DomainAuthDenied) as denied:
        await svc.complete_authorization("good-code", state, browser)
    assert denied.value.code == "email_not_verified"
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


async def test_oidc_accounts_confirmed_attachment_must_persist_before_native_exchange(env, monkeypatch):
    user = accounts_human(env)
    monkeypatch.setattr(env.keystone.users, "update", lambda uid, **fields: user)
    state, browser = await start(env.wire.idp, "cfg:corp")
    with pytest.raises(svc.AccountEntryRequired) as required:
        await svc.complete_authorization("good-code", state, browser)
    with pytest.raises(svc.DomainAuthUnavailable) as denied:
        await svc.complete_account_entry(required.value.entry_token, browser, action="connect")
    assert denied.value.code == "native_attachment_unconfirmed"
    assert user.federated == [] and user.afterglow_external_identities == []
    assert env.wire.federation.calls == []


async def test_oidc_accounts_confirmed_attachment_rejects_substituted_native_token(env):
    user = accounts_human(env)
    env.wire.federation.user_id = "wrong-native-human"
    state, browser = await start(env.wire.idp, "cfg:corp")
    with pytest.raises(svc.AccountEntryRequired) as required:
        await svc.complete_authorization("good-code", state, browser)
    with pytest.raises(svc.DomainAuthDenied) as denied:
        await svc.complete_account_entry(required.value.entry_token, browser, action="connect")
    assert denied.value.code == "canonical_subject_mismatch"
    assert env.keystone.revoked == ["unscoped-fed"]
    assert user.domain_id == "dom-accounts" and user.password == "unchanged-native-password"


async def test_oidc_accounts_confirmation_rechecks_email_before_native_write(env, monkeypatch):
    user = accounts_human(env)
    state, browser = await start(env.wire.idp, "cfg:corp")
    with pytest.raises(svc.AccountEntryRequired) as required:
        await svc.complete_authorization("good-code", state, browser)
    get_user = env.keystone.users.get
    reads = 0

    def change_email(uid):
        nonlocal reads
        reads += 1
        if reads == 2:
            user.email = "new-owner@corp.example"
        return get_user(uid)

    monkeypatch.setattr(env.keystone.users, "get", change_email)
    with pytest.raises(svc.DomainAuthConflict) as denied:
        await svc.complete_account_entry(required.value.entry_token, browser, action="connect")
    assert denied.value.code == "account_changed"
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


async def test_tenant_managed_oidc_cannot_claim_accounts_member_by_its_verified_email(env):
    from tests.test_project_membership_roles import Membership, rid

    user = accounts_human(env)
    env.keystone.catalog = Membership().catalog
    env.keystone.project_rows["existing-organization"] = SimpleNamespace(
        id="existing-organization", name="Existing membership", domain_id="dom-a", enabled=True, parent_id=None
    )
    env.keystone.roles.grant(rid("project_reader"), user=user.id, project="existing-organization")
    provider = await svc.create_provider("dom-a", actor_user_id="tenant-manager", fields=oidc_fields())
    env.settings.auth.default.allow_providers.append(provider["id"])
    state, browser = await start(env.wire.idp, provider["id"])
    with pytest.raises(svc.AccountLinkRequired):
        await svc.complete_authorization("good-code", state, browser)
    assert user.federated == [] and user.afterglow_external_identities == []
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


async def account_entry(env):
    state, browser = await start(env.wire.idp, "cfg:corp")
    with pytest.raises(svc.AccountEntryRequired) as required:
        await svc.complete_authorization("good-code", state, browser)
    return required.value, browser


@pytest.mark.parametrize("legacy_email", [False, True])
async def test_oidc_entry_create_ignores_legacy_only_email_and_enrolls_accounts_personal(external_env, legacy_email):
    from app.services import account_spaces
    from tests.test_domain_auth import configure_file_auth

    env = external_env
    configure_file_auth(env.settings, default=["corp"])
    legacy = SimpleNamespace(id="legacy", name="legacy", domain_id="dom-b", email="DEV@CORP.EXAMPLE.", enabled=True)
    if legacy_email:
        env.keystone.user_rows[legacy.id] = legacy
    required, browser = await account_entry(env)
    assert required.action == "create" and required.username is None
    assert env.keystone.user_writes == [] and env.keystone.project_writes == []
    assert env.keystone.assignments == [] and env.wire.federation.calls == []
    async with env.db() as session:
        assert (await session.execute(select(DomainEnrollment))).scalars().all() == []
    login = await svc.complete_account_entry(required.entry_token, browser, action="create")
    user = env.keystone.users.get(login.user_id)
    assert user.id == "new-user" and user.domain_id == "dom-accounts"
    assert account_spaces.personal_project(user.id, ks=env.keystone)["domain_id"] == "dom-personal"
    assert user.afterglow_local_password is False
    assert user.afterglow_external_identities == [{"issuer": ISSUER, "subject": "subject-1"}]
    assert len(env.wire.federation.calls) == 1
    if legacy_email:
        assert vars(legacy) == dict(
            id="legacy", name="legacy", domain_id="dom-b", email="DEV@CORP.EXAMPLE.", enabled=True
        )


@pytest.mark.parametrize("failure", ["browser", "revision", "action", "expired", "ciphertext"])
async def test_oidc_entry_ticket_fences_before_native_write_and_is_one_use(env, failure):
    from tests.test_domain_auth import configure_file_auth

    accounts_human(env)
    required, browser = await account_entry(env)
    redis = await svc._redis()
    key = "afterglow:domain_auth:entry:" + svc._digest(required.entry_token)
    raw = await redis.get(key)
    raw = raw.encode() if isinstance(raw, str) else raw
    assert b"subject-1" not in raw and b"corp.example" not in raw and SECRET.encode() not in raw
    if failure == "revision":
        configure_file_auth(env.settings, default=["corp"], providers={"corp": oidc_fields(client_id="changed")})
    elif failure == "expired":
        await redis.delete(key)
    elif failure == "ciphertext":
        await redis.set(key, "invalid-ciphertext")
    with pytest.raises(svc.DomainAuthError) as denied:
        await svc.complete_account_entry(
            required.entry_token,
            "different-browser" if failure == "browser" else browser,
            action="create" if failure == "action" else "connect",
        )
    assert denied.value.code == {"revision": "provider_changed", "action": "invalid_entry_action"}.get(
        failure, "invalid_entry_token"
    )
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []
    with pytest.raises(svc.DomainAuthUnauthenticated) as replay:
        await svc.complete_account_entry(required.entry_token, browser, action="connect")
    assert replay.value.code == "invalid_entry_token"


async def test_oidc_entry_success_cannot_replay(env):
    accounts_human(env)
    required, browser = await account_entry(env)
    await svc.complete_account_entry(required.entry_token, browser, action="connect")
    with pytest.raises(svc.DomainAuthUnauthenticated):
        await svc.complete_account_entry(required.entry_token, browser, action="connect")
    assert len(env.keystone.user_writes) == 1 and len(env.wire.federation.calls) == 1


@pytest.mark.parametrize("race", ["email", "home", "disabled", "replaced", "duplicate", "stable", "native"])
async def test_oidc_entry_connect_revalidates_exact_accounts_owner(env, race):
    import copy

    user = accounts_human(env)
    required, browser = await account_entry(env)
    expected = "account_changed"
    if race == "email":
        user.email = "new@corp.example"
    elif race == "home":
        user.domain_id = "dom-b"
    elif race == "disabled":
        user.enabled = False
        expected = "account_disabled"
    else:
        other = SimpleNamespace(id="other", name="other", email="other@corp.example", domain_id="dom-b", enabled=True)
        env.keystone.user_rows[other.id] = other
        if race in {"replaced", "duplicate"}:
            other.domain_id, other.email = "dom-accounts", "dev@corp.example"
            if race == "replaced":
                user.email = "new@corp.example"
            else:
                expected = "account_ambiguous"
        elif race == "stable":
            other.afterglow_external_identities = [{"issuer": ISSUER, "subject": "subject-1"}]
            expected = "account_email_conflict"
        else:
            other.federated = [{"idp_id": "idp-a", "protocols": [{"protocol_id": "openid", "unique_id": "subject-1"}]}]
            expected = "native_binding_conflict"
    original = {uid: copy.deepcopy(vars(row)) for uid, row in env.keystone.user_rows.items()}
    with pytest.raises(svc.DomainAuthError) as denied:
        await svc.complete_account_entry(required.entry_token, browser, action="connect")
    assert denied.value.code == expected
    assert {uid: vars(row) for uid, row in env.keystone.user_rows.items()} == original
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


async def test_oidc_entry_create_rejects_raced_accounts_owner(env):
    from tests.test_domain_auth import configure_file_auth

    configure_file_auth(env.settings, default=["corp"])
    unbound(env)  # Legacy-only email must propose create, not password-link.
    required, browser = await account_entry(env)
    assert required.action == "create"
    env.keystone.user_rows["new-owner"] = SimpleNamespace(
        id="new-owner", name="new-owner", email="dev@corp.example", domain_id="dom-accounts", enabled=True
    )
    with pytest.raises(svc.DomainAuthConflict) as denied:
        await svc.complete_account_entry(required.entry_token, browser, action="create")
    assert denied.value.code == "account_changed"
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


@pytest.mark.parametrize("binding", ["stable", "native"])
async def test_oidc_entry_legacy_owned_subject_is_never_reassigned_to_accounts(env, binding):
    from tests.test_domain_auth import configure_file_auth

    configure_file_auth(env.settings, default=["corp"])
    user = env.keystone.user_rows["fed-user"]
    if binding == "native":
        user.afterglow_external_identities = []
        state, browser = await start(env.wire.idp, "cfg:corp")
        with pytest.raises(svc.DomainAuthConflict) as denied:
            await svc.complete_authorization("good-code", state, browser)
        assert denied.value.code == "native_binding_conflict"
        assert env.wire.federation.calls == []
    else:
        state, browser = await start(env.wire.idp, "cfg:corp")
        with pytest.raises(svc.DomainAuthConflict) as denied:
            await svc.complete_authorization("good-code", state, browser)
        assert denied.value.code == "native_binding_conflict"
        assert user.domain_id == "dom-a" and env.wire.federation.calls == []
    assert env.keystone.user_writes == []


@pytest.mark.parametrize("decision", ["pending", "rejected"])
async def test_oidc_entry_confirmed_creation_retains_approval_boundary(external_env, decision):
    from tests.test_domain_auth import configure_file_auth

    env = external_env
    configure_file_auth(env.settings, default=["corp"])
    await set_approval_mode(env, "admin")
    required, browser = await account_entry(env)
    with pytest.raises(svc.DomainAuthDenied) as pending:
        await svc.complete_account_entry(required.entry_token, browser, action="create")
    assert pending.value.code == "signup_approval_pending"
    async with env.db() as session:
        request = (await session.execute(select(SignupRequest))).scalar_one()
        request.status = decision
        if decision == "rejected":
            request.reviewed_at = datetime.now(UTC)
            request.reviewed_by_user_id = "reviewer"
        await session.commit()
    required, browser = await account_entry(env)
    with pytest.raises(svc.DomainAuthDenied) as denied:
        await svc.complete_account_entry(required.entry_token, browser, action="create")
    assert denied.value.code == "signup_approval_" + decision
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


async def test_oidc_entry_api_retains_browser_cookie_then_finishes_normal_login(api, env, monkeypatch):
    from app.api.identity import auth
    from app.models.auth import TokenResponse

    user = accounts_human(env)
    monkeypatch.setattr(
        keystone,
        "get_identity_user",
        lambda uid: {
            "id": uid,
            "domain_id": "dom-accounts",
            "email": user.email,
        },
    )
    refresh, _, _ = jwt_service.sign_refresh(user.id)
    issue = AsyncMock(
        return_value=TokenResponse(
            token="normal-access",
            refresh_token=refresh,
            project_id="personal-fed-user",
            project_name="Personal",
            user_id=user.id,
            username=user.name,
            domain_id="dom-personal",
            domain_name="Personal",
            identity_domain_id="dom-accounts",
            identity_domain_name="Accounts",
            expires_at="2099-01-01T00:00:00Z",
            auth_method="oidc",
        )
    )
    monkeypatch.setattr(auth, "issue_federated_login", issue)
    async with api.client as client:
        begun = await client.post("/api/v1/auth/domains/dom-a/providers/cfg:corp/authorize")
        state = env.wire.idp.remember(begun.json()["authorize_url"])
        required = await client.post("/api/v1/auth/providers/callback", json={"code": "good-code", "state": state})
        assert required.status_code == 409
        payload = required.json()
        assert payload["code"] == "account_entry_required" and payload["action"] == "connect"
        assert payload["email"] == "dev@corp.example" and payload["username"] == user.name
        assert "no-store" in required.headers["cache-control"]
        assert client.cookies.get(svc.STATE_COOKIE)
        assert env.keystone.user_writes == [] and env.wire.federation.calls == []
        issue.assert_not_called()
        done = await client.post(
            "/api/v1/auth/providers/entry",
            json={
                "entry_token": payload["entry_token"],
                "action": "connect",
            },
        )
        assert done.status_code == 200 and done.json()["token"] == "normal-access"
        assert done.json()["identity_domain_id"] == "dom-accounts"
        assert done.json()["refresh_token"] is None
        assert done.cookies["afterglow_refresh"] == refresh
        assert client.cookies.get(svc.STATE_COOKIE) is None
        assert "no-store" in done.headers["cache-control"]
        assert issue.await_args.kwargs["user_id"] == user.id
        assert issue.await_args.kwargs["unscoped_token"] == "unscoped-fed"
        replay = await client.post(
            "/api/v1/auth/providers/entry",
            json={
                "entry_token": payload["entry_token"],
                "action": "connect",
            },
        )
        assert replay.status_code == 401 and replay.json()["code"] == "invalid_entry_token"
        assert issue.await_count == 1


async def test_oidc_entry_api_rejects_cross_site_and_credentials(api, env):
    accounts_human(env)
    async with api.client as client:
        required, browser = await account_entry(env)
        client.cookies.set(svc.STATE_COOKIE, browser, domain="api.example.com", path=svc.STATE_COOKIE_PATH)
        invalid = await client.post(
            "/api/v1/auth/providers/entry",
            json={
                "entry_token": required.entry_token,
                "action": "connect",
                "password": "never-accepted",
            },
        )
        assert invalid.status_code == 422 and "never-accepted" not in invalid.text
        denied = await client.post(
            "/api/v1/auth/providers/entry",
            json={
                "entry_token": required.entry_token,
                "action": "connect",
            },
            headers={"Origin": "https://untrusted.example", "Sec-Fetch-Site": "cross-site"},
        )
        assert denied.status_code == 403 and client.cookies.get(svc.STATE_COOKIE) is None
        assert env.keystone.user_writes == [] and env.wire.federation.calls == []


def default_transfer_pair(env):
    import copy

    target = accounts_human(env)
    target.federated = [{"idp_id": "other", "protocols": [{"protocol_id": "oidc", "unique_id": "keep-target"}]}]
    target.afterglow_external_identities = [{"issuer": "https://other.example", "subject": "keep-target"}]
    source = copy.deepcopy(target)
    source.id, source.name, source.domain_id = "legacy-default", "legacy-default", "default"
    source.password = "legacy-password-preserved"
    source.default_project_id = "legacy-project-preserved"
    source.federated.append({"idp_id": "idp-a", "protocols": [{"protocol_id": "openid", "unique_id": "subject-1"}]})
    source.afterglow_external_identities.append(
        {"issuer": ISSUER, "subject": "subject-1", "label": "preserved-on-rollback"}
    )
    env.keystone.domain_rows["default"] = SimpleNamespace(id="default", name="Default", enabled=True)
    env.keystone.user_rows[source.id] = source
    return source, target


async def test_oidc_entry_default_transfer_connect_preserves_both_native_accounts(env):
    import copy

    from app.models.account_spaces import AccountIdentityTransfer

    source, target = default_transfer_pair(env)
    originals = {user.id: copy.deepcopy(vars(user)) for user in (source, target)}
    required, browser = await account_entry(env)
    assert required.transfer_existing is True and required.action == "connect"
    assert svc.domain_auth_error_response(required).body.find(b'"transfer_existing":true') != -1
    assert {user.id: vars(user) for user in (source, target)} == originals
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []
    async with env.db() as session:
        assert (await session.execute(select(AccountIdentityTransfer))).scalars().all() == []
    login = await svc.complete_account_entry(required.entry_token, browser, action="connect")
    assert login.user_id == target.id and target.domain_id == "dom-accounts"
    assert source.federated == originals[target.id]["federated"]
    assert source.afterglow_external_identities == originals[target.id]["afterglow_external_identities"]
    for user in (source, target):
        assert all(
            vars(user)[key] == value
            for key, value in originals[user.id].items()
            if key not in {"federated", "afterglow_external_identities"}
        )
    assert env.keystone.assignments == [] and env.keystone.project_writes == []
    assert len(env.keystone.user_writes) == 2 and len(env.wire.federation.calls) == 1
    async with env.db() as session:
        journal = (await session.execute(select(AccountIdentityTransfer))).scalar_one()
        assert journal.status == "committed" and journal.target_user_id == target.id
        assert "subject-1" not in journal.snapshot_ciphertext and "legacy-password" not in journal.snapshot_ciphertext
    state, browser = await start(env.wire.idp, "cfg:corp")
    assert (await svc.complete_authorization("good-code", state, browser)).user_id == target.id
    assert len(env.keystone.user_writes) == 2


async def test_oidc_entry_default_transfer_compensates_failed_native_exchange(env):
    import copy

    from app.models.account_spaces import AccountIdentityTransfer

    source, target = default_transfer_pair(env)
    original = {user.id: copy.deepcopy(vars(user)) for user in (source, target)}
    required, browser = await account_entry(env)
    env.wire.federation.user_id = "wrong-user"
    with pytest.raises(svc.DomainAuthDenied) as denied:
        await svc.complete_account_entry(required.entry_token, browser, action="connect")
    assert denied.value.code == "canonical_subject_mismatch"
    assert env.keystone.revoked == ["unscoped-fed"]
    assert {user.id: vars(user) for user in (source, target)} == original
    async with env.db() as session:
        journal = (await session.execute(select(AccountIdentityTransfer))).scalar_one()
        assert journal.status == "rolled_back"


@pytest.mark.parametrize("fault", ["detach", "attach"])
async def test_oidc_entry_default_transfer_requires_both_native_write_readbacks(env, monkeypatch, fault):
    import copy

    from app.models.account_spaces import AccountIdentityTransfer
    from app.services import account_identity, domain_iam

    source, target = default_transfer_pair(env)
    original = {user.id: copy.deepcopy(vars(user)) for user in (source, target)}
    required, browser = await account_entry(env)
    update = env.keystone.users.update

    def omit_write(uid, **fields):
        if uid == (source.id if fault == "detach" else target.id):
            return env.keystone.user_rows[uid]
        return update(uid, **fields)

    monkeypatch.setattr(env.keystone.users, "update", omit_write)
    with pytest.raises(svc.DomainAuthUnavailable):
        await svc.complete_account_entry(required.entry_token, browser, action="connect")
    assert env.wire.federation.calls == []
    async with env.db() as session:
        assert (await session.execute(select(AccountIdentityTransfer))).scalar_one().status == "recovery_required"
    monkeypatch.setattr(env.keystone.users, "update", update)
    row = await svc._load_provider("dom-a", "cfg:corp")
    identity = svc.VerifiedIdentity("Dev@corp.example", "bearer", ISSUER, "subject-1")
    async with domain_iam._iam_write() as (lease, ks, _):
        await account_identity.recover_identity_transfer(row, identity, lease=lease, ks=ks, native_writes_settled=True)
    assert {user.id: vars(user) for user in (source, target)} == original


async def test_oidc_entry_default_transfer_crash_requires_explicit_native_settlement(env):
    import copy

    from app.models.account_spaces import AccountIdentityTransfer
    from app.services import account_identity, domain_iam

    source, target = default_transfer_pair(env)
    original = {user.id: copy.deepcopy(vars(user)) for user in (source, target)}
    row = await svc._load_provider("dom-a", "cfg:corp")
    identity = svc.VerifiedIdentity("Dev@corp.example", "never-persist-this-bearer", ISSUER, "subject-1")
    async with domain_iam._iam_write() as (lease, ks, _):
        await account_identity.begin_identity_transfer(source, target, row, identity, lease=lease, ks=ks)
    with pytest.raises(svc.DomainAuthUnavailable) as fenced:
        await account_identity.directory(env.keystone, identity, row)
    assert fenced.value.code == "identity_transfer_recovery_required"
    async with env.db() as session:
        journal = (await session.execute(select(AccountIdentityTransfer))).scalar_one()
        assert journal.status == "detached" and identity.bearer not in journal.snapshot_ciphertext
    state, browser = await start(env.wire.idp, "cfg:corp")
    with pytest.raises(svc.DomainAuthUnavailable):
        await svc.complete_authorization("good-code", state, browser)
    async with domain_iam._iam_write() as (lease, ks, _):
        await account_identity.recover_identity_transfer(row, identity, lease=lease, ks=ks, native_writes_settled=True)
    required, _ = await account_entry(env)
    assert required.transfer_existing is True
    assert {user.id: vars(user) for user in (source, target)} == original
    assert env.wire.federation.calls == []
    async with env.db() as session:
        assert (await session.execute(select(AccountIdentityTransfer))).scalar_one().status == "rolled_back"


async def test_oidc_entry_default_transfer_unknown_drift_stays_fenced_until_safe_recovery(env):
    import copy

    from app.models.account_spaces import AccountIdentityTransfer
    from app.services import account_identity, domain_iam

    source, target = default_transfer_pair(env)
    row = await svc._load_provider("dom-a", "cfg:corp")
    identity = svc.VerifiedIdentity("Dev@corp.example", "bearer", ISSUER, "subject-1")
    async with domain_iam._iam_write() as (lease, ks, _):
        await account_identity.begin_identity_transfer(source, target, row, identity, lease=lease, ks=ks)
    detached = copy.deepcopy(source.federated)
    source.federated.append({"idp_id": "unexpected", "protocols": []})
    state, browser = await start(env.wire.idp, "cfg:corp")
    with pytest.raises(svc.DomainAuthUnavailable) as denied:
        await svc.complete_authorization("good-code", state, browser)
    assert denied.value.code == "identity_transfer_recovery_required" and env.wire.federation.calls == []
    async with env.db() as session:
        assert (await session.execute(select(AccountIdentityTransfer))).scalar_one().status == "recovery_required"
    async with domain_iam._iam_write() as (lease, ks, _):
        with pytest.raises(svc.DomainAuthUnavailable):
            await account_identity.recover_identity_transfer(
                row, identity, lease=lease, ks=ks, native_writes_settled=True
            )
    source.federated = detached  # Operator removes only the independently observed drift.
    async with domain_iam._iam_write() as (lease, ks, _):
        await account_identity.recover_identity_transfer(row, identity, lease=lease, ks=ks, native_writes_settled=True)
    required, _ = await account_entry(env)
    assert required.transfer_existing is True


@pytest.mark.parametrize(
    "race", ["source_home", "source_email", "source_disabled", "source_subject", "source_duplicate"]
)
async def test_oidc_entry_default_transfer_revalidates_both_owners_before_detach(env, race):
    import copy

    source, _ = default_transfer_pair(env)
    required, browser = await account_entry(env)
    if race == "source_home":
        source.domain_id = "dom-b"
    elif race == "source_email":
        source.email = "different@corp.example"
    elif race == "source_disabled":
        source.enabled = False
    elif race == "source_subject":
        source.afterglow_external_identities[-1]["subject"] = "other-subject"
    else:
        duplicate = copy.deepcopy(source)
        duplicate.id = "duplicate-source"
        env.keystone.user_rows[duplicate.id] = duplicate
    with pytest.raises(svc.DomainAuthError):
        await svc.complete_account_entry(required.entry_token, browser, action="connect")
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


@pytest.mark.parametrize("approval", ["auto", "pending", "rejected"])
async def test_oidc_entry_supported_transfer_create_respects_approval_and_preserves_other_binding(
    external_env, approval
):
    import copy

    from app.models.account_spaces import AccountIdentityTransfer
    from tests.test_domain_auth import configure_file_auth

    env = external_env
    configure_file_auth(env.settings, default=["corp"])
    env.keystone.domain_rows["default"] = SimpleNamespace(id="default", name="Default", enabled=True)
    source = SimpleNamespace(
        id="legacy-default",
        domain_id="default",
        name="legacy",
        email="dev@corp.example",
        enabled=True,
        password="preserved",
        default_project_id="legacy-project",
        federated=[
            {"idp_id": "idp-a", "protocols": [{"protocol_id": "openid", "unique_id": "subject-1"}]},
            {"idp_id": "idp-b", "protocols": [{"protocol_id": "openid", "unique_id": "other-provider-sub"}]},
        ],
        afterglow_external_identities=[{"issuer": ISSUER, "subject": "subject-1"}],
    )
    env.keystone.user_rows[source.id] = source
    original = copy.deepcopy(vars(source))
    if approval != "auto":
        await set_approval_mode(env, "admin")
    required, browser = await account_entry(env)
    assert required.action == "create" and required.transfer_existing is True
    assert vars(source) == original and env.keystone.user_writes == []
    if approval != "auto":
        with pytest.raises(svc.DomainAuthDenied) as pending:
            await svc.complete_account_entry(required.entry_token, browser, action="create")
        assert pending.value.code == "signup_approval_pending"
        assert vars(source) == original and env.keystone.user_writes == []
        assert env.wire.federation.calls == [] and env.keystone.project_writes == []
        async with env.db() as session:
            assert (await session.execute(select(AccountIdentityTransfer))).scalars().all() == []
            request = (await session.execute(select(SignupRequest))).scalar_one()
            request.status = approval
            if approval == "rejected":
                request.reviewed_at = datetime.now(UTC)
                request.reviewed_by_user_id = "reviewer"
            await session.commit()
        again, browser = await account_entry(env)
        assert again.transfer_existing is True and again.action == "create"
        with pytest.raises(svc.DomainAuthDenied) as denied:
            await svc.complete_account_entry(again.entry_token, browser, action="create")
        assert denied.value.code == "signup_approval_" + approval
        assert vars(source) == original and env.keystone.user_writes == []
        return
    login = await svc.complete_account_entry(required.entry_token, browser, action="create")
    user = env.keystone.users.get(login.user_id)
    assert user.id == "new-user" and user.domain_id == "dom-accounts"
    assert source.domain_id == "default" and source.password == "preserved"
    assert source.default_project_id == "legacy-project"
    assert source.federated == [original["federated"][1]]
    assert source.afterglow_external_identities == []


async def test_oidc_entry_default_transfer_never_changes_existing_grants_or_projects(env):
    import copy

    from tests.test_project_membership_roles import Membership, rid

    source, target = default_transfer_pair(env)
    env.keystone.catalog = Membership().catalog
    env.keystone.project_rows["legacy-work"] = SimpleNamespace(
        id="legacy-work", name="Legacy work", domain_id="default", enabled=True, parent_id=None
    )
    env.keystone.project_rows["personal-existing"] = SimpleNamespace(
        id="personal-existing", name="Existing personal", domain_id="dom-personal", enabled=True, parent_id=None
    )
    env.keystone.roles.grant(rid("member"), user=source.id, project="legacy-work")
    env.keystone.roles.grant(rid("member"), user=target.id, project="personal-existing")
    assignments = copy.deepcopy(env.keystone.assignments)
    projects = {pid: copy.deepcopy(vars(project)) for pid, project in env.keystone.project_rows.items()}
    required, browser = await account_entry(env)
    await svc.complete_account_entry(required.entry_token, browser, action="connect")
    assert env.keystone.assignments == assignments
    assert {pid: vars(project) for pid, project in env.keystone.project_rows.items()} == projects
    assert env.keystone.project_writes == []


async def test_oidc_entry_cannot_replace_tenant_managed_password_proof(env):
    user = accounts_human(env)
    provider = await svc.create_provider("dom-a", actor_user_id="tenant-manager", fields=oidc_fields())
    env.settings.auth.default.allow_providers.append(provider["id"])
    row = await svc._load_provider("dom-a", provider["id"])
    identity = svc.VerifiedIdentity("Dev@corp.example", "signed-bearer", ISSUER, "subject-1")
    browser = "browser-binding"
    ticket = await svc._entry_ticket(row, identity, user, browser, ks=env.keystone)
    with pytest.raises(svc.DomainAuthDenied) as denied:
        await svc.complete_account_entry(ticket, browser, action="connect")
    assert denied.value.code == "provider_disabled"
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


async def test_oidc_entry_ticket_is_not_a_legacy_password_link_ticket(env):
    accounts_human(env)
    required, browser = await account_entry(env)
    with pytest.raises(svc.DomainAuthUnauthenticated) as denied:
        await svc.complete_account_link(required.entry_token, browser, username="dev", password="unused")
    assert denied.value.code == "invalid_link_token"
    assert env.keystone.user_writes == []
    await svc.complete_account_entry(required.entry_token, browser, action="connect")


async def test_oidc_entry_default_transfer_failed_compensation_stays_durably_fenced(env, monkeypatch):
    from app.models.account_spaces import AccountIdentityTransfer
    from app.services import account_identity, domain_iam

    source, target = default_transfer_pair(env)
    required, browser = await account_entry(env)
    update = env.keystone.users.update
    source_writes = 0

    def refuse_restore(uid, **fields):
        nonlocal source_writes
        if uid == source.id:
            source_writes += 1
            if source_writes > 1:
                raise OSError("native restore unavailable")
        return update(uid, **fields)

    monkeypatch.setattr(env.keystone.users, "update", refuse_restore)
    env.wire.federation.user_id = "wrong-user"
    with pytest.raises(svc.DomainAuthUnavailable) as denied:
        await svc.complete_account_entry(required.entry_token, browser, action="connect")
    assert denied.value.code == "identity_transfer_recovery_required"
    assert env.keystone.revoked == ["unscoped-fed"]
    assert target.afterglow_external_identities == [{"issuer": "https://other.example", "subject": "keep-target"}]
    async with env.db() as session:
        assert (await session.execute(select(AccountIdentityTransfer))).scalar_one().status == "recovery_required"
    monkeypatch.setattr(env.keystone.users, "update", update)
    row = await svc._load_provider("dom-a", "cfg:corp")
    identity = svc.VerifiedIdentity("Dev@corp.example", "bearer", ISSUER, "subject-1")
    async with domain_iam._iam_write() as (lease, ks, _):
        await account_identity.recover_identity_transfer(row, identity, lease=lease, ks=ks, native_writes_settled=True)
    again, _ = await account_entry(env)
    assert again.transfer_existing is True
    async with env.db() as session:
        assert (await session.execute(select(AccountIdentityTransfer))).scalar_one().status == "rolled_back"


async def test_oidc_entry_default_transfer_timeout_delayed_commit_never_auto_rolls_back(env, monkeypatch):
    from app.models.account_spaces import AccountIdentityTransfer
    from app.services import account_identity, domain_iam

    source, _ = default_transfer_pair(env)
    required, browser = await account_entry(env)
    update = env.keystone.users.update
    pending = []

    def timeout_before_commit(uid, **fields):
        pending.append((uid, fields))
        raise TimeoutError("request may still commit on native server")

    monkeypatch.setattr(env.keystone.users, "update", timeout_before_commit)
    with pytest.raises(svc.DomainAuthUnavailable) as denied:
        await svc.complete_account_entry(required.entry_token, browser, action="connect")
    assert denied.value.code == "identity_transfer_recovery_required"
    assert len(pending) == 1 and env.keystone.user_writes == []
    uid, fields = pending[0]
    update(uid, **fields)  # The native server commits after the timeout/response.
    assert source.afterglow_external_identities == [{"issuer": "https://other.example", "subject": "keep-target"}]
    monkeypatch.setattr(env.keystone.users, "update", update)
    state, browser = await start(env.wire.idp, "cfg:corp")
    with pytest.raises(svc.DomainAuthUnavailable):
        await svc.complete_authorization("good-code", state, browser)
    assert len(env.keystone.user_writes) == 1 and env.wire.federation.calls == []
    async with env.db() as session:
        assert (await session.execute(select(AccountIdentityTransfer))).scalar_one().status == "recovery_required"
    row = await svc._load_provider("dom-a", "cfg:corp")
    identity = svc.VerifiedIdentity("Dev@corp.example", "fresh-proof", ISSUER, "subject-1")
    async with domain_iam._iam_write() as (lease, ks, _):
        await account_identity.recover_identity_transfer(row, identity, lease=lease, ks=ks, native_writes_settled=True)
    assert source.afterglow_external_identities[-1] == {
        "issuer": ISSUER,
        "subject": "subject-1",
        "label": "preserved-on-rollback",
    }


@pytest.mark.parametrize("action", ["connect", "create"])
async def test_oidc_entry_single_native_tuple_requires_operator_unlink_before_any_write(env, monkeypatch, action):
    import copy

    from app.models.account_spaces import AccountIdentityTransfer

    source, target = default_transfer_pair(env)
    source.federated = [source.federated[-1]]
    if action == "create":
        del env.keystone.user_rows[target.id]
    monkeypatch.setattr(svc, "_origin_admission_required", AsyncMock(return_value=True))
    from app.services import account_identity

    monkeypatch.setattr(
        account_identity,
        "require_admission",
        AsyncMock(side_effect=AssertionError("No admission before unlink preflight")),
    )
    original = {user.id: copy.deepcopy(vars(user)) for user in (source, target)}
    required, browser = await account_entry(env)
    with pytest.raises(svc.DomainAuthConflict) as denied:
        await svc.complete_account_entry(required.entry_token, browser, action=action)
    assert denied.value.code == "native_binding_conflict"
    assert {user.id: vars(user) for user in (source, target)} == original
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []
    async with env.db() as session:
        assert (await session.execute(select(AccountIdentityTransfer))).scalars().all() == []


async def test_oidc_entry_compensation_never_clears_metadata_when_last_native_link_cannot_be_removed(env):
    from app.models.account_spaces import AccountIdentityTransfer

    source, target = default_transfer_pair(env)
    target.federated = []
    target.afterglow_external_identities = []
    required, browser = await account_entry(env)
    env.wire.federation.user_id = "wrong-user"
    with pytest.raises(svc.DomainAuthUnavailable) as denied:
        await svc.complete_account_entry(required.entry_token, browser, action="connect")
    assert denied.value.code == "identity_transfer_recovery_required"
    assert target.federated == [{"idp_id": "idp-a", "protocols": [{"protocol_id": "openid", "unique_id": "subject-1"}]}]
    assert target.afterglow_external_identities == [{"issuer": ISSUER, "subject": "subject-1"}]
    assert len(env.keystone.user_writes) == 2
    assert env.keystone.revoked == ["unscoped-fed"]
    async with env.db() as session:
        assert (await session.execute(select(AccountIdentityTransfer))).scalar_one().status == "recovery_required"


def accounts_email_rules():
    return [
        {
            "local": [{"user": {"name": "{0}", "email": "{1}", "type": "local", "domain": {"id": "dom-accounts"}}}],
            "remote": [{"type": "OIDC-preferred_username"}, {"type": "OIDC-email"}],
        }
    ]


def test_native_local_accounts_email_mapping_does_not_require_subject_mapping(env):
    row = SimpleNamespace(
        id="cfg:gitlab", kind="oidc", domain_id="dom-a", keystone_idp_id="idp-a", keystone_protocol_id="openid"
    )
    env.keystone.mapping_rules = accounts_email_rules()
    svc._require_native_mapping(env.keystone, row)
    assert "OIDC-sub" not in str(env.keystone.mapping_rules)
    assert env.keystone.user_writes == []


def test_operator_group_claim_rules_allow_existing_groups_only_in_login_organization(env):
    row = SimpleNamespace(
        id="cfg:gitlab", kind="oidc", domain_id="dom-a", keystone_idp_id="idp-a", keystone_protocol_id="openid"
    )
    env.keystone.group_rows["nlp"] = SimpleNamespace(id="nlp", name="NLP", domain_id="dom-a")
    group_rule = {
        "local": [{"group": {"name": "NLP", "domain": {"id": "dom-a"}}}],
        "remote": [{"type": "OIDC-groups_direct", "any_one_of": ["(^|[,; ])nlp([,; ]|$)"], "regex": True}],
    }
    env.keystone.mapping_rules = accounts_email_rules() + [group_rule]
    svc._require_native_mapping(env.keystone, row)
    assert env.keystone.user_writes == []


@pytest.mark.parametrize(
    "rejection", ["foreign", "unconditional", "username_claim", "missing_group", "tenant_provider", "projects"]
)
def test_email_mapping_rejects_unbounded_group_and_project_grants(env, rejection):
    row = SimpleNamespace(
        id="cfg:gitlab", kind="oidc", domain_id="dom-a", keystone_idp_id="idp-a", keystone_protocol_id="openid"
    )
    env.keystone.group_rows["nlp"] = SimpleNamespace(id="nlp", name="NLP", domain_id="dom-a")
    group_rule = {
        "local": [{"group": {"name": "NLP", "domain": {"id": "dom-a"}}}],
        "remote": [{"type": "OIDC-groups_direct", "any_one_of": ["nlp"]}],
    }
    if rejection == "foreign":
        group_rule["local"][0]["group"]["domain"]["id"] = "dom-b"
    elif rejection == "unconditional":
        group_rule["remote"] = [{"type": "OIDC-groups_direct"}]
    elif rejection == "username_claim":
        group_rule["remote"][0]["type"] = "OIDC-preferred_username"
    elif rejection == "missing_group":
        env.keystone.group_rows.clear()
    elif rejection == "tenant_provider":
        row.id = "manager-owned"
    elif rejection == "projects":
        group_rule["local"] = [{"projects": [{"name": "Default", "roles": [{"name": "admin"}]}]}]
    env.keystone.mapping_rules = accounts_email_rules() + [group_rule]
    with pytest.raises(svc.DomainAuthUnavailable) as caught:
        svc._require_native_mapping(env.keystone, row)
    assert caught.value.code == "native_mapping_unsafe"
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


def test_tenant_sql_oidc_cannot_use_accounts_email_mapping(env):
    row = SimpleNamespace(
        id="manager-owned", kind="oidc", domain_id="dom-a", keystone_idp_id="idp-a", keystone_protocol_id="openid"
    )
    env.keystone.mapping_rules = accounts_email_rules()
    with pytest.raises(svc.DomainAuthUnavailable) as caught:
        svc._require_native_mapping(env.keystone, row)
    assert caught.value.code == "native_mapping_unsafe"
    assert env.keystone.user_writes == [] and env.wire.federation.calls == []


@pytest.mark.parametrize("kind", ["oidc", "github"])
async def test_auto_approval_mode_never_creates_an_oidc_account_without_an_administrator(external_env, kind):
    """A provider without a native pin shares the boundary: auto mode is not an OIDC decision."""
    env = external_env
    env.administrator_approves_oidc = False
    provider = await external_provider(env, kind)
    state, browser = await start(env.wire.idp, provider["id"])
    if kind == "github":
        assert (await svc.complete_authorization("good-code", state, browser)).user_id
        return
    with pytest.raises(svc.DomainAuthDenied) as pending:
        await svc.complete_authorization("good-code", state, browser)
    assert pending.value.code == "signup_approval_pending"
    assert env.keystone.user_rows == {} and env.keystone.user_writes == []
    assert env.wire.federation.calls == []
    async with env.db() as session:
        assert [r.status for r in (await session.execute(select(SignupRequest))).scalars()] == ["pending"]
        assert (await session.execute(select(DomainEnrollment))).scalars().all() == []
