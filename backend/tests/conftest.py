"""공통 테스트 픽스처."""

import os

os.environ.setdefault("AFTERGLOW_ALLOW_INSECURE", "1")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_ACCESS_TTL", "36000")
os.environ.setdefault("JWT_REFRESH_TTL", "36000")
os.environ.setdefault("SESSION_TIMEOUT_SECONDS", "36000")
# Cookie refresh only accepts the configured frontend origin; the ASGI test client is http://test.
os.environ.setdefault("FRONTEND_BASE_URL", "http://test:3080")
os.environ.setdefault("K3S_KUBECONFIG_ENCRYPTION_KEY", "0123456789abcdef" * 4)
os.environ.setdefault("SERVICE_BARBICAN_ENABLED", "true")
os.environ.setdefault("SERVICE_MANILA_ENABLED", "true")
os.environ.setdefault("SERVICE_MAGNUM_ENABLED", "true")
os.environ.setdefault("SERVICE_K3S_ENABLED", "true")
os.environ.setdefault("SERVICE_TROVE_ENABLED", "true")
os.environ.setdefault("SERVICE_SWIFT_ENABLED", "true")
os.environ.setdefault("SERVICE_WAYGATE_ENABLED", "true")
os.environ.setdefault("SERVICE_CHAT_ENABLED", "true")

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import Depends
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import ArgumentError

from app.api.deps import get_admin_os_conn, get_os_conn, get_token_info, require_admin
from app.main import app
from app.rate_limit import limiter as _rate_limiter

# 단위/계약 계층 non-loopback 네트워크 가드. 구현과 한계는 tests/_network_guard.py 에 있다.
# conftest 가 fixture 를 import 하므로 tests/ 아래 모든 테스트에 autouse 로 적용된다(tests/integration/ 과
# `db` marker 는 가드 내부에서 제외). 별도 plugin 모듈인 이유는 teardown 강제를 별도 pytest 프로세스에서
# `-p tests._network_guard` 로 검증하기 위해서다(tests/test_network_guard.py).
from tests._network_guard import (  # noqa: F401 — pytest 는 conftest namespace 의 fixture 를 등록한다
    NonLoopbackConnectBlocked,
    _block_non_loopback_network,
    _is_loopback_target,
)
from tests.admin_gate import synthetic_verified_admin
from tests.db_target_safety import (
    UnsafeDatabaseTargetError,
    assert_isolated_test_database,
)


def pytest_collection_modifyitems(config, items):
    """Block destructive DB tests from sharing the configured app schema."""
    if not any(item.get_closest_marker("db") for item in items):
        return

    test_database_url = os.environ.get("AFTERGLOW_TEST_DATABASE_URL", "")
    if not test_database_url:
        return

    from app.config import get_settings

    try:
        assert_isolated_test_database(
            test_database_url=test_database_url,
            application_database_url=get_settings().database_url,
            allow_shared=os.environ.get("AFTERGLOW_ALLOW_SHARED_TEST_DATABASE") == "1",
        )
    except (ArgumentError, UnsafeDatabaseTargetError) as exc:
        raise pytest.UsageError(str(exc)) from exc


# 단위 테스트는 rate limit 동작 자체를 검증하지 않는 한 limiter 를 비활성화 — 누적
# state 가 다음 테스트에 누수되거나 동일 IP 로 5/min 같은 제한에 부딪히는 것을 회피.
# 실제 limiter 의 IP 추출/거부 동작은 tests/test_rate_limit_proxies.py 에서 별도 검증.
_rate_limiter.enabled = False


