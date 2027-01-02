"""Personal projects, the Personal domain and the Accounts domain lack the gated features."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient

from app.api import deps, space_deps
from app.api.compute import gpu_reservations as reservation_routes
from app.api.identity import admin, admin_identity, compute_pools, domains, vpn_reserved_ranges
from app.api.identity import gpu_quota_requests as quota_request_routes
from app.api.identity import projects as project_routes
from app.services import account_spaces, gpu_reservations, project_service, space_policy

# Saved before the suite-wide fixture replaces them with "everything is ordinary".
_READ_DOMAIN_KIND = space_policy._read_domain_kind
_READ_PROJECT_DOMAIN = space_policy._read_project_domain

PINNED_ACCOUNT, PINNED_PERSONAL = "pinned-account-id", "pinned-personal-id"
# id -> native (name, marker). A display name is deliberately misleading in two of them.
DOMAINS = {
    PINNED_ACCOUNT: {"name": "people", "marker": None},
    PINNED_PERSONAL: {"name": "homes", "marker": None},
    "personal-domain": {"name": "Personal", "marker": "personal"},
    "accounts-domain": {"name": "Accounts", "marker": "account"},
    "org": {"name": "ag-0001", "marker": "organization", "afterglow_display_name": "Personal"},
    "legacy": {"name": "Default", "marker": None, "afterglow_display_name": "Accounts"},
}
PROJECTS = {"mine": "personal-domain", "pinned-mine": PINNED_PERSONAL, "team": "org", "old": "legacy"}
RESTRICTED_DOMAINS = [PINNED_ACCOUNT, PINNED_PERSONAL, "personal-domain", "accounts-domain"]
RESTRICTED_PROJECTS = ["mine", "pinned-mine"]


def _manager(rows):
    def get(resource_id):
        if resource_id == "unreadable":
            raise ConnectionError("native transport lost")
        if resource_id not in rows:
            error = LookupError("missing")
            error.http_status = 404
            raise error
        return {"id": resource_id, **rows[resource_id]}

    return SimpleNamespace(get=get)


@pytest.fixture(autouse=True)
def directory(monkeypatch):
    domains_by_id = {
        key: {"name": row["name"], "afterglow_domain_kind": row["marker"], **row} for key, row in DOMAINS.items()
    }
    client = SimpleNamespace(
        domains=_manager(domains_by_id),
        projects=_manager({key: {"domain_id": value} for key, value in PROJECTS.items()}),
    )
    pin = SimpleNamespace(account_domain_id=PINNED_ACCOUNT, personal_domain_id=PINNED_PERSONAL)
    settings = SimpleNamespace(auth=SimpleNamespace(providers={"sso": SimpleNamespace(native_mapping=pin)}))
    monkeypatch.setattr(account_spaces, "get_settings", lambda: settings)
    monkeypatch.setattr(space_policy.keystone, "_get_admin_ks_client", lambda: client)
    monkeypatch.setattr(space_policy, "_read_domain_kind", _READ_DOMAIN_KIND)
    monkeypatch.setattr(space_policy, "_read_project_domain", _READ_PROJECT_DOMAIN)


@pytest.mark.parametrize(
    "domain_id,kind",
    [
        (PINNED_ACCOUNT, "accounts_domain"),
        (PINNED_PERSONAL, "personal_domain"),
        ("personal-domain", "personal_domain"),
        ("accounts-domain", "accounts_domain"),
        ("org", "organization"),
        ("legacy", "legacy"),
    ],
)
def test_domain_kind_comes_from_configured_ids_then_native_identity_never_the_display_name(domain_id, kind):
    assert space_policy.domain_space_sync(domain_id) == kind


def test_a_project_of_the_personal_domain_is_a_personal_project():
    assert space_policy.project_space_sync("mine") == "personal_project"
    assert space_policy.project_space_sync("team") == "organization"
    assert space_policy.project_space_sync("old") == "legacy"


@pytest.mark.parametrize("target,status", [("unreadable", 503), ("absent", 404), ("", 503), (None, 503)])
async def test_an_unknown_target_is_refused(target, status):
    for check in (space_policy.require_domain_target, space_policy.require_project_target):
        with pytest.raises(HTTPException) as refused:
            await check(target)
        assert refused.value.status_code == status


def _routes(router):
    return sorted(
        (method, route.path) for route in router.routes if isinstance(route, APIRoute) for method in route.methods
    )


def _path(path: str) -> str:
    for name in ("resident_id", "reservation_id", "key_id", "gateway_id", "setup_id", "request_id", "loan_id"):
        path = path.replace("{" + name + "}", "00000000-0000-0000-0000-000000000001")
    for name in ("volume", "shared_id"):
        path = path.replace("{" + name + "}", "00000000-0000-0000-0000-000000000002")
    return path.replace("{", "").replace("}", "")


def _app(router, principal, prefix=""):
    app = FastAPI()
    app.include_router(router, prefix=prefix)
    app.dependency_overrides[deps.get_token_info] = lambda: principal
    app.dependency_overrides[deps.require_admin] = lambda: principal
    app.dependency_overrides[deps.require_domain_manager] = lambda: principal
    app.dependency_overrides[deps.require_project_write] = lambda: principal
    app.dependency_overrides[deps.get_os_conn] = lambda: MagicMock()
    app.dependency_overrides[deps.get_os_conn_write] = lambda: MagicMock()
    app.dependency_overrides[deps.get_admin_os_conn] = lambda: MagicMock()
    app.dependency_overrides[admin_identity._selected_objects] = lambda: None
    return app


async def _call(app, method, path, **kwargs):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.request(method, path, **kwargs)


def _principal(domain_id, kind=None):
    principal = {"user_id": "u", "project_id": "p", "domain_id": domain_id, "roles": ["member"]}
    return {**principal, "domain_kind": kind} if kind else principal


@pytest.mark.parametrize("method,path", _routes(reservation_routes.router))
async def test_every_reservation_route_refuses_system_spaces(method, path):
    for domain_id, kind in (("personal-domain", "personal"), ("accounts-domain", "account")):
        app = _app(reservation_routes.router, _principal(domain_id, kind))
        response = await _call(app, method, _path(path))
        assert (response.status_code, response.json()) == (403, {"detail": space_policy.UNAVAILABLE})
    unreadable = await _call(_app(reservation_routes.router, _principal("unreadable")), method, _path(path))
    assert unreadable.status_code == 503


@pytest.mark.parametrize("domain_id,kind", [("org", "organization"), ("legacy", "legacy")])
async def test_ordinary_spaces_keep_reservations(domain_id, kind):
    app = _app(reservation_routes.router, _principal(domain_id, kind))
    response = await _call(app, "GET", "/gpu-reservations/server-time")
    assert response.status_code == 200


@pytest.mark.parametrize("domain_id", [None, ""])
async def test_a_kind_without_an_authoritative_domain_id_cannot_enable_reservations(domain_id):
    app = _app(reservation_routes.router, _principal(domain_id, "organization"))
    response = await _call(app, "GET", "/gpu-reservations/server-time")
    assert (response.status_code, response.json()) == (503, {"detail": space_policy.UNKNOWN})


def test_the_application_serves_reservations_only_through_the_gate():
    from app.main import app

    served = [route for route in app.routes if isinstance(route, APIRoute) and "/gpu-reservations" in route.path]
    assert served
    for route in served:
        assert any(dep.call is space_deps.require_reservation_space for dep in route.dependant.dependencies), route.path


@pytest.mark.parametrize("method,path", [("POST", "/iam/gpu-quota-requests"), ("GET", "/iam/gpu-quota-requests")])
async def test_gpu_quota_request_routes_refuse_a_system_space_caller(method, path):
    app = _app(quota_request_routes.router, _principal("personal-domain", "personal"))
    response = await _call(app, method, path, json={})
    assert response.json() == {"detail": space_policy.UNAVAILABLE}


_ADMIN = _principal("legacy", "legacy")
_ROLE = {"project_id": "mine", "role_id": "r", "user_id": "u"}
_PROJECT_ROUTES = [
    (admin.router, "GET", "/gpu-quotas/{p}", {}),
    (admin.router, "PUT", "/gpu-quotas/{p}", {"json": {"gpu_type": "a100", "limit": 1}}),
    (admin.router, "DELETE", "/gpu-quotas/{p}/a100", {}),
    (admin_identity.router, "PUT", "/compute-policy/{p}", {"json": {"cores": 1}}),
    (admin_identity.router, "PUT", "/quotas/{p}", {"json": {"cores": 1}}),
    (admin_identity.router, "GET", "/projects/{p}/members", {}),
]


@pytest.mark.parametrize("router,method,path,kwargs", _PROJECT_ROUTES)
@pytest.mark.parametrize("project_id", RESTRICTED_PROJECTS)
async def test_administrators_cannot_manage_a_personal_project(router, method, path, kwargs, project_id):
    response = await _call(_app(router, _ADMIN), method, path.replace("{p}", project_id), **kwargs)
    assert (response.status_code, response.json()) == (403, {"detail": space_policy.UNAVAILABLE})


@pytest.mark.parametrize("path", ["/roles/assign", "/roles/assign-group"])
async def test_administrators_cannot_grant_roles_on_a_personal_project(path, monkeypatch):
    change = AsyncMock(return_value={})
    monkeypatch.setattr(admin_identity.identity_roles, "change_project_assignment", change)
    body = {**_ROLE, "group_id": "g"}
    response = await _call(_app(admin_identity.router, _ADMIN), "POST", path, json=body)
    assert response.json() == {"detail": space_policy.UNAVAILABLE}
    change.assert_not_awaited()
    response = await _call(_app(admin_identity.router, _ADMIN), "POST", path, json={**body, "project_id": "team"})
    assert response.status_code == 200
    change.assert_awaited_once()


_DOMAIN_ROUTES = [
    (domains.router, "GET", "/domains/{d}/members", {}),
    (compute_pools.router, "GET", "/admin/domains/{d}/compute-pool", {}),
    (compute_pools.router, "PUT", "/admin/domains/{d}/compute-pool", {"json": {"revision": 0, "limits": {}}}),
    (
        compute_pools.router,
        "PUT",
        "/admin/domains/{d}/compute-pool/projects/mine",
        {"json": {"revision": 0, "limits": {}}},
    ),
    (compute_pools.router, "DELETE", "/admin/domains/{d}/compute-pool/projects/mine?revision=0", {}),
    (domains.router, "GET", "/domains/{d}/monitoring", {}),
    (domains.router, "GET", "/domains/{d}/managers", {}),
    (domains.router, "PUT", "/domains/{d}/owner", {"json": {"user_id": "u"}}),
    (domains.router, "POST", "/domains/{d}/managers", {"json": {"user_id": "u", "role_id": "r"}}),
    (domains.router, "DELETE", "/domains/{d}/managers?user_id=u&role_id=r", {}),
    (vpn_reserved_ranges.router, "GET", "/admin/domains/{d}/vpn-reserved-ranges", {}),
    (
        vpn_reserved_ranges.router,
        "PUT",
        "/admin/domains/{d}/vpn-reserved-ranges",
        {"json": {"vpn_reserved_cidrs": [], "revision": 0}},
    ),
]


@pytest.mark.parametrize("router,method,path,kwargs", _DOMAIN_ROUTES)
@pytest.mark.parametrize("domain_id", RESTRICTED_DOMAINS)
async def test_administrators_cannot_manage_a_system_domain(router, method, path, kwargs, domain_id):
    response = await _call(_app(router, _ADMIN), method, path.replace("{d}", domain_id), **kwargs)
    assert (response.status_code, response.json()) == (403, {"detail": space_policy.UNAVAILABLE})


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/p/members"),
        ("GET", "/p/assignable-roles"),
        ("GET", "/p/eligible-users"),
        ("GET", "/p/ownership"),
        ("PUT", "/p/members/u/roles"),
        ("DELETE", "/p/members/u"),
        ("GET", "/p/deletion-check"),
    ],
)
async def test_personal_owner_has_no_project_management(method, path, monkeypatch):
    from app.services import domain_scope

    ks = MagicMock()
    ks.projects.get.return_value = {"id": "p", "domain_id": "personal-domain", "enabled": True}
    ks.users.get.return_value = {"id": "u", "domain_id": "accounts-domain"}
    monkeypatch.setattr(project_service.keystone, "_get_admin_ks_client", lambda: ks)
    monkeypatch.setattr(project_service.backup_system_account, "assert_not_system_account", AsyncMock())
    monkeypatch.setattr(domain_scope, "domain_context", lambda *_a, **_k: {"domain_kind": "personal"})
    principal = _principal("personal-domain", "personal")
    app = _app(project_routes.router, principal, "/projects")
    body = {"json": {"role_ids": []}} if method == "PUT" else {}
    response = await _call(app, method, "/projects" + path, **body)
    assert (response.status_code, response.json()) == (403, {"detail": space_policy.UNAVAILABLE})


async def test_nobody_creates_a_personal_project_by_hand(monkeypatch):
    from app.services import domain_scope

    monkeypatch.setattr(domain_scope, "resolve_domain", lambda *_a, **_k: {"id": "personal-domain", "kind": "personal"})
    monkeypatch.setattr(project_service.backup_system_account, "assert_not_system_account", AsyncMock())
    create = AsyncMock()
    monkeypatch.setattr(account_spaces, "create_personal_project", create)
    app = _app(project_routes.router, _principal("personal-domain", "personal"), "/projects")
    response = await _call(app, "POST", "/projects", json={"domain_id": "personal-domain"})
    assert (response.status_code, response.json()) == (403, {"detail": space_policy.UNAVAILABLE})
    create.assert_not_awaited()


@pytest.mark.parametrize("domain_id", ["personal-domain", "accounts-domain", "unreadable"])
async def test_every_mcp_reservation_handler_and_preview_refuses_a_system_or_unknown_workspace(domain_id):
    from contextlib import asynccontextmanager
    from datetime import UTC, datetime, timedelta

    from app.services.mcp_control_plane import tools_reservations

    @asynccontextmanager
    async def connection():
        yield SimpleNamespace(_afterglow_domain_id=domain_id, _afterglow_username="u", _afterglow_roles=["member"])

    context = SimpleNamespace(user_id="u", project_id="mine", openstack_connection=connection)
    code = space_policy.UNKNOWN if domain_id == "unreadable" else space_policy.UNAVAILABLE
    assert len(tools_reservations.ENTRIES) == 8
    names = {entry.name for entry in tools_reservations.ENTRIES}
    assert {"afterglow_reservation_key_add", "afterglow_reservation_finish"} <= names
    now = datetime.now(UTC)
    # Only the availability handler computes its time window before it scopes the caller.
    args = SimpleNamespace(starts_at=now, ends_at=now + timedelta(hours=1))
    for entry in tools_reservations.ENTRIES:
        for handler in filter(None, (entry.handler, entry.preview_builder)):
            with pytest.raises(ValueError, match=code):
                await handler(context, args)


@pytest.mark.parametrize(
    "domain_id,claims", [("personal-domain", False), (PINNED_PERSONAL, False), ("org", True), ("legacy", True)]
)
async def test_worker_never_starts_a_booking_of_a_system_space(domain_id, claims, monkeypatch):
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    row = SimpleNamespace(
        reservation_id="r",
        status="scheduled",
        domain_id=domain_id,
        starts_at=now.replace(tzinfo=None),
        ends_at=(now + timedelta(hours=1)).replace(tzinfo=None),
    )
    transition = AsyncMock(return_value=None)
    monkeypatch.setattr(gpu_reservations, "_transition", transition)
    await gpu_reservations._advance_reservation(row, now)
    assert transition.await_count == (1 if claims else 0)


@pytest.mark.parametrize(
    "domain_id,allowed",
    [("org", True), ("legacy", True), ("accounts-domain", False), ("personal-domain", False), ("unreadable", False)],
)
async def test_deferred_work_requires_a_current_ordinary_space(domain_id, allowed):
    assert await space_policy.allows_deferred_work(domain_id) is allowed


@pytest.mark.parametrize("status", ["preempting", "provisioning", "starting", "unknown"])
async def test_worker_does_not_resume_in_flight_personal_reservation(status, monkeypatch):
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    row = SimpleNamespace(
        domain_id="personal-domain", status=status, ends_at=gpu_reservations._db_time(now + timedelta(hours=1))
    )
    reconcile = AsyncMock()
    preempt = AsyncMock()
    monkeypatch.setattr(gpu_reservations, "_reconcile_instance", reconcile)
    monkeypatch.setattr(gpu_reservations, "_preempt_previous_reservation", preempt)
    await gpu_reservations._advance_reservation(row, now)
    reconcile.assert_not_awaited()
    preempt.assert_not_awaited()


@pytest.mark.parametrize("domain_id", ["personal-domain", "accounts-domain"])
@pytest.mark.parametrize(
    "method,suffix,body",
    [
        ("GET", "invite-options", None),
        ("POST", "members", {"user_id": "u", "access": "member"}),
        ("POST", "default", {"creator_id": "u"}),
        ("PATCH", "", {"description": "new"}),
    ],
)
async def test_domain_administration_rejected_for_system_domains(domain_id, method, suffix, body):
    path = f"/domains/{domain_id}" + (f"/{suffix}" if suffix else "")
    response = await _call(_app(domains.router, _ADMIN), method, path, json=body)
    assert (response.status_code, response.json()) == (403, {"detail": space_policy.UNAVAILABLE})


@pytest.mark.parametrize("domain_id", ["personal-domain", "accounts-domain", "unreadable"])
async def test_resident_end_cannot_open_new_post_booking_access(domain_id, monkeypatch):
    from datetime import UTC, datetime

    from app.services import gpu_resident

    read = AsyncMock()
    monkeypatch.setattr(gpu_resident, "_read_resident", read)
    assert (
        await gpu_resident._ask_post_access(SimpleNamespace(domain_id=domain_id), datetime.now(UTC))
        == space_policy.UNAVAILABLE
    )
    read.assert_not_awaited()
