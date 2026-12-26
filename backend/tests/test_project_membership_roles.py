"""Keystone-only membership authority and safe direct-assignment mutation."""

import asyncio
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from app.api.deps import get_token_info, require_admin
from app.api.identity.projects import router
from app.database import get_session
from app.services import cache, domain_projects, identity_roles, session_store
from app.services import project_service as service
from app.services.service_permissions import ROLE_IMPLICATIONS, ROLE_PRESETS
from tests.admin_gate import synthetic_verified_admin
from tests.ownership_journal import ownership_journal as ownership_journal

PROJECT = "screenshot-project"


def rid(name):
    return f"existing-{name}-id"


def assignment(user_id, role, *, group=None, inherited=False, project_id=PROJECT, domain_id=None):
    scope = {"domain": {"id": domain_id}} if domain_id is not None else {"project": {"id": project_id}}
    row = {"role": {"id": rid(role)}, "scope": scope}
    if user_id:
        row["user"] = {"id": user_id}
    if group:
        if user_id:
            row["links"] = {"membership": f"https://identity/v3/groups/{group}/users/{user_id}"}
        else:
            row["group"] = {"id": group}
    if inherited:
        row["scope"]["OS-INHERIT:inherited_to"] = "projects"
        row["links"] = {
            "assignment": "https://identity/v3/OS-INHERIT/domains/domain/users/owner/roles/role/inherited_to_projects"
        }
    return row


def token(user_id="owner", *, system_admin=False, project_id=PROJECT):
    return {
        "user_id": user_id,
        "username": user_id,
        "project_id": project_id,
        "is_system_admin": system_admin,
        "domain_id": "domain",
        "roles": ["member"],
    }


class Membership:
    def __init__(self):
        rows = [{"id": rid(name), "name": name} for name in ["admin", "manager", "member", "reader", "unrelated"]]
        rows.extend({"id": rid(row["name"]), "name": row["name"]} for row in ROLE_PRESETS)
        edges = [
            {"prior_role": {"id": rid(prior)}, "implies": [{"id": rid(implied)}]}
            for prior, implied in ROLE_IMPLICATIONS
        ]
        self.catalog = identity_roles._catalog(rows, edges)
        self.direct = [
            assignment("owner", "project_owner"),
            assignment("admin", "project_admin"),
            assignment("member", "project_member"),
        ]
        self.domain_direct = []
        self.inherited = []
        self.groups = {}
        self.calls = []
        self.lock = asyncio.Lock()
        self.active = 0
        self.max_active = 0
        self.fail = False
        self.ks = SimpleNamespace(
            role_assignments=SimpleNamespace(list=self.assignments),
            users=SimpleNamespace(
                get=lambda uid: SimpleNamespace(
                    id=uid, name=uid, email=f"{uid}@test.invalid", domain_id="domain", enabled=True
                ),
                list=self.user_inventory,
            ),
            groups=SimpleNamespace(
                get=lambda gid: SimpleNamespace(id=gid, name=f"group-{gid}", description="", domain_id="domain"),
                list=lambda user=None, **kwargs: [
                    SimpleNamespace(id=gid, name=f"group-{gid}", description="", domain_id="domain")
                    for gid, members in self.groups.items()
                    if user is None or user in members
                ],
            ),
            roles=SimpleNamespace(grant=self.grant, revoke=self.revoke, list=self.roles),
            inference_rules=SimpleNamespace(
                list_inference_roles=lambda: [
                    {"prior_role": {"id": row["id"]}, "implies": [{"id": child} for child in row["implied_role_ids"]]}
                    for row in self.catalog
                ]
            ),
            projects=SimpleNamespace(
                get=lambda pid: SimpleNamespace(id=pid, name="Tenant", domain_id="domain", enabled=True),
                list=lambda domain=None: [self.ks.projects.get(PROJECT)] if domain in {None, "domain"} else [],
            ),
            domains=SimpleNamespace(
                get=lambda did: SimpleNamespace(id=did, name=did, enabled=True),
                list=lambda name=None: [
                    SimpleNamespace(id=did, name=did, enabled=True)
                    for did in ("domain", "other")
                    if name is None or did == name
                ],
            ),
        )

    def roles(self, *, user=None, group=None, system=None, name=None):
        rows = self.catalog
        if system is not None:
            ids = {
                identity_roles._field(row, "role")["id"]
                for row in self.ks.role_assignments.list(system=system, user=user, group=group)
                if identity_roles._field(row, "scope") == {"system": {"all": True}}
            }
            rows = [role for role in rows if role["id"] in ids]
        return [role for role in rows if name is None or role["name"] == name]

    def user_inventory(self, *, group=None, domain=None, name=None):
        ids = (
            set(self.groups.get(group, []))
            if group is not None
            else {row["user"]["id"] for row in self.direct + self.inherited if "user" in row}
            | {uid for members in self.groups.values() for uid in members}
        )
        return [
            user
            for user in (self.ks.users.get(uid) for uid in sorted(ids))
            if (domain is None or user.domain_id == domain) and (name is None or user.name == name)
        ]

    def sdk_identity(self, **overrides):
        """Expose the same fresh native directory through SDK-shaped reads."""

        def role_assignments(role_id=None, effective=False, include_names=False, **query):
            translated = {
                {"scope_project_id": "project", "user_id": "user", "group_id": "group"}.get(key, key): value
                for key, value in query.items()
            }
            rows = self.ks.role_assignments.list(effective=effective, **translated)
            group_id = translated.get("group")
            return [
                row
                for row in rows
                if (role_id is None or row["role"]["id"] == role_id)
                and (group_id is None or row.get("group", {}).get("id") == group_id)
            ]

        fields = {
            "domains": lambda name=None: self.ks.domains.list(name=name),
            "users": lambda domain_id=None, name=None: self.ks.users.list(domain=domain_id, name=name),
            "get_domain": self.ks.domains.get,
            "get_user": self.ks.users.get,
            "group_users": lambda gid: self.ks.users.list(group=gid),
            "role_assignments": role_assignments,
        }
        fields.update(overrides)
        return SimpleNamespace(**fields)

    def add_roles(self, *names, implications=()):
        edges = [
            {"prior_role": {"id": row["id"]}, "implies": [{"id": child} for child in row["implied_role_ids"]]}
            for row in self.catalog
        ]
        edges.extend(
            {"prior_role": {"id": rid(prior)}, "implies": [{"id": rid(child)}]} for prior, child in implications
        )
        self.catalog = identity_roles._catalog(
            [*self.catalog, *({"id": rid(name), "name": name} for name in names)], edges
        )

    def assignments(self, project=None, effective=False, user=None, **kwargs):
        if self.fail:
            raise RuntimeError("Keystone unavailable")
        if kwargs.get("domain"):
            return [
                row
                for row in self.domain_direct
                if row["scope"]["domain"]["id"] == kwargs["domain"]
                and (user is None or row.get("user") == {"id": user})
            ]
        if project not in {None, PROJECT} or kwargs.get("system"):
            return []
        if not effective:
            rows = list(self.direct)
        else:
            rows = list(self.inherited)
            for row in self.direct:
                if "user" in row:
                    rows.append(row)
                else:
                    gid = row["group"]["id"]
                    name = next(role["name"] for role in self.catalog if role["id"] == row["role"]["id"])
                    rows.extend(assignment(uid, name, group=gid) for uid in self.groups[gid])
        if project is None and not effective:
            rows.extend(self.domain_direct)
        return [row for row in rows if user is None or row.get("user", {}).get("id") == user]

    def grant(self, role_id, *, user, project):
        assert project == PROJECT
        self.calls.append(("grant", user, role_id))
        if not any(row.get("user", {}).get("id") == user and row["role"]["id"] == role_id for row in self.direct):
            name = next(row["name"] for row in self.catalog if row["id"] == role_id)
            self.direct.append(assignment(user, name))

    def revoke(self, role_id, *, user, project):
        assert project == PROJECT
        self.calls.append(("revoke", user, role_id))
        self.direct = [
            row for row in self.direct if not (row.get("user", {}).get("id") == user and row["role"]["id"] == role_id)
        ]

    @asynccontextmanager
    async def write(self, project_id):
        assert project_id == PROJECT
        async with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            lease = SimpleNamespace(assert_owned=AsyncMock())
            try:
                yield (
                    lease,
                    self.ks,
                    self.catalog,
                    service._assignment_rows(self.ks, PROJECT, effective=True),
                    service._assignment_rows(self.ks, PROJECT),
                )
            finally:
                self.active -= 1