def make_mock_conn(project_id: str = "test-project-123") -> MagicMock:
    """모의 OpenStack Connection 객체 생성.

    `assert_resource_owner` (defense-in-depth IDOR 가드) 가 호출하는 SDK 조회
    `conn.network.get_*`, `conn.load_balancer.get_*` 등을 caller project 와 owner 가
    일치하는 자원으로 default 응답하도록 stub. cross-project 거부 테스트는 매 테스트
    별로 patch 하거나 다른 project_id 로 별도 mock 을 만들면 된다.
    """
    conn = MagicMock()
    conn._afterglow_token = "test-token"
    conn._afterglow_project_id = project_id
    conn._afterglow_authenticated_project_id = project_id
    conn._afterglow_user_id = "test-user-123"
    conn._afterglow_domain_id = "default"
    conn._afterglow_domain_name = "Default"
    conn._afterglow_identity_domain_id = "default"
    conn.session.auth.get_access.return_value.user_domain_id = "default"
    conn.session.auth.get_access.return_value.project_domain_id = "default"
    conn.close = MagicMock()
    conn.endpoint_for.return_value = "http://synthetic-native.test/identity/v3"
    native_user = SimpleNamespace(
        id=None,
        name="test-native-user",
        domain_id="default",
        enabled=True,
        is_enabled=True,
        email="user@example.test",
    )
    user_lookup = MagicMock(return_value=native_user)

    def _native_identity_user(user_id):
        value = user_lookup.return_value
        if value is native_user and value.id is None:
            return SimpleNamespace(**(vars(value) | {"id": user_id}))
        return value

    user_lookup.side_effect = _native_identity_user
    conn.identity.get_user = user_lookup
    conn.identity.domains = MagicMock(return_value=[SimpleNamespace(id="default", name="Default", is_enabled=True)])
    conn.identity.users = MagicMock(return_value=[])

    def _owned():
        m = MagicMock()
        m.project_id = project_id
        m.tenant_id = None
        m.is_router_external = False
        m.is_shared = False
        return m

    # return_value 패턴 — 테스트가 `mock_conn.network.get_*.return_value = X` 로
    # override 할 때 정상 동작하도록 (side_effect 사용 시 override 가 무시됨)
    # Neutron
    conn.network.get_network = MagicMock(return_value=_owned())
    conn.network.get_subnet = MagicMock(return_value=_owned())
    conn.network.get_router = MagicMock(return_value=_owned())
    conn.network.get_security_group = MagicMock(return_value=_owned())
    conn.network.get_ip = MagicMock(return_value=_owned())
    # Octavia
    conn.load_balancer.get_load_balancer = MagicMock(return_value=_owned())
    conn.load_balancer.get_listener = MagicMock(return_value=_owned())
    conn.load_balancer.get_pool = MagicMock(return_value=_owned())
    conn.load_balancer.get_health_monitor = MagicMock(return_value=_owned())
    # Cinder
    conn.block_storage.get_volume = MagicMock(return_value=_owned())
    conn.block_storage.get_snapshot = MagicMock(return_value=_owned())
    conn.block_storage.get_backup = MagicMock(return_value=_owned())
    # Trove (database)
    conn.database.get_instance = MagicMock(return_value=_owned())
    return conn


def make_token_info(
    roles: list[str] | None = None,
    project_id: str = "test-project-123",
    is_system_admin: bool = False,
    auth_method: str = "password",
    domain_id: str = "default",
    domain_name: str = "Default",
    is_domain_manager: bool = False,
) -> dict:
    """모의 token_info 딕셔너리 생성."""
    return {
        "token": "test-token",
        "session_token": "test-login-proof",
        "project_id": project_id,
        "project_name": "test-project",
        "user_id": "test-user-123",
        "username": "testuser",
        "roles": roles or ["member"],
        "expires_at": "2099-01-01T00:00:00Z",
        "is_system_admin": is_system_admin,
        "auth_method": auth_method,
        "domain_id": domain_id,
        "domain_name": domain_name,
        "identity_domain_id": domain_id,
        "identity_domain_name": domain_name,
        "is_domain_manager": is_domain_manager,
    }


