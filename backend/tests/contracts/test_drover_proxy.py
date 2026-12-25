"""Afterglow compatibility contracts for the extracted Drover service."""

import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import Request
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient, ByteStream, MockTransport, ReadError, Response

from app.api.deps import get_token_info, require_admin
from app.main import app
from tests.admin_gate import synthetic_verified_admin


@pytest.fixture
async def api_client():
    app.dependency_overrides[require_admin] = synthetic_verified_admin
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.pop(get_token_info, None)
    app.dependency_overrides.pop(require_admin, None)


async def _member(request: Request) -> dict:
    token_info = {
        "token": "caller-token",
        "project_id": "project-1",
        "user_id": "user-1",
        "username": "user",
        "roles": ["member"],
        "domain_id": "default",
        "is_system_admin": False,
    }
    request.state.token_info = token_info
    return token_info


async def _admin(request: Request) -> dict:
    token_info = await _member(request)
    token_info["roles"] = ["admin"]
    token_info["is_system_admin"] = True
    return token_info


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,path,upstream_path,body",
    [
        ("get", "/api/v1/k3s/clusters", "/v1/clusters", None),
        ("post", "/api/v1/k3s/clusters", "/v1/clusters", {"name": "cluster"}),
        ("patch", "/api/v1/k3s/clusters/cluster-1/scale", "/v1/clusters/cluster-1/scale", {"agent_count": 2}),
        ("delete", "/api/v1/k3s/clusters/cluster-1", "/v1/clusters/cluster-1", None),
        ("get", "/api/v1/k3s/cluster-templates", "/v1/cluster-templates", None),
        ("get", "/api/v1/k3s/application-templates", "/v1/application-templates", None),
        ("get", "/api/v1/k3s/application-templates/app", "/v1/application-templates/app", None),
        ("get", "/api/v1/k3s/clusters/c/applications/app", "/v1/clusters/c/applications/app", None),
        ("post", "/api/v1/k3s/clusters/c/applications/app/retry", "/v1/clusters/c/applications/app/retry", None),
        ("delete", "/api/v1/k3s/clusters/c/applications/app", "/v1/clusters/c/applications/app", None),
    ],
)
async def test_tenant_routes_proxy_to_drover(api_client, method, path, upstream_path, body):
    app.dependency_overrides[get_token_info] = _member
    forwarded = JSONResponse(status_code=207, content={"forwarded": True})
    with patch("app.api.drover.proxy.proxy", new=AsyncMock(return_value=forwarded)) as proxy_call:
        call = getattr(api_client, method)
        response = await (call(path, json=body) if body is not None else call(path))

    assert response.status_code == 207
    assert proxy_call.await_args.args[0] == "drover"
    assert proxy_call.await_args.args[2] == upstream_path
    assert proxy_call.await_args.args[1].state.token_info["project_id"] == "project-1"


@pytest.mark.asyncio
async def test_tenant_proxy_requires_authentication(api_client):
    with patch("app.api.drover.proxy.proxy", new=AsyncMock()) as proxy_call:
        response = await api_client.get("/api/v1/k3s/clusters")

    assert response.status_code == 401
    proxy_call.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,path,upstream_path",
    [
        ("get", "/api/v1/admin/k3s-clusters", "/v1/admin/clusters"),
        ("get", "/api/v1/admin/k3s-clusters/cluster-1/kubeconfig", "/v1/admin/clusters/cluster-1/kubeconfig"),
        ("post", "/api/v1/admin/k3s-clusters/cluster-1/delete-async", "/v1/admin/clusters/cluster-1/delete-async"),
        ("get", "/api/v1/admin/k3s-cluster-templates", "/v1/admin/cluster-templates"),
    ],
)
async def test_admin_routes_preserve_paths_and_system_admin_gate(api_client, method, path, upstream_path):
    app.dependency_overrides[get_token_info] = _admin
    forwarded = JSONResponse(status_code=206, content={"admin": True})
    with patch("app.api.drover.admin.proxy", new=AsyncMock(return_value=forwarded)) as proxy_call:
        response = await getattr(api_client, method)(path)

    assert response.status_code == 206
    assert proxy_call.await_args.args[0] == "drover"
    assert proxy_call.await_args.args[2] == upstream_path

    app.dependency_overrides[get_token_info] = _member
    with patch("app.api.drover.admin.proxy", new=AsyncMock()) as denied_call:
        denied = await api_client.get("/api/v1/admin/k3s-clusters")
    assert denied.status_code == 403
    denied_call.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/v1/k3s/callback", "/api/k3s/callback"])
async def test_baked_callback_proxies_without_browser_auth(api_client, path):
    forwarded = JSONResponse(status_code=202, content={"accepted": True})
    with patch("app.api.drover.callback.proxy_passthrough", new=AsyncMock(return_value=forwarded)) as proxy_call:
        response = await api_client.post(
            path,
            json={"token": "one-time-token"},
            headers={"Authorization": "Bearer callback-token"},
        )

    assert response.status_code == 202
    assert proxy_call.await_args.args[0] == "drover"
    assert proxy_call.await_args.args[2] == "/v1/callback"
    assert proxy_call.await_args.args[1].headers["authorization"] == "Bearer callback-token"