@pytest.fixture
def membership(monkeypatch, ownership_journal):
    state = Membership()
    monkeypatch.setattr(
        "app.services.backup_system_account.get_settings", lambda: SimpleNamespace(os_user_domain_name="domain")
    )
    monkeypatch.setattr(service.keystone, "_get_admin_ks_client", lambda: state.ks)
    monkeypatch.setattr(identity_roles, "_trusted_catalog", lambda: state.catalog)
    monkeypatch.setattr(service, "_membership_write", state.write)
    monkeypatch.setattr(identity_roles.activity, "record", AsyncMock())
    # This suite models a legacy domain without a Default project. Projection
    # mutation behavior is covered by the Default-domain service suite.
    monkeypatch.setattr(domain_projects, "sync_manager_access", AsyncMock())
    return state


@pytest.fixture
async def membership_login(membership, _fake_redis_global):
    """Real family/native proof storage alongside the stateful directory boundary."""
    snapshots = {}
    for uid in ("owner", "admin", "member", "unaffected"):
        jti = "membership-" + uid
        await session_store.store_session(jti, "unscoped-" + uid, PROJECT, uid, int(time.time()) + 3600)
        snapshots[uid] = await session_store.get_session(jti)
    return snapshots


async def assert_login_preserved(snapshots, *users):
    redis = await session_store._get_redis()
    for uid in users:
        before = snapshots[uid]
        assert await session_store.get_session("membership-" + uid) == before
        assert await redis.get("afterglow:session-family:" + before["family_id"]) == "membership-" + uid


@pytest.mark.asyncio
async def test_effective_assignment_revocation_removes_manager_without_db_authority(membership):
    access = await service.get_project_access(PROJECT, "admin")
    assert access["is_manager"] is True
    assert access["is_owner"] is False
    membership.revoke(rid("project_admin"), user="admin", project=PROJECT)
    # No ProjectRole/session argument is consulted even when legacy DB rows remain.
    assert await service.get_project_access(PROJECT, "admin") == {"is_owner": False, "is_manager": False, "roles": []}


@pytest.mark.asyncio
async def test_native_manager_can_manage_standard_project_membership(membership):
    membership.direct.append(assignment("native-manager", "manager"))
    result = await service.replace_member_roles(PROJECT, "member", [rid("project_reader")], token("native-manager"))
    assert result["direct_role_ids"] == [rid("project_reader")]


@pytest.mark.asyncio
async def test_lookup_provider_failure_is_not_stale_or_empty_success(membership):
    membership.fail = True
    with pytest.raises(HTTPException) as unavailable:
        await service.get_project_access(PROJECT, "admin")
    assert unavailable.value.status_code == 503


@pytest.mark.asyncio
async def test_cross_project_mutation_denied_before_provider(membership):
    with pytest.raises(HTTPException) as denied:
        await service.replace_member_roles(PROJECT, "member", [], token(project_id="other-project"))
    assert denied.value.status_code == 403
    assert not membership.calls


@pytest.mark.asyncio
async def test_mixed_group_and_direct_membership_is_accurate(membership):
    membership.groups["team"] = ["member", "group-only"]
    membership.direct.append(assignment(None, "project_reader", group="team"))
    rows = (await service.list_members(PROJECT, token()))["items"]
    mixed = next(row for row in rows if row["user_id"] == "member")
    assert mixed["source"] == "mixed"
    assert mixed["direct_role_ids"] == [rid("project_member")]
    assert rid("project_reader") in mixed["effective_role_ids"]
    assert "project_reader" in mixed["roles"]
    assert mixed["group_name"] == "group-team"
    assert next(row for row in rows if row["user_id"] == "group-only")["source"] == "group"


@pytest.mark.asyncio
@pytest.mark.parametrize("origin", ["group", "inherited"])
async def test_member_http_preserves_external_grants_overlapping_direct_parent(membership, origin):
    membership.direct.append(assignment("member", "member"))
    if origin == "group":
        membership.groups["team"] = ["member"]
        membership.direct.append(assignment(None, "reader", group="team"))
    else:
        membership.inherited.append(assignment("member", "reader", inherited=True))
    app = FastAPI()
    app.include_router(router, prefix="/projects")
    app.dependency_overrides[get_token_info] = lambda: token()
    expected = [rid("reader")]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(f"/projects/{PROJECT}/members")
        assert response.status_code == 200
        mixed = next(row for row in response.json()["items"] if row["user_id"] == "member")
        assert mixed["external_role_ids"] == expected
        assert set(expected) <= set(mixed["effective_role_ids"])
        assert set(mixed["direct_role_ids"]) == {rid("project_member"), rid("member")}
        updated = await client.put(
            f"/projects/{PROJECT}/members/member/roles", json={"role_ids": [rid("project_reader")]}
        )
        assert updated.status_code == 200
        member = updated.json()
        assert member["direct_role_ids"] == [rid("project_reader")]
        assert member["external_role_ids"] == expected
        assert set(expected) <= set(member["effective_role_ids"])
        assert rid("member") not in member["effective_role_ids"]


@pytest.mark.asyncio
async def test_direct_replacement_preserves_group_and_unrelated_native_grants(membership, membership_login):
    membership.groups["team"] = ["member"]
    membership.direct.extend(
        [
            assignment(None, "project_reader", group="team"),
            assignment("member", "unrelated"),
            assignment("member", "reader"),
        ]
    )
    updated = await service.replace_member_roles(
        PROJECT, "member", [rid("project_reader"), rid("reader")], token("admin")
    )
    assert updated["direct_role_ids"] == sorted([rid("project_reader"), rid("reader"), rid("unrelated")])
    assert "project_reader" in updated["roles"]
    assert updated["source"] == "mixed"
    assert membership.calls == [("grant", "member", rid("project_reader")), ("revoke", "member", rid("project_member"))]
    assert "project_member" not in (await service.get_project_access(PROJECT, "member"))["roles"]
    await assert_login_preserved(membership_login, "member", "unaffected")