@pytest.fixture(autouse=True)
def _ordinary_spaces(monkeypatch):
    """Native fakes without a domain directory describe ordinary (legacy) spaces to the feature gate.

    ``tests/test_space_policy*.py`` replace these two readers with their own directory.
    """
    from app.services import space_policy

    monkeypatch.setattr(space_policy, "_read_domain_kind", lambda domain_id: "legacy")
    monkeypatch.setattr(space_policy, "_read_project_domain", lambda project_id: "ordinary-domain")


@pytest.fixture(autouse=True)
def _restore_global_session_factory(monkeypatch):
    """`close_db` keeps the factory, so a test that called `init_db` would hand its database to later tests."""
    from app import database

    monkeypatch.setattr(database, "_session_factory", database._session_factory)


@pytest.fixture
def auth_directory(monkeypatch):
    """Synthetic Keystone directory for browser-session transition regressions.

    Canonical domain/role boundaries, personal ownership and Redis rotation run.
    SQL/native provisioning is isolated here and exercised separately by
    test_personal_domains and test_login_native_operation. Legacy grants stay put.
    """
    from keystoneauth1.exceptions.http import NotFound

    from app.services import account_spaces, domain_auth, domain_projects, identity_roles, keystone
    from app.services.service_permissions import ROLE_IMPLICATIONS, ROLE_PRESETS

    domains = {
        "default": {"id": "default", "name": "Default", "enabled": True},
        "tenant-a": {"id": "tenant-a", "name": "Tenant A", "enabled": True},
        "tenant-b": {"id": "tenant-b", "name": "Tenant B", "enabled": True},
        "accounts": {"id": "accounts", "name": "Accounts", "enabled": True},
        "personal": {"id": "personal", "name": "Personal", "enabled": True},
    }
    state = SimpleNamespace(domains=domains, users={}, projects={}, assignments=[])
    state.users = {
        uid: {
            "id": uid,
            "name": name,
            "domain_id": "accounts",
            "enabled": True,
            "email": "actual@example.test",
            "default_project_id": "",
        }
        for uid, name in (
            ("test-user-123", "testuser"),
            ("user-1", "alice"),
            ("user-timeout", "bob"),
            ("security-user", "security-user"),
        )
    }
    state.projects = {
        pid: {"id": pid, "name": name, "domain_id": "default", "enabled": True}
        for pid, name in (
            ("test-project-123", "test-project"),
            ("other-project-456", "other-project"),
            ("proj-1", "myproject"),
            ("security-project", "Security Project"),
        )
    }
    state.grants = {
        "test-user-123": ["test-project-123", "other-project-456"],
        "user-1": ["proj-1"],
        "security-user": ["security-project"],
    }
    state.roles = [
        {"id": name + "-role", "name": name, "domain_id": None} for name in ("admin", "manager", "member", "reader")
    ]
    state.roles.extend({"id": row["name"] + "-role", "name": row["name"], "domain_id": None} for row in ROLE_PRESETS)
    state.inferences = [
        {"prior_role": {"id": prior + "-role"}, "implies": [{"id": implied + "-role"}]}
        for prior, implied in ROLE_IMPLICATIONS
    ]

    def domain_get(did):
        if did not in domains:
            raise NotFound()
        return domains[did]

    def user_get(uid):
        return state.users.setdefault(
            uid,
            {
                "id": uid,
                "name": uid,
                "domain_id": "accounts",
                "enabled": True,
                "email": "actual@example.test",
                "default_project_id": "",
            },
        )

    def project_get(pid):
        return state.projects.setdefault(pid, {"id": pid, "name": pid, "domain_id": "default", "enabled": True})

    def project_list(domain=None, user=None):
        rows = list(state.projects.values())
        if domain is not None:
            rows = [p for p in rows if p["domain_id"] == domain]
        if user is not None:
            ids = set(getattr(state, "grants", {}).get(user, []))
            ids.update(
                r.get("scope", {}).get("project", {}).get("id")
                for r in state.assignments
                if r.get("user", {}).get("id") == user
            )
            rows = [p for p in rows if p["id"] in ids]
        return rows

    def assignments(**query):
        rows = list(state.assignments)
        for uid, project_ids in getattr(state, "grants", {}).items():
            rows.extend(
                {"user": {"id": uid}, "role": {"id": "member-role"}, "scope": {"project": {"id": pid}}}
                for pid in project_ids
                if state.projects.get(pid, {}).get("afterglow_personal_primary") is not True
            )
        for key in ("user", "group"):
            if key in query:
                rows = [row for row in rows if row.get(key, {}).get("id") == query[key]]
        for key in ("project", "domain"):
            if key in query:
                rows = [row for row in rows if row.get("scope", {}).get(key, {}).get("id") == query[key]]
        if "system" in query:
            rows = [row for row in rows if "system" in row.get("scope", {})]
        return rows

    def roles(*, user=None, group=None, system=None, name=None):
        rows = state.roles
        if system is not None:
            ids = {
                row["role"]["id"]
                for row in assignments(**({"user": user} if user is not None else {"group": group}))
                if row.get("scope") == {"system": {"all": True}} and ("user" in row) != ("group" in row)
            }
            rows = [role for role in rows if role["id"] in ids]
        return [role for role in rows if name is None or role["name"] == name]

    ks = SimpleNamespace(
        domains=SimpleNamespace(
            get=domain_get, list=lambda name=None: [d for d in domains.values() if name is None or d["name"] == name]
        ),
        users=SimpleNamespace(
            get=user_get,
            list=lambda domain=None, name=None: [
                user
                for user in state.users.values()
                if (domain is None or user["domain_id"] == domain) and (name is None or user.get("name") == name)
            ],
        ),
        groups=SimpleNamespace(list=lambda **kwargs: []),
        projects=SimpleNamespace(get=project_get, list=project_list),
        roles=SimpleNamespace(list=roles),
        inference_rules=SimpleNamespace(list_inference_roles=lambda: state.inferences),
        role_assignments=SimpleNamespace(list=assignments),
    )

    async def ensure_personal_project(uid, *, operation=None):
        # Static native state replaces only the provisioning boundary, not the
        # runtime primary/marker/owner verification or identity/session logic.
        user = user_get(uid)
        pid = "personal-" + uid
        if pid not in state.projects:
            state.projects[pid] = {
                "id": pid,
                "name": user["name"] + "-personal",
                "domain_id": "personal",
                "enabled": True,
                "afterglow_personal_user_id": uid,
                "afterglow_personal_primary": True,
            }
            state.assignments.extend(
                {"user": {"id": uid}, "role": {"id": role + "-role"}, "scope": {"project": {"id": pid}}}
                for role in ("project_owner", "project_reader")
            )
            state.grants.setdefault(uid, []).append(pid)
        return account_spaces.personal_project(uid, ks=ks)

    monkeypatch.setattr(account_spaces, "ensure_personal_project", ensure_personal_project)
    monkeypatch.setattr(keystone, "_get_admin_ks_client", lambda: ks)
    monkeypatch.setattr(
        identity_roles, "_trusted_catalog", lambda: identity_roles._catalog(state.roles, state.inferences)
    )
    monkeypatch.setattr(domain_auth, "require_password", AsyncMock())
    monkeypatch.setattr(domain_auth, "require_provider", AsyncMock(return_value=None))
    monkeypatch.setattr(
        domain_auth, "get_policy", AsyncMock(side_effect=lambda did: domain_auth.LoginPolicy(domain_id=did))
    )
    monkeypatch.setattr(domain_projects, "ensure_login_access", AsyncMock())
    return state


