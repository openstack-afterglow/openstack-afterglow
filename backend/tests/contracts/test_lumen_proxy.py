"""Lumen transport contracts with synthetic native identity and upstream I/O.

Project membership is synthetic; native account/home/token/system-grant and
service action guards remain live for administrator transport cases.
"""

import asyncio
import gzip
import importlib.util
import json
import tomllib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request
from httpx import ASGITransport, AsyncClient, Headers
from httpx import Request as HttpxRequest
from httpx import Response as HttpxResponse

from app.api.deps import get_token_info
from app.api.lumen import register_lumen
from app.main import app
from app.services.service_proxy import proxy, proxy_passthrough


@pytest.fixture(autouse=True)
def current_access(monkeypatch):
    """Current native project membership, not stale token-role authority."""
    access = {"roles": ["member"]}

    async def get_project_access(project_id, user_id):
        assert (project_id, user_id) == ("project-1", "user-1")
        return access

    monkeypatch.setattr("app.services.project_service.get_project_access", get_project_access)
    return access


@pytest.fixture
def current_system_admin(auth_directory, native_auth):
    native_auth.user_id = "user-1"
    native_auth.token = "caller-token"
    auth_directory.users["user-1"]["domain_id"] = "default"
    auth_directory.projects["project-1"] = {
        "id": "project-1",
        "name": "Project",
        "domain_id": "default",
        "enabled": True,
    }
    auth_directory.assignments.append(
        {"user": {"id": "user-1"}, "role": {"id": "admin-role"}, "scope": {"system": {"all": True}}}
    )
    auth_directory.grants["user-1"] = ["project-1"]


@pytest.fixture
async def api_client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.pop(get_token_info, None)


@pytest.fixture
def decisions_policy():
    with patch(
        "app.api.lumen.proxy.get_policy_capabilities",
        new_callable=AsyncMock,
        return_value={"capabilities": ["lumen-chat_user"]},
    ) as policy:
        yield policy


async def _authenticated(request: Request) -> dict:
    token_info = {
        "token": "caller-token",
        "project_id": "project-1",
        "user_id": "user-1",
        "username": "user",
        "domain_id": "default",
        "identity_domain_id": "default",
        "roles": ["member"],
    }
    request.state.token_info = token_info
    request.state.user_id = token_info["user_id"]
    return token_info


async def _authenticated_system_admin(request: Request) -> dict:
    """Supply the candidate flag; the real guard still revalidates native authority."""
    token_info = await _authenticated(request)
    token_info["is_system_admin"] = True
    return token_info


def _make_dummy_request(
    path: str = "/api/v1/chat/conversations",
    method: str = "GET",
    headers: dict[str, str] | None = None,
    query: str = "",
) -> Request:
    raw_headers = []
    if headers:
        for k, v in headers.items():
            raw_headers.append((k.lower().encode("latin-1"), v.encode("latin-1")))

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": raw_headers,
        "query_string": query.encode("latin-1"),
        "client": ("203.0.113.19", 54321),
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    return Request(scope, receive)


def test_lumen_feature_gate_routes_inclusion():
    enabled_app = FastAPI()
    enabled_settings = SimpleNamespace(service_chat_enabled=True)
    assert register_lumen(enabled_app, enabled_settings) is True
    enabled_paths = {getattr(r, "path", "") for r in enabled_app.routes}
    assert "/api/v1/chat/mcp-oauth/callback" in enabled_paths
    assert "/api/v1/chat/{path:path}" in enabled_paths

    disabled_app = FastAPI()
    disabled_settings = SimpleNamespace(service_chat_enabled=False)
    assert register_lumen(disabled_app, disabled_settings) is False
    disabled_paths = {getattr(r, "path", "") for r in disabled_app.routes}
    assert not any(p.startswith("/api/v1/chat") for p in disabled_paths)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path", "upstream_path", "request_body", "response_body", "response_type"),
    [
        (
            "POST",
            "audio/speech",
            "/v1/chat/audio/speech",
            b'{"model_id":"12","model_row_id":12,"input":"hello","voice":"alloy"}',
            b"\x00\xffID3\x01\x80",
            "audio/mpeg",
        ),
        (
            "POST",
            "audio/transcriptions",
            "/v1/chat/audio/transcriptions",
            b'{"model_row_id":23,"input_asset_id":"f6d18ec7-c8d8-4db8-9bd7-2dceb0f0f68e"}',
            b'{"text":"hello"}',
            "application/json",
        ),
        (
            "POST",
            "images/generations",
            "/v1/chat/images/generations",
            b'{"model_row_id":34, "prompt":"A blue square"}',
            b'{"run_id":"image-run"}',
            "application/json",
        ),
        (
            "POST",
            "images/edits",
            "/v1/chat/images/edits",
            b'{"model_row_id":34,"input_asset_id":"f6d18ec7-c8d8-4db8-9bd7-2dceb0f0f68e","prompt":"Make it red"}',
            b'{"run_id":"image-run"}',
            "application/json",
        ),
        (
            "POST",
            "temp-completions",
            "/v1/temp-completions",
            b'{"model_id":"configured-model","model_row_id":45,"parts":[{"type":"text","text":"hello"}]}',
            b'{"run_id":"chat-run"}',
            "application/json",
        ),
        (
            "POST",
            "conversations/42/runs/chat-run/retry",
            "/v1/conversations/42/runs/chat-run/retry",
            b'{"model_row_id":45}',
            b'{"run_id":"retried-run"}',
            "application/json",
        ),
        (
            "POST",
            "agents",
            "/v1/agents",
            b'{"name":"Agent","model_name":"configured-model","model_row_id":45}',
            b'{"id":1}',
            "application/json",
        ),
        (
            "PATCH",
            "agents/1",
            "/v1/agents/1",
            b'{"model_name":"configured-model","model_row_id":56}',
            b'{"id":1}',
            "application/json",
        ),
    ],
)
async def test_model_routes_preserve_bytes_types_and_caller_scope(
    api_client, method, path, upstream_path, request_body, response_body, response_type
):
    app.dependency_overrides[get_token_info] = _authenticated
    received = []

    async def handler(request):
        received.append((request.method, str(request.url), request.headers, await request.aread()))
        return HttpxResponse(
            200,
            headers={"content-type": response_type},
            stream=httpx.ByteStream(response_body),
        )

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.request(
            method,
            f"/api/v1/chat/{path}",
            content=request_body,
            headers={
                "content-type": "application/json",
                "authorization": "Bearer browser-jwt",
                "idempotency-key": "model-request-1",
            },
        )

    assert response.status_code == 200
    assert response.content == response_body
    assert response.headers["content-type"] == response_type
    forwarded_method, url, headers, body = received.pop()
    assert (forwarded_method, url, body) == (method, f"http://isolated.test{upstream_path}", request_body)
    assert headers["content-type"] == "application/json"
    assert headers["idempotency-key"] == "model-request-1"
    assert headers["x-auth-token"] == "caller-token"
    assert headers["x-project-id"] == "project-1"
    assert "authorization" not in headers


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path", "query", "body", "media_type", "reply"),
    [
        (
            "GET",
            "images/gallery",
            "?view=shared&limit=1&before=a%2Bb",
            b"",
            "application/json",
            b'{"items":[],"next":null}',
        ),
        ("GET", "images/gallery/run-1/assets/asset-1", "", b"", "image/png", b"\x89PNG\r\n\x1a\n"),
        ("PUT", "images/runs/run-1/share", "", b'{"shared":true}', "application/json", b'{"shared":true}'),
    ],
)
async def test_image_gallery_forwards_exact_wire_request(api_client, method, path, query, body, media_type, reply):
    app.dependency_overrides[get_token_info] = _authenticated
    received = []

    async def handler(request):
        received.append(request)
        assert await request.aread() == body
        return HttpxResponse(200, headers={"content-type": media_type}, stream=httpx.ByteStream(reply))

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.request(
            method, f"/api/v1/chat/{path}{query}", content=body, headers={"content-type": "application/json"}
        )

    assert (response.status_code, response.content) == (200, reply)
    assert response.headers["content-type"] == media_type
    assert response.headers["cache-control"] == "no-store"
    [sent] = received
    assert (sent.method, str(sent.url)) == (method, f"http://isolated.test/v1/chat/{path}{query}")
    assert sent.headers["x-auth-token"] == "caller-token"
    assert sent.headers["x-project-id"] == "project-1"