@pytest.mark.asyncio
@pytest.mark.parametrize("additive", [False, True])
async def test_self_standard_role_grant_and_reduction_preserve_login(membership, membership_login, additive):
    async def current():
        return {
            **await service.get_project_access(PROJECT, "admin"),
            "direct_role_ids": sorted(service._direct_ids(membership.direct, "admin")),
        }

    async def validated():
        return await cache.cached_call("afterglow:session:admin-proof", 300, current)

    before = await validated()
    assert rid("reader") not in before["direct_role_ids"]
    await service.replace_member_roles(
        PROJECT,
        "admin",
        [rid("reader")] if additive else [rid("project_admin"), rid("reader")],
        token("admin"),
        additive=additive,
    )
    assert rid("reader") in (await validated())["direct_role_ids"]
    await assert_login_preserved(membership_login, "admin", "unaffected")
    await service.replace_member_roles(PROJECT, "admin", [rid("project_admin")], token("admin"))
    assert rid("reader") not in (await validated())["direct_role_ids"]
    assert (await service.get_project_access(PROJECT, "admin"))["is_manager"]
    await assert_login_preserved(membership_login, "admin", "unaffected")


@pytest.mark.asyncio
async def test_member_removal_keeps_login_proof_but_denies_role_access(membership, membership_login):
    before = await service.get_project_access(PROJECT, "member")
    assert "project_member" in before["roles"]
    await service.replace_member_roles(PROJECT, "member", [], token("admin"), remove=True)
    assert await service.get_project_access(PROJECT, "member") == {"is_owner": False, "is_manager": False, "roles": []}
    with pytest.raises(HTTPException) as denied:
        await service.assignable_roles(PROJECT, token("member"))
    assert denied.value.status_code == 403
    await assert_login_preserved(membership_login, "member", "unaffected")


@pytest.mark.asyncio
async def test_member_removal_keeps_read_only_group_membership(membership):
    membership.groups["team"] = ["member"]
    membership.direct.append(assignment(None, "project_member", group="team"))
    updated = await service.replace_member_roles(PROJECT, "member", [], token("admin"), remove=True)
    assert updated["source"] == "group"
    assert updated["direct_role_ids"] == []
    assert "project_member" in updated["roles"]
    assert membership.calls == [("revoke", "member", rid("project_member"))]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "target,desired",
    [
        ("owner", ["project_member"]),
        ("admin", ["project_member"]),
        ("member", ["project_admin"]),
        ("member", ["project_owner"]),
    ],
)
async def test_admin_cannot_edit_owner_or_change_protected_grants(membership, target, desired):
    with pytest.raises(HTTPException) as denied:
        await service.replace_member_roles(PROJECT, target, [rid(name) for name in desired], token("admin"))
    assert denied.value.status_code == 403
    assert not membership.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("granted", [False, True], ids=["grant", "revoke"])
async def test_project_admin_cannot_change_project_manager_grant(membership, granted):
    if granted:
        membership.direct.append(assignment("member", "manager"))
    desired = [rid("project_member")] if granted else [rid("project_member"), rid("manager")]
    choices = await service.assignable_roles(PROJECT, token("admin"))
    assert not {rid("manager"), rid("project_admin")} & {role["id"] for role in choices["roles"]}

    with pytest.raises(HTTPException) as denied:
        await service.replace_member_roles(PROJECT, "member", desired, token("admin"))
    assert (denied.value.status_code, denied.value.detail) == (
        403,
        "Only an owner may change project owner/admin/manager grants",
    )
    assert not membership.calls


@pytest.mark.asyncio
async def test_project_owner_can_revoke_project_manager_grant(membership):
    membership.direct.append(assignment("member", "manager"))
    result = await service.replace_member_roles(PROJECT, "member", [rid("project_member")], token())
    assert result["direct_role_ids"] == [rid("project_member")]
    assert not result["is_manager"]
    assert membership.calls == [("revoke", "member", rid("manager"))]


@pytest.mark.asyncio
async def test_system_admin_without_effective_ownership_cannot_change_owner(membership):
    with pytest.raises(HTTPException) as denied:
        await service.replace_member_roles(PROJECT, "owner", [], token("platform", system_admin=True))
    assert denied.value.status_code == 403


@pytest.mark.asyncio
async def test_owner_may_assign_existing_admin_id(membership):
    result = await service.replace_member_roles(PROJECT, "member", [rid("project_admin")], token())
    assert result["is_manager"]
    assert not result["is_owner"]
    assert result["direct_role_ids"] == [rid("project_admin")]


@pytest.mark.asyncio
async def test_last_effective_owner_removal_blocked(membership):
    with pytest.raises(HTTPException) as conflict:
        await service.replace_member_roles(PROJECT, "owner", [], token(), remove=True)
    assert conflict.value.status_code == 409
    assert not membership.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["group", "domain"])
async def test_group_or_domain_owner_conflict_cannot_be_silently_stripped(membership, source):
    if source == "group":
        membership.groups["owners"] = ["group-owner"]
        membership.direct.append(assignment(None, "project_owner", group="owners"))
    else:
        membership.inherited.append(assignment("domain-owner", "project_owner", inherited=True))
    with pytest.raises(HTTPException) as conflict:
        await service.replace_member_roles(PROJECT, "owner", [rid("project_member")], token())
    assert conflict.value.status_code == 409
    assert not membership.calls


@pytest.mark.asyncio
async def test_same_user_group_owner_cannot_hide_generic_owner_removal(membership):
    membership.groups["owners"] = ["owner"]
    membership.direct.append(assignment(None, "project_owner", group="owners"))
    with pytest.raises(HTTPException) as conflict:
        await service.replace_member_roles(PROJECT, "owner", [], token(), remove=True)
    assert conflict.value.status_code == 409
    assert not membership.calls


@pytest.mark.asyncio
async def test_concurrent_owner_revocation_serializes_and_protects_last_owner(membership):
    membership.direct.append(assignment("second-owner", "project_owner"))
    # A legacy conflict is not permission to silently choose/revoke an owner.
    results = await asyncio.gather(
        service.replace_member_roles(PROJECT, "owner", [], token(), remove=True),
        service.replace_member_roles(PROJECT, "second-owner", [], token("second-owner"), remove=True),
        return_exceptions=True,
    )
    assert all(isinstance(result, HTTPException) and result.status_code == 409 for result in results)
    assert not membership.calls
    assert membership.max_active == 1
    owners = [uid for uid in ["owner", "second-owner"] if (await service.get_project_access(PROJECT, uid))["is_owner"]]
    assert len(owners) == 2