@pytest.fixture
def native_auth(monkeypatch, auth_directory):
    """Synthetic Password/Token I/O; canonical identity and live admin gates run.

    Like domain_client's native adapter, exchanges return the provider access
    shape, not an asserted is_system_admin claim. Authority comes exclusively
    from auth_directory's exact resources, role IDs and current assignments.
    """
    from keystoneauth1.exceptions.http import NotFound, Unauthorized

    from app.services import keystone

    state = SimpleNamespace(user_id="test-user-123", token="test-token", password="valid", roles=["member"])
    ks = keystone._get_admin_ks_client()

    def exact(rows, resource_id):
        if resource_id not in rows:
            raise NotFound()
        return rows[resource_id]

    ks.users.get = lambda uid: exact(auth_directory.users, uid)
    ks.projects.get = lambda pid: exact(auth_directory.projects, pid)

    def access(uid, pid=""):
        user = ks.users.get(uid)
        project = ks.projects.get(pid) if pid else None
        return SimpleNamespace(
            user_id=uid,
            username=user["name"],
            user_domain_id=user["domain_id"],
            project_id=pid,
            project_name=project["name"] if project else "",
            project_domain_id=project["domain_id"] if project else "",
            auth_token=state.token,
            role_names=list(state.roles) if pid else [],
            expires=None,
        )

    def password_access(**kwargs):
        matches = ks.users.list(domain=kwargs["user_domain_id"], name=kwargs["username"])
        if len(matches) != 1 or kwargs["password"] != state.password:
            raise Unauthorized()
        return access(matches[0]["id"])

    def token_access(**kwargs):
        if kwargs["token"] != state.token:
            raise Unauthorized()
        return access(state.user_id, kwargs.get("project_id", ""))

    state.password_exchange = MagicMock(side_effect=password_access)
    state.token_exchange = MagicMock(side_effect=token_access)

    class Password:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def get_access(self, session):
            return state.password_exchange(**self.kwargs)

    class Token:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def get_access(self, session):
            return state.token_exchange(**self.kwargs)

    monkeypatch.setattr(keystone.v3, "Password", Password)
    monkeypatch.setattr(keystone.v3, "Token", Token)
    monkeypatch.setattr("keystoneclient.v3.client.Client", lambda **kwargs: SimpleNamespace(projects=ks.projects))
    return state