_PRIVATE_IMAGE = {
    "content-type": "image/webp",
    "cache-control": "private, max-age=3600",
    "etag": '"sha-thumb-v1"',
    "vary": "Authorization, X-Project-Id",
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "status", "upstream", "kept"),
    [
        ("images/gallery/run-1/assets/asset-1", 200, _PRIVATE_IMAGE, True),
        ("images/gallery/run-1/assets/asset-1", 304, _PRIVATE_IMAGE, True),
        # A rendition that could not be made yet, a public answer and errors stay uncached.
        ("images/gallery/run-1/assets/asset-1", 200, {"cache-control": "private, no-store"}, False),
        ("images/gallery/run-1/assets/asset-1", 200, {"cache-control": "public, max-age=3600"}, False),
        ("images/gallery/run-1/assets/asset-1", 404, _PRIVATE_IMAGE, False),
        # Only image bytes may be kept, never the listing.
        ("images/gallery", 200, _PRIVATE_IMAGE, False),
    ],
)
async def test_image_gallery_keeps_private_image_cache_and_revalidates(api_client, path, status, upstream, kept):
    app.dependency_overrides[get_token_info] = _authenticated
    received = []
    reply = b"" if status == 304 else b"RIFF-webp"

    async def handler(request):
        received.append(request)
        return HttpxResponse(status, headers=upstream, stream=httpx.ByteStream(reply))

    transport = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=transport),
    ):
        response = await api_client.get(
            f"/api/v1/chat/{path}?variant=thumb", headers={"if-none-match": '"sha-thumb-v1"'}
        )

    assert (response.status_code, response.content) == (status, reply)
    if kept:
        assert response.headers["cache-control"] == "private, max-age=3600"
        assert response.headers["etag"] == '"sha-thumb-v1"'
        assert response.headers["vary"].startswith("Authorization, X-Project-Id")
    else:
        assert response.headers["cache-control"] == "no-store"
    [sent] = received
    assert str(sent.url) == f"http://isolated.test/v1/chat/{path}?variant=thumb"
    assert sent.headers.get("if-none-match") == (None if path == "images/gallery" else '"sha-thumb-v1"')


@pytest.mark.asyncio
async def test_asset_download_forwards_the_cache_validator(api_client):
    app.dependency_overrides[get_token_info] = _authenticated
    received = []

    async def handler(request):
        received.append(request)
        return HttpxResponse(304, headers=_PRIVATE_IMAGE, stream=httpx.ByteStream(b""))

    transport = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=transport),
    ):
        response = await api_client.get(
            "/api/v1/chat/assets/asset-1/download?variant=preview", headers={"if-none-match": '"sha-thumb-v1"'}
        )

    assert response.status_code == 304
    assert response.headers["cache-control"] == "private, max-age=3600"
    [sent] = received
    assert str(sent.url) == "http://isolated.test/v1/assets/asset-1/download?variant=preview"
    assert sent.headers["if-none-match"] == '"sha-thumb-v1"'


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path", "status", "allow"),
    [
        ("POST", "images/gallery", 405, "GET"),
        ("HEAD", "images/gallery/run-1/assets/asset-1", 405, "GET"),
        ("GET", "images/runs/run-1/share", 405, "PUT"),
        ("GET", "images/gallery/run-1/assets", 404, None),
        ("GET", "images/gallery/run-1/assets/asset-1/extra", 404, None),
        ("PUT", "images/runs/run-1/share/other", 404, None),
        ("GET", "chat/images/gallery", 404, None),
    ],
)
async def test_image_gallery_does_not_forward_other_shapes_or_methods(api_client, method, path, status, allow):
    app.dependency_overrides[get_token_info] = _authenticated
    with patch("app.api.lumen.proxy.proxy", new=AsyncMock()) as forwarded:
        response = await api_client.request(method, f"/api/v1/chat/{path}")
    assert response.status_code == status
    assert response.headers.get("allow") == allow
    forwarded.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "images/gallery"), ("GET", "images/gallery/run-1/assets/asset-1"), ("PUT", "images/runs/run-1/share")],
)
async def test_image_gallery_requires_browser_session(api_client, method, path):
    with patch("app.api.lumen.proxy.proxy", new=AsyncMock()) as forwarded:
        response = await api_client.request(method, f"/api/v1/chat/{path}")
    assert response.status_code == 401
    assert response.headers["cache-control"] == "no-store"
    forwarded.assert_not_awaited()


@pytest.mark.asyncio
async def test_embedding_playground_proxy_uses_native_route_and_no_store(api_client, current_access):
    app.dependency_overrides[get_token_info] = _authenticated
    current_access["roles"].append("lumen-chat_user")
    request_body = b'{"model_id":1,"input":["hello"],"dimensions":3}'
    response_body = b'{"model_id":1,"model":"embed","dimensions":3,"embeddings":[],"usage":{"prompt_tokens":1}}'
    received = []

    async def handler(request):
        received.append((str(request.url), await request.aread()))
        return HttpxResponse(200, headers={"content-type": "application/json"}, stream=httpx.ByteStream(response_body))

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.post(
            "/api/v1/chat/embeddings", content=request_body, headers={"content-type": "application/json"}
        )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert received == [("http://isolated.test/v1/chat/embeddings", request_body)]


@pytest.mark.asyncio
async def test_decisions_proxy_preserves_wire_scope_and_private_response(api_client, current_access, decisions_policy):
    app.dependency_overrides[get_token_info] = _authenticated
    current_access["roles"].append("lumen-chat_user")
    body = (
        b'{"model":"gpt-6-luna","model_row_id":67,"input":"Synthetic",'
        b'"questions":[{"type":"predicate","instructions":"Is it text?"}]}'
    )
    result = b'{"model":"gpt-6-luna","answers":[{"type":"predicate","probability":0.9}],"cost_usd":"0.000001"}'
    received = []

    async def handler(request):
        received.append((request.method, str(request.url), request.headers, await request.aread()))
        return HttpxResponse(200, headers={"content-type": "application/json"}, stream=httpx.ByteStream(result))

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream) as create_upstream,
    ):
        response = await api_client.post(
            "/api/v1/chat/decisions",
            content=body,
            headers={"content-type": "application/json", "authorization": "Bearer synthetic-browser"},
        )
    assert response.status_code == 200
    assert response.content == result
    assert response.headers["cache-control"] == "no-store"
    method, url, headers, forwarded = received.pop()
    assert (method, url, forwarded) == ("POST", "http://isolated.test/v1/chat/decisions", body)
    assert headers["x-auth-token"] == "caller-token"
    assert headers["x-project-id"] == "project-1"
    assert "authorization" not in headers
    assert create_upstream.call_args.kwargs["timeout"].read == 125.0
    decisions_policy.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(("granted", "declared_size", "status"), [(True, 20 * 1024 * 1024 + 1, 413), (False, 1, 403)])