@pytest.mark.asyncio
async def test_native_reader_assignment_does_not_mint_member_or_management_authority(membership):
    membership.direct = [row for row in membership.direct if row.get("user", {}).get("id") != "member"]
    membership.groups["readers"] = ["member"]
    membership.direct.append(assignment(None, "project_reader", group="readers"))
    result = await service.replace_member_roles(PROJECT, "member", [rid("reader")], token())
    assert set(result["roles"]) == {"project_reader", "reader"}
    assert not result["is_manager"] and not result["is_owner"]
    assert membership.calls == [("grant", "member", rid("reader"))]


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["admin", "unrelated"])
async def test_native_admin_and_unknown_roles_are_never_delegable(membership, role):
    with pytest.raises(HTTPException) as invalid:
        await service.replace_member_roles(PROJECT, "member", [rid(role)], token())
    assert invalid.value.status_code == 422
    assert not membership.calls


@pytest.mark.asyncio
async def test_standard_reader_transitively_implying_native_admin_is_not_delegable(membership):
    reader = next(row for row in membership.catalog if row["name"] == "reader")
    reader["inherited_role_ids"].append(rid("admin"))
    reader["system_only"] = True
    roles = (await service.assignable_roles(PROJECT, token()))["roles"]
    assert rid("reader") not in {row["id"] for row in roles}
    with pytest.raises(HTTPException) as invalid:
        await service.replace_member_roles(PROJECT, "member", [rid("reader")], token())
    assert invalid.value.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("native_name", ["admin", "AdMiN"])
@pytest.mark.parametrize("domain_management", [False, True])
async def test_assignable_catalog_omits_native_admin(membership, monkeypatch, native_name, domain_management):
    membership.add_roles("lumen_admin", "lumen-chat_user")
    next(row for row in membership.catalog if row["id"] == rid("admin"))["name"] = native_name
    app = FastAPI()
    app.include_router(router, prefix="/api/v1/projects")
    app.dependency_overrides[get_token_info] = lambda: token()
    if domain_management:
        from app.api.deps import require_domain_manager
        from app.api.identity.iam import router as iam_router
        from app.services import domain_scope

        monkeypatch.setattr(
            domain_scope,
            "domain_context",
            lambda *args, **kwargs: {"domain_id": "domain", "is_domain_manager": True},
        )
        app.dependency_overrides[require_domain_manager] = lambda: token()
        app.include_router(iam_router, prefix="/api/v1/iam")
    root = "/api/v1/iam" if domain_management else "/api/v1/projects"
    path = f"{root}/projects/{PROJECT}/assignable-roles" if domain_management else f"{root}/{PROJECT}/assignable-roles"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(path)
    assert response.status_code == 200, response.text
    choices = response.json()["roles"]
    assert not any(row["name"].casefold() == "admin" for row in choices)
    choice_ids = {row["id"] for row in choices}
    assert {
        rid("project_admin"),
        rid("project_member"),
        rid("project_reader"),
        rid("member"),
        rid("reader"),
    } <= choice_ids
    assert not {rid("lumen_admin"), rid("lumen-chat_user")} & choice_ids


@pytest.mark.asyncio
async def test_hidden_direct_admin_metadata_preserves_external_provenance(membership):
    membership.add_roles("audit", implications=(("admin", "unrelated"), ("unrelated", "audit")))
    membership.direct.extend(assignment("member", name) for name in ("admin", "unrelated"))
    app = FastAPI()
    app.include_router(router, prefix="/api/v1/projects")
    app.dependency_overrides[get_token_info] = lambda: token()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(f"/api/v1/projects/{PROJECT}/members")
        assert response.status_code == 200, response.text
        before = next(row for row in response.json()["items"] if row["user_id"] == "member")
        metadata = next(row for row in before["direct_roles"] if row["id"] == rid("admin"))
        assert metadata["name"] == "admin"
        assert {rid("unrelated"), rid("audit")} <= set(metadata["inherited_role_ids"])
        assert before["external_role_ids"] == [] and before["source"] == "direct"
        updated = await client.put(
            f"/api/v1/projects/{PROJECT}/members/member/roles",
            json={"role_ids": [rid("admin"), rid("project_member")]},
        )
    assert updated.status_code == 200, updated.text
    result = updated.json()
    assert rid("unrelated") in result["direct_role_ids"]
    assert metadata in result["direct_roles"]
    assert result["external_role_ids"] == [] and result["source"] == "direct"
    assert {"admin", "unrelated", "audit"} <= set(result["roles"])
    assert membership.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("additive", [False, True])
async def test_mixed_native_admin_request_is_rejected_before_any_membership_write(membership, additive):
    with pytest.raises(HTTPException) as denied:
        await service.replace_member_roles(PROJECT, "member", [rid("member"), rid("admin")], token(), additive=additive)
    assert denied.value.status_code == 422
    assert "removal-only" in denied.value.detail
    assert membership.calls == []
    assert service._direct_ids(membership.direct, "member") == {rid("project_member")}


@pytest.mark.asyncio
async def test_existing_native_admin_can_be_preserved_revoked_but_not_readded(membership):
    membership.direct.extend(assignment("member", name) for name in ("admin", "reader", "unrelated"))
    kept = await service.replace_member_roles(
        PROJECT, "member", [rid("project_member"), rid("admin"), rid("reader"), rid("member")], token()
    )
    assert rid("admin") in kept["direct_role_ids"]
    assert membership.calls == [("grant", "member", rid("member"))]
    membership.calls.clear()
    removed = await service.replace_member_roles(
        PROJECT, "member", [rid("project_member"), rid("reader"), rid("member")], token()
    )
    assert set(removed["direct_role_ids"]) == {
        rid("project_member"),
        rid("member"),
        rid("reader"),
        rid("unrelated"),
    }
    assert membership.calls == [("revoke", "member", rid("admin"))]
    membership.calls.clear()
    with pytest.raises(HTTPException) as denied:
        await service.replace_member_roles(
            PROJECT, "member", [rid("project_member"), rid("admin"), rid("reader"), rid("member")], token()
        )
    assert denied.value.status_code == 422
    assert membership.calls == []


