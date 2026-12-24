"""Admission of a user from another domain, against the fake native directory."""

from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.services import domain_iam, domain_invites, domain_membership, domain_projects, identity_roles
from tests.ownership_journal import ownership_journal as ownership_journal
from tests.test_domain_projects import domain_native as domain_native
from tests.test_domain_projects import row

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("ownership_journal")]
READER, ACCESS = "default_reader", "domain_only"


@pytest.fixture
def native(domain_native, monkeypatch):
    n = domain_native

    def create(name):
        n.calls.append(("role.create", name))
        n.role_rows.append(row(id=name, name=name, domain_id=None))
        return n.role_rows[-1]

    n.roles.create = create
    monkeypatch.setattr(identity_roles, "_session_ready", AsyncMock())
    monkeypatch.setattr(domain_projects, "_invalidate", AsyncMock())
    return n


def grants(n, uid):
    return {
        (r.role["id"], next(iter(r.scope.values()))["id"]) for r in n.raw if getattr(r, "user", {}).get("id") == uid
    }


def domains(uid):
    return {d["id"] for d in domain_projects.accessible_domains(uid)}


async def refused(status, detail, *args, **kwargs):
    with pytest.raises(HTTPException) as error:
        await domain_invites.invite(*args, **kwargs)
    assert (error.value.status_code, error.value.detail) == (status, detail)


async def test_default_reader_invite(native):
    assert "tenant-a" not in domains("other")
    await domain_invites.invite("tenant-a", "other", access=READER, projects={})
    assert grants(native, "other") == {("project_reader", "default-a")}
    assert domains("other") == {"tenant-a", "tenant-b"}


async def test_domain_only_invite_opens_no_project_even_after_login(native):
    await domain_invites.invite("tenant-a", "other", access=ACCESS, projects={})
    await domain_projects.ensure_login_access("other", "tenant-a")
    assert grants(native, "other") == {("domain_access", "tenant-a")}
    assert domains("other") == {"tenant-a", "tenant-b"}
    assert not domain_projects.has_manager("other", "tenant-a")
    for project in ("default-a", "work-a"):
        with pytest.raises(HTTPException) as error:
            domain_projects.assert_project_membership("other", project)
        assert error.value.status_code == 403


async def test_domain_only_with_a_project_opens_only_that_project(native):
    await domain_invites.invite("tenant-a", "other", access=ACCESS, projects={"work-a": "project_member"})
    await domain_projects.ensure_login_access("other", "tenant-a")
    assert grants(native, "other") == {("domain_access", "tenant-a"), ("project_member", "work-a")}
    domain_projects.assert_project_membership("other", "work-a")


async def test_repeat_completes_without_duplicate_writes(native):
    for _ in range(2):
        await domain_invites.invite("tenant-a", "other", access=ACCESS, projects={"work-a": "project_reader"})
    assert [c for c in native.calls if c[0] == "role.create"] == [("role.create", "domain_access")]
    assert len([r for r in native.raw if getattr(r, "user", {}).get("id") == "other"]) == 2


@pytest.mark.parametrize(
    ("domain", "user", "projects", "status", "detail"),
    [
        ("tenant-a", "ordinary", {}, 409, "domain_user_is_home"),
        ("tenant-a", "other", {"work-b": "project_reader"}, 422, "domain_invite_project_invalid"),
        ("tenant-a", "other", {"default-a": "project_member"}, 422, "domain_invite_project_invalid"),
        ("tenant-a", "other", {"work-a": "project_owner"}, 422, "domain_invite_role_invalid"),
        ("tenant-a", "other", {"work-a": "manager"}, 422, "domain_invite_role_invalid"),
    ],
)
async def test_invalid_plan_writes_nothing(native, domain, user, projects, status, detail):
    before = list(native.raw)
    await refused(status, detail, domain, user, access=ACCESS, projects=projects)
    assert native.raw == before
    assert native.calls == []


async def test_disabled_domain_and_user_are_refused(native):
    native.domain_rows["tenant-a"].enabled = False
    await refused(403, "domain_disabled", "tenant-a", "other", access=ACCESS, projects={})
    native.domain_rows["tenant-a"].enabled = True
    native.user_rows["other"].enabled = False
    await refused(403, "domain_user_disabled", "tenant-a", "other", access=ACCESS, projects={})
    assert native.calls == []


async def test_access_role_with_an_implication_is_refused(native):
    native.roles.create("domain_access")
    native.edges.append({"prior_role": {"id": "domain_access"}, "implies": [{"id": "manager"}]})
    await refused(409, "domain_access_role_not_empty", "tenant-a", "other", access=ACCESS, projects={})
    assert grants(native, "other") == set()


async def test_invited_user_is_listed_and_can_be_removed(native):
    await domain_invites.invite("tenant-a", "other", access=ACCESS, projects={"work-a": "project_reader"})
    assert "other" in {user.id for user in await domain_iam.directory_users("tenant-a")}
    catalog = identity_roles._catalog(native.role_rows, native.edges)
    direct, groups = domain_membership._plan(native, catalog, "tenant-a", "other")
    assert {(r["kind"], r["scope_id"]) for r in direct} == {("domain", "tenant-a"), ("project", "work-a")}
    assert groups == []


async def test_options_offer_only_other_domains_and_non_default_projects(native):
    result = await domain_invites.options("tenant-a")
    assert {u["id"]: u["joined"] for u in result["users"]} == {
        "creator": True,
        "operator": False,
        "other": False,
        "second": False,
    }
    assert [p["id"] for p in result["projects"]] == ["work-a"]
    assert result["default_available"] is True


async def test_routes_require_a_system_administrator(non_admin_client):
    body = {"user_id": "other", "access": ACCESS}
    assert (await non_admin_client.post("/api/v1/admin/domains/tenant-a/members", json=body)).status_code == 403
    assert (await non_admin_client.get("/api/v1/admin/domains/tenant-a/invite-options")).status_code == 403


async def test_route_records_the_invitation(admin_client, monkeypatch):
    from app.api.identity import domains as api

    invite, audit = AsyncMock(return_value={"user_id": "other"}), AsyncMock()
    monkeypatch.setattr(api.domain_invites, "invite", invite)
    monkeypatch.setattr(api, "_audit", audit)
    project = {"project_id": "work-a", "role": "project_member"}
    url = "/api/v1/admin/domains/tenant-a/members"
    resp = await admin_client.post(url, json={"user_id": "other", "access": ACCESS, "projects": [project]})
    assert resp.status_code == 201
    invite.assert_awaited_once_with("tenant-a", "other", access=ACCESS, projects={"work-a": "project_member"})
    audit.assert_awaited_once()
    twice = await admin_client.post(url, json={"user_id": "other", "access": ACCESS, "projects": [project, project]})
    assert twice.status_code == 422