@pytest.mark.asyncio
@pytest.mark.parametrize("create", [False, True])
@pytest.mark.parametrize("transport_error", [False, True])
async def test_application_input_not_echoed_logged_or_audited(api_client, caplog, create, transport_error):
    app.dependency_overrides[get_token_info] = _member
    marker = "test-input-do-not-disclose"
    inputs = {"github_app_private_key": marker}
    body = (
        {"name": "cluster", "application_template": {"id": "github-actions", "inputs": inputs}}
        if create
        else {"inputs": inputs}
    )
    path = "/clusters/async" if create else "/clusters/c/applications/github-actions"

    def upstream(request):
        assert request.url.path == f"/v1{path}"
        assert marker.encode() in request.content
        if transport_error:
            raise ReadError(marker)
        return Response(422, json={"detail": [{"input": marker}]}, headers={"X-Upstream-Error": marker})

    with (
        patch("app.services.service_authorization.current_service_principal", new=AsyncMock(return_value={})),
        patch("app.services.service_proxy._get_internal_endpoint", return_value="https://drover.test"),
        patch(
            "app.services.service_proxy.httpx.AsyncClient", return_value=AsyncClient(transport=MockTransport(upstream))
        ),
        patch("app.main._record_activity", new_callable=AsyncMock) as record,
        patch("app.main._record_request_observations", new_callable=AsyncMock) as batch,
    ):
        failure = await api_client.post(f"/api/v1/k3s{path}", json=body)

    assert failure.status_code == (503 if transport_error else 422)
    if not transport_error:
        assert failure.json() == {"detail": "application_request_failed"}
        assert failure.headers["cache-control"] == "no-store"
    assert marker not in failure.text
    assert marker not in str(failure.headers)
    assert marker not in caplog.text
    assert record.await_count + batch.await_count == 1
    observations = [record.await_args.kwargs] if record.await_args else batch.await_args.args[0]
    assert marker not in str(observations)
    assert all(entry["error_message"] is None for entry in observations)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,path",
    [
        ("post", "/application-templates"),
        ("get", "/application-templates/app/extra"),
        ("patch", "/clusters/c/applications/app"),
        ("get", "/clusters/c/applications/app/retry"),
    ],
)
async def test_application_allowlist_rejects_unknown_browser_operations(api_client, method, path):
    app.dependency_overrides[get_token_info] = _member
    with (
        patch("app.services.service_authorization.current_service_principal", new=AsyncMock(return_value={})),
        patch("app.services.service_proxy._get_internal_endpoint") as discover,
    ):
        response = await getattr(api_client, method)(f"/api/v1/k3s{path}")
    assert response.status_code == 404
    discover.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["", "?delete_data=true", "?delete_data=false"])
async def test_application_removal_forwards_only_the_data_confirmation(api_client, query):
    app.dependency_overrides[get_token_info] = _member
    seen = []

    def upstream(outgoing):
        seen.append((outgoing.method, outgoing.url.path, outgoing.url.query.decode()))
        return Response(202, json={"state": "REMOVING", "step": "queued", "error_code": None})

    with (
        patch("app.services.service_authorization.current_service_principal", new=AsyncMock(return_value={})),
        patch("app.services.service_proxy._get_internal_endpoint", return_value="https://drover.test"),
        patch(
            "app.services.service_proxy.httpx.AsyncClient", return_value=AsyncClient(transport=MockTransport(upstream))
        ),
    ):
        response = await api_client.delete(f"/api/v1/k3s/clusters/c/applications/slurm{query}")
    assert response.status_code == 202
    assert seen == [("DELETE", "/v1/clusters/c/applications/slurm", query.removeprefix("?"))]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,path",
    [
        ("delete", "/clusters/c/applications/app?delete_data=1"),
        ("delete", "/clusters/c/applications/app?delete_data=false&delete_data=true"),
        ("delete", "/clusters/c/applications/app?delete_data=true&force=true"),
        ("get", "/clusters/c/applications/app?delete_data=true"),
        ("post", "/clusters/c/applications/app/retry?delete_data=true"),
        ("get", "/application-templates?all=true"),
    ],
)
async def test_application_routes_reject_other_queries(api_client, method, path):
    app.dependency_overrides[get_token_info] = _member
    with (
        patch("app.services.service_authorization.current_service_principal", new=AsyncMock(return_value={})),
        patch("app.services.service_proxy._get_internal_endpoint") as discover,
    ):
        response = await getattr(api_client, method)(f"/api/v1/k3s{path}")
    assert response.status_code == 400
    discover.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 409])
@pytest.mark.parametrize(
    "code",
    [
        "application_data_present",
        "application_external_custom_resources",
        "chart_checksum_mismatch",
        "chart_download_failed",
    ],
)
async def test_application_worker_error_codes_reach_the_browser(api_client, code, status):
    app.dependency_overrides[get_token_info] = _member
    body = {"detail": code}
    if status == 200:
        body = {"state": "FAILED", "step": "check_user_data", "error_code": code}
    # The proxy relays unread upstream bytes, so the mock must not preload its body.
    transport = MockTransport(lambda _: Response(status, stream=ByteStream(json.dumps(body).encode())))
    with (
        patch("app.services.service_authorization.current_service_principal", new=AsyncMock(return_value={})),
        patch("app.services.service_proxy._get_internal_endpoint", return_value="https://drover.test"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=AsyncClient(transport=transport)),
    ):
        response = await api_client.get("/api/v1/k3s/clusters/c/applications/app")
    assert response.status_code == status
    assert response.json() == body
    assert response.headers["cache-control"] == "no-store"