@pytest.fixture(autouse=True)
def _unmanaged_compute_pool_native(monkeypatch):
    """Give pre-pool consumer fixtures an explicit native unmanaged domain."""
    from app.services import compute_pools
    from tests.compute_pool_provider import unmanaged_pool_operator

    domain_policies = {}
    monkeypatch.setattr(compute_pools, "_operator", lambda: unmanaged_pool_operator(domain_policies))
    return domain_policies


@pytest.fixture(autouse=True)
def _domain_owner_store(monkeypatch):
    """Default: no domain has an owner and writes are dropped, without any SQL.

    Tests that exercise ownership opt in through `ownership_journal`, which installs a real
    SQLite schema and replaces this factory.
    """
    from app.services import domain_owner

    class Empty:
        def scalar_one_or_none(self):
            return None

        def first(self):
            return None

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def execute(self, _query):
            return Empty()

        def add(self, _row):
            pass

        async def commit(self):
            pass

        async def rollback(self):
            pass

    monkeypatch.setattr(domain_owner, "get_session_factory", lambda: Session)


@pytest.fixture(autouse=True)
def _vpn_reserved_ranges_store(monkeypatch):
    """In-memory per-domain VPN reserved ranges; an absent domain keeps the documented default.

    Persistence itself is covered against a real SQLite schema in test_vpn_reserved_ranges.py.
    """
    from app.services import vpn_reserved_ranges

    rows: dict[str, dict] = {}

    async def stored_row(domain_id):
        return {**rows[domain_id]} if domain_id in rows else None

    async def stored_range_lists():
        return [list(row["vpn_reserved_cidrs"]) for row in rows.values()]

    monkeypatch.setattr(vpn_reserved_ranges, "_stored_row", stored_row)
    monkeypatch.setattr(vpn_reserved_ranges, "_stored_range_lists", stored_range_lists)
    return rows