async def test_decisions_proxy_rejects_without_reading_body(
    api_client, current_access, decisions_policy, granted, declared_size, status
):
    app.dependency_overrides[get_token_info] = _authenticated
    current_access["roles"].append("lumen-chat_user")
    if not granted:
        decisions_policy.return_value = {"capabilities": []}

    body_read = False

    async def input_chunks():
        nonlocal body_read
        body_read = True
        yield b"x"

    with patch("app.services.service_proxy._get_internal_endpoint") as endpoint:
        response = await api_client.post(
            "/api/v1/chat/decisions",
            content=input_chunks(),
            headers={"content-type": "application/json", "content-length": str(declared_size)},
        )
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    assert not body_read
    endpoint.assert_not_called()
    if granted:
        assert response.json() == {"detail": "decision_request_too_large"}
        decisions_policy.assert_not_awaited()
    else:
        decisions_policy.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("extra", "status"),
    [(0, 200), (1, 413)],
)
async def test_decisions_proxy_bounds_streamed_body_without_content_length(
    api_client, current_access, decisions_policy, extra, status
):
    app.dependency_overrides[get_token_info] = _authenticated
    current_access["roles"].append("lumen-chat_user")
    size = 20 * 1024 * 1024
    block = b"x" * (1024 * 1024)
    prefix = b'{"model":"lumen/14/7","input":"'
    suffix = b'","questions":{}}'
    remainder = size + extra - len(prefix) - len(suffix) - 19 * len(block)

    async def input_chunks():
        decisions_policy.assert_awaited_once()
        yield prefix
        for _ in range(19):
            yield block
        yield block[:remainder]
        yield suffix

    async def handler(request):
        body = await request.aread()
        assert len(body) == size
        assert body.startswith(prefix) and body.endswith(suffix)
        return HttpxResponse(200, stream=httpx.ByteStream(b"{}"))

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1") as endpoint,
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.post(
            "/api/v1/chat/decisions", content=input_chunks(), headers={"content-type": "application/json"}
        )
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    if extra:
        endpoint.assert_not_called()
        assert response.json() == {"detail": "decision_request_too_large"}
    else:
        endpoint.assert_called_once()
    await upstream.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "detail"), [(422, "decision_input_modality_unsupported"), (400, "image_safety")])
async def test_gemini_decisions_preserves_upstream_error_code(
    api_client, current_access, decisions_policy, status, detail
):
    app.dependency_overrides[get_token_info] = _authenticated
    current_access["roles"].append("lumen-chat_user")
    body = {"model": "lumen/14/7", "input": [{"type": "image", "data": "aGk=", "mime_type": "image/png"}]}

    async def handler(request):
        assert str(request.url) == "http://isolated.test/v1/chat/decisions"
        assert json.loads(await request.aread()) == body
        return HttpxResponse(
            status,
            headers={"content-type": "application/json"},
            stream=httpx.ByteStream(json.dumps({"detail": detail}).encode()),
        )

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.post("/api/v1/chat/decisions", json=body)
    assert response.status_code == status
    assert response.json() == {"detail": detail}
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_native_catalog_requires_current_system_admin_and_preserves_filter(api_client, current_system_admin):
    app.dependency_overrides[get_token_info] = _authenticated_system_admin
    catalog = {"schema_version": 1, "catalog_version": "2026-11-17", "providers": []}
    received = []

    async def handler(request):
        received.append((request.method, str(request.url), request.headers))
        return HttpxResponse(
            200, headers={"content-type": "application/json"}, stream=httpx.ByteStream(json.dumps(catalog).encode())
        )

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.get("/api/v1/chat/admin/models/native-catalog?provider_type=openai")
    assert response.status_code == 200
    assert response.json() == catalog
    assert response.headers["cache-control"] == "no-store"
    method, url, headers = received.pop()
    assert (method, url) == ("GET", "http://isolated.test/v1/admin/models/native-catalog?provider_type=openai")
    assert headers["x-auth-token"] == "caller-token"
    assert headers["x-project-id"] == "project-1"


@pytest.mark.asyncio
async def test_native_catalog_denies_non_admin_before_upstream(api_client):
    app.dependency_overrides[get_token_info] = _authenticated
    with patch("app.services.service_proxy._get_internal_endpoint", new=AsyncMock()) as endpoint:
        response = await api_client.get("/api/v1/chat/admin/models/native-catalog")
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    endpoint.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["decisions", "admin/models/native-catalog"])
async def test_new_model_routes_require_session(api_client, path):
    with patch("app.api.lumen.proxy.proxy", new=AsyncMock()) as forwarded:
        response = await api_client.request("POST" if path == "decisions" else "GET", f"/api/v1/chat/{path}", json={})
    assert response.status_code == 401
    assert response.headers["cache-control"] == "no-store"
    forwarded.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path", "allow"),
    [
        ("GET", "decisions", "POST"),
        ("PUT", "decisions", "POST"),
        ("POST", "admin/models/native-catalog", "GET"),
        ("PATCH", "admin/models/native-catalog", "GET"),
    ],
)
async def test_new_model_routes_reject_wrong_methods(api_client, method, path, allow):
    app.dependency_overrides[get_token_info] = _authenticated
    with patch("app.api.lumen.proxy.proxy", new=AsyncMock()) as forwarded:
        response = await api_client.request(method, f"/api/v1/chat/{path}")
    assert response.status_code == 405
    assert response.headers["allow"] == allow
    assert response.headers["cache-control"] == "no-store"
    forwarded.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "providers"), ("GET", "providers/openai"), ("POST", "import")],
)
async def test_retired_models_dev_browser_routes_never_forward(api_client, method, path):
    app.dependency_overrides[get_token_info] = _authenticated_system_admin
    with patch("app.api.lumen.proxy.proxy", new=AsyncMock()) as forwarded:
        response = await api_client.request(method, f"/api/v1/chat/admin/models/pricing/models-dev/{path}")
    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"
    forwarded.assert_not_awaited()