@pytest.mark.asyncio
async def test_additive_membership_keeps_existing_native_admin_until_explicit_removal(membership):
    membership.direct.append(assignment("member", "admin"))
    kept = await service.replace_member_roles(PROJECT, "member", [rid("member")], token(), additive=True)
    assert {rid("admin"), rid("project_member"), rid("member")} == set(kept["direct_role_ids"])
    assert membership.calls == [("grant", "member", rid("member"))]
    membership.calls.clear()
    removed = await service.replace_member_roles(PROJECT, "member", [], token(), remove=True)
    assert removed["direct_role_ids"] == []
    assert {role_id for action, _, role_id in membership.calls if action == "revoke"} == {
        rid("admin"),
        rid("project_member"),
        rid("member"),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("origin", ["group", "inherited"])
async def test_external_admin_is_not_revoked_or_preserved_as_a_direct_user_grant(membership, origin):
    if origin == "group":
        membership.groups["operators"] = ["member"]
        membership.direct.append(assignment(None, "admin", group="operators"))
    else:
        membership.inherited.append(assignment("member", "admin", inherited=True))
    with pytest.raises(HTTPException) as denied:
        await service.replace_member_roles(PROJECT, "member", [rid("admin")], token())
    assert denied.value.status_code == 422
    assert membership.calls == []
    removed = await service.replace_member_roles(PROJECT, "member", [], token(), remove=True)
    assert removed["direct_role_ids"] == []
    assert rid("admin") in removed["external_role_ids"]
    assert "admin" in removed["roles"]
    assert membership.calls == [("revoke", "member", rid("project_member"))]


@pytest.mark.parametrize("origin", ["group", "inherited-marker", "inherited-link"])
def test_direct_role_ids_do_not_treat_external_user_rows_as_direct(origin):
    row = assignment("member", "admin", group="operators" if origin == "group" else None)
    if origin == "inherited-marker":
        row["scope"]["OS-INHERIT:inherited_to"] = "projects"
    elif origin == "inherited-link":
        row["links"] = {"assignment": "https://identity/v3/OS-INHERIT/domains/domain/users/member/roles/admin"}
    assert service._direct_ids([row], "member") == set()


@pytest.mark.asyncio
async def test_membership_http_rejects_new_admin_and_allows_existing_direct_revoke(membership):
    app = FastAPI()
    app.include_router(router, prefix="/projects")
    app.dependency_overrides[get_token_info] = lambda: token()
    path = f"/projects/{PROJECT}/members/member/roles"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        denied = await client.put(path, json={"role_ids": [rid("admin"), rid("member")]})
        assert denied.status_code == 422
        assert membership.calls == []
        membership.direct.append(assignment("member", "admin"))
        kept = await client.put(path, json={"role_ids": [rid("admin"), rid("project_member")]})
        assert kept.status_code == 200
        assert membership.calls == []
        revoked = await client.put(path, json={"role_ids": [rid("project_member")]})
        assert revoked.status_code == 200
        assert membership.calls == [("revoke", "member", rid("admin"))]
        denied_again = await client.put(path, json={"role_ids": [rid("admin"), rid("project_member")]})
        assert denied_again.status_code == 422
        assert membership.calls == [("revoke", "member", rid("admin"))]


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["admin", "lumen_admin"])
async def test_removing_default_project_alias_preserves_domain_manager_grant(membership, role):
    retired = [role] if role != "admin" else []
    membership.add_roles(*retired, implications=[(role, "manager")])
    membership.ks.projects.get = lambda pid: SimpleNamespace(id=pid, name="Default", domain_id="domain", enabled=True)
    membership.ks.projects.list = lambda **kwargs: [membership.ks.projects.get(PROJECT)]
    membership.ks.domains.list = lambda: [membership.ks.domains.get("domain")]
    membership.direct.append(assignment("member", role))
    membership.domain_direct.append(assignment("member", role, domain_id="domain"))
    assert domain_projects.has_manager("member", "domain", ks=membership.ks, catalog=membership.catalog)
    removed = await service.replace_member_roles(PROJECT, "member", [rid("reader")], token())
    assert rid(role) not in removed["direct_role_ids"]
    assert rid("project_reader") in removed["direct_role_ids"]
    assert ("revoke", "member", rid(role)) in membership.calls
    assert domain_projects.has_manager("member", "domain", ks=membership.ks, catalog=membership.catalog)


@pytest.mark.asyncio
@pytest.mark.parametrize("roles", [("lumen_admin", "waygate_admin"), ("admin", "lumen_admin")])
@pytest.mark.parametrize("remove", [False, True])
async def test_combined_removal_of_project_aliases_preserves_default_reader(membership, roles, remove):
    retired = [name for name in roles if name != "admin"]
    membership.add_roles(
        *retired,
        implications=[(name, "manager") for name in roles],
    )
    membership.ks.projects.get = lambda pid: SimpleNamespace(id=pid, name="Default", domain_id="domain", enabled=True)
    membership.ks.projects.list = lambda **kwargs: [membership.ks.projects.get(PROJECT)]
    membership.ks.domains.list = lambda: [membership.ks.domains.get("domain")]
    membership.direct.extend(assignment("member", name) for name in (*roles, "reader", "unrelated"))
    requested = [] if remove else [rid("project_member"), rid("reader")]

    assert not domain_projects.has_manager("member", "domain", ks=membership.ks, catalog=membership.catalog)
    updated = await service.replace_member_roles(PROJECT, "member", requested, token(), remove=remove)
    expected = {rid("unrelated"), rid("project_reader")}
    if not remove:
        expected |= {rid("reader"), rid("project_member")}
    assert set(updated["direct_role_ids"]) == expected
    expected_roles = {"reader", "unrelated", "project_reader"}
    if not remove:
        expected_roles |= {"project_member", "member"}
    assert set(updated["roles"]) == expected_roles
    assert not updated["is_manager"] and not updated["is_owner"]
    assert {role_id for action, user_id, role_id in membership.calls if action == "revoke" and user_id == "member"} == {
        rid(name) for name in roles
    } | ({rid("project_member"), rid("reader")} if remove else set())
    assert all(user_id == "member" for _, user_id, _ in membership.calls)
    assert not domain_projects.has_manager("member", "domain", ks=membership.ks, catalog=membership.catalog)


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["duplicate-global", "assigned-domain"])
async def test_ambiguous_or_nonglobal_owner_authority_fails_closed(membership, problem):
    original = next(row for row in membership.catalog if row["name"] == "project_owner")
    if problem == "duplicate-global":
        membership.catalog.append({**original, "id": "duplicate-owner-id"})
    else:
        original["domain_id"] = "domain"
    with pytest.raises(HTTPException) as unavailable:
        await service.get_project_access(PROJECT, "owner")
    assert unavailable.value.status_code == 503


@pytest.mark.asyncio
async def test_creator_grant_uses_existing_owner_id_and_requires_safe_hierarchy(membership):
    membership.direct = [row for row in membership.direct if row.get("user", {}).get("id") != "owner"]
    await service._grant_project_role(PROJECT, "creator", "project_owner", require_hierarchy=True)
    assert membership.calls == [("grant", "creator", rid("project_owner"))]
    owner = next(row for row in membership.catalog if row["name"] == "project_owner")
    owner["inherited_role_ids"].remove(rid("member"))
    with pytest.raises(HTTPException) as incomplete:
        await service._grant_project_role(PROJECT, "other-creator", "project_owner", require_hierarchy=True)
    assert incomplete.value.status_code == 409


def legacy_session(*users):
    rows = [SimpleNamespace(user_id=uid) for uid in users]
    session = AsyncMock()
    session.execute.return_value = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))
    return session, rows


@pytest.mark.asyncio
async def test_legacy_migration_requires_verified_system_admin_and_explicit_owner(membership):
    session, _ = legacy_session("admin")
    with pytest.raises(HTTPException) as denied:
        await service.migrate_legacy_managers(PROJECT, "owner", token(), session)
    assert denied.value.status_code == 403
    with pytest.raises(HTTPException) as missing:
        await service.migrate_legacy_managers(PROJECT, "", token(system_admin=True), session)
    assert missing.value.status_code == 422
    session.execute.assert_not_awaited()
    assert not membership.calls