@pytest.fixture(autouse=True)
def _no_inherited_dependency_overrides():
    """`monkeypatch.setitem` on the overrides is undone after `client` cleared them, which brings its fake back."""
    from app.main import app

    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _reset_settings_cache():
    from app.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _reset_provider_discovery_cache():
    """The per-process OIDC discovery cache must never leak one test's IdP document into another."""
    from app.services import domain_auth

    domain_auth._discovery_cache.clear()
    domain_auth._discovery_flights.clear()
    yield
    domain_auth._discovery_cache.clear()
    domain_auth._discovery_flights.clear()


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """각 테스트 전에 rate limiter storage를 리셋하여 테스트 간 간섭 방지."""
    from app.rate_limit import limiter

    try:
        limiter._storage.reset()
    except Exception:
        pass
    yield


@pytest.fixture(autouse=True)
def _fake_redis_global(monkeypatch):
    """Use fakeredis by default; functional tests opt into the disposable real Redis."""
    from app.services import cache as cache_mod

    if os.environ.get("AFTERGLOW_TEST_REAL_REDIS") == "1":
        cache_mod.set_backend(None)
        try:
            yield None
        finally:
            cache_mod.set_backend(None)
        return

    import fakeredis.aioredis as _fakeredis

    from app.services.cache.redis_backend import RedisBackend

    fake = _fakeredis.FakeRedis(decode_responses=True)
    cache_mod.set_backend(None)
    cache_mod.set_backend(RedisBackend(client=fake))

    async def _get_fake():
        return fake

    monkeypatch.setattr(cache_mod, "_get_redis", _get_fake, raising=False)
    monkeypatch.setattr(cache_mod, "_get_client", lambda: fake, raising=False)
    monkeypatch.setattr("app.services.session_store._get_redis", _get_fake, raising=False)
    try:
        yield fake
    finally:
        cache_mod.set_backend(None)


@pytest.fixture
def mock_conn():
    return make_mock_conn()


def patch_redis_cache_miss(monkeypatch):
    """Force cache misses: cache._get_client() returns a mock whose get/setex/delete are no-ops."""
    fake = AsyncMock()
    fake.get.return_value = None
    fake.setex.return_value = None
    fake.delete.return_value = None
    monkeypatch.setattr("app.services.cache._get_client", lambda: fake)
    return fake


@contextmanager
def patch_usage_report_deps(*, usage=None, quota=None, volume_quota=None, flavors=None, gpu=None):
    """Patch every usage-report source; values that are exceptions become side effects.

    The GPU source reaches the database and Nova, so every usage-report test must
    patch it even when GPU rows are irrelevant.
    """

    def _source(target: str, value):
        if isinstance(value, BaseException):
            return patch(target, side_effect=value)
        return patch(target, return_value=value)

    gpu_status = AsyncMock(side_effect=gpu) if isinstance(gpu, BaseException) else AsyncMock(return_value=gpu or [])
    with (
        _source("app.api.common.dashboard.nova.get_project_usage", usage or {}),
        _source("app.api.common.dashboard.nova.get_project_quota", quota or {}),
        _source("app.api.common.dashboard.cinder.get_volume_quota", volume_quota or {}),
        _source("app.api.common.dashboard._list_flavors_as_dicts", flavors or []),
        patch("app.services.gpu_quota.get_effective_gpu_quota_status", new=gpu_status),
    ):
        yield gpu_status


