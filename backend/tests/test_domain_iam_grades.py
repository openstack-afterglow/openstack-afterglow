"""Default-project grades and single-owner succession for domain managers."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from app.api.deps import get_token_info
from app.api.identity import iam
from app.services import (
    domain_iam,
    domain_iam_grades,
    domain_membership,
    domain_owner,
    domain_projects,
    project_service,
)
from tests.ownership_journal import ownership_journal as ownership_journal
from tests.test_domain_iam import directory as directory
from tests.test_domain_iam import manager
from tests.test_domain_projects import domain_native as domain_native
from tests.test_domain_projects import grant
from tests.test_project_membership_roles import assignment, rid

pytestmark = pytest.mark.usefixtures("ownership_journal")

DEFAULT = "default-project"
OWNER = "domain-manager"


def row(uid, role):
    return assignment(uid, role, project_id=DEFAULT)


@pytest.fixture
async def grades(directory, monkeypatch):
    for uid in ("reader1", "member1", "mgr2"):
        directory.users[uid] = SimpleNamespace(
            id=uid, name=uid, email=f"{uid}@test.invalid", enabled=True, domain_id="domain", password="x"
        )
    directory.managers = {OWNER, "mgr2"}
    directory.default_direct.extend(
        [
            row("reader1", "reader"),
            row("member1", "member"),
            row("member1", "reader"),
        ]
    )
    change = AsyncMock()
    replace = AsyncMock()
    monkeypatch.setattr(domain_projects, "change_manager", change)
    monkeypatch.setattr(project_service, "replace_member_roles", replace)
    monkeypatch.setattr(domain_iam_grades.activity, "record", AsyncMock())
    async with domain_owner.session() as db:
        await domain_owner.assign(db, "domain", OWNER, OWNER)
    return SimpleNamespace(change=change, replace=replace, directory=directory)


async def clear_owner():
    async with domain_owner.session() as db:
        await db.delete(await domain_owner._row(db, "domain"))
        await db.commit()


@pytest.mark.asyncio
async def test_list_reports_grades_owner_and_editability(grades):
    result = await domain_iam_grades.list_users(manager(OWNER))
    by_id = {item["id"]: item for item in result["items"]}
    assert result["owner_user_id"] == OWNER and result["caller_is_owner"] and not result["owner_required"]
    assert [by_id[uid]["grade"] for uid in (OWNER, "mgr2", "member1", "reader1")] == [
        "manager",
        "manager",
        "member",
        "reader",
    ]
    assert by_id[OWNER]["is_owner"] and not by_id["mgr2"]["is_owner"]
    assert all(by_id[uid]["grade_editable"] for uid in ("mgr2", "member1", "reader1"))
    assert (await domain_iam_grades.list_users(manager("mgr2")))["caller_is_owner"] is False


@pytest.mark.asyncio
async def test_non_owner_manager_moves_reader_member_but_not_manager_grades(grades):
    await domain_iam_grades.set_grade("reader1", "member", manager("mgr2"))
    args = grades.replace.await_args
    assert args.args[:2] == (DEFAULT, "reader1")
    assert set(args.args[2]) == {rid("member"), rid("reader")}
    assert args.kwargs["domain_management"] is True
    grades.change.assert_not_awaited()
    await domain_iam_grades.set_grade("member1", "reader", manager("mgr2"))
    assert grades.replace.await_args.args[2] == [rid("reader")]
    for target, wanted in (("reader1", "manager"), ("mgr2", "member")):
        with pytest.raises(HTTPException) as denied:
            await domain_iam_grades.set_grade(target, wanted, manager("mgr2"))
        assert denied.value.status_code == 403 and denied.value.detail == "domain_owner_required"
    grades.change.assert_not_awaited()


@pytest.mark.asyncio
async def test_promoting_manager_writes_domain_grant_and_keeps_default_reader(domain_native):
    native = domain_native
    native.raw = [
        grant("manager", user="creator", domain="tenant-a"),
        grant("project_reader", user="ordinary", project="default-a"),
    ]
    async with domain_owner.session() as db:
        await domain_owner.assign(db, "tenant-a", "creator", "creator")

    result = await domain_iam_grades.set_grade("ordinary", "manager", manager("creator", "tenant-a"))

    assert result == {"user_id": "ordinary", "grade": "manager"}
    assert [(row.role["id"], row.scope) for row in native.assignments(user="ordinary")] == [
        ("project_reader", {"project": {"id": "default-a"}}),
        ("manager", {"domain": {"id": "tenant-a"}}),
    ]
    assert domain_projects.has_manager("ordinary", "tenant-a")
    listing = await domain_iam_grades.list_users(manager("creator", "tenant-a"))
    assert next(item for item in listing["items"] if item["id"] == "ordinary")["grade"] == "manager"


@pytest.mark.asyncio
async def test_owner_promotes_and_demotes_managers(grades):
    await domain_iam_grades.set_grade("reader1", "manager", manager(OWNER))
    promote = grades.change.await_args
    assert promote.args == ("domain", "reader1", rid("manager")) and promote.kwargs["remove"] is False
    grades.replace.assert_not_awaited()
    grades.change.reset_mock()
    await domain_iam_grades.set_grade("mgr2", "member", manager(OWNER))
    assert grades.change.await_args.kwargs["remove"] is True
    assert set(grades.replace.await_args.args[2]) == {rid("member"), rid("reader")}


@pytest.mark.asyncio
async def test_owner_grade_is_fixed_until_ownership_moves(grades):
    for caller in (OWNER, "mgr2"):
        with pytest.raises(HTTPException) as denied:
            await domain_iam_grades.set_grade(OWNER, "member", manager(caller))
        assert denied.value.status_code == 409 and denied.value.detail == "domain_owner_transfer_required"
    grades.change.assert_not_awaited()
    grades.replace.assert_not_awaited()


@pytest.mark.asyncio
async def test_manager_grades_are_blocked_while_no_owner_exists(grades):
    await clear_owner()
    listing = await domain_iam_grades.list_users(manager(OWNER))
    assert listing["owner_required"] and listing["owner_user_id"] is None
    with pytest.raises(HTTPException) as blocked:
        await domain_iam_grades.set_grade("reader1", "manager", manager(OWNER))
    assert blocked.value.status_code == 409 and blocked.value.detail == "domain_owner_required"
    await domain_iam_grades.set_grade("reader1", "member", manager(OWNER))
    assert grades.replace.await_count == 1


@pytest.mark.asyncio
async def test_invalid_and_noop_grades_change_nothing(grades):
    with pytest.raises(HTTPException) as invalid:
        await domain_iam_grades.set_grade("reader1", "admin", manager(OWNER))
    assert invalid.value.status_code == 422
    assert await domain_iam_grades.set_grade("reader1", "reader", manager(OWNER)) == {
        "user_id": "reader1",
        "grade": "reader",
    }
    grades.change.assert_not_awaited()
    grades.replace.assert_not_awaited()


@pytest.mark.asyncio
async def test_ownership_succession_moves_the_single_owner_atomically(grades):
    assert await domain_iam_grades.transfer_ownership("mgr2", manager(OWNER)) == {"owner_user_id": "mgr2"}
    assert await domain_owner.get("domain") == "mgr2"
    listing = await domain_iam_grades.list_users(manager("mgr2"))
    assert listing["caller_is_owner"] and {i["id"] for i in listing["items"] if i["is_owner"]} == {"mgr2"}
    # The previous owner keeps manager access but loses owner authority.
    assert next(i for i in listing["items"] if i["id"] == OWNER)["grade"] == "manager"
    with pytest.raises(HTTPException) as lost:
        await domain_iam_grades.transfer_ownership(OWNER, manager(OWNER))
    assert lost.value.status_code == 403
    with pytest.raises(HTTPException) as lost_grade:
        await domain_iam_grades.set_grade("reader1", "manager", manager(OWNER))
    assert lost_grade.value.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("caller,target,status", [(OWNER, OWNER, 409), (OWNER, "member1", 409), ("mgr2", "mgr2", 403)])
async def test_succession_requires_current_owner_and_current_manager_target(grades, caller, target, status):
    with pytest.raises(HTTPException) as denied:
        await domain_iam_grades.transfer_ownership(target, manager(caller))
    assert denied.value.status_code == status
    assert await domain_owner.get("domain") == OWNER


@pytest.mark.asyncio
async def test_owner_cannot_be_evicted_disabled_or_demoted_through_other_paths(grades):
    with pytest.raises(HTTPException) as evict:
        await domain_membership.remove_user(OWNER, manager("mgr2"))
    assert evict.value.status_code == 409 and evict.value.detail == "domain_owner_transfer_required"
    with pytest.raises(HTTPException) as disable:
        await domain_iam.update_user(OWNER, {"enabled": False}, manager("mgr2"))
    assert disable.value.status_code == 409 and disable.value.detail == "domain_owner_transfer_required"
    with pytest.raises(HTTPException) as unmanage:
        await domain_owner.assert_not_owner("domain", OWNER)
    assert unmanage.value.status_code == 409
    await domain_owner.assert_not_owner("domain", "mgr2")
    await domain_owner.assert_user_not_owner("mgr2")


@pytest.mark.asyncio
async def test_system_administrator_designates_owner_only_from_current_managers(grades):
    admin = {"user_id": "system-admin", "username": "system-admin", "domain_id": "domain", "is_system_admin": True}
    await clear_owner()
    assert await domain_iam_grades.designate_owner("domain", "mgr2", admin) == {
        "domain_id": "domain",
        "owner_user_id": "mgr2",
    }
    assert await domain_owner.get("domain") == "mgr2"
    with pytest.raises(HTTPException) as plain:
        await domain_iam_grades.designate_owner("domain", "member1", admin)
    assert plain.value.status_code == 409 and await domain_owner.get("domain") == "mgr2"


@pytest.mark.asyncio
async def test_initial_owner_is_the_creator_and_never_replaces_an_existing_owner(grades):
    await domain_owner.set_initial("domain", "mgr2")
    assert await domain_owner.get("domain") == OWNER
    await clear_owner()
    await domain_owner.set_initial("domain", "mgr2")
    assert await domain_owner.get("domain") == "mgr2"


@pytest.mark.asyncio
async def test_routes_expose_grade_and_succession_to_managers_only(grades):
    app = FastAPI()
    app.include_router(iam.router, prefix="/api/v1/iam")
    caller = {"uid": OWNER}
    app.dependency_overrides[get_token_info] = lambda: manager(caller["uid"])
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        listing = await client.get("/api/v1/iam/users")
        assert listing.status_code == 200 and listing.json()["owner_user_id"] == OWNER
        assert (await client.put("/api/v1/iam/users/reader1/grade", json={"grade": "member"})).status_code == 200
        assert (await client.put("/api/v1/iam/users/reader1/grade", json={"grade": "bogus"})).status_code == 422
        assert (
            await client.put("/api/v1/iam/users/reader1/grade", json={"grade": "member", "x": 1})
        ).status_code == 422
        moved = await client.post("/api/v1/iam/ownership/transfer", json={"user_id": "mgr2"})
        assert moved.status_code == 200 and moved.json() == {"owner_user_id": "mgr2"}
        again = await client.post("/api/v1/iam/ownership/transfer", json={"user_id": OWNER})
        assert again.status_code == 403
        caller["uid"] = "member1"
        assert (await client.put("/api/v1/iam/users/reader1/grade", json={"grade": "member"})).status_code == 403