@pytest.mark.asyncio
async def test_browser_proxy_requires_authentication(api_client):
    with patch("app.api.lumen.proxy.proxy", new=AsyncMock()) as proxy_call:
        response = await api_client.get("/api/v1/chat/conversations")

    assert response.status_code == 401
    proxy_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_lumen_mcp_oauth_callback_proxies_unauthenticated_with_cookies():
    req = _make_dummy_request(
        path="/api/v1/chat/mcp-oauth/callback",
        query="state=state-123&code=code-456",
        headers={"Cookie": "mcp_oauth_initiator_nonce=nonce-789"},
    )

    sent_requests: list[tuple[HttpxRequest, bool]] = []

    async def mock_send(outgoing_req: HttpxRequest, stream: bool = False):
        sent_requests.append((outgoing_req, stream))
        resp_headers = Headers(
            [
                ("location", "http://test/dashboard/chat?mcp_oauth=connected"),
                ("set-cookie", "cookie1=val1; Path=/"),
                ("set-cookie", "cookie2=val2; Path=/"),
            ]
        )
        resp = MagicMock(spec=HttpxResponse)
        resp.status_code = 303
        resp.headers = resp_headers
        resp.aiter_raw = MagicMock()
        resp.aclose = AsyncMock()
        return resp

    mock_client = MagicMock()
    mock_client.build_request.side_effect = lambda method, url, headers, content: HttpxRequest(
        method, url, headers=headers, content=content
    )
    mock_client.send = AsyncMock(side_effect=mock_send)
    mock_client.aclose = AsyncMock()

    with patch("app.services.service_proxy.resolve_service_endpoint", return_value="http://lumen.internal"):
        with patch("httpx.AsyncClient", return_value=mock_client):
            response = await proxy_passthrough("lumen", req, "/v1/mcp-oauth/callback", forward_cookie=True)

    assert len(sent_requests) == 1
    sent_req, stream = sent_requests[0]
    assert str(sent_req.url) == "http://lumen.internal/v1/mcp-oauth/callback?state=state-123&code=code-456"
    assert sent_req.headers.get("cookie") == "mcp_oauth_initiator_nonce=nonce-789"
    assert sent_req.headers.get("x-forwarded-for") == "203.0.113.19"
    assert stream is True

    assert response.status_code == 303
    set_cookies = [val.decode("latin-1") for name, val in response.raw_headers if name.lower() == b"set-cookie"]
    assert set_cookies == ["cookie1=val1; Path=/", "cookie2=val2; Path=/"]


@pytest.mark.asyncio
async def test_lumen_proxy_sse_streaming_non_buffering():
    req = _make_dummy_request(
        path="/api/v1/chat/runs/run-123/events",
        headers={
            "X-Auth-Token": "forged-token",
            "X-Project-Id": "forged-project",
            "X-Target-Project-Id": "forged-target",
            "X-User-Id": "forged-user",
            "X-Roles": "admin",
        },
    )
    req.state.token_info = {"token": "caller-token", "project_id": "project-1", "user_id": "user-1"}

    chunk2_released = asyncio.Event()

    async def mock_aiter_raw():
        yield b"data: chunk 1\n\n"
        await chunk2_released.wait()
        yield b"data: chunk 2\n\n"

    sent_requests: list[tuple[HttpxRequest, bool]] = []

    async def mock_send(outgoing_req: HttpxRequest, stream: bool = False):
        sent_requests.append((outgoing_req, stream))
        resp_headers = Headers([("content-type", "text/event-stream")])
        resp = MagicMock(spec=HttpxResponse)
        resp.status_code = 200
        resp.headers = resp_headers
        resp.aiter_raw = mock_aiter_raw
        resp.aclose = AsyncMock()
        return resp

    mock_client = MagicMock()
    mock_client.build_request.side_effect = lambda method, url, headers, content: HttpxRequest(
        method, url, headers=headers, content=content
    )
    mock_client.send = AsyncMock(side_effect=mock_send)
    mock_client.aclose = AsyncMock()

    with patch("app.services.service_proxy._get_internal_endpoint", return_value="http://lumen.internal"):
        with patch("httpx.AsyncClient", return_value=mock_client):
            response = await proxy("lumen", req, "/v1/runs/run-123/events")

    assert len(sent_requests) == 1
    sent_request, stream = sent_requests[0]
    assert stream is True
    assert sent_request.headers["x-auth-token"] == "caller-token"
    assert sent_request.headers["x-project-id"] == "project-1"
    assert "x-target-project-id" not in sent_request.headers
    assert "x-user-id" not in sent_request.headers
    assert "x-roles" not in sent_request.headers

    iterator = response.body_iterator
    chunk1 = await anext(iterator)
    assert chunk1 == b"data: chunk 1\n\n"

    assert not chunk2_released.is_set()

    chunk2_released.set()
    chunk2 = await anext(iterator)
    assert chunk2 == b"data: chunk 2\n\n"
    with pytest.raises(StopAsyncIteration):
        await anext(iterator)
    mock_client.aclose.assert_awaited_once()


@pytest.mark.asyncio
async def test_lumen_proxy_streams_owned_asset_download_without_redirect():
    req = _make_dummy_request(path="/api/v1/chat/assets/asset-1/download")
    req.state.token_info = {
        "token": "caller-token",
        "project_id": "project-1",
        "connection_project_id": "connection-project",
        "user_id": "user-1",
    }

    async def mock_aiter_raw():
        yield b"name,value\n"
        yield b"latency,12\n"

    upstream_response = MagicMock(spec=HttpxResponse)
    upstream_response.status_code = 200
    upstream_response.headers = Headers(
        {
            "content-type": "text/csv",
            "content-disposition": "attachment; filename=\"download\"; filename*=UTF-8''report.csv",
            "cache-control": "private, no-store",
        }
    )
    upstream_response.aiter_raw = mock_aiter_raw
    upstream_response.aclose = AsyncMock()

    mock_client = MagicMock()
    mock_client.build_request.side_effect = lambda method, url, headers, content: HttpxRequest(
        method, url, headers=headers, content=content
    )
    mock_client.send = AsyncMock(return_value=upstream_response)
    mock_client.aclose = AsyncMock()

    with patch("app.services.service_proxy._get_internal_endpoint", return_value="http://lumen.internal") as endpoint:
        with patch("httpx.AsyncClient", return_value=mock_client):
            response = await proxy("lumen", req, "/v1/assets/asset-1/download")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv"
    assert response.headers["content-disposition"].endswith("filename*=UTF-8''report.csv")
    assert "location" not in response.headers
    assert b"".join([chunk async for chunk in response.body_iterator]) == b"name,value\nlatency,12\n"
    upstream_response.aclose.assert_awaited_once()
    mock_client.aclose.assert_awaited_once()
    endpoint.assert_called_once_with("caller-token", "connection-project", "lumen")
    sent_request = mock_client.send.await_args.args[0]
    assert sent_request.headers["x-auth-token"] == "caller-token"
    assert sent_request.headers["x-project-id"] == "connection-project"
    assert sent_request.headers["x-target-project-id"] == "project-1"


@pytest.mark.asyncio
async def test_lumen_proxy_preserves_compressed_stream_bytes():
    original = b"data: compressed first delta\n\n"
    encoded = gzip.compress(original)
    req = _make_dummy_request(path="/api/v1/chat/runs/run-1/events")
    req.state.token_info = {"token": "caller-token", "project_id": "project-1", "user_id": "user-1"}
    upstream = AsyncClient(
        transport=httpx.MockTransport(
            lambda request: HttpxResponse(
                200,
                headers={"content-type": "text/event-stream", "content-encoding": "gzip"},
                stream=httpx.ByteStream(encoded),
            )
        )
    )
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await proxy("lumen", req, "/v1/runs/run-1/events")
        body = b"".join([chunk async for chunk in response.body_iterator])
    assert dict(response.raw_headers)[b"content-encoding"] == b"gzip"
    assert body == encoded
    assert gzip.decompress(body) == original
    assert upstream.is_closed


