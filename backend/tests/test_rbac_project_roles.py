"""Project RBAC: current authority, stale token claims, and reader mutation gates."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from app.api.deps import get_caller_project_permissions, get_os_conn, get_token_info, require_project_write
from app.main import app
from app.services import keystone
from tests.conftest import make_token_info


@pytest.fixture
def project_authority(monkeypatch):
    """Model provider role IDs, not permission responses or token-derived authority."""
    state = SimpleNamespace(roles=["member"], project_id="test-project-123", failure=None)
    catalog = [{"id": "role-" + name, "name": name} for name in ("admin", "manager", "member", "reader")]

    def assignments(**query):
        assert query == {"project": state.project_id, "effective": True}
        if state.failure is not None:
            raise state.failure
        return [
            {
                "user": {"id": "test-user-123"},
                "role": {"id": "role-" + name},
                "scope": {"project": {"id": state.project_id}},
            }
            for name in state.roles
        ]

    state.assignments = MagicMock(side_effect=assignments)
    ks = SimpleNamespace(
        roles=SimpleNamespace(list=lambda: catalog),
        inference_rules=SimpleNamespace(list_inference_roles=lambda: []),
        role_assignments=SimpleNamespace(list=state.assignments),
        projects=SimpleNamespace(
            get=lambda project_id: SimpleNamespace(id=project_id, domain_id="default", enabled=True)
        ),
    )
    monkeypatch.setattr(keystone, "_get_admin_ks_client", lambda: ks)

    # These tests exercise current project-role authority. Native service action
    # capabilities are a separate boundary and must not contact the real cloud.
    async def unavailable_capabilities(service, token_info):
        raise HTTPException(503, "synthetic native policy unavailable")

    monkeypatch.setattr("app.services.service_proxy.get_policy_capabilities", unavailable_capabilities)
    return state


def test_require_project_write_direct():
    # 1. member 권한 -> 성공
    token_member = make_token_info(roles=["member"])
    assert require_project_write(token_member) == token_member

    # 2. admin 권한 -> 성공
    token_admin = make_token_info(roles=["admin"])
    assert require_project_write(token_admin) == token_admin

    # 3. system_admin 플래그 -> role 상관없이 성공
    token_sys_admin = make_token_info(roles=["reader"], is_system_admin=True)
    assert require_project_write(token_sys_admin) == token_sys_admin

    # 4. reader 단독 권한 -> 403 차단
    token_reader = make_token_info(roles=["reader"])
    with pytest.raises(HTTPException) as exc_info:
        require_project_write(token_reader)
    assert exc_info.value.status_code == 403
    assert "읽기 전용(reader)" in exc_info.value.detail

    # 5. 역할 없음 (빈 리스트) -> 403 차단
    token_empty = dict(token_reader)
    token_empty["roles"] = []
    with pytest.raises(HTTPException) as exc_info:
        require_project_write(token_empty)
    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("current_role,stale_role,can_write", [("reader", "member", False), ("member", "reader", True)])
async def test_get_caller_project_permissions_direct(project_authority, current_role, stale_role, can_write):
    project_authority.roles = [current_role]
    info = make_token_info(roles=[stale_role])
    permissions = await get_caller_project_permissions(token_info=info)
    assert permissions["roles"] == [current_role]
    assert permissions["can_read"] is True
    assert permissions["can_write"] is can_write
    assert permissions["is_reader"] is (not can_write)
    assert permissions["is_system_admin"] is False
    assert permissions["is_manager"] is False
    assert permissions["is_owner"] is False
    assert info["roles"] == [stale_role]
    project_authority.assignments.assert_called_once_with(project=info["project_id"], effective=True)


@pytest.mark.asyncio
async def test_permissions_resolve_explicit_target_not_token_project(project_authority):
    project_authority.project_id = "target-project"
    project_authority.roles = ["reader"]
    info = make_token_info(roles=["admin"])
    permissions = await get_caller_project_permissions(project_id="target-project", token_info=info)
    assert permissions["project_id"] == "target-project"
    assert permissions["can_write"] is False
    project_authority.assignments.assert_called_once_with(project="target-project", effective=True)


@pytest.mark.asyncio
async def test_permissions_refresh_after_role_revocation(client, project_authority):
    before = await client.get("/api/v1/projects/current/permissions")
    assert before.status_code == 200
    assert before.json()["can_write"] is True
    project_authority.roles = ["reader"]
    after = await client.get("/api/v1/projects/current/permissions")
    assert after.status_code == 200
    assert after.json()["roles"] == ["reader"]
    assert after.json()["can_write"] is False
    assert project_authority.assignments.call_count == 2


@pytest.mark.asyncio
async def test_permissions_provider_outage_never_falls_back_to_token(client, project_authority):
    project_authority.failure = RuntimeError("synthetic authority outage")
    response = await client.get("/api/v1/projects/current/permissions")
    assert response.status_code == 503
    assert "can_write" not in response.json()
    project_authority.assignments.assert_called_once_with(project="test-project-123", effective=True)


@pytest.fixture
async def reader_client(mock_conn, project_authority):
    """Reader client with matching current provider authority."""
    project_authority.roles = ["reader"]

    async def override_get_os_conn():
        yield mock_conn

    async def override_get_token_info():
        return make_token_info(roles=["reader"], is_system_admin=False)

    app.dependency_overrides[get_os_conn] = override_get_os_conn
    app.dependency_overrides[get_token_info] = override_get_token_info
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": "Bearer test-token", "X-Project-Id": "test-project-123"},
    ) as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_api_get_current_permissions_reader(reader_client):
    """GET /api/v1/projects/current/permissions endpoint reader 테스트."""
    resp = await reader_client.get("/api/v1/projects/current/permissions")
    assert resp.status_code == 200
    data = resp.json()
    assert data["can_read"] is True
    assert data["can_write"] is False
    assert data["is_reader"] is True
    assert "reader" in data["roles"]


@pytest.mark.asyncio
async def test_api_get_current_permissions_member(client, project_authority):
    """GET /api/v1/projects/current/permissions endpoint member 테스트."""
    resp = await client.get("/api/v1/projects/current/permissions")
    assert resp.status_code == 200
    data = resp.json()
    assert data["can_read"] is True
    assert data["can_write"] is True
    assert data["is_reader"] is False
    assert "member" in data["roles"]


@pytest.mark.asyncio
async def test_api_keypairs_mutation_blocked_for_reader(reader_client, mock_conn):
    """reader 역할 사용자의 키페어 생성/삭제 차단 검증."""
    # 1. 생성 시도 -> 403 차단
    resp_create = await reader_client.post(
        "/api/v1/keypairs",
        json={"name": "test-key", "public_key": "ssh-rsa AAAA..."},
    )
    assert resp_create.status_code == 403
    assert "읽기 전용" in resp_create.json()["detail"]

    # 2. 삭제 시도 -> 403 차단
    resp_delete = await reader_client.delete("/api/v1/keypairs/test-key")
    assert resp_delete.status_code == 403
    assert "읽기 전용" in resp_delete.json()["detail"]

    # 3. 조회 시도 -> 정상 허용 (200)
    async def _mock_cached(key, ttl, fn, **kw):
        return fn()

    with (
        patch("app.api.compute.keypairs.nova.list_keypairs", return_value=[]),
        patch("app.api.compute.keypairs.cached_call", new=_mock_cached),
    ):
        resp_list = await reader_client.get("/api/v1/keypairs")
    assert resp_list.status_code == 200


@pytest.mark.asyncio
async def test_api_volumes_mutation_blocked_for_reader(reader_client):
    """reader 역할 사용자의 볼륨 생성/삭제 차단 검증."""
    # 생성 시도 -> 403 차단
    resp_create = await reader_client.post(
        "/api/v1/volumes",
        json={"name": "test-vol", "size_gb": 10},
    )
    assert resp_create.status_code == 403
    assert "읽기 전용" in resp_create.json()["detail"]

    # 삭제 시도 -> 403 차단
    resp_delete = await reader_client.delete("/api/v1/volumes/vol-123")
    assert resp_delete.status_code == 403
    assert "읽기 전용" in resp_delete.json()["detail"]


@pytest.mark.asyncio
async def test_api_instances_mutation_blocked_for_reader(reader_client):
    """reader 역할 사용자의 인스턴스 생성/삭제/액션 차단 검증."""
    # 생성 시도 -> 403 차단
    resp_create = await reader_client.post(
        "/api/v1/instances",
        json={
            "name": "test-vm",
            "flavor_id": "f-1",
            "image_id": "img-1",
            "network_id": "net-1",
        },
    )
    assert resp_create.status_code == 403
    assert "읽기 전용" in resp_create.json()["detail"]

    # 삭제 시도 -> 403 차단
    resp_delete = await reader_client.delete("/api/v1/instances/inst-123")
    assert resp_delete.status_code == 403
    assert "읽기 전용" in resp_delete.json()["detail"]

    # 액션 시도 -> 403 차단
    resp_start = await reader_client.post("/api/v1/instances/inst-123/start")
    assert resp_start.status_code == 403
    assert "읽기 전용" in resp_start.json()["detail"]


@pytest.mark.asyncio
async def test_slow_native_policy_is_bounded_then_read_alone(client, project_authority, monkeypatch):
    """A slow service no longer holds back the snapshot; the client re-reads just that service."""
    import asyncio

    from app.services import service_authorization, service_proxy

    monkeypatch.setattr(
        service_authorization,
        "service_policy_availability",
        lambda: {"lumen": True, "drover": False, "waygate": True, "palimpsest": False},
    )
    monkeypatch.setattr("app.api.deps.BROWSER_POLICY_TIMEOUT_SECONDS", 0.05)
    release = asyncio.Event()

    async def policy(service, token_info, *, timeout=None):
        if service == "waygate":
            await release.wait()
        return {"capabilities": [f"{service}-inventory_reader"]}

    monkeypatch.setattr(service_proxy, "get_policy_capabilities", policy)
    first = (await client.get("/api/v1/projects/current/permissions")).json()
    assert first["service_permissions"]["lumen"] == ["lumen-inventory_reader"]
    assert first["service_permission_errors"]["waygate"] == "policy_timeout"
    assert "lumen" not in first["service_permission_errors"]

    release.set()
    again = await client.get("/api/v1/projects/current/permissions", params={"services": "waygate"})
    assert again.status_code == 200
    assert again.json()["service_permissions"]["waygate"] == ["waygate-inventory_reader"]
    assert "waygate" not in again.json()["service_permission_errors"]
    unknown = await client.get("/api/v1/projects/current/permissions", params={"services": "waygate,nope"})
    assert unknown.status_code == 422


@pytest.mark.asyncio
async def test_page_services_first_defers_other_policies_without_reading_them(client, project_authority, monkeypatch):
    """The chat page reads only Lumen first; other configured services are deferred, not denied."""
    from app.services import service_authorization, service_proxy

    monkeypatch.setattr(
        service_authorization,
        "service_policy_availability",
        lambda: {"lumen": True, "drover": True, "waygate": True, "palimpsest": False},
    )
    read = []

    async def policy(service, token_info, *, timeout=None):
        read.append(service)
        return {"capabilities": [f"{service}-inventory_reader"]}

    monkeypatch.setattr(service_proxy, "get_policy_capabilities", policy)
    first = await client.get("/api/v1/projects/current/permissions", params={"first": "lumen"})
    assert first.status_code == 200
    body = first.json()
    assert read == ["lumen"]
    assert body["service_permissions"] == {"lumen": ["lumen-inventory_reader"]}
    assert body["service_permission_errors"] == {
        "drover": "policy_deferred",
        "waygate": "policy_deferred",
        "palimpsest": "service_disabled",
    }

    rest = (await client.get("/api/v1/projects/current/permissions", params={"services": "drover,waygate"})).json()
    assert rest["service_permissions"] == {
        "drover": ["drover-inventory_reader"],
        "waygate": ["waygate-inventory_reader"],
    }
    assert "drover" not in rest["service_permission_errors"] and "waygate" not in rest["service_permission_errors"]

    both = await client.get("/api/v1/projects/current/permissions", params={"first": "lumen", "services": "waygate"})
    assert both.status_code == 422
    assert (await client.get("/api/v1/projects/current/permissions", params={"first": "nope"})).status_code == 422
