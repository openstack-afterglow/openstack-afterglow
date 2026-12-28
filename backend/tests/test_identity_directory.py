"""Cross-domain administrator listings through the real router, against a Keystone-shaped HTTP fake."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.api.deps import get_admin_os_conn, require_admin
from app.api.identity import admin_identity
from app.database import Base
from app.models.account_spaces import AccountIdentityTransfer
from app.models.domain_iam import DomainEnrollment
from app.models.enrollment_policy import NativeMappingRule, SignupRequest
from app.models.identity_observation import IdentityObservationState, IdentityUserObservation
from app.services import activity, domain_scope, identity_directory, identity_observations
from app.services import cache as cache_service

OLD = datetime(2026, 1, 1, tzinfo=UTC)
INHERIT = "OS-INHERIT:inherited_to"
MODELS = (
    DomainEnrollment,
    SignupRequest,
    NativeMappingRule,
    AccountIdentityTransfer,
    IdentityUserObservation,
    IdentityObservationState,
)


class MemoryCache:
    def __init__(self):
        self.values = {}

    async def get(self, key):
        return self.values.get(key)

    async def set(self, key, value, ttl):
        self.values[key] = value

    async def delete(self, *keys):
        for key in keys:
            self.values.pop(key, None)


class Response:
    def __init__(self, status, body):
        self.status_code, self.body = status, body

    def raise_for_status(self):
        if self.status_code >= 400:
            error = RuntimeError("native-secret-detail")
            error.status_code = self.status_code
            raise error

    def json(self):
        return self.body


class Keystone:
    """Only the documented v3 collections, their filters and page links."""

    def __init__(self):
        self.domains = [
            {"id": "tenant-a", "name": "Alpha", "enabled": True},
            {"id": "tenant-b", "name": "Beta", "enabled": True},
        ]
        self.users, self.projects, self.assignments = [], [], []
        self.group_rows = []
        self.groups = {}
        self.roles = {"r-admin": "admin", "r-member": "member", "r-reader": "reader", "r-service": "service"}
        self.providers = []
        self.fail, self.truncate, self.calls = set(), set(), []
        self.page_size = None
        self.ignores_provider_filter = False
        self.separate_drivers = set()

    def user(self, user_id, domain="tenant-a", **extra):
        self.users.append({"id": user_id, "name": user_id, "domain_id": domain, "enabled": True, **extra})

    def grant(self, role, *, user=None, group=None, inherited=False, **scope):
        kind, target = next(iter(scope.items()))
        row = {
            "role": {"id": role},
            "scope": {kind: {"all": True} if kind == "system" else {"id": target}},
            **({"user": {"id": user}} if user else {"group": {"id": group}}),
        }
        if inherited:
            row["scope"][INHERIT] = "projects"
        self.assignments.append(row)

    def get(self, path, params=None):
        params = params or {}
        self.calls.append((path, dict(params)))
        name = path.strip("/").split("/")
        if ("system_assignments" if "scope.system" in params else path) in self.fail:
            return Response(503, {})
        if path == "/domains":
            key, rows = "domains", self.domains
        elif path == "/projects":
            key, rows = "projects", self.projects
        elif path == "/groups":
            key = "groups"
            rows = [
                r
                for r in self.group_rows
                if (
                    r["domain_id"] == params["domain_id"]
                    if "domain_id" in params
                    else r["domain_id"] not in self.separate_drivers
                )
            ]
        elif path == "/roles":
            # Roles owned by a domain are left out, as Keystone does.
            key, rows = "roles", [{"id": i, "name": n} for i, n in self.roles.items() if not i.startswith("d-")]
        elif name[0] == "roles":
            return Response(200, {"role": {"id": name[1], "name": self.roles[name[1]]}})
        elif path == "/role_assignments":
            key = "role_assignments"
            rows = [r for r in self.assignments if ("system" in r["scope"]) == ("scope.system" in params)]
        elif name[0] == "groups":
            if name[1] not in self.groups:
                return Response(404, {})
            key, rows = "users", [{"id": i} for i in self.groups[name[1]]]
        elif path == "/OS-FEDERATION/identity_providers":
            key, rows = "identity_providers", self.providers
        else:
            assert path == "/users", path
            key, rows = "users", self.users
            if "domain_id" in params:
                rows = [r for r in rows if r["domain_id"] == params["domain_id"]]
            else:
                rows = [r for r in rows if r["domain_id"] not in self.separate_drivers]
            if "idp_id" in params and not self.ignores_provider_filter:
                rows = [r for r in rows if r.get("_idp") == params["idp_id"]]
        body = {key: rows, "links": {"next": None}}
        if path in self.truncate:
            body["truncated"] = True
        if self.page_size:
            start = int(params.get("marker", 0))
            body[key] = rows[start : start + self.page_size]
            if start + self.page_size < len(rows):
                body["links"]["next"] = f"https://public.example/v3{path}?marker={start + self.page_size}"
        return Response(200, body)


@pytest.fixture
def native():
    return Keystone()


@pytest.fixture
def cache():
    previous = cache_service._backend
    backend = MemoryCache()
    cache_service.set_backend(backend)
    yield backend
    cache_service.set_backend(previous)


@pytest.fixture
async def store(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: Base.metadata.create_all(sync, tables=[m.__table__ for m in MODELS]))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(identity_observations, "get_session_factory", lambda: factory)
    monkeypatch.setattr(identity_observations, "is_db_available", lambda: True)
    yield factory
    await engine.dispose()


@pytest.fixture
def first_seen(monkeypatch):
    seen = {}

    async def bounds(ids):
        return {i: {"first_seen": seen[i]} for i in ids if i in seen}

    monkeypatch.setattr(activity, "get_user_activity_bounds", bounds)
    monkeypatch.setattr(activity, "get_resource_creation_times", AsyncMock(return_value={}))
    return seen


@pytest.fixture
def app(native, cache, store, first_seen):
    application = FastAPI()
    application.include_router(admin_identity.router, prefix="/api/v1/admin")

    async def executor(_admin=Depends(require_admin)):
        yield SimpleNamespace(identity=native)

    application.dependency_overrides[get_admin_os_conn] = executor
    application.dependency_overrides[require_admin] = lambda: {"user_id": "operator", "is_system_admin": True}
    return application


async def get(app, path="/users/directory", **params):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        return await http.get(f"/api/v1/admin{path}", params=params)


async def listing(app, **params):
    response = await get(app, **params)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store, private"
    body = response.json()
    return body, {item["id"]: item for item in body["items"]}


async def add(store, *rows):
    async with store() as session:
        session.add_all(rows)
        await session.commit()


def enrollment(kind, user_id, marker, *, accepted=None, new_user=True):
    row = DomainEnrollment(
        kind=kind,
        email="a@example.org",
        status="accepted",
        user_id=user_id,
        new_user=new_user,
        created_at=OLD,
        accepted_at=accepted,
        expires_at=OLD + timedelta(days=7),
        role_ids=[],
        added_role_ids=[],
        added_grants=[],
    )
    row.token_hash = marker
    return row


async def test_equal_names_in_two_domains_stay_two_users(app, native):
    native.user("u-a", name="kim", email="kim@a.example")
    native.user("u-b", "tenant-b", name="kim", email="kim@b.example")
    body, users = await listing(app)
    assert (body["total"], body["complete"], body["domains_complete"]) == (2, True, True)
    assert {(u["name"], u["domain_id"], u["email"]) for u in users.values()} == {
        ("kim", "tenant-a", "kim@a.example"),
        ("kim", "tenant-b", "kim@b.example"),
    }
    assert [d["name"] for d in body["domains"]] == ["Alpha", "Beta"]


async def test_direct_group_and_inherited_roles_by_scope(app, native):
    for name in ("direct", "grouped", "heir", "nobody"):
        native.user(name)
    native.roles["d-auditor"] = "auditor"
    native.groups = {"g1": ["grouped"], "g2": ["grouped"]}
    native.grant("r-admin", user="direct", system="all")
    native.grant("r-reader", group="g1", system="all")
    native.grant("d-auditor", user="direct", domain="tenant-a")
    native.grant("r-member", user="direct", project="p1")
    native.grant("r-member", user="direct", project="p2")
    native.grant("r-member", group="g1", project="p1")
    native.grant("r-member", group="g2", project="p1")
    native.grant("r-reader", user="heir", domain="tenant-a", inherited=True)
    native.grant("r-reader", group="deleted-group", domain="tenant-a")
    body, users = await listing(app)
    assert body["roles_unchecked"] == []

    def held(user, scope):
        return {
            (r["name"], r["targets"], *(k for k in ("direct", "group", "inherited") if r[k]))
            for r in users[user]["roles"][scope]
        }

    assert held("direct", "system") == {("admin", 1, "direct")}
    assert held("direct", "domain") == {("auditor", 1, "direct")}
    assert held("direct", "project") == {("member", 2, "direct")}
    assert held("grouped", "system") == {("reader", 1, "group")}
    assert held("grouped", "project") == {("member", 1, "group")}
    # Inherited from the domain: it applies to the projects below, not to the domain itself.
    assert held("heir", "domain") == set()
    assert held("heir", "project") == {("reader", 0, "inherited")}
    assert users["nobody"]["roles"] == {"system": [], "domain": [], "project": []}


@pytest.mark.parametrize(
    ("failure", "unchecked"),
    [
        ("system_assignments", ["system"]),
        ("/role_assignments", ["domain", "project"]),
        ("/groups/g1/users", ["project"]),
    ],
)
async def test_unreadable_roles_are_named_and_never_cached(app, native, cache, failure, unchecked):
    native.user("u1")
    native.groups = {"g1": ["u1"]}
    native.grant("r-admin", user="u1", system="all")
    native.grant("r-member", group="g1", project="p1")
    native.fail = {failure}
    body, _ = await listing(app)
    assert body["roles_unchecked"] == unchecked
    assert body["total"] == 1
    assert identity_directory.ROLES_KEY not in cache.values
    native.fail = set()
    body, users = await listing(app)
    assert body["roles_unchecked"] == []
    assert users["u1"]["roles"]["project"][0]["group"] is True


async def test_truncated_or_malformed_assignments_are_unchecked(app, native):
    native.user("u1")
    native.assignments.append({"role": {"id": "r-admin"}, "user": {"id": "u1"}, "scope": {"mystery": {"id": "x"}}})
    assert (await listing(app))[0]["roles_unchecked"] == ["domain", "project"]
    native.assignments.clear()
    native.truncate = {"/role_assignments"}
    assert (await listing(app))[0]["roles_unchecked"] == ["domain", "project", "system"]


async def test_a_failed_user_listing_is_an_error_without_native_detail(app, native):
    native.fail = {"/users"}
    response = await get(app)
    assert response.status_code == 503
    assert "native-secret-detail" not in response.text


async def test_a_cut_user_listing_is_reported_and_is_no_evidence(app, native, store):
    native.user("u1")
    native.truncate = {"/users"}
    body, _ = await listing(app)
    assert body["complete"] is False
    async with store() as session:
        assert (await session.execute(select(IdentityUserObservation))).all() == []


async def test_creation_path_and_date_come_from_records(app, native, store, first_seen):
    accepted = datetime(2026, 5, 2, 3, 4, 5, tzinfo=UTC)
    kinds = {
        "registration": "email_signup",
        "invitation": "invitation",
        "invitation_multi": "invitation",
        "managed_create": "administrator",
        "external": "oidc",
    }
    for kind in kinds:
        native.user(kind)
        await add(store, enrollment(kind, kind, f"m-{kind}", accepted=accepted))
        first_seen[kind] = "2026-12-01T00:00:00"
    # An existing account that merely accepted an invitation was not created by it.
    native.user("joined-later")
    await add(store, enrollment("invitation_multi", "joined-later", "m-joined", accepted=accepted, new_user=False))
    # The row may lack the ID after an interrupted signup; the native marker still proves it.
    native.user("marked", afterglow_enrollment_id="m-marked")
    await add(store, enrollment("registration", None, "m-marked"))
    first_seen["marked"] = "2026-12-02T00:00:00"
    native.user("approved", afterglow_enrollment_id="m-approved")
    await add(
        store,
        SignupRequest(
            id="s1",
            source="oidc",
            identity_hash="h",
            binding_hash="b",
            email="x@example.org",
            status="consumed",
            created_at=OLD,
            reviewed_at=accepted,
            user_id="approved",
            account_marker="m-approved",
        ),
    )
    _, users = await listing(app)
    for kind, path in kinds.items():
        user = users[kind]
        assert (user["creation_path"], user["created_at"], user["created_at_source"]) == (
            path,
            "2026-05-02T03:04:05+00:00",
            "record",
        )
    assert users["joined-later"]["creation_path"] == "unknown"
    assert users["approved"]["creation_path"] == "oidc"
    # The link was issued earlier; when the account followed is not known.
    assert (users["marked"]["creation_path"], users["marked"]["created_at"], users["marked"]["created_at_source"]) == (
        "email_signup",
        "2026-12-02T00:00:00+00:00",
        "first_activity",
    )


async def test_federation_service_accounts_and_no_guessing(app, native, store, first_seen):
    native.providers = [{"id": "corp"}]
    native.user("sso", _idp="corp")
    native.user("local-first", _idp="corp", afterglow_local_password=True)
    native.user("mapped", _idp="corp")
    native.user("robot")
    native.user("plain")
    native.grant("r-service", user="robot", project="services")
    first_seen["plain"] = "2026-03-01T00:00:00"
    await add(
        store,
        NativeMappingRule(
            provider_id="p", mapping_id="m", email="e", username="n", user_id="mapped", rule={}, created_at=OLD
        ),
    )
    body, users = await listing(app)
    assert body["creation_unchecked"] is False
    assert (users["sso"]["creation_path"], users["sso"]["creation_provider"]) == ("federation", "corp")
    assert users["local-first"]["creation_path"] == "unknown"
    assert users["mapped"]["creation_path"] == "unknown"
    assert users["robot"]["creation_path"] == "service_account"
    assert users["plain"]["creation_path"] == "unknown"
    assert (users["plain"]["created_at_source"], users["plain"]["created_at"]) == (
        "first_activity",
        "2026-03-01T00:00:00+00:00",
    )


async def test_unreadable_creation_evidence_is_unchecked(app, native, monkeypatch):
    native.providers = [{"id": "corp"}]
    native.user("u1")
    native.ignores_provider_filter = True
    body, users = await listing(app)
    assert body["creation_unchecked"] is True and users["u1"]["creation_path"] == "unchecked"
    native.ignores_provider_filter = False
    monkeypatch.setattr(identity_observations, "is_db_available", lambda: False)
    body, users = await listing(app)
    assert body["creation_unchecked"] is True and users["u1"]["creation_path"] == "unchecked"


async def test_new_native_account_gets_a_bounded_window(app, native, first_seen):
    native.user("before")
    await listing(app)
    native.user("after")
    first_seen["after"] = "2030-01-01T00:00:00"
    body, users = await listing(app, refresh=True)
    assert (users["before"]["creation_path"], users["before"]["created_at"]) == ("unknown", None)
    after = users["after"]
    assert after["creation_path"] == "keystone" and after["created_at_source"] == "observed"
    assert after["created_after"] <= after["created_at"]
    # Newest first, unknown dates last.
    assert [item["id"] for item in body["items"]] == ["after", "before"]


async def test_separate_domain_directories_are_included_but_not_called_new(app, native):
    native.user("home")
    native.separate_drivers = {"tenant-b"}
    await listing(app)
    native.user("ldap", "tenant-b")
    body, users = await listing(app, refresh=True)
    assert set(users) == {"home", "ldap"} and body["complete"] is True
    assert (users["ldap"]["creation_path"], users["ldap"]["created_at"]) == ("unknown", None)


async def test_the_listing_is_cached_until_it_is_refreshed(app, native):
    native.user("u1")
    await listing(app)
    reads = len(native.calls)
    native.grant("r-admin", user="u1", system="all")
    _, users = await listing(app)
    assert users["u1"]["roles"]["system"] == []
    assert len(native.calls) == reads + 1  # Only the domain names are read again.
    _, users = await listing(app, refresh=True)
    assert users["u1"]["roles"]["system"][0]["name"] == "admin"


async def test_every_authority_change_drops_the_listing(monkeypatch):
    dropped = AsyncMock()
    monkeypatch.setattr(cache_service, "invalidate", dropped)
    await domain_scope.invalidate_authority()
    assert "afterglow:admin:users:*" in [call.args[0] for call in dropped.await_args_list]
    for key in (identity_directory.USERS_KEY, identity_directory.ROLES_KEY, identity_directory.FEDERATION_KEY):
        assert key.startswith("afterglow:admin:users:")


async def test_thousands_of_users_need_a_constant_number_of_calls(app, native):
    native.page_size = 1000
    native.groups = {"g1": [f"u{i}" for i in range(0, 6000, 2)]}
    for index in range(6000):
        native.user(f"u{index}", "tenant-a" if index % 3 else "tenant-b", email=f"u{index}@example.org")
        native.grant("r-member", user=f"u{index}", project=f"p{index}")
    native.grant("r-reader", group="g1", domain="tenant-a")
    body, users = await listing(app)
    assert body["total"] == len(users) == 6000
    assert sum(bool(u["roles"]["domain"]) for u in users.values()) == 3000
    assert all(u["roles"]["project"] for u in users.values())
    # Six pages of users, seven of assignments, three of members and a handful of small lists.
    assert len(native.calls) < 30
    assert not any(path.startswith("/users/") for path, _ in native.calls)


async def test_projects_of_every_domain_newest_first(app, native, monkeypatch):
    native.projects = [
        {"id": "p1", "name": "web", "domain_id": "tenant-a", "enabled": True},
        {"id": "p2", "name": "web", "domain_id": "tenant-b", "enabled": False, "description": "b"},
        {"id": "p3", "name": "old", "domain_id": "tenant-b", "enabled": True},
    ]
    times = {"p2": "2026-06-02T00:00:00+00:00", "p1": "2026-06-01T00:00:00+00:00"}
    monkeypatch.setattr(activity, "get_resource_creation_times", AsyncMock(return_value=times))
    body = (await get(app, "/projects/directory")).json()
    assert [p["id"] for p in body["items"]] == ["p2", "p1", "p3"]
    assert body["items"][2]["created_at"] is None
    assert body["total"] == 3 and body["complete"] is True
    assert {p["domain_id"] for p in body["items"]} == {"tenant-a", "tenant-b"}


def group(group_id, domain="tenant-a", **extra):
    return {"id": group_id, "name": group_id, "domain_id": domain, "description": "", **extra}


async def test_groups_of_every_domain_newest_first_without_projections(app, native, monkeypatch):
    from app.services import domain_projects

    native.group_rows = [
        group("g1", name="ops"),
        group("g2", "tenant-b", name="ops", description="b"),
        group("hidden", "tenant-b", name=domain_projects._PROJECTION_PREFIX + "x"),
    ]
    times = {"g2": "2026-06-02T00:00:00+00:00", "g1": "2026-06-01T00:00:00+00:00"}
    monkeypatch.setattr(activity, "get_resource_creation_times", AsyncMock(return_value=times))
    response = await get(app, "/groups/directory")
    body = response.json()
    assert response.headers["cache-control"] == "no-store, private"
    assert [(g["id"], g["domain_id"]) for g in body["items"]] == [("g2", "tenant-b"), ("g1", "tenant-a")]
    assert body["total"] == 2 and body["complete"] is True and body["domains_complete"] is True
    assert [d["id"] for d in body["domains"]] == ["tenant-a", "tenant-b"]


async def test_groups_are_cached_complete_and_need_few_calls(app, native, cache):
    native.page_size = 1000
    native.group_rows = [group(f"g{i}", "tenant-a" if i % 2 else "tenant-b") for i in range(3000)]
    assert (await get(app, "/groups/directory")).json()["total"] == 3000
    assert len([1 for path, _ in native.calls if path == "/groups"]) == 3
    native.calls.clear()
    await get(app, "/groups/directory")
    assert not [1 for path, _ in native.calls if path == "/groups"]
    assert identity_directory.GROUPS_KEY.startswith("afterglow:admin:groups:")
    native.truncate.add("/groups")
    assert (await get(app, "/groups/directory", refresh="true")).json()["complete"] is False
    native.fail.add("/groups")
    failed = await get(app, "/groups/directory", refresh="true")
    assert failed.status_code == 503 and "native-secret-detail" not in failed.text


async def test_groups_of_separate_domain_drivers_are_included(app, native):
    native.separate_drivers = {"tenant-b"}
    native.group_rows = [group("g1"), group("g2", "tenant-b")]
    assert {g["id"] for g in (await get(app, "/groups/directory")).json()["items"]} == {"g1", "g2"}


async def test_unreadable_domain_names_do_not_block_groups(app, native, monkeypatch):
    native.group_rows = [group("g1")]
    monkeypatch.setattr(identity_directory, "read_domains", lambda conn: {"items": [], "complete": False})
    body = (await get(app, "/groups/directory")).json()
    assert body["total"] == 1 and body["domains_complete"] is False


async def test_activity_card_covers_all_domains_without_a_filter(app, monkeypatch):
    events = AsyncMock(return_value=[])
    monkeypatch.setattr(activity, "list_user_management_events", events)
    assert (await get(app, "/users/activity", limit=10)).status_code == 200
    events.assert_awaited_once_with(limit=10, before_id=None)


@pytest.mark.parametrize(
    "path", ["/users/directory", "/projects/directory", "/groups/directory", "/domains/quotas", "/users/activity"]
)
async def test_only_system_administrators_read_the_listing(non_admin_client, path):
    assert (await non_admin_client.get(f"/api/v1/admin{path}")).status_code == 403


async def test_single_domain_routes_still_require_a_domain(app):
    assert (await get(app, "/users")).status_code == 422
    assert (await get(app, "/projects")).status_code == 422
    assert (await get(app, "/groups")).status_code == 422


async def test_row_domain_guard(monkeypatch):
    ks = MagicMock()
    ks.users.get.side_effect = lambda user_id: SimpleNamespace(id=user_id, domain_id="tenant-a")
    monkeypatch.setattr(identity_directory.keystone, "_get_admin_ks_client", lambda: ks)
    await identity_directory.home_domain_guard("u1", "tenant-a")
    with pytest.raises(HTTPException) as caught:
        await identity_directory.home_domain_guard("u1", "tenant-b")
    assert caught.value.status_code == 403


def test_actions_addressed_by_user_id_carry_the_guard():
    from app.main import app as application

    guarded = {
        route.path
        for route in application.routes
        if hasattr(route, "dependant")
        and any(item.call is identity_directory.home_domain_guard for item in route.dependant.dependencies)
    }
    assert guarded == {
        "/api/v1/admin/users/{user_id}/password/reset-email",
        "/api/v1/admin/users/{user_id}/second-factor/reset",
    }