@pytest.mark.asyncio
@pytest.mark.parametrize("resource", ["conversations/42", "temp-threads/thread-1"])
@pytest.mark.parametrize("operation", ["context-preview", "compactions"])
async def test_context_routes_preserve_post_body_and_idempotency(api_client, current_access, resource, operation):
    app.dependency_overrides[get_token_info] = _authenticated
    if operation == "compactions":
        current_access["roles"].append("lumen-chat_user")
    request_body = {"model_id": "configured-model"}
    if operation == "context-preview":
        request_body["model_row_id"] = 78
        request_body["parts"] = [{"type": "text", "text": "unsent draft"}]
    else:
        request_body["expected_context_revision"] = "revision-1"
    key = "29b9c011-b273-423c-9e8b-0848a36c052e"
    expected_status = 200 if operation == "context-preview" else 202
    received = []

    async def handler(request):
        received.append((request.method, request.url.path, json.loads(await request.aread()), request.headers))
        return HttpxResponse(
            expected_status,
            headers={"content-type": "application/json"},
            stream=httpx.ByteStream(b'{"state":"accepted"}'),
        )

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.post(
            f"/api/v1/chat/{resource}/{operation}",
            json=request_body,
            headers={"Idempotency-Key": key},
        )
    assert response.status_code == expected_status
    assert response.json() == {"state": "accepted"}
    method, path, body, headers = received.pop()
    assert (method, path, body) == ("POST", f"/v1/{resource}/{operation}", request_body)
    assert headers["idempotency-key"] == key
    assert headers["x-auth-token"] == "caller-token"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path", "body", "status_code", "response_body"),
    [
        (
            "POST",
            "/api/v1/chat/admin/providers/7/accounts/11/credentials/17/auth/device",
            {},
            201,
            {
                "attempt_id": "opaque-attempt",
                "status": "pending",
                "verification_uri": "https://auth.openai.com/device",
                "user_code": "ABCD-EFGH",
                "expires_at": "2030-01-01T00:00:00Z",
                "interval_seconds": 5,
            },
        ),
        (
            "POST",
            "/api/v1/chat/admin/providers/7/accounts/11/credentials/17/auth/device/opaque-attempt/poll",
            {},
            200,
            {
                "attempt_id": "opaque-attempt",
                "status": "connected",
                "expires_at": "2030-01-01T00:00:00Z",
                "interval_seconds": 5,
            },
        ),
        (
            "DELETE",
            "/api/v1/chat/admin/providers/7/accounts/11/credentials/17/auth/device/opaque-attempt",
            None,
            204,
            None,
        ),
        (
            "PUT",
            "/api/v1/chat/admin/providers/8/accounts/12/credentials/18/auth/token",
            {"token": "sk-ant-oat01-contract-fixture-token", "expires_at": None},
            200,
            {
                "id": 8,
                "auth_mode": "anthropic_subscription",
                "has_credentials": True,
                "auth_status": "configured",
            },
        ),
        (
            "DELETE",
            "/api/v1/chat/admin/providers/8/accounts/12/credentials/18/auth",
            None,
            204,
            None,
        ),
    ],
)
async def test_subscription_auth_routes_preserve_method_body_response_and_no_store(
    api_client,
    current_system_admin,
    method,
    path,
    body,
    status_code,
    response_body,
):
    app.dependency_overrides[get_token_info] = _authenticated_system_admin
    received = []

    async def handler(request):
        raw_body = await request.aread()
        received.append(
            (
                request.method,
                request.url.path,
                json.loads(raw_body) if raw_body else None,
                request.headers,
            )
        )
        content = b"" if response_body is None else json.dumps(response_body).encode()
        return HttpxResponse(
            status_code,
            headers={"content-type": "application/json", "cache-control": "no-store"},
            stream=httpx.ByteStream(content),
        )

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        request_kwargs = {"json": body} if body is not None else {}
        response = await api_client.request(method, path, **request_kwargs)

    assert response.status_code == status_code
    assert response.headers["cache-control"] == "no-store"
    if response_body is not None:
        assert response.json() == response_body
    else:
        assert response.content == b""
    forwarded_method, forwarded_path, forwarded_body, forwarded_headers = received.pop()
    assert forwarded_method == method
    assert forwarded_path == f"/v1{path.removeprefix('/api/v1/chat')}"
    assert forwarded_body == body
    assert forwarded_headers["x-auth-token"] == "caller-token"
    assert forwarded_headers["x-project-id"] == "project-1"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "code"),
    [
        (429, "subscription_rate_limited"),
        (503, "subscription_upstream_unavailable"),
    ],
)
async def test_subscription_auth_proxy_preserves_safe_error_and_no_store(
    api_client, current_system_admin, status_code, code
):
    app.dependency_overrides[get_token_info] = _authenticated_system_admin
    error_body = {"detail": {"code": code, "message": "구독 인증 요청을 계속할 수 없습니다"}}

    def handler(_request):
        return HttpxResponse(
            status_code,
            headers={"content-type": "application/json", "cache-control": "no-store"},
            stream=httpx.ByteStream(json.dumps(error_body).encode()),
        )

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.post(
            "/api/v1/chat/admin/providers/7/accounts/11/credentials/17/auth/device", json={}
        )

    assert response.status_code == status_code
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == error_body


@pytest.mark.asyncio
async def test_provider_discovery_preserves_safe_failure_without_session_unauthorized(api_client, current_system_admin):
    """Provider-key rejection is not a browser session 401 or a successful fallback list."""
    app.dependency_overrides[get_token_info] = _authenticated_system_admin
    body = {
        "provider_id": 7,
        "models": [],
        "source": "none",
        "fetched_at": "2026-09-23T00:00:00Z",
        "live_status": "error",
        "complete": False,
        "error": {
            "code": "discovery_invalid_key",
            "message": "프로바이더 API 키가 유효하지 않습니다",
            "retryable": False,
        },
        "candidates": [],
    }

    def handler(request):
        assert request.url.path == "/v1/admin/providers/7/available-models"
        assert request.headers["x-auth-token"] == "caller-token"
        return HttpxResponse(
            200,
            headers={"content-type": "application/json", "cache-control": "no-store"},
            stream=httpx.ByteStream(json.dumps(body).encode()),
        )

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.get("/api/v1/chat/admin/providers/7/available-models")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == body


_CACHE_PRICED_MODEL = {
    "id": 3,
    "provider_id": 1,
    "model_name": "anthropic/claude-test",
    "input_price_per_million": "3",
    "output_price_per_million": "15",
    "cache_read_price_per_million": "0.3",
    "cache_write_price_per_million": "3.75",
    "cache_write_1h_price_per_million": None,
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path", "body", "status_code", "response_body"),
    [
        (
            "POST",
            "/api/v1/chat/admin/models",
            {
                "provider_id": 1,
                "model_name": "anthropic/claude-test",
                "display_name": None,
                "input_price_per_million": None,
                "output_price_per_million": None,
                "cache_read_price_per_million": "0.3",
            },
            201,
            _CACHE_PRICED_MODEL,
        ),
        (
            "PATCH",
            "/api/v1/chat/admin/models/3",
            {
                "input_price_per_million": "3",
                "output_price_per_million": "15",
                "cache_read_price_per_million": None,
                "cache_write_price_per_million": "3.75",
                "cache_write_1h_price_per_million": None,
            },
            200,
            _CACHE_PRICED_MODEL,
        ),
        ("GET", "/api/v1/chat/admin/models", None, 200, [_CACHE_PRICED_MODEL]),
    ],
)
async def test_admin_model_routes_forward_cache_price_fields_byte_exact(
    api_client,
    current_system_admin,
    method,
    path,
    body,
    status_code,
    response_body,
):
    """The BFF has no model schema: optional cache prices, including explicit nulls, pass through."""
    app.dependency_overrides[get_token_info] = _authenticated_system_admin
    request_bytes = json.dumps(body).encode() if body is not None else b""
    response_bytes = json.dumps(response_body).encode()
    received = []

    async def handler(request):
        received.append((request.method, request.url.path, await request.aread()))
        return HttpxResponse(
            status_code,
            headers={"content-type": "application/json"},
            stream=httpx.ByteStream(response_bytes),
        )

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        request_kwargs = (
            {"content": request_bytes, "headers": {"content-type": "application/json"}} if body is not None else {}
        )
        response = await api_client.request(method, path, **request_kwargs)

    assert response.status_code == status_code
    assert response.content == response_bytes
    forwarded_method, forwarded_path, forwarded_bytes = received.pop()
    assert forwarded_method == method
    assert forwarded_path == f"/v1{path.removeprefix('/api/v1/chat')}"
    assert forwarded_bytes == request_bytes