@pytest.mark.asyncio
async def test_explicit_migration_verifies_members_and_deletes_only_migrated_rows(membership):
    membership.direct = [row for row in membership.direct if row.get("user", {}).get("id") != "owner"]
    session, rows = legacy_session("admin", "member")
    result = await service.migrate_legacy_managers(PROJECT, "member", token("platform", system_admin=True), session)
    assert result == {
        "project_id": PROJECT,
        "owner_user_id": "member",
        "migrated_user_ids": ["admin", "member"],
        "deleted_legacy_rows": 2,
    }
    assert (await service.get_project_access(PROJECT, "member"))["is_owner"]
    assert membership.calls == [("grant", "member", rid("project_owner"))]
    assert [call.args[0] for call in session.delete.await_args_list] == rows
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_migration_does_not_infer_owner_from_legacy_manager_or_granted_by(membership):
    session, rows = legacy_session("missing-member")
    rows[0].granted_by = "owner"
    with pytest.raises(HTTPException) as unverified:
        await service.migrate_legacy_managers(PROJECT, "member", token(system_admin=True), session)
    assert unverified.value.status_code == 409
    session.delete.assert_not_awaited()
    session.commit.assert_not_awaited()
    assert not membership.calls


@pytest.mark.asyncio
async def test_migration_provider_partial_failure_preserves_rows_for_explicit_retry(membership):
    membership.direct = [row for row in membership.direct if row.get("user", {}).get("id") != "owner"]
    session, _ = legacy_session("admin", "member")
    original_grant = membership.ks.roles.grant

    def broken_grant(role_id, **kwargs):
        original_grant(role_id, **kwargs)
        raise RuntimeError("Provider response lost")

    membership.ks.roles.grant = broken_grant
    with pytest.raises(HTTPException) as unavailable:
        await service.migrate_legacy_managers(PROJECT, "member", token(system_admin=True), session)
    assert unavailable.value.status_code == 503
    session.delete.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_assignment_query_rejects_wrong_project_and_malformed_effective_rows(membership):
    membership.inherited.append(assignment("owner", "project_owner", project_id="other-project"))
    with pytest.raises(HTTPException) as unavailable:
        await service.get_project_access(PROJECT, "owner")
    assert unavailable.value.status_code == 503
    membership.inherited = [assignment(None, "project_owner", group="owners")]
    with pytest.raises(HTTPException) as malformed:
        await service.get_project_access(PROJECT, "owner")
    assert malformed.value.status_code == 503


