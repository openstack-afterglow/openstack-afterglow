"""Browser proxy routing, authority and private response boundaries."""

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.api.deps import get_token_info
from app.api.lumen import proxy as proxy_module
from app.services import service_proxy
from app.services.service_authorization import project_service


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["assets/asset-a/download-link", "runs/run-a/sources/source-a"])
@pytest.mark.parametrize("denied", [False, True])
async def test_private_source_response_overrides_cache_policy(monkeypatch, path, denied):
    app = FastAPI()
    app.include_router(proxy_module.router, prefix="/api/v1/chat")

    async def principal(request: Request):
        if denied:
            raise HTTPException(status_code=403, detail="Current project permission was revoked")
        request.state.token_info = {"user_id": "user-a", "project_id": "project-a"}
        return request.state.token_info

    async def upstream(*args, **kwargs):
        return JSONResponse({"title": "Private project source"}, headers={"Cache-Control": "public, max-age=3600"})

    app.dependency_overrides[get_token_info] = principal
    monkeypatch.setattr(proxy_module, "proxy", upstream)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://app.example") as client:
        response = await client.get(f"/api/v1/chat/{path}")
    assert response.status_code == (403 if denied else 200)
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"


@pytest.fixture
def skill_directory_proxy(monkeypatch):
    app = FastAPI()
    app.include_router(proxy_module.router, prefix="/api/v1/chat")
    forwarded = []

    async def principal(request: Request):
        request.state.token_info = {
            "token": "caller-token",
            "user_id": "user-a",
            "project_id": "project-a",
            "is_system_admin": request.headers.get("x-test-role") == "admin",
        }
        return request.state.token_info

    async def access(*args, **kwargs):
        return {"roles": ["member", "manager"]}

    async def verify_admin(info):
        info["_live_system_admin"] = True

    async def forward(service, request, path, *, headers, **kwargs):
        forwarded.append((service, request.method, path, dict(request.query_params), headers["x-auth-token"]))
        return JSONResponse({"ok": True}, headers={"Cache-Control": "public, max-age=60"})

    app.dependency_overrides[get_token_info] = principal
    monkeypatch.setattr(project_service, "get_project_access", access)
    monkeypatch.setattr(deps, "require_admin", verify_admin)
    monkeypatch.setattr(service_proxy, "_get_internal_endpoint", lambda *args: "https://lumen.example")
    monkeypatch.setattr(service_proxy, "_forward", forward)
    return app, forwarded


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "method", "admin"),
    [
        ("skills/directory/status", "GET", False),
        ("skills/directory/search", "GET", False),
        ("skills/directory/resolve", "GET", False),
        ("skills/directory/preview", "GET", False),
        ("skills/directory/import", "POST", False),
        ("admin/skills/directory/import", "POST", True),
    ],
)
async def test_skill_directory_proxy_exact_routes(skill_directory_proxy, path, method, admin):
    app, forwarded = skill_directory_proxy
    headers = {"x-test-role": "admin"} if admin else {}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://app.example") as client:
        url = f"/api/v1/chat/{path}"
        allowed = await client.request(method, url, params={"source": "owner/repo"}, headers=headers)
        for refused_method in {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"} - {method}:
            refused = await client.request(refused_method, url, headers=headers)
            assert refused.status_code == 405
            assert refused.headers["allow"] == method
            assert refused.headers["cache-control"] == "no-store"

    assert allowed.status_code == 200
    assert allowed.headers["cache-control"] == "no-store"
    assert forwarded == [("lumen", method, f"/v1/{path}", {"source": "owner/repo"}, "caller-token")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "method", "status"),
    [
        ("skills/directory", "GET", 404),
        ("skills/directory/preview/extra", "GET", 404),
        ("skills/directory/unknown", "POST", 404),
        ("admin/skills/directory/search", "GET", 404),
        ("admin/skills/directory/import", "POST", 403),
    ],
)
async def test_skill_directory_proxy_denials_do_not_forward(skill_directory_proxy, path, method, status):
    app, forwarded = skill_directory_proxy
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://app.example") as client:
        refused = await client.request(method, f"/api/v1/chat/{path}")
    assert refused.status_code == status
    assert refused.headers["cache-control"] == "no-store"
    assert forwarded == []