@pytest.mark.asyncio
@pytest.mark.parametrize("resource", ["runs/run-1/events", "assets/asset-1/download"])
@pytest.mark.parametrize("user_id", [None, ""])
async def test_stream_proxy_requires_validated_identity_before_catalog(resource, user_id):
    request = _make_dummy_request(path=f"/api/v1/chat/{resource}")
    request.state.token_info = {"token": "caller-token", "project_id": "project-1", "user_id": user_id}
    with (
        patch("app.services.service_proxy._get_internal_endpoint") as endpoint,
        patch("app.services.service_proxy.httpx.AsyncClient") as client,
        pytest.raises(HTTPException) as failure,
    ):
        await proxy("lumen", request, f"/v1/{resource}")

    assert failure.value.status_code == 401
    endpoint.assert_not_called()
    client.assert_not_called()


@pytest.mark.asyncio
async def test_current_access_failure_never_falls_back_to_token_roles(api_client, monkeypatch):
    async def stale_reader(request: Request):
        token_info = await _authenticated(request)
        token_info["roles"] = ["admin", "member"]
        return token_info

    app.dependency_overrides[get_token_info] = stale_reader
    lookup = AsyncMock(side_effect=HTTPException(status_code=503, detail="Current access unavailable"))
    monkeypatch.setattr("app.services.project_service.get_project_access", lookup)
    with (
        patch("app.services.service_proxy._get_internal_endpoint") as endpoint,
        patch("app.services.service_proxy.httpx.AsyncClient") as client,
    ):
        response = await api_client.get("/api/v1/chat/models")

    assert response.status_code == 503
    # The registered BFF error handler intentionally hides private provider details.
    assert response.json() == {"detail": "내부 서버 오류"}
    lookup.assert_awaited_once_with("project-1", "user-1")
    endpoint.assert_not_called()
    client.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/chat/admin/providers/7/accounts"),
        ("POST", "/api/v1/chat/admin/providers/7/accounts"),
        ("PATCH", "/api/v1/chat/admin/providers/7/accounts/11"),
        ("DELETE", "/api/v1/chat/admin/providers/7/accounts/11"),
        ("GET", "/api/v1/chat/admin/providers/7/accounts/11/usage"),
        ("GET", "/api/v1/chat/admin/providers/7/accounts/11/credentials/17/relays?limit=10"),
        ("POST", "/api/v1/chat/admin/providers/7/accounts/11/credentials"),
        ("PATCH", "/api/v1/chat/admin/providers/7/accounts/11/credentials/17"),
        ("DELETE", "/api/v1/chat/admin/providers/7/accounts/11/credentials/17"),
        ("POST", "/api/v1/chat/admin/providers/7/accounts/11/credentials/17/probe"),
        ("PUT", "/api/v1/chat/admin/providers/7/accounts/11/credentials/17/auth/token"),
        ("DELETE", "/api/v1/chat/admin/providers/7/accounts/11/credentials/17/auth"),
        ("POST", "/api/v1/chat/admin/providers/7/accounts/11/credentials/17/auth/device"),
        ("POST", "/api/v1/chat/admin/providers/7/accounts/11/credentials/17/auth/device/attempt/poll"),
        ("DELETE", "/api/v1/chat/admin/providers/7/accounts/11/credentials/17/auth/device/attempt"),
        ("PATCH", "/api/v1/chat/admin/providers/7"),
        ("GET", "/api/v1/chat/admin/models"),
    ],
)
async def test_admin_routes_reject_project_roles_and_forged_authority(api_client, current_access, method, path):
    async def project_admin(request: Request):
        token_info = await _authenticated(request)
        token_info["roles"] = ["admin", "project_owner", "lumen-resources_admin"]
        return token_info

    app.dependency_overrides[get_token_info] = project_admin
    current_access["roles"] = ["member", "admin", "project_owner", "lumen-resources_admin"]
    with (
        patch("app.services.service_proxy._get_internal_endpoint") as endpoint,
        patch("app.services.service_proxy.httpx.AsyncClient") as client,
    ):
        response = await api_client.request(
            method,
            path,
            headers={"X-Roles": "admin", "X-Is-System-Admin": "true", "X-User-Id": "root"},
        )

    assert response.status_code == 403
    assert response.json() == {"detail": "시스템 관리자 권한이 필요합니다"}
    if "/providers/" in path:
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["pragma"] == "no-cache"
    endpoint.assert_not_called()
    client.assert_not_called()


@pytest.mark.asyncio
async def test_stream_failure_propagates_and_closes_upstream():
    request = _make_dummy_request(path="/api/v1/chat/runs/run-1/events")
    request.state.token_info = {"token": "caller-token", "project_id": "project-1", "user_id": "user-1"}

    async def broken_stream():
        yield b"data: first delta\n\n"
        raise httpx.ReadError("upstream stream failed")

    upstream_response = MagicMock(spec=HttpxResponse)
    upstream_response.status_code = 200
    upstream_response.headers = Headers({"content-type": "text/event-stream"})
    upstream_response.aiter_raw = broken_stream
    upstream_response.aclose = AsyncMock()
    client = MagicMock()
    client.build_request.side_effect = lambda method, url, headers, content: HttpxRequest(
        method, url, headers=headers, content=content
    )
    client.send = AsyncMock(return_value=upstream_response)
    client.aclose = AsyncMock()
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=client),
    ):
        response = await proxy("lumen", request, "/v1/runs/run-1/events")

    iterator = response.body_iterator
    assert await anext(iterator) == b"data: first delta\n\n"
    with pytest.raises(httpx.ReadError, match="upstream stream failed"):
        await anext(iterator)
    upstream_response.aclose.assert_awaited_once()
    client.aclose.assert_awaited_once()


@pytest.mark.asyncio
async def test_lumen_proxy_unavailable_catalog_503(api_client):
    app.dependency_overrides[get_token_info] = _authenticated
    with patch("app.services.service_proxy._get_internal_endpoint", return_value=None):
        response = await api_client.get("/api/v1/chat/conversations")

    assert response.status_code == 503
    assert response.json() == {"detail": "lumen 서비스를 사용할 수 없습니다"}


@pytest.mark.asyncio
async def test_external_v1_openai_anthropic_unmounted(api_client):
    resps = [
        await api_client.post("/v1/chat/completions", json={"model": "gpt-4"}),
        await api_client.post("/v1/messages", json={"model": "claude-3"}),
        await api_client.get("/v1/models"),
    ]
    for r in resps:
        assert r.status_code == 404


