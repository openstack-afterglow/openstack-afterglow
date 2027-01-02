"""Administrator review, the pinned-mapping link and the signup allow-list.

Same scripted boundaries as test_native_signup: no live provider, Keystone or mailbox.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models.account_spaces import PersonalProjectIntent
from app.models.enrollment_policy import (
    EnrollmentPolicy,
    EnrollmentPolicyUpdate,
    NativeMappingRule,
    SignupRequest,
)
from app.services import account_spaces, domain_iam, enrollment_policy, native_oidc, native_signup
from app.services import domain_auth as svc
from tests.test_domain_auth import api as api
from tests.test_domain_auth import db as db
from tests.test_domain_auth import env as env
from tests.test_domain_auth import keystone_admin as keystone_admin
from tests.test_domain_auth import public_dns as public_dns
from tests.test_domain_auth import settings as settings
from tests.test_domain_auth import wire as wire
from tests.test_native_oidc import digest
from tests.test_native_signup import (
    ACTOR,
    CHOSEN,
    EMAIL,
    as_approved_local_account,
    callback,
    mailed_code,
    offered,
    recorded,
    restore_account,
    review,
    set_allowed,
    submitted,
    the_request,
)
from tests.test_native_signup import signup as signup
from tests.test_project_membership_roles import rid

RULE = {
    "local": [{"user": {"name": "dev", "type": "local", "domain": {"id": "dom-accounts"}}}],
    "remote": [
        {"type": "OIDC-email", "any_one_of": ["Dev@Corp.Example", "Dev@corp.example"]},
        {"type": "OIDC-email_verified", "any_one_of": ["true"]},
    ],
}


async def approved(fixture):
    request = await submitted(fixture)
    result = await review(request.id, "approved")
    as_approved_local_account(fixture)
    return request, result


def descriptor(fixture):
    return next(native_oidc._configured())


# ── 5. approval ─────────────────────────────────────────────────────────────


async def test_approval_enables_provisions_links_notifies_and_the_next_login_succeeds(signup):
    fixture = signup
    ks = fixture.env.keystone
    request, result = await approved(fixture)
    assert (result["status"], result["account_state"], result["notification"]) == ("approved", "active", "sent")
    assert result["reviewed_by_user_id"] == "reviewer" and result["user_id"] == "new-user"
    user = ks.user_rows["new-user"]
    assert user.enabled is True
    project = account_spaces.personal_project("new-user", ks=ks)
    assert project["enabled"] is True and project["domain_id"] == "dom-personal"
    native = ks.project_rows[project["id"]]
    assert native.afterglow_personal_user_id == "new-user" and native.afterglow_personal_primary is True
    assert [row["role"]["id"] for row in ks.role_assignments.list(user="new-user")] == [rid("member")]
    enrollment_policy.initialize_personal_quotas.assert_awaited_once()
    assert enrollment_policy.initialize_personal_quotas.await_args.args[0] == project["id"]
    # The pinned operator document is untouched; exactly one recorded rule precedes it.
    assert fixture.mapping["rules"] == [RULE, *fixture.operator_rules]
    assert [(row.email, row.username, row.user_id, row.request_id, row.rule) for row in await recorded(fixture)] == [
        (EMAIL, "dev", "new-user", request.id, RULE)
    ]
    assert fixture.sent[-1].to == EMAIL and "approved" in fixture.sent[-1].subject
    stored = await the_request(fixture)
    assert (stored.status, stored.consumed_by_user_id) == ("consumed", "new-user") and stored.consumed_at is not None
    assert (await enrollment_policy.list_requests(status="approved"))["items"][0]["id"] == request.id
    assert (await enrollment_policy.list_requests(status="pending"))["items"] == []
    writes = len(fixture.mapping_writes)
    login, _ = await callback(fixture)
    assert (login.user_id, login.username, login.provider_id) == ("new-user", "dev", "cfg:native")
    assert len(fixture.env.wire.federation.calls) == 1 and len(fixture.mapping_writes) == writes
    # Approving again is a no-op.
    assert (await review(request.id, "approved"))["status"] == "approved"
    assert len(fixture.mapping_writes) == writes
    with pytest.raises(HTTPException) as late:
        await review(request.id, "rejected")
    assert late.value.status_code == 409 and "new-user" in ks.user_rows


async def test_mail_failure_does_not_undo_approval(signup):
    fixture = signup
    request = await submitted(fixture)
    fixture.deliver = False
    result = await review(request.id, "approved")
    assert (result["status"], result["notification"]) == ("approved", "failed")
    assert fixture.env.keystone.user_rows["new-user"].enabled is True
    as_approved_local_account(fixture)
    login, _ = await callback(fixture)
    assert login.user_id == "new-user"


async def test_oidc_signup_needs_approval_even_when_the_policy_is_automatic(signup):
    fixture = signup
    await set_allowed([], mode="auto")
    request = await submitted(fixture)
    assert request.status == "pending" and fixture.env.keystone.user_writes == []
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthDenied) and result.code == "signup_approval_pending"
    assert fixture.env.wire.federation.calls == []


async def test_pending_and_rejected_people_get_a_clear_answer(signup):
    fixture = signup
    ks = fixture.env.keystone
    request = await submitted(fixture)
    for _ in range(2):
        result, _ = await callback(fixture)
        assert isinstance(result, svc.DomainAuthDenied) and result.code == "signup_approval_pending"
    assert fixture.env.wire.federation.calls == []
    rejected = await review(request.id, "rejected")
    assert (rejected["status"], rejected["account_state"]) == ("rejected", "removed")
    # Nothing was ever created, and the sealed secret is erased with the decision.
    assert ks.user_writes == [] and ks.project_writes == [] and fixture.mapping_writes == []
    stored = await the_request(fixture)
    assert stored.sealed_credential is None and stored.expires_at is None
    assert await recorded(fixture) == []
    assert await review(request.id, "rejected") == rejected
    with pytest.raises(HTTPException) as late:
        await review(request.id, "approved")
    assert late.value.status_code == 409
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthDenied) and result.code == "signup_approval_rejected"
    assert fixture.env.wire.federation.calls == [] and "new-user" not in ks.user_rows


async def interrupted_after_create(fixture, monkeypatch):
    """An approval that created the disabled account and then lost its mapping write."""
    request = await submitted(fixture)
    with monkeypatch.context() as patch:
        patch.setattr(native_oidc, "link_account", AsyncMock(side_effect=HTTPException(503, "lost")))
        with pytest.raises(HTTPException):
            await review(request.id, "approved")
    assert (await the_request(fixture)).account_state == "approving"
    return request


@pytest.mark.parametrize("tamper", ["enabled", "role", "group", "marker", "renamed", "email", "federated"])
async def test_resumed_approval_refuses_an_account_someone_else_touched(signup, monkeypatch, tamper):
    fixture = signup
    ks = fixture.env.keystone
    request = await interrupted_after_create(fixture, monkeypatch)
    user = ks.user_rows["new-user"]
    if tamper == "enabled":
        # Enabled is tolerated only together with this approval's own Personal grant.
        user.enabled = None
    elif tamper == "role":
        ks.project_rows["other"] = SimpleNamespace(id="other", name="other", domain_id="dom-a", enabled=True)
        ks.roles.grant(rid("member"), user="new-user", project="other")
    elif tamper == "group":
        group = ks.groups.create("staff", "dom-a")
        ks.users.add_to_group("new-user", group.id)
    elif tamper == "marker":
        user.afterglow_enrollment_id = "0" * 64
    elif tamper == "renamed":
        user.name = "renamed"
    elif tamper == "email":
        user.email = "other@corp.example"
    else:
        user.federated = [{"idp_id": "idp-a", "protocols": [{"protocol_id": "openid", "unique_id": "dev"}]}]
    with pytest.raises(HTTPException) as refused:
        await review(request.id, "approved")
    assert refused.value.status_code == 409
    assert "new-user" in ks.user_rows and fixture.mapping_writes == [] and await recorded(fixture) == []
    assert (await the_request(fixture)).status == "pending"
    if tamper == "marker":
        # Not provably the account this request created: rejection does not touch it either.
        with pytest.raises(HTTPException) as refused:
            await review(request.id, "rejected")
        assert refused.value.status_code == 409 and (await the_request(fixture)).status == "pending"
        return
    # Cancelling never merges or deletes a touched account: it is left disabled and unlinked.
    cancelled = await review(request.id, "rejected")
    assert (cancelled["status"], cancelled["account_state"]) == ("rejected", "disabled")
    assert ks.user_rows["new-user"].enabled is False
    assert fixture.mapping_writes == [] and await recorded(fixture) == []


@pytest.mark.parametrize("taken", ["email", "username", "disabled", "linked"])
async def test_approval_race_never_merges_into_an_account_that_appeared_meanwhile(signup, taken):
    fixture = signup
    ks = fixture.env.keystone
    request = await submitted(fixture)
    # While the request waited, another path produced an account with the same e-mail or name.
    restore_account(fixture)
    user = fixture.user
    if taken == "disabled":
        user.enabled = False
    elif taken != "linked":
        user.federated, user.afterglow_external_identities = [], []
        user.name = "someone" if taken == "email" else "DEV"
        if taken == "username":
            user.email = "other@corp.example"
    before = (user.name, user.email, user.enabled, ks.assignments[:])
    with pytest.raises(HTTPException) as refused:
        await review(request.id, "approved")
    assert refused.value.status_code == 409
    assert (user.name, user.email, user.enabled, ks.assignments) == before
    assert ks.user_writes == [] and fixture.mapping_writes == [] and await recorded(fixture) == []
    stored = await the_request(fixture)
    assert (stored.status, stored.account_state, stored.user_id) == ("pending", "requested", None)
    # The administrator can still close the request; nothing of the other account is removed.
    assert (await review(request.id, "rejected"))["status"] == "rejected"
    assert fixture.user.id in ks.user_rows and ks.user_writes == []


async def test_concurrent_decisions_create_exactly_one_account(signup, monkeypatch):
    fixture = signup
    ks = fixture.env.keystone
    request = await submitted(fixture)
    # Model the identity graph lease: one reviewer at a time, as in production.
    import asyncio
    from contextlib import asynccontextmanager

    from app.services import identity_roles

    gate = asyncio.Lock()

    @asynccontextmanager
    async def graph(_conn, **_):
        async with gate:
            yield SimpleNamespace(assert_owned=AsyncMock())

    monkeypatch.setattr(identity_roles, "_graph_lock", graph)
    results = await asyncio.gather(
        review(request.id, "approved"),
        review(request.id, "approved"),
        review(request.id, "rejected"),
        return_exceptions=True,
    )
    assert [r["status"] for r in results[:2]] == ["approved", "approved"]
    assert isinstance(results[2], HTTPException) and results[2].status_code == 409
    assert len([write for write in ks.user_writes if write[0] == "create"]) == 1
    assert len([write for write in ks.project_writes if write[0] == "create"]) == 1
    assert len(await recorded(fixture)) == 1 and list(ks.user_rows) == ["new-user"]


async def test_reject_wins_a_race_and_a_later_approval_creates_nothing(signup):
    fixture = signup
    ks = fixture.env.keystone
    request = await submitted(fixture)
    assert (await review(request.id, "rejected"))["status"] == "rejected"
    with pytest.raises(HTTPException) as late:
        await review(request.id, "approved")
    assert (late.value.status_code, late.value.detail) == (409, "signup_request_already_reviewed")
    assert ks.user_writes == [] and fixture.mapping_writes == []
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthDenied) and result.code == "signup_approval_rejected"


async def test_reject_removes_only_the_account_an_interrupted_approval_created(signup):
    fixture = signup
    ks = fixture.env.keystone
    request = await submitted(fixture)
    create = ks.users.create

    def landed_but_lost(name, domain, **kwargs):
        create(name, domain, **kwargs)
        raise ConnectionError("reply lost")

    ks.users.create = landed_but_lost
    with pytest.raises(HTTPException):
        await review(request.id, "approved")
    ks.users.create = create
    assert ks.user_rows["new-user"].enabled is False
    ks.user_rows["bystander"] = SimpleNamespace(
        id="bystander", name="bystander", domain_id="dom-accounts", email="bystander@corp.example", enabled=False
    )
    rejected = await review(request.id, "rejected")
    assert (rejected["status"], rejected["account_state"]) == ("rejected", "removed")
    assert set(ks.user_rows) == {"bystander"}
    assert (await the_request(fixture)).sealed_credential is None


@pytest.mark.parametrize("lands", [True, False])
async def test_rejection_waits_while_a_remote_create_is_unsettled(signup, monkeypatch, lands):
    fixture = signup
    ks = fixture.env.keystone
    request = await submitted(fixture)
    create, late = ks.users.create, []

    def lost_before_landing(name, domain, **kwargs):
        late.append((name, domain, kwargs))
        raise ConnectionError("no reply")

    ks.users.create = lost_before_landing
    with pytest.raises(HTTPException):
        await review(request.id, "approved")
    ks.users.create = create
    stored = await the_request(fixture)
    assert (stored.status, stored.account_state) == ("pending", "creating") and stored.reviewed_by_user_id
    # Nothing is visible yet, but the create may still land: the request must stay open.
    with pytest.raises(HTTPException) as unsettled:
        await review(request.id, "rejected")
    assert (unsettled.value.status_code, unsettled.value.detail) == (409, "signup_account_outcome_unknown")
    assert (await the_request(fixture)).status == "pending"
    if lands:
        name, domain, kwargs = late[0]
        create(name, domain, **kwargs)
        rejected = await review(request.id, "rejected")
        assert "new-user" not in ks.user_rows
    else:
        monkeypatch.setattr(native_signup, "_CREATE_SETTLE", native_signup.timedelta(0))
        rejected = await review(request.id, "rejected")
    assert (rejected["status"], rejected["account_state"]) == ("rejected", "removed")
    assert (await the_request(fixture)).sealed_credential is None


async def test_interrupted_approval_keeps_the_decision_and_resumes(signup, monkeypatch):
    fixture = signup
    ks = fixture.env.keystone
    request = await submitted(fixture)
    link = native_oidc.link_account
    monkeypatch.setattr(native_oidc, "link_account", AsyncMock(side_effect=HTTPException(503, "lost")))
    with pytest.raises(HTTPException) as failed:
        await review(request.id, "approved")
    assert failed.value.status_code == 503
    stored = await the_request(fixture)
    assert (stored.status, stored.account_state) == ("pending", "approving")
    assert ks.user_rows["new-user"].enabled is False and fixture.mapping_writes == []
    # The decision was committed before any activation work.
    assert stored.reviewed_by_user_id and stored.reviewed_at is not None
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthDenied) and result.code == "signup_approval_pending"
    monkeypatch.setattr(native_oidc, "link_account", link)
    assert (await review(request.id, "approved"))["status"] == "approved"
    async with fixture.env.db() as session:
        intents = (await session.execute(select(PersonalProjectIntent))).scalars().all()
    assert [intent.status for intent in intents] == ["accepted"]
    assert len([write for write in ks.project_writes if write[0] == "create"]) == 1
    as_approved_local_account(fixture)
    login, _ = await callback(fixture)
    assert login.user_id == "new-user"


async def test_approved_account_is_unusable_until_a_fresh_provider_login(signup, monkeypatch):
    from app import database

    fixture = signup
    # Without any database there are no signup requests and nothing to refuse.
    await native_signup.require_first_login("new-user")
    monkeypatch.setattr(database, "is_db_configured", lambda: True)
    await approved(fixture)
    # The sign-in secret alone must not open the account on a proof that may be days old.
    with pytest.raises(svc.DomainAuthDenied) as early:
        await native_signup.require_first_login("new-user")
    assert early.value.code == "signup_first_login_required" and early.value.status_code == 403
    assert (await the_request(fixture)).first_login_at is None
    # A refused provider login (the fresh check fails) proves nothing.
    result, _ = await callback(fixture)
    if isinstance(result, svc.DomainAuthError):
        with pytest.raises(svc.DomainAuthDenied):
            await native_signup.require_first_login("new-user")
    as_approved_local_account(fixture)
    login, _ = await callback(fixture)
    assert login.user_id == "new-user"
    assert (await the_request(fixture)).first_login_at is not None
    await native_signup.require_first_login("new-user")
    # Accounts this flow never created are not affected.
    await native_signup.require_first_login("someone-else")


def test_the_sign_in_secret_login_path_enforces_the_first_provider_login():
    import inspect

    from app.api.identity import auth

    source = inspect.getsource(auth._login)
    assert 'native_signup.require_first_login(account["id"])' in source
    assert source.index("require_first_login") < source.index("_prepare_initial_session")


async def test_approval_refuses_a_proof_made_under_another_provider_revision(signup, monkeypatch):
    fixture = signup
    ks = fixture.env.keystone
    request = await submitted(fixture)
    current = native_signup._mapping_mode

    async def reconfigured(*args, **kwargs):
        mode, revision = await current(*args, **kwargs)
        return mode, revision + 1

    monkeypatch.setattr(native_signup, "_mapping_mode", reconfigured)
    with pytest.raises(HTTPException) as changed:
        await review(request.id, "approved")
    assert (changed.value.status_code, changed.value.detail) == (409, "signup_provider_changed")
    assert "new-user" not in ks.user_rows and (await the_request(fixture)).account_state == "requested"
    monkeypatch.setattr(native_signup, "_mapping_mode", current)
    assert (await review(request.id, "approved"))["status"] == "approved"


async def lost_enable_reply(fixture):
    """Keystone enables the account, but the reply never arrives."""
    ks = fixture.env.keystone
    request = await submitted(fixture)
    update = ks.users.update

    def enabled_but_lost(user_id, **fields):
        update(user_id, **fields)
        if fields.get("enabled") is True:
            raise ConnectionError("reply lost")

    ks.users.update = enabled_but_lost
    with pytest.raises(HTTPException) as failed:
        await review(request.id, "approved")
    ks.users.update = update
    assert failed.value.status_code == 503
    stored = await the_request(fixture)
    # Journaled: the request says the account may be enabled, and who decided it.
    assert (stored.status, stored.account_state) == ("pending", "activating")
    assert stored.reviewed_by_user_id and ks.user_rows["new-user"].enabled is True
    return request


async def test_lost_enable_reply_is_journaled_and_rejection_disables_and_unlinks(signup):
    fixture = signup
    ks = fixture.env.keystone
    request = await lost_enable_reply(fixture)
    async with fixture.env.db() as session:
        assert len((await session.execute(select(NativeMappingRule))).scalars().all()) == 1
    rejected = await review(request.id, "rejected")
    assert (rejected["status"], rejected["account_state"]) == ("rejected", "disabled")
    assert ks.user_rows["new-user"].enabled is False
    async with fixture.env.db() as session:
        assert (await session.execute(select(NativeMappingRule))).scalars().all() == []
    managed, _ = native_oidc.split_mapping(
        ks.federation.mappings.get(descriptor(fixture).mapping_id), descriptor(fixture)
    )
    assert managed == []
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthDenied) and result.code == "signup_approval_rejected"
    with pytest.raises(HTTPException) as again:
        await review(request.id, "approved")
    assert again.value.status_code == 409 and ks.user_rows["new-user"].enabled is False


async def test_lost_enable_reply_is_recovered_by_approving_again(signup):
    fixture = signup
    request = await lost_enable_reply(fixture)
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthDenied) and result.code == "signup_approval_pending"
    assert (await review(request.id, "approved"))["status"] == "approved"
    stored = await the_request(fixture)
    assert (stored.status, stored.account_state) == ("consumed", "active")


# ── 6. link with the pinned mapping ─────────────────────────────────────────


async def test_rules_are_restored_after_the_operator_document_is_reconfigured(signup):
    fixture = signup
    await approved(fixture)
    # Kolla re-registers the operator's pinned document on a Keystone reconfigure.
    fixture.mapping["rules"] = copy.deepcopy(fixture.operator_rules)
    assert digest({"schema_version": "2.0", "rules": fixture.mapping["rules"]}) == fixture.config["sha256"]
    fixture.mapping_writes.clear()
    login, _ = await callback(fixture)
    assert login.user_id == "new-user"
    assert fixture.mapping["rules"] == [RULE, *fixture.operator_rules]
    assert fixture.mapping_writes == [{"rules": [RULE, *fixture.operator_rules], "schema_version": "2.0"}]
    # Restoring is idempotent: an intact mapping is never written again.
    login, _ = await callback(fixture)
    assert login.user_id == "new-user" and len(fixture.mapping_writes) == 1


@pytest.mark.parametrize("change", ["disabled", "renamed", "deleted"])
async def test_rules_are_not_restored_for_an_account_that_is_gone_renamed_or_disabled(signup, change):
    fixture = signup
    ks = fixture.env.keystone
    await approved(fixture)
    fixture.mapping["rules"] = copy.deepcopy(fixture.operator_rules)
    fixture.mapping_writes.clear()
    if change == "disabled":
        ks.user_rows["new-user"].enabled = False
    elif change == "renamed":
        ks.user_rows["new-user"].name = "someone-else"
    else:
        del ks.user_rows["new-user"]
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthError)
    # The local rule selects by name: it must not come back for this account.
    assert fixture.mapping["rules"] == fixture.operator_rules
    assert all(RULE not in write["rules"] for write in fixture.mapping_writes)
    assert change == "deleted" or fixture.mapping_writes == []


@pytest.mark.parametrize("change", ["disabled", "renamed"])
async def test_a_present_rule_is_withdrawn_when_its_account_is_renamed_or_disabled(signup, change):
    fixture = signup
    ks = fixture.env.keystone
    await approved(fixture)
    assert fixture.mapping["rules"][0] == RULE
    if change == "disabled":
        ks.user_rows["new-user"].enabled = False
    else:
        ks.user_rows["new-user"].name = "someone-else"
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthError)
    assert fixture.mapping["rules"] == fixture.operator_rules
    if change == "disabled":
        # The record stays: re-enabling the same account restores its rule.
        ks.user_rows["new-user"].enabled = True
        login, _ = await callback(fixture)
        assert login.user_id == "new-user" and fixture.mapping["rules"][0] == RULE


async def test_restore_also_runs_for_an_ordinary_existing_user(signup):
    fixture = signup
    await approved(fixture)
    fixture.mapping["rules"] = copy.deepcopy(fixture.operator_rules)
    restore_account(fixture)
    fixture.user.name, fixture.user.email = "old", "old@corp.example"
    fixture.user.federated[0]["protocols"][0]["unique_id"] = "old"
    fixture.project.name = "old-project"
    idp, federation = fixture.env.wire.idp, fixture.env.wire.federation
    idp.claims.update(sub="77", preferred_username="old", email="old@corp.example")
    idp.gitlab_user.update(id=77, email="old@corp.example")
    fixture.user.afterglow_external_identities = [{"issuer": idp.issuer, "subject": "77"}]
    federation.user_id, federation.federation_block = fixture.user.id, True
    login, _ = await callback(fixture)
    assert login.user_id == fixture.user.id
    assert fixture.mapping["rules"] == [RULE, *fixture.operator_rules]


@pytest.mark.parametrize(
    "tamper",
    ["operator-rule", "operator-appended", "operator-removed", "unrecorded-rule", "retargeted", "reordered", "schema"],
)
async def test_tampered_mapping_is_still_refused(signup, tamper):
    fixture = signup
    await approved(fixture)
    rules = fixture.mapping["rules"]
    if tamper == "operator-rule":
        rules[1]["remote"][3]["any_one_of"] = ["true", "false"]
    elif tamper == "operator-appended":
        rules.append({"local": [{"user": {"name": "{0}"}}], "remote": [{"type": "OIDC-sub"}]})
    elif tamper == "operator-removed":
        del rules[1]
    elif tamper == "unrecorded-rule":
        stranger = copy.deepcopy(RULE)
        stranger["local"][0]["user"]["name"] = "admin"
        stranger["remote"][0]["any_one_of"] = ["stranger@corp.example"]
        rules.insert(0, stranger)
    elif tamper == "retargeted":
        rules[0]["local"][0]["user"]["name"] = "admin"
    elif tamper == "reordered":
        rules.append(rules.pop(0))
    else:
        fixture.mapping["schema_version"] = "1.0"
    fixture.mapping_writes.clear()
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthUnavailable) and result.code == "native_mapping_unsafe"
    assert fixture.env.wire.federation.calls == [] and fixture.mapping_writes == []
    # Read-only consumers refuse the same documents (except shapes only SQL can tell apart).
    if tamper not in {"unrecorded-rule", "retargeted"}:
        row = await svc._load_provider("dom-a", "cfg:native")
        with pytest.raises(svc.DomainAuthUnavailable):
            svc._require_native_mapping(fixture.env.keystone, row)


def test_only_the_exact_managed_shape_may_precede_the_pinned_document(signup):
    fixture = signup
    pin = descriptor(fixture)
    operator = fixture.operator_rules

    def split(rules):
        return native_oidc.split_mapping(SimpleNamespace(id=pin.mapping_id, schema_version="2.0", rules=rules), pin)

    assert split(operator) == ([], operator)
    assert split([RULE, *operator]) == ([RULE], operator)
    for change in (
        lambda r: r["local"][0]["user"].update(type="ephemeral"),
        lambda r: r["local"][0]["user"].update(domain={"id": "dom-a"}),
        lambda r: r["local"][0]["user"].update(domain={"name": "Accounts"}),
        lambda r: r["local"][0]["user"].update(name="{0}"),
        lambda r: r["local"][0]["user"].update(email="{1}"),
        lambda r: r["local"][0].update(group={"name": "admins", "domain": {"id": "dom-a"}}),
        lambda r: r["local"][0].update(projects=[{"name": "p", "roles": [{"name": "admin"}]}]),
        lambda r: r["local"].append({"group": {"name": "admins", "domain": {"id": "dom-a"}}}),
        lambda r: r["remote"][0].update(regex=True),
        lambda r: r["remote"][0].update(any_one_of=["a@corp.example", "b@corp.example"]),
        lambda r: r["remote"][0].update(type="OIDC-preferred_username"),
        lambda r: r["remote"].__setitem__(0, {"type": "OIDC-email"}),
        lambda r: r["remote"][0].pop("any_one_of") or r["remote"][0].update(not_any_of=["x@corp.example"]),
        lambda r: r["remote"].append({"type": "OIDC-groups", "any_one_of": ["staff"]}),
        lambda r: r.update(extra=True),
    ):
        rule = copy.deepcopy(RULE)
        change(rule)
        assert split([rule, *operator]) is None, rule
    assert native_oidc.split_mapping(SimpleNamespace(id="other", schema_version="2.0", rules=operator), pin) is None
    assert split([*operator, RULE]) is None


async def test_unrecorded_rule_for_the_same_person_is_not_adopted(signup):
    fixture = signup
    request = await submitted(fixture)
    fixture.mapping["rules"].insert(0, copy.deepcopy(RULE))
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthUnavailable) and result.code == "native_mapping_unsafe"
    with pytest.raises(HTTPException) as refused:
        await review(request.id, "approved")
    assert refused.value.status_code == 503 and fixture.env.keystone.user_writes == []


async def test_recorded_rule_authorizes_only_its_own_account(signup):
    fixture = signup
    ks = fixture.env.keystone
    await approved(fixture)
    # The approved account is replaced by another one with the same name and email.
    replacement = copy.copy(ks.user_rows.pop("new-user"))
    replacement.id = "impostor"
    ks.user_rows["impostor"] = replacement
    fixture.env.wire.federation.user_id = "impostor"
    result, _ = await callback(fixture)
    # The old rule is retired with its deleted account; the newcomer is a plain e-mail collision.
    assert isinstance(result, svc.DomainAuthConflict) and result.code == "account_email_conflict"
    assert fixture.env.wire.federation.calls == [] and fixture.mapping["rules"] == fixture.operator_rules
    rows = [SimpleNamespace(email=EMAIL, user_id="new-user")]
    native_oidc.require_recorded_owner(rows, "Dev@corp.example", "new-user")
    native_oidc.require_recorded_owner(rows, "other@corp.example", "impostor")
    with pytest.raises(svc.DomainAuthUnavailable) as refused:
        native_oidc.require_recorded_owner(rows, "Dev@corp.example", "impostor")
    assert refused.value.code == "native_mapping_unsafe"


async def test_deleted_approved_account_retires_its_rule_and_may_ask_again(signup):
    fixture = signup
    ks = fixture.env.keystone
    request, _ = await approved(fixture)
    project = account_spaces.personal_project("new-user", ks=ks)
    del ks.user_rows["new-user"], ks.project_rows[project["id"]]
    ks.assignments = []
    result, _ = await callback(fixture)
    assert isinstance(result, svc.AccountSignupRequired)
    assert fixture.mapping["rules"] == fixture.operator_rules and await recorded(fixture) == []
    assert (await the_request(fixture)).account_state == "deleted"
    assert fixture.env.wire.federation.calls == []


async def test_operator_rule_for_the_same_email_blocks_a_second_selector(signup):
    fixture = signup
    request = await submitted(fixture)
    pin = descriptor(fixture)
    operator = [{**copy.deepcopy(RULE), "remote": [{"type": "OIDC-email", "any_one_of": [EMAIL]}]}]
    ks = SimpleNamespace(
        federation=SimpleNamespace(
            mappings=SimpleNamespace(
                get=lambda _: SimpleNamespace(id=pin.mapping_id, schema_version="2.0", rules=operator)
            )
        )
    )
    pinned = SimpleNamespace(**{**vars(pin), "sha256": digest({"schema_version": "2.0", "rules": operator})})
    async with fixture.env.db() as session:
        with pytest.raises(svc.DomainAuthUnavailable):
            await native_oidc.link_account(
                pinned,
                email=EMAIL,
                claim_email="Dev@Corp.Example",
                username="dev",
                user_id="new-user",
                request_id=request.id,
                ks=ks,
                lease=SimpleNamespace(assert_owned=AsyncMock()),
                session=session,
            )
    assert await recorded(fixture) == []


async def test_group_rule_allow_list_is_untouched_and_not_needed(signup):
    fixture = signup
    # The operator's group rule carries its own e-mail allow-list that excludes the newcomer.
    group_rule = {
        "local": [{"group": {"name": "staff", "domain": {"id": "dom-a"}}}],
        "remote": [
            {"type": "OIDC-groups_direct", "any_one_of": ["staff"]},
            {"type": "OIDC-email", "any_one_of": ["veteran@corp.example"]},
        ],
    }
    fixture.mapping["rules"].append(group_rule)
    fixture.operator_rules.append(copy.deepcopy(group_rule))
    fixture.config["sha256"] = digest({"schema_version": "2.0", "rules": fixture.operator_rules})
    from tests.test_domain_auth import configure_file_auth, oidc_fields
    from tests.test_native_signup import GITLAB_SCOPES

    configure_file_auth(
        fixture.env.settings,
        providers={"native": oidc_fields(native_mapping=fixture.config, scopes=GITLAB_SCOPES, account_status="gitlab")},
        default=["native"],
    )
    await approved(fixture)
    assert fixture.mapping["rules"] == [RULE, *fixture.operator_rules]
    assert fixture.mapping["rules"][-1] == group_rule
    login, _ = await callback(fixture)
    assert login.user_id == "new-user" and fixture.env.keystone.groups.list(user="new-user") == []


# ── 7. allowed signup e-mails ───────────────────────────────────────────────


def test_allow_list_is_normalized_bounded_and_strict():
    normalize = enrollment_policy.normalize_allowed_signup_emails
    assert normalize([" Dev@Corp.Example ", "@Corp.Example", "dev@corp.example", "@corp.example."]) == [
        "@corp.example",
        "dev@corp.example",
    ]
    assert normalize([]) == [] and normalize(None) == []
    for invalid in (["no-at"], ["@"], ["@*.example.com"], ["a@b@c.example"], [5], "dev@corp.example", ["@localhost"]):
        with pytest.raises(HTTPException) as error:
            normalize(invalid)
        assert (error.value.status_code, error.value.detail) == (422, "allowed_signup_emails_invalid")
    with pytest.raises(HTTPException):
        normalize([f"user{index}@corp.example" for index in range(201)])
    with pytest.raises(ValueError):
        EnrollmentPolicyUpdate(
            revision=0,
            public_signup_enabled=True,
            public_signup_button_visible=True,
            approval_mode="auto",
            personal_quotas={},
            allowed_signup_emails=["x@corp.example"] * 201,
        )
    allowed = enrollment_policy.signup_email_allowed
    assert allowed({"allowed_signup_emails": []}, "anyone@else.example") is True
    listed = {"allowed_signup_emails": ["@corp.example", "guest@partner.example"]}
    assert allowed(listed, "Dev@CORP.example") and allowed(listed, "Guest@Partner.Example")
    for refused in ("dev@sub.corp.example", "dev@corp.example.evil.example", "other@partner.example", "", None):
        assert allowed(listed, refused) is False


async def test_allow_list_is_revisioned_and_kept_by_older_clients(signup):
    first = await set_allowed(["@Corp.Example", "guest@partner.example"])
    assert (first["revision"], first["allowed_signup_emails"]) == (1, ["@corp.example", "guest@partner.example"])
    with pytest.raises(HTTPException) as stale:
        await set_allowed([], revision=0)
    assert stale.value.status_code == 409
    # A client that does not know the field leaves the list alone.
    older = await enrollment_policy.update_policy(
        None,
        {
            "revision": 1,
            "public_signup_enabled": True,
            "public_signup_button_visible": True,
            "approval_mode": "admin",
            "personal_quotas": {"instances": 1},
        },
        token_info=ACTOR,
    )
    assert (older["revision"], older["allowed_signup_emails"]) == (2, first["allowed_signup_emails"])
    cleared = await set_allowed([], revision=2)
    assert (cleared["revision"], cleared["allowed_signup_emails"]) == (3, [])
    with pytest.raises(HTTPException) as invalid:
        await set_allowed(["not an address"], revision=3)
    assert invalid.value.status_code == 422


async def test_malformed_stored_allow_list_fails_closed(signup):
    fixture = signup
    await set_allowed(["@corp.example"])
    async with fixture.env.db() as session:
        (await session.get(EnrollmentPolicy, 1)).allowed_signup_emails = {"anyone": True}
        await session.commit()
    with pytest.raises(HTTPException) as broken:
        await enrollment_policy.read_policy()
    assert broken.value.status_code == 503
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthUnavailable) and fixture.env.keystone.user_writes == []


@pytest.mark.parametrize("entries", [["@corp.example"], ["dev@corp.example"], []])
async def test_listed_addresses_may_sign_up(signup, entries):
    await set_allowed(entries)
    request = await submitted(signup)
    assert (await review(request.id, "approved"))["status"] == "approved"


async def test_unlisted_address_is_refused_before_a_ticket_or_a_code(signup):
    fixture = signup
    await set_allowed(["@partner.example", "someone@corp.example"])
    result, _ = await callback(fixture)
    assert isinstance(result, svc.DomainAuthDenied) and result.code == "signup_email_not_allowed"
    assert fixture.sent == [] and fixture.env.keystone.user_writes == [] and fixture.env.wire.federation.calls == []


async def test_allow_list_is_enforced_again_at_code_sending_submit_and_approval(signup):
    fixture = signup
    ks = fixture.env.keystone
    ticket, binding = await offered(fixture)
    await set_allowed(["@partner.example"])
    with pytest.raises(svc.DomainAuthDenied) as refused:
        await native_signup.send_code(ticket, binding)
    assert refused.value.code == "signup_email_not_allowed" and fixture.sent == []
    await set_allowed([], revision=1)
    await native_signup.send_code(ticket, binding)
    await native_signup.verify_code(ticket, binding, mailed_code(fixture))
    await set_allowed(["@partner.example"], revision=2)
    with pytest.raises(svc.DomainAuthDenied) as refused:
        await native_signup.submit(ticket, binding, CHOSEN, CHOSEN)
    assert refused.value.code == "signup_email_not_allowed" and ks.user_writes == []
    await set_allowed([], revision=3)
    assert (await native_signup.submit(ticket, binding, CHOSEN, CHOSEN))["status"] == "pending"
    request = await the_request(fixture)
    await set_allowed(["@partner.example"], revision=4)
    with pytest.raises(HTTPException) as refused:
        await review(request.id, "approved")
    assert (refused.value.status_code, refused.value.detail) == (409, "signup_email_not_allowed")
    assert ks.user_writes == [] and fixture.mapping_writes == []
    # The administrator may still reject, or widen the list and approve.
    await set_allowed(["dev@corp.example"], revision=5)
    assert (await review(request.id, "approved"))["status"] == "approved"


async def test_existing_accounts_log_in_whatever_the_signup_allow_list_says(signup):
    fixture = signup
    restore_account(fixture)
    await set_allowed(["@partner.example"])
    login, _ = await callback(fixture)
    assert login.user_id == fixture.user.id


async def test_public_email_signup_honours_the_allow_list_at_every_stage(signup, monkeypatch):
    fixture = signup
    from app.services import account_recovery

    monkeypatch.setattr(account_recovery, "recovery_enabled", AsyncMock(return_value=True))
    monkeypatch.setattr(domain_iam, "get_settings", lambda: fixture.env.settings)
    fixture.env.settings.auth.signup_email_domains = []
    await set_allowed(["@corp.example"])
    async with fixture.env.db() as session:
        assert await domain_iam._public_signup_email("new@corp.example", session=session) == "new@corp.example"
        for refused in ("new@other.example", "new@sub.corp.example"):
            with pytest.raises(HTTPException) as denied:
                await domain_iam._public_signup_email(refused, session=session)
            assert (denied.value.status_code, denied.value.detail) == (403, "signup_email_not_allowed")
        issue = AsyncMock()
        monkeypatch.setattr(domain_iam, "issue_enrollment", issue)
        with pytest.raises(HTTPException):
            await domain_iam.register("new@other.example", session)
        issue.assert_not_awaited()
        assert await domain_iam.register("new@corp.example", session) == {"accepted": True}
    # Approval of a queued e-mail request re-checks the list.
    await set_allowed(["@corp.example"], revision=1, mode="admin")
    async with fixture.env.db() as session:
        with pytest.raises(HTTPException):
            await enrollment_policy.require_signup_approval(session, source="email", email="late@corp.example")
    async with fixture.env.db() as session:
        queued = (await session.execute(select(SignupRequest))).scalar_one()
    await set_allowed(["@partner.example"], revision=2, mode="admin")
    with pytest.raises(HTTPException) as refused:
        await review(queued.id, "approved")
    assert (refused.value.status_code, refused.value.detail) == (409, "signup_email_not_allowed")
    assert (await review(queued.id, "rejected"))["status"] == "rejected"