@pytest.mark.asyncio
async def test_custom_reader_descendant_preserves_project_management_and_membership(membership):
    edges = [
        {"prior_role": {"id": row["id"]}, "implies": [{"id": child} for child in row["implied_role_ids"]]}
        for row in membership.catalog
    ]
    edges.append({"prior_role": {"id": rid("project_reader")}, "implies": [{"id": rid("audit")}]})
    membership.catalog = identity_roles._catalog(
        [*membership.catalog, {"id": rid("audit"), "name": "audit", "domain_id": None}], edges
    )
    app = FastAPI()
    app.include_router(router, prefix="/projects")
    app.dependency_overrides[get_token_info] = lambda: token("admin")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        choices = await client.get(f"/projects/{PROJECT}/assignable-roles")
        assert choices.status_code == 200, choices.text
        assert choices.json()["is_owner"] is False
        assert rid("project_reader") in {row["id"] for row in choices.json()["roles"]}
        assert rid("audit") not in {row["id"] for row in choices.json()["roles"]}
        updated = await client.put(
            f"/projects/{PROJECT}/members/member/roles", json={"role_ids": [rid("project_reader")]}
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["direct_role_ids"] == [rid("project_reader")]
        assert set(updated.json()["roles"]) == {"project_reader", "reader", "audit"}
        assert updated.json()["is_manager"] is False
        denied = await client.put(f"/projects/{PROJECT}/members/member/roles", json={"role_ids": [rid("audit")]})
        assert denied.status_code == 422
    access = await service.get_project_access(PROJECT, "admin")
    assert access["is_manager"] is True and access["is_owner"] is False
    assert "audit" in access["roles"]


@pytest.mark.asyncio
async def test_membership_http_shapes_and_removed_manager_api(membership):
    app = FastAPI()
    app.include_router(router, prefix="/projects")
    app.dependency_overrides[get_token_info] = lambda: token()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        choices = await client.get(f"/projects/{PROJECT}/assignable-roles")
        assert choices.status_code == 200
        assert choices.json()["is_owner"] is True
        assert {"id", "name", "area", "grade"} <= choices.json()["roles"][0].keys()
        updated = await client.put(
            f"/projects/{PROJECT}/members/member/roles", json={"role_ids": [rid("project_reader")]}
        )
        assert updated.status_code == 200
        assert {
            "user_id",
            "username",
            "email",
            "source",
            "is_owner",
            "is_manager",
            "roles",
            "direct_role_ids",
            "effective_role_ids",
        } <= updated.json().keys()
        removed = await client.delete(f"/projects/{PROJECT}/members/member")
        assert removed.status_code == 200
        assert removed.json()["status"] == "removed"
        assert removed.json()["member"]["direct_role_ids"] == []
        old = await client.post(f"/projects/{PROJECT}/managers/member")
        assert old.status_code == 404


@pytest.mark.asyncio
async def test_migration_http_requires_owner_body_and_system_admin(membership):
    membership.direct = [row for row in membership.direct if row.get("user", {}).get("id") != "owner"]
    app = FastAPI()
    app.include_router(router, prefix="/projects")
    session, _ = legacy_session("member")

    async def db():
        yield session

    app.dependency_overrides[get_session] = db
    app.dependency_overrides[get_token_info] = lambda: token(system_admin=True)
    app.dependency_overrides[require_admin] = synthetic_verified_admin
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        missing = await client.post(f"/projects/{PROJECT}/members/migrate-legacy-managers", json={})
        assert missing.status_code == 422
        result = await client.post(
            f"/projects/{PROJECT}/members/migrate-legacy-managers", json={"owner_user_id": "member"}
        )
        assert result.status_code == 200
        assert result.json()["deleted_legacy_rows"] == 1
        app.dependency_overrides[get_token_info] = lambda: token()
        denied = await client.post(
            f"/projects/{PROJECT}/members/migrate-legacy-managers", json={"owner_user_id": "member"}
        )
        assert denied.status_code == 403


@pytest.mark.asyncio
async def test_full_direct_selection_preserves_selected_native_reader(membership):
    membership.direct.append(assignment("member", "reader"))
    result = await service.replace_member_roles(
        PROJECT, "member", [rid("project_reader"), rid("reader")], token("admin")
    )
    assert result["direct_role_ids"] == sorted([rid("project_reader"), rid("reader")])
    assert all(role_id != rid("reader") for _, _, role_id in membership.calls)


@pytest.mark.asyncio
async def test_nonowner_can_preserve_existing_admin_while_editing_standard_roles(membership):
    result = await service.replace_member_roles(PROJECT, "admin", [rid("project_admin"), rid("member")], token("admin"))
    assert result["is_manager"]
    assert rid("member") in result["direct_role_ids"]
    assert membership.calls == [("grant", "admin", rid("member"))]


@pytest.mark.asyncio
async def test_partial_revoke_response_failure_still_invalidates_permissions(membership, membership_login):
    original_revoke = membership.ks.roles.revoke

    def uncertain_revoke(role_id, **kwargs):
        original_revoke(role_id, **kwargs)
        raise RuntimeError("Provider response lost after removal")

    membership.ks.roles.revoke = uncertain_revoke
    with pytest.raises(HTTPException) as unavailable:
        await service.replace_member_roles(PROJECT, "member", [], token("admin"), remove=True)
    assert unavailable.value.status_code == 503
    await assert_login_preserved(membership_login, "member", "unaffected")
    assert (await service.get_project_access(PROJECT, "member"))["roles"] == []


@pytest.mark.asyncio
async def test_real_membership_write_uses_shared_graph_lease_and_admin_identity_scope(monkeypatch):
    state = Membership()
    conn = SimpleNamespace(close=MagicMock())
    events = []
    lease = SimpleNamespace(assert_owned=AsyncMock())

    @asynccontextmanager
    async def graph_lock(connection, *, wait=False):
        assert connection is conn
        assert wait is True
        events.append("locked")
        yield lease
        events.append("unlocked")

    def load_catalog(connection):
        assert connection is conn
        assert events == ["locked"]
        return state.catalog

    def assignments(project, effective=False):
        assert events == ["locked"]
        return state.assignments(project, effective)

    state.ks.role_assignments.list = assignments
    admin_connection = MagicMock(return_value=conn)
    monkeypatch.setattr(service.keystone, "get_admin_project_connection", admin_connection)
    monkeypatch.setattr(service.keystone, "_get_admin_ks_client", lambda: state.ks)
    monkeypatch.setattr(identity_roles, "_graph_lock", graph_lock)
    monkeypatch.setattr(identity_roles, "load_catalog", load_catalog)
    async with service._membership_write(PROJECT) as snapshot:
        assert snapshot[0] is lease
        assert service._access(snapshot[3], snapshot[2], "owner")["is_owner"]
    assert events == ["locked", "unlocked"]
    admin_connection.assert_called_once_with()
    conn.close.assert_called_once_with()


@pytest.mark.asyncio
async def test_incomplete_project_hierarchy_invitation_fails_without_granting(membership, monkeypatch):
    from app.services import domain_iam, domain_scope

    monkeypatch.setattr(domain_scope, "domain_context", lambda uid, did: {"is_domain_manager": True})
    member = next(row for row in membership.catalog if row["name"] == "project_member")
    member["inherited_role_ids"].remove(rid("member"))
    with pytest.raises(HTTPException) as denied:
        await domain_iam.validate_invitation_roles(PROJECT, [rid("project_member")], token())
    assert denied.value.status_code == 409
    assert not membership.calls


@pytest.mark.asyncio
async def test_inherited_and_direct_member_view_preserves_read_only_provenance(membership):
    membership.inherited.append(assignment("member", "project_reader", inherited=True))
    rows = (await service.list_members(PROJECT, token()))["items"]
    member = next(row for row in rows if row["user_id"] == "member")
    assert member["source"] == "mixed"
    assert member["direct_role_ids"] == [rid("project_member")]
    removed = await service.replace_member_roles(PROJECT, "member", [], token("admin"), remove=True)
    assert removed["source"] == "inherited"
    assert removed["direct_role_ids"] == []
    assert "project_reader" in removed["roles"]


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["member", "reader"])
async def test_native_standard_roles_are_selectable_and_assignable(membership, role):
    choices = await service.assignable_roles(PROJECT, token("admin"))
    assert rid(role) in {row["id"] for row in choices["roles"]}
    updated = await service.replace_member_roles(PROJECT, "member", [rid(role)], token("admin"))
    assert updated["direct_role_ids"] == [rid(role)]
    assert role in updated["roles"]
    assert not updated["is_manager"] and not updated["is_owner"]
    assert not any(name.startswith("lumen") for name in updated["roles"])


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["lumen_user", "lumen-chat_user"])
async def test_retired_direct_grants_are_removal_only_and_preserved_when_selected(membership, role):
    membership.add_roles(role)
    membership.direct.append(assignment("member", role))
    retired = next(row for row in membership.catalog if row["name"] == role)
    assert retired["retired"] is True and retired["assignable"] is False
    choices = await service.assignable_roles(PROJECT, token("admin"))
    assert rid(role) not in {row["id"] for row in choices["roles"]}
    updated = await service.replace_member_roles(PROJECT, "member", [rid(role)], token("admin"))
    assert updated["direct_role_ids"] == [rid(role)]
    assert updated["roles"] == [role]
    assert not updated["is_manager"] and not updated["is_owner"]
    assert membership.calls == [("revoke", "member", rid("project_member"))]


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["lumen_user", "lumen-chat_user"])
@pytest.mark.parametrize("method", ["put", "delete"])
async def test_omitted_retired_direct_grants_are_revoked_by_replacement_and_removal(membership, role, method):
    membership.add_roles(role)
    membership.direct.append(assignment("member", role))
    app = FastAPI()
    app.include_router(router, prefix="/projects")
    app.dependency_overrides[get_token_info] = lambda: token("admin")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        path = f"/projects/{PROJECT}/members/member"
        response = (
            await client.put(f"{path}/roles", json={"role_ids": []}) if method == "put" else await client.delete(path)
        )
    assert response.status_code == 200, response.text
    updated = response.json() if method == "put" else response.json()["member"]
    assert updated["direct_role_ids"] == []
    assert updated["roles"] == []
    assert not updated["is_manager"] and not updated["is_owner"]
    assert {role_id for action, _, role_id in membership.calls if action == "revoke"} == {
        rid("project_member"),
        rid(role),
    }
    assert all(action == "revoke" for action, _, _ in membership.calls)


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["lumen_user", "lumen-chat_user"])
@pytest.mark.parametrize("additive", [False, True])
async def test_retired_grade_and_leaf_cannot_be_newly_assigned(membership, role, additive):
    membership.add_roles(role)
    with pytest.raises(HTTPException) as invalid:
        await service.replace_member_roles(
            PROJECT, "member", [rid("project_member"), rid(role)], token(), additive=additive
        )
    assert invalid.value.status_code == 422
    assert membership.calls == []
    assert service._direct_ids(membership.direct, "member") == {rid("project_member")}