def test_afterglow_chat_boundary_has_no_ai_runtime_dependencies():
    # 1. Verify app.chat_worker entry point does not exist
    assert importlib.util.find_spec("app.chat_worker") is None

    # 2. Verify install metadata has no AI execution packages.
    repo_root = Path(__file__).resolve().parents[3]
    pyproject = tomllib.loads((repo_root / "backend" / "pyproject.toml").read_text(encoding="utf-8"))
    dependency_specs = [
        *pyproject["project"]["dependencies"],
        *pyproject["dependency-groups"]["worker"],
    ]
    dependency_names = {
        spec.split("@", 1)[0].split("[", 1)[0].split("=", 1)[0].split("<", 1)[0].strip().lower()
        for spec in dependency_specs
    }
    forbidden_deps = {
        "litellm",
        "langgraph",
        "langchain-core",
        "langgraph-checkpoint-postgres",
        "langchain-mcp-adapters",
        "pgvector",
        "psycopg",
        "lumen-sdk",
    }
    assert dependency_names.isdisjoint(forbidden_deps)


@pytest.mark.asyncio
async def test_account_mutation_rejects_cookie_and_forged_native_auth_without_browser_bearer(api_client):
    with patch("app.services.service_proxy._get_internal_endpoint") as endpoint:
        response = await api_client.post(
            "/api/v1/chat/admin/providers/7/accounts/11/credentials",
            json={"name": "private", "api_key": "synthetic-secret-never-echo"},
            headers={
                "Cookie": "access_token=forged; session=forged",
                "Origin": "https://attacker.invalid",
                "X-Auth-Token": "forged-native-admin-token",
                "X-Is-System-Admin": "true",
                "X-Project-Id": "forged-project",
            },
        )
    assert response.status_code == 401
    assert response.headers["cache-control"] == "no-store"
    assert "synthetic-secret-never-echo" not in response.text
    endpoint.assert_not_called()


@pytest.mark.asyncio
async def test_account_mutation_revalidates_revoked_system_grant(api_client, current_system_admin, auth_directory):
    app.dependency_overrides[get_token_info] = _authenticated_system_admin
    # The browser's candidate flag survives, but the current native grant does not.
    auth_directory.assignments.clear()
    with (
        patch("app.services.service_proxy._get_internal_endpoint") as endpoint,
        patch("app.services.service_proxy.httpx.AsyncClient") as client,
    ):
        response = await api_client.delete("/api/v1/chat/admin/providers/7/accounts/11/credentials/17")
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    endpoint.assert_not_called()
    client.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [200, 403, 404, 409, 422, 503])
async def test_private_account_response_is_not_cacheable_even_without_native_cache_headers(
    api_client, current_system_admin, status_code, caplog
):
    app.dependency_overrides[get_token_info] = _authenticated_system_admin
    secret = "synthetic-write-only-upstream-key"
    result = {"api_key_configured": True} if status_code == 200 else {"detail": "Credential request rejected"}
    received = []

    async def handler(request):
        received.append(request)
        assert json.loads(await request.aread())["api_key"] == secret
        return HttpxResponse(
            status_code,
            headers={"content-type": "application/json", "cache-control": "public, max-age=3600"},
            stream=httpx.ByteStream(json.dumps(result).encode()),
        )

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.patch(
            "/api/v1/chat/admin/providers/7/accounts/11/credentials/17",
            json={"api_key": secret},
            headers={
                "Authorization": "Bearer browser-jwt",
                "X-Auth-Token": "forged-token",
                "X-Project-Id": "forged-project",
                "X-Target-Project-Id": "forged-target",
                "X-User-Id": "forged-user",
                "X-Roles": "admin",
                "Cookie": "provider_key=private-cookie",
            },
        )
    assert response.status_code == status_code
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"
    assert secret not in response.text
    assert secret not in caplog.text
    assert len(received) == 1
    headers = received[0].headers
    assert headers["x-auth-token"] == "caller-token"
    assert headers["x-project-id"] == "project-1"
    assert all(
        name not in headers for name in ("authorization", "cookie", "x-target-project-id", "x-user-id", "x-roles")
    )


@pytest.mark.asyncio
async def test_private_account_transport_failure_does_not_log_url_or_exception_secrets(
    api_client, current_system_admin, caplog
):
    app.dependency_overrides[get_token_info] = _authenticated_system_admin
    secret = "synthetic-private-url-and-exception-key"

    def handler(request):
        raise httpx.ConnectError(f"transport rejected {secret}", request=request)

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.post(
            "/api/v1/chat/admin/providers/7/accounts/11/credentials",
            json={"name": "new", "api_key": secret},
        )
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert secret not in response.text
    assert secret not in caplog.text
    assert "provider administration failed" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "api-keys"),
        ("POST", "service-keys"),
        ("PATCH", "domain-pool"),
        ("GET", "admin/domain-pools"),
        ("PATCH", "admin/domain-pools/domain-1"),
        ("POST", "admin/domain-pools/domain-1/topups"),
        ("GET", "admin/domain-pools/domain-1/topups/topup-test-id"),
        ("GET", "admin/service-keys"),
    ],
)
async def test_lumen_key_billing_routes_require_session(api_client, method, path):
    with patch("app.services.service_proxy._get_internal_endpoint") as endpoint:
        response = await api_client.request(method, f"/api/v1/chat/{path}")
    assert response.status_code == 401
    assert response.headers["cache-control"] == "no-store"
    endpoint.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "admin/domain-pools"),
        ("PATCH", "admin/domain-pools/domain-1"),
        ("POST", "admin/domain-pools/domain-1/topups"),
        ("GET", "admin/domain-pools/domain-1/topups/topup-test-id"),
        ("GET", "admin/service-keys"),
    ],
)
async def test_lumen_key_billing_admin_routes_deny_project_members(api_client, method, path):
    app.dependency_overrides[get_token_info] = _authenticated
    with patch("app.services.service_proxy._get_internal_endpoint") as endpoint:
        response = await api_client.request(method, f"/api/v1/chat/{path}")
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    endpoint.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["service-keys", "service-keys/member-keys", "domain-pool"])
async def test_lumen_key_billing_manager_routes_deny_stale_or_spoofed_authority(api_client, path):
    app.dependency_overrides[get_token_info] = _authenticated
    with (
        patch("app.services.domain_scope.domain_context", return_value={"is_domain_manager": False}) as context,
        patch("app.services.service_proxy._get_internal_endpoint") as endpoint,
    ):
        response = await api_client.get(f"/api/v1/chat/{path}", headers={"X-Is-Domain-Manager": "true"})
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    context.assert_called_once_with("user-1", "default")
    endpoint.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path", "status", "body", "reply"),
    [
        ("GET", "api-keys", 200, None, []),
        ("GET", "api-keys/issuance-policy", 200, None, {"allowed_scopes": ["models:read"]}),
        ("POST", "api-keys", 201, {"name": "CLI"}, {"key": "issued-once-fixture"}),
        ("DELETE", "api-keys/12", 204, None, None),
        ("GET", "service-keys", 200, None, []),
        ("GET", "service-keys/issuance-policy", 200, None, {"allowed_scopes": ["models:read", "decisions:write"]}),
        (
            "GET",
            "service-keys/member-keys",
            200,
            None,
            [{"id": 9, "key_kind": "personal", "owner_user_name": "Member"}],
        ),
        ("POST", "service-keys", 201, {"name": "Job"}, {"key": "issued-once-fixture"}),
        ("DELETE", "service-keys/7", 204, None, None),
        ("GET", "domain-pool", 200, None, {"domain_id": "default", "balance_credits": "3"}),
        ("PATCH", "domain-pool", 409, {"manager_monthly_limit_credits": "5"}, {"detail": "domain_credit_insufficient"}),
        ("GET", "admin/domain-pools", 200, None, {"items": []}),
        ("PATCH", "admin/domain-pools/domain-1", 200, {"is_active": False}, {"is_active": False}),
        (
            "POST",
            "admin/domain-pools/domain-1/topups",
            409,
            {"amount_credits": "1.5", "note": "test receipt"},
            {"detail": {"code": "idempotency_key_reused_with_different_intent"}},
        ),
        ("GET", "admin/domain-pools/domain-1/topups/topup-test-id", 200, None, {"found": False, "entry": None}),
        (
            "GET",
            "admin/service-keys?owner_domain_id=domain-1&before_id=10",
            200,
            None,
            {"items": [], "next_before_id": None},
        ),
    ],
)
async def test_lumen_key_billing_transport_preserves_scope_and_codes(
    api_client, current_system_admin, method, path, status, body, reply
):
    app.dependency_overrides[get_token_info] = (
        _authenticated_system_admin if path.startswith("admin/") else _authenticated
    )

    async def handler(request):
        assert request.method == method
        assert str(request.url) == f"http://isolated.test/v1/{path}"
        assert request.headers["x-auth-token"] == "caller-token"
        assert request.headers["x-project-id"] == "project-1"
        assert "x-domain-id" not in request.headers
        if path.endswith("/topups"):
            assert request.headers["idempotency-key"] == "topup-test-id"
        if body is not None:
            assert json.loads(await request.aread()) == body
        return HttpxResponse(
            status,
            headers={"content-type": "application/json", "cache-control": "public, max-age=60"},
            stream=httpx.ByteStream(b"" if reply is None else json.dumps(reply).encode()),
        )

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.api.lumen.proxy.require_domain_manager", new_callable=AsyncMock) as manager_guard,
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.request(
            method,
            f"/api/v1/chat/{path}",
            json=body,
            headers={"X-Domain-Id": "spoofed-domain", "Idempotency-Key": "topup-test-id"},
        )
    assert manager_guard.await_count == (1 if path.startswith(("service-keys", "domain-pool")) else 0)
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    if reply is None:
        assert not response.content
    else:
        assert response.json() == reply


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("GET", "service-keys/7", 405),
        ("POST", "service-keys/issuance-policy", 405),
        ("POST", "service-keys/member-keys", 405),
        ("DELETE", "service-keys/member-keys", 405),
        ("DELETE", "service-keys/member-keys/9", 404),
        ("GET", "service-keys/member-keys/unknown", 404),
        ("GET", "api-keys/member-keys", 404),
        ("POST", "admin/domain-pools/a/topup", 404),
        ("POST", "admin/domain-pools/a/topups/topup-test-id", 405),
        ("GET", f"admin/domain-pools/a/topups/{'k' * 121}", 404),
        ("GET", "admin/domain-pools/a/topups/key.with.dots", 404),
        ("POST", "domain-pool", 405),
    ],
)
async def test_lumen_key_billing_allowlist_denies_unknown_paths_and_methods(api_client, method, path, status):
    app.dependency_overrides[get_token_info] = _authenticated
    with patch("app.services.service_proxy._get_internal_endpoint") as endpoint:
        response = await api_client.request(method, f"/api/v1/chat/{path}")
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    endpoint.assert_not_called()