@pytest.fixture
def available_flavor_capacity(monkeypatch):
    """Isolate VM mutation units from native compute quota and host capacity authorities."""
    from app.models.compute import FlavorCapacityInfo
    from app.services.resource_policy_store import resolve_policies

    async def capacity(flavors, **_kwargs):
        return {
            flavor.id: FlavorCapacityInfo(
                status="available",
                checked_at="2026-10-01T00:00:00+00:00",
                candidate_hosts=1,
                cpu_resource_class="VCPU",
                remaining_vcpus=128,
                remaining_ram_mb=524288,
            )
            for flavor in flavors
        }

    async def policies(*, conn, keys, **kwargs):
        if tuple(keys) == ("nova.default_compute_availability_zone",):
            return {"nova.default_compute_availability_zone": "nova"}
        return await resolve_policies(conn=conn, keys=keys, **kwargs)

    authority = AsyncMock(side_effect=capacity)
    monkeypatch.setattr("app.services.flavor_capacity.evaluate_flavor_capacities", authority)
    # Mutation units using this fixture isolate both admission authorities. Tests
    # of native quota responses or contention override this known compute snapshot.
    monkeypatch.setattr(
        "app.services.nova.get_project_quota",
        lambda *_args, **_kwargs: {key: {"limit": -1, "in_use": 0} for key in ("instances", "cores", "ram")},
    )
    monkeypatch.setattr("app.services.resource_policy_store.resolve_policies", policies)
    return authority


@pytest.fixture
async def empty_layer_consume_db(tmp_path, monkeypatch):
    """Readable empty ownership authority for legacy VM deletion scenarios."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.models.db import LayerConsume

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'layer-consume.sqlite'}")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(LayerConsume.__table__.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        for module in ("app.services.palimpsest_catalog", "app.services.layer_consume_resources"):
            monkeypatch.setattr(f"{module}.get_session_factory", lambda: factory)
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def client(mock_conn):
    """인증 의존성을 모의 객체로 오버라이드한 AsyncClient (일반 사용자)."""

    async def override_get_os_conn():
        try:
            yield mock_conn
        finally:
            pass

    async def override_get_token_info():
        return make_token_info(roles=["member"])

    app.dependency_overrides[get_os_conn] = override_get_os_conn

    async def override_get_admin_os_conn(_admin=Depends(require_admin)):
        yield mock_conn

    app.dependency_overrides[get_admin_os_conn] = override_get_admin_os_conn
    app.dependency_overrides[get_token_info] = override_get_token_info
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Auth-Token": "test-token", "X-Project-Id": "test-project-123"},
    ) as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.fixture
async def admin_client(mock_conn):
    """Synthetic verified admin for endpoint tests; real gate has dedicated regressions."""

    async def override_get_os_conn():
        try:
            yield mock_conn
        finally:
            pass

    async def override_get_token_info():
        return make_token_info(roles=["admin", "member"], is_system_admin=True)

    app.dependency_overrides[get_os_conn] = override_get_os_conn
    app.dependency_overrides[get_admin_os_conn] = override_get_os_conn
    app.dependency_overrides[get_token_info] = override_get_token_info
    app.dependency_overrides[require_admin] = synthetic_verified_admin
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Auth-Token": "test-token", "X-Project-Id": "test-project-123"},
    ) as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.fixture
async def non_admin_client(mock_conn):
    """admin 역할 없이 member 역할만 가진 AsyncClient (403 테스트용)."""

    async def override_get_os_conn():
        try:
            yield mock_conn
        finally:
            pass

    async def override_get_token_info():
        return make_token_info(roles=["member"])

    app.dependency_overrides[get_os_conn] = override_get_os_conn

    async def override_get_admin_os_conn(_admin=Depends(require_admin)):
        yield mock_conn

    app.dependency_overrides[get_admin_os_conn] = override_get_admin_os_conn
    app.dependency_overrides[get_token_info] = override_get_token_info
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Auth-Token": "test-token", "X-Project-Id": "test-project-123"},
    ) as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _isolate_backup_system_identity_cache(monkeypatch):
    """Canonical machine identity caches belong to one test's native cloud."""
    from app.services import backup_system_account

    monkeypatch.setattr(backup_system_account, "_cached_record", None)
    monkeypatch.setattr(backup_system_account, "_cached_domain", None)


@pytest.fixture(autouse=True)
def _fresh_auth_reuse():
    """Each test starts without another test's short-lived authentication results."""
    from app.services import auth_reuse

    auth_reuse.clear()
    yield
    auth_reuse.clear()