@pytest.mark.asyncio
@pytest.mark.parametrize("origin", ["direct", "group", "inherited"])
@pytest.mark.parametrize("root", ["lumen_user", "observer"])
async def test_existing_readonly_graph_keeps_native_core_inference(membership, origin, root):
    membership.add_roles(root, implications=((root, "member"), ("member", "reader")))
    membership.direct = [row for row in membership.direct if row.get("user", {}).get("id") != "member"]
    if origin == "group":
        membership.groups["legacy-team"] = ["member"]
        membership.direct.append(assignment(None, root, group="legacy-team"))
    elif origin == "inherited":
        membership.inherited.append(assignment("member", root, inherited=True))
    else:
        membership.direct.append(assignment("member", root))
    access = await service.get_project_access(PROJECT, "member")
    assert set(access["roles"]) == {root, "member", "reader"}
    assert not access["is_manager"] and not access["is_owner"]
    assert membership.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["domain", "duplicate", "case-alias", "unknown-child", "cycle"])
async def test_effective_standard_identity_binding_and_graph_fail_closed(membership, problem):
    membership.direct.append(assignment("member", "reader"))
    reader = next(row for row in membership.catalog if row["name"] == "reader")
    if problem == "domain":
        reader["domain_id"] = "tenant-domain"
    elif problem == "duplicate":
        membership.catalog.append({**reader, "id": "duplicate-global-reader"})
    elif problem == "case-alias":
        membership.catalog.append({**reader, "id": "uppercase-alias", "name": "READER"})
    elif problem == "unknown-child":
        reader["implied_role_ids"].append("missing-role-id")
    else:
        reader["implied_role_ids"].append(reader["id"])
    with pytest.raises(HTTPException) as unavailable:
        await service.get_project_access(PROJECT, "member")
    assert unavailable.value.status_code == 503


@pytest.mark.asyncio
async def test_standard_reader_cannot_acquire_member_authority(membership):
    reader = next(row for row in membership.catalog if row["name"] == "reader")
    reader["inherited_role_ids"].append(rid("member"))
    reader["implied_role_ids"].append(rid("member"))
    choices = await service.assignable_roles(PROJECT, token())
    assert reader["id"] not in {row["id"] for row in choices["roles"]}
    with pytest.raises(HTTPException) as invalid:
        await service.replace_member_roles(PROJECT, "member", [reader["id"]], token())
    assert invalid.value.status_code == 422


@pytest.mark.asyncio
async def test_unassigned_domain_alias_does_not_disable_global_owner_or_standard_grants(membership):
    for name in ("project_owner", "member", "reader"):
        original = next(row for row in membership.catalog if row["name"] == name)
        membership.catalog.append({**original, "id": "domain-" + name, "domain_id": "domain"})
    membership.direct.append(assignment("member", "reader"))
    assert (await service.get_project_access(PROJECT, "owner"))["is_owner"] is True
    access = await service.get_project_access(PROJECT, "member")
    assert "reader" in access["roles"]
    choices = await service.assignable_roles(PROJECT, token())
    assert rid("project_owner") not in {row["id"] for row in choices["roles"]}
    assert {rid("member"), rid("reader")} <= {row["id"] for row in choices["roles"]}
    assert not any(row["id"].startswith("domain-") for row in choices["roles"])


@pytest.mark.asyncio
async def test_default_required_reader_survives_ordinary_member_removal(membership):
    membership.ks.projects.get = lambda pid: SimpleNamespace(id=pid, name="Default", domain_id="domain", enabled=True)
    membership.ks.projects.list = lambda **kwargs: [membership.ks.projects.get(PROJECT)]
    membership.direct.append(assignment("owner", "manager"))
    removed = await service.replace_member_roles(PROJECT, "member", [], token(), remove=True)
    assert removed["roles"] == ["project_reader", "reader"]
    assert removed["direct_role_ids"] == [rid("project_reader")]
    assert not removed["is_manager"] and not removed["is_owner"]
    assert ("revoke", "member", rid("project_reader")) not in membership.calls
    assert not (await service.get_project_access(PROJECT, "member"))["is_manager"]


@pytest.mark.asyncio
async def test_project_owner_cannot_revoke_last_legacy_default_manager_grant(membership):
    membership.ks.projects.get = lambda pid: SimpleNamespace(id=pid, name="Default", domain_id="domain", enabled=True)
    membership.ks.projects.list = lambda **kwargs: [membership.ks.projects.get(PROJECT)]
    membership.direct.extend([assignment("member", "manager"), assignment("member", "project_reader")])

    with pytest.raises(HTTPException) as denied:
        await service.replace_member_roles(PROJECT, "member", [rid("project_reader")], token())
    assert (denied.value.status_code, denied.value.detail) == (409, "last_domain_manager")
    assert not membership.calls


@pytest.mark.asyncio
async def test_project_owner_lists_external_group_member_without_identity_authority(membership):
    membership.groups["external-team"] = ["external"]
    membership.direct.append(assignment(None, "project_reader", group="external-team"))
    get_user = membership.ks.users.get
    membership.ks.users.get = lambda uid: (
        SimpleNamespace(id=uid, name=uid, email="external@test.invalid", domain_id="other", enabled=True)
        if uid == "external"
        else get_user(uid)
    )
    membership.ks.groups.get = lambda gid: SimpleNamespace(id=gid, name="Other identity team", domain_id="other")
    members = await service.list_members(PROJECT, token())
    external = next(row for row in members["items"] if row["user_id"] == "external")
    assert external["domain_id"] == "other" and external["identity_read_only"]
    assert external["source"] == "group" and external["roles"] == ["project_reader", "reader"]
    assert not external["is_manager"] and not external["is_owner"]


def _manager_above(*implied):
    names = ["admin", "manager", "member", "reader", *(row["name"] for row in ROLE_PRESETS)]
    edges = [("admin", "manager"), ("manager", "member"), *(("manager", name) for name in implied), *ROLE_IMPLICATIONS]
    return identity_roles._catalog(
        [{"id": rid(name), "name": name} for name in names],
        [{"prior_role": {"id": rid(prior)}, "implies": [{"id": rid(child)}]} for prior, child in edges],
    )


@pytest.mark.asyncio
async def test_members_list_when_native_manager_includes_project_admin(membership):
    """Production Keystone maps manager -> project_admin and the operator holds native admin on a project."""
    membership.catalog = _manager_above("project_admin")
    membership.direct.append(assignment("operator", "admin"))
    result = await service.list_members(PROJECT, token("owner"))
    operator = next(item for item in result["items"] if item["user_id"] == "operator")
    assert {"admin", "manager", "project_admin"} <= set(operator["roles"])


@pytest.mark.parametrize("implied", ["project_owner", "admin"])
def test_manager_above_owner_or_admin_is_still_unsafe(implied):
    catalog = _manager_above(implied) if implied != "admin" else None
    if catalog is None:
        names = ["admin", "manager", "member", "reader", *(row["name"] for row in ROLE_PRESETS)]
        catalog = identity_roles._catalog(
            [{"id": rid(name), "name": name} for name in names],
            [
                {"prior_role": {"id": rid(prior)}, "implies": [{"id": rid(child)}]}
                for prior, child in [("manager", "admin"), *ROLE_IMPLICATIONS]
            ],
        )
    assert rid("manager") not in service._managed_roles(catalog)
    with pytest.raises(HTTPException) as unsafe:
        service._access([assignment("person", "manager")], catalog, "person")
    assert unsafe.value.status_code == 503