@pytest.mark.asyncio
async def test_lumen_key_billing_transport_does_not_log_private_exception(api_client, caplog):
    app.dependency_overrides[get_token_info] = _authenticated
    private = "private-native-fixture"

    def handler(request):
        raise httpx.ConnectError(f"transport rejected {private}", request=request)

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.post("/api/v1/chat/api-keys", json={"name": "CLI"})
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert private not in response.text
    assert private not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path",
    [
        "usage?scope=domain",
        "usage/timeseries?bucket=day&range=30d&scope=domain",
        "usage/keys?scope=domain",
        "usage/records?limit=50&source=api&scope=domain",
        "usage/rates?window=hour&scope=domain&api_key_id=4&model=claude%2Fopus",
    ],
)
async def test_lumen_usage_forwards_domain_scope_and_refusal(api_client, path):
    app.dependency_overrides[get_token_info] = _authenticated

    async def handler(request):
        assert request.method == "GET"
        assert str(request.url) == f"http://isolated.test/v1/{path}"
        assert request.headers["x-auth-token"] == "caller-token"
        assert request.headers["x-project-id"] == "project-1"
        # Lumen alone decides live domain-manager authority for the pool view.
        return HttpxResponse(
            403,
            headers={"content-type": "application/json", "cache-control": "public, max-age=60"},
            stream=httpx.ByteStream(b'{"detail":"domain_manager_required"}'),
        )

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.get(f"/api/v1/chat/{path}")
    assert response.status_code == 403
    assert response.json() == {"detail": "domain_manager_required"}
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
@pytest.mark.parametrize("status,body", [(200, b'{"window":"hour","limits":[]}'), (404, b'{"detail":"Not Found"}')])
async def test_lumen_usage_rates_keep_the_answer_private_and_unchanged(api_client, status, body):
    """A 404 reaches the browser as is: this Lumen release has no rates route."""
    app.dependency_overrides[get_token_info] = _authenticated

    async def handler(request):
        assert str(request.url) == "http://isolated.test/v1/usage/rates?window=hour"
        return HttpxResponse(
            status,
            headers={"content-type": "application/json", "cache-control": "public, max-age=60"},
            stream=httpx.ByteStream(body),
        )

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.get("/api/v1/chat/usage/rates?window=hour")
    assert response.status_code == status
    assert response.content == body
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_lumen_refusal_keeps_its_code_source_and_retry_after(api_client):
    """The browser tells a Lumen limit from a provider limit by these exact values."""
    app.dependency_overrides[get_token_info] = _authenticated
    body = b'{"detail":{"code":"provider_rate_limited"}}'

    async def handler(request):
        return HttpxResponse(
            429,
            headers={"content-type": "application/json", "retry-after": "12", "x-lumen-limit-source": "provider"},
            stream=httpx.ByteStream(body),
        )

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.post("/api/v1/chat/runs", json={})
    assert response.status_code == 429
    assert response.content == body
    assert response.headers["retry-after"] == "12"
    assert response.headers["x-lumen-limit-source"] == "provider"


@pytest.mark.asyncio
async def test_chat_bootstrap_forwards_once_under_the_caller_scope(api_client):
    """The chat first-paint bundle is one Lumen read with the caller's own token and project."""
    app.dependency_overrides[get_token_info] = _authenticated
    received = []
    bundle = b'{"models":{"status":200,"body":[]},"usage":{"status":403}}'

    async def handler(request):
        received.append((request.method, str(request.url), request.headers))
        return HttpxResponse(200, headers={"content-type": "application/json"}, stream=httpx.ByteStream(bundle))

    upstream = AsyncClient(transport=httpx.MockTransport(handler))
    with (
        patch("app.services.service_proxy._get_internal_endpoint", return_value="http://isolated.test/v1"),
        patch("app.services.service_proxy.httpx.AsyncClient", return_value=upstream),
    ):
        response = await api_client.get(
            "/api/v1/chat/bootstrap?cache=true", headers={"authorization": "Bearer browser-jwt"}
        )

    assert response.status_code == 200
    assert response.content == bundle
    [(method, url, headers)] = received
    assert (method, url) == ("GET", "http://isolated.test/v1/bootstrap?cache=true")
    assert headers["x-auth-token"] == "caller-token"
    assert headers["x-project-id"] == "project-1"
    assert "authorization" not in headers
