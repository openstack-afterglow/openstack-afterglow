"""Palimpsest BFF contracts with real proxy gates and in-memory HTTP transports.

Only validated identity, current directory access and native Hub/provider responses
are synthetic; Request parsing, httpx streaming and authorization run unchanged.
"""

import json
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException, Request
from httpx import ASGITransport, AsyncClient

from app.api.palimpsest.hub import proxy_palimpsest_hub
from app.config import get_settings
from app.main import app
from app.services.service_proxy import proxy

BASE = "/api/v1/palimpsest/hub"
SESSION = "44444444444444448444444444444444"
DIGEST = "sha256:" + "a" * 64
RESOURCE_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


@pytest.fixture
async def api_client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", trust_env=False) as client:
        yield client


@pytest.fixture
def validated_identity():
    return {"token": "caller-token", "project_id": "caller-project", "user_id": "caller-user"}


@pytest.fixture
def current_access(monkeypatch):
    """Substitute the directory boundary, never the service action classifier."""
    access = {"roles": ["member"]}
    monkeypatch.setattr("app.services.project_service.get_project_access", AsyncMock(return_value=access))
    return access


def _make_request(*, method="GET", path="/layers", headers=None, body_chunks=(), token_info=None):
    chunks = iter(body_chunks)

    async def receive():
        try:
            return {"type": "http.request", "body": next(chunks), "more_body": True}
        except StopIteration:
            return {"type": "http.request", "body": b"", "more_body": False}

    request = Request(
        {
            "type": "http",
            "method": method,
            "path": BASE + path,
            "query_string": b"",
            "headers": [
                (name.lower().encode("latin-1"), value.encode("latin-1")) for name, value in (headers or {}).items()
            ],
            "client": ("127.0.0.1", 12345),
        },
        receive,
    )
    if token_info is not None:
        request.state.token_info = token_info
    return request


class _UnreadStream(httpx.AsyncByteStream):
    def __init__(self, *chunks):
        self.chunks = chunks
        self.read_chunks = []
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            self.read_chunks.append(chunk)
            yield chunk

    async def aclose(self):
        self.closed = True


def _use_transport(monkeypatch, transport):
    client = AsyncClient(transport=transport, trust_env=False)
    monkeypatch.setattr("app.services.service_proxy.httpx.AsyncClient", lambda **_kwargs: client)
    monkeypatch.setattr("app.services.service_proxy._get_internal_endpoint", lambda *_args: "http://127.0.0.1:8013")
    return client


def _unexpected_catalog(*_args):
    pytest.fail("Denied request must not reach catalog discovery")


@pytest.fixture
def browser_hub(monkeypatch, validated_identity, current_access):
    monkeypatch.setattr(get_settings(), "service_palimpsest_enabled", True)

    async def identity(request, **kwargs):
        assert kwargs["authorization"] == "Bearer browser-jwt"
        assert kwargs["x_project_id"] == validated_identity["project_id"]
        request.state.token_info = validated_identity
        return validated_identity

    monkeypatch.setattr("app.api.palimpsest.hub.resolve_token_info", identity)
    return {"Authorization": "Bearer browser-jwt", "X-Project-Id": validated_identity["project_id"]}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/image-jobs?limit=19"),
        ("GET", f"/image-jobs/{RESOURCE_ID}"),
        ("POST", "/registry-imports"),
        ("POST", "/dockerfile-builds"),
        ("POST", "/git-builds"),
        ("GET", "/instance-options"),
        ("POST", "/instances"),
        ("GET", "/instances?limit=30"),
        ("GET", f"/instances/{RESOURCE_ID.upper()}"),
        ("POST", f"/instances/{RESOURCE_ID}/advance"),
        ("POST", f"/instances/{RESOURCE_ID}/stop"),
        ("POST", f"/instances/{RESOURCE_ID}/resume"),
        ("POST", f"/instances/{RESOURCE_ID}/lifecycle/renew"),
        ("GET", f"/instances/{RESOURCE_ID}/connection"),
        ("DELETE", f"/instances/{RESOURCE_ID}"),
        ("DELETE", f"/image-jobs/{RESOURCE_ID}"),
        ("GET", "/published-images?limit=200&offset=0"),
        ("DELETE", f"/published-images/{RESOURCE_ID}"),
        ("GET", "/"),
        ("PATCH", f"/uploads/{SESSION}"),
    ],
)
async def test_browser_hub_proxies_exact_consumer_routes(api_client, monkeypatch, browser_hub, method, path):
    has_body = method in {"POST", "PATCH"} and not path.endswith(("/stop", "/resume", "/renew"))
    body = b'{"data":"opaque"}' if has_body else b""
    upstream_status = 409 if path.endswith("/advance") else 200

    def upstream(outgoing):
        assert outgoing.method == method
        assert outgoing.url.raw_path == f"/v1{path}".encode()
        assert outgoing.headers["x-auth-token"] == "caller-token"
        assert outgoing.headers["x-project-id"] == "caller-project"
        assert "authorization" not in outgoing.headers
        assert outgoing.content == body
        return httpx.Response(
            upstream_status,
            headers={"cache-control": "public, max-age=60", "retry-after": "10"},
            stream=_UnreadStream(b'{"native":true}'),
        )

    client = _use_transport(monkeypatch, httpx.MockTransport(upstream))
    response = await api_client.request(method, BASE + path, headers=browser_hub, content=body)
    assert response.status_code == upstream_status
    assert response.json() == {"native": True}
    assert response.headers["retry-after"] == "10"
    if path.startswith(("/instances", "/instance-options", "/image-jobs", "/published-images")):
        assert response.headers["cache-control"] == "private, no-store"
    assert client.is_closed


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/registry-imports"),
        ("GET", "/git-builds"),
        ("PUT", "/dockerfile-builds"),
        ("POST", "/dockerfile-builds/"),
        ("POST", "/build-contexts"),
        ("GET", "/image-worker/jobs"),
        ("POST", "/instance-bootstrap/report"),
        ("POST", "/image-jobs"),
        ("GET", "/image-jobs/not-a-uuid"),
        ("GET", f"/image-jobs/{SESSION}"),
        ("GET", f"/image-jobs/{RESOURCE_ID}/extra"),
        ("DELETE", "/published-images"),
        ("DELETE", "/published-images/not-a-uuid"),
        ("DELETE", f"/published-images/{SESSION}"),
        ("DELETE", f"/published-images/{RESOURCE_ID}/extra"),
        ("DELETE", f"/published-images%2F{RESOURCE_ID}"),
        ("GET", f"/published-images/{RESOURCE_ID}"),
        ("POST", "/published-images"),
        ("GET", "/published-images/quota"),
        ("PUT", f"/published-images/blobs/{DIGEST}"),
        ("GET", f"/published-images/{RESOURCE_ID}/blobs/{DIGEST}"),
        ("POST", "/instance-options"),
        ("HEAD", "/instances"),
        ("DELETE", "/instances"),
        ("DELETE", "/instances/no-id"),
        ("DELETE", "/image-jobs"),
        ("DELETE", "/image-jobs/not-a-uuid"),
        ("DELETE", f"/image-jobs/{RESOURCE_ID}/extra"),
        ("DELETE", f"/image-jobs%2F{RESOURCE_ID}"),
        ("PATCH", f"/instances/{RESOURCE_ID}"),
        ("POST", f"/instances/{RESOURCE_ID}/connection"),
        ("GET", f"/instances/{RESOURCE_ID}/advance"),
        ("POST", f"/instances/{RESOURCE_ID}/lifecycle/renew/extra"),
        ("POST", f"/instances/{RESOURCE_ID}/lifecycle//renew"),
        ("OPTIONS", "/image-jobs"),
        ("GET", f"/image-jobs%2F{RESOURCE_ID}"),
        ("GET", f"/instances/{RESOURCE_ID}%2fconnection"),
        ("GET", f"/instances/%2E%2E/{RESOURCE_ID}"),
        ("POST", f"/instances/{RESOURCE_ID}/lifecycle/%2e/renew"),
        ("GET", f"/image-jobs/{RESOURCE_ID}%0A"),
        ("GET", f"/image-jobs/{RESOURCE_ID}/./extra"),
        ("GET", f"/image-jobs/{RESOURCE_ID}/extra/../extra"),
    ],
)
async def test_browser_hub_denies_other_routes_before_rescope(api_client, monkeypatch, method, path):
    monkeypatch.setattr(get_settings(), "service_palimpsest_enabled", True)
    validate = AsyncMock(side_effect=AssertionError("Denied route must not rescope caller"))
    monkeypatch.setattr("app.api.palimpsest.hub.resolve_token_info", validate)
    monkeypatch.setattr("app.services.service_proxy._get_internal_endpoint", _unexpected_catalog)

    response = await api_client.request(method, BASE + path, headers={"Authorization": "Bearer browser-jwt"})

    assert response.status_code == 403
    if method not in {"HEAD", "OPTIONS"}:
        assert response.json()["error"]["message"] == "Native Hub routes require dedicated package credentials"
    validate.assert_not_awaited()


async def test_browser_hub_options_does_not_enter_proxy(monkeypatch):
    validate = AsyncMock(side_effect=AssertionError("Denied route must not rescope caller"))
    monkeypatch.setattr("app.api.palimpsest.hub.resolve_token_info", validate)
    request = _make_request(method="OPTIONS", path="/image-jobs")
    response = await proxy_palimpsest_hub("image-jobs", request=request)
    assert response.status_code == 403
    assert json.loads(response.body)["error"]["code"] == "ACTION_DENIED"
    validate.assert_not_awaited()


@pytest.mark.parametrize("dot", [".", ".."])
async def test_browser_hub_denies_raw_dot_segments_before_normalization(monkeypatch, dot):
    validate = AsyncMock(side_effect=AssertionError("Denied route must not rescope caller"))
    monkeypatch.setattr("app.api.palimpsest.hub.resolve_token_info", validate)
    path = f"instances/{dot}/{RESOURCE_ID}"
    response = await proxy_palimpsest_hub(path, request=_make_request(path="/" + path))
    assert response.status_code == 403
    validate.assert_not_awaited()


@pytest.mark.parametrize(
    ("method", "path", "limit"),
    [
        ("POST", "/registry-imports", 8 * 1024),
        ("POST", "/dockerfile-builds", 2 * 1024 * 1024),
        ("POST", "/git-builds", 64 * 1024),
        ("POST", "/instances", 256 * 1024),
        ("POST", f"/instances/{RESOURCE_ID}/advance", 1024),
        ("POST", f"/instances/{RESOURCE_ID}/stop", 0),
        ("POST", f"/instances/{RESOURCE_ID}/resume", 0),
        ("POST", f"/instances/{RESOURCE_ID}/lifecycle/renew", 0),
        ("DELETE", f"/instances/{RESOURCE_ID}", 0),
        ("DELETE", f"/image-jobs/{RESOURCE_ID}", 0),
    ],
)
@pytest.mark.parametrize("declared_length", [False, True])
async def test_browser_hub_caps_body_before_upstream(
    api_client, monkeypatch, browser_hub, method, path, limit, declared_length
):
    monkeypatch.setattr("app.services.service_proxy._get_internal_endpoint", _unexpected_catalog)
    consumed = []

    async def chunks():
        for index, size in enumerate((limit, 1, 1)):
            consumed.append(index)
            yield b"x" * size

    headers = {**browser_hub, "Content-Type": "application/json"}
    if declared_length:
        headers["Content-Length"] = str(limit + 2)
    response = await api_client.request(method, BASE + path, headers=headers, content=chunks())

    assert response.status_code == 413
    assert consumed == ([] if declared_length else [0, 1])
    if path.startswith("/instances"):
        assert response.headers["cache-control"] == "private, no-store"


async def test_browser_hub_forwards_body_at_exact_limit(api_client, monkeypatch, browser_hub):
    payload = b"x" * (8 * 1024)

    async def chunks():
        yield payload[:4096]
        yield payload[4096:]

    def upstream(outgoing):
        assert outgoing.content == payload
        return httpx.Response(202, stream=_UnreadStream(b"{}"))

    _use_transport(monkeypatch, httpx.MockTransport(upstream))
    assert (await api_client.post(BASE + "/registry-imports", headers=browser_hub, content=chunks())).status_code == 202


@pytest.mark.parametrize(
    ("headers", "status", "error"),
    [
        ({"X-Auth-Token": "caller-token"}, 401, None),
        ({"Authorization": "Bearer ppk_v1_example"}, 403, "ACTION_DENIED"),
        ({"Authorization": "Bearer ppk_v1_example", "X-Auth-Token": "caller-token"}, 401, "AUTH_REQUIRED"),
    ],
)
async def test_browser_hub_new_routes_do_not_accept_native_credentials(api_client, monkeypatch, headers, status, error):
    monkeypatch.setattr(get_settings(), "service_palimpsest_enabled", True)
    service = AsyncMock(side_effect=AssertionError("Rejected credentials must not reach Hub"))
    monkeypatch.setattr("app.api.palimpsest.hub.package_key_proxy", service)
    monkeypatch.setattr("app.api.palimpsest.hub.resolve_token_info", service)

    response = await api_client.post(BASE + "/instances", headers=headers, json={})

    assert response.status_code == status
    if error:
        assert response.json()["error"]["code"] == error
    else:
        assert response.json()["detail"] == "Keystone credentials are not accepted by this gateway"
    service.assert_not_awaited()


@pytest.mark.asyncio
async def test_palimpsest_hub_disabled_by_default(api_client, monkeypatch):
    """When service_palimpsest_enabled is False (default), router returns 503."""
    monkeypatch.setattr(get_settings(), "service_palimpsest_enabled", False)

    response = await api_client.get("/api/v1/palimpsest/hub/layers")
    assert response.status_code == 503


@pytest.mark.asyncio
async def test_palimpsest_hub_proxy_requires_auth(api_client, monkeypatch):
    """Protected Hub endpoints return 401 without auth when enabled."""
    monkeypatch.setattr(get_settings(), "service_palimpsest_enabled", True)
    monkeypatch.setattr("app.services.service_proxy._get_internal_endpoint", _unexpected_catalog)

    response = await api_client.get(BASE + "/layers")

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_hub_identity_read_survives_native_panel_denial_but_not_membership_revocation(
    api_client, monkeypatch, validated_identity, current_access
):
    monkeypatch.setattr(get_settings(), "service_palimpsest_enabled", True)

    async def identity(request, **_kwargs):
        request.state.token_info = validated_identity
        return validated_identity

    monkeypatch.setattr("app.api.palimpsest.hub.resolve_token_info", identity)
    native_actor = {
        "user_id": "caller-user",
        "project_id": "caller-project",
        "is_system_admin": False,
        "capabilities": {"inventory": True, "download": False, "build": False},
    }
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200, headers={"content-type": "application/json"}, stream=_UnreadStream(json.dumps(native_actor).encode())
        )
    )
    client = _use_transport(monkeypatch, transport)
    headers = {"Authorization": "Bearer browser-jwt"}
    response = await api_client.get(BASE + "/me", headers=headers)
    assert response.status_code == 200
    assert response.json()["capabilities"] == {"inventory": True, "download": False, "build": False}
    assert response.headers["cache-control"] == "private, no-store"
    assert client.is_closed
    assert (await api_client.get(BASE + "/projects/current", headers=headers)).status_code == 403

    current_access["roles"] = []
    monkeypatch.setattr("app.services.service_proxy._get_internal_endpoint", _unexpected_catalog)
    assert (await api_client.get(BASE + "/me", headers=headers)).status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("authorization", [None, "Bearer ppk_v1_" + SESSION + "." + "A" * 43])
async def test_hub_identity_requires_browser_authority(api_client, monkeypatch, authorization):
    monkeypatch.setattr(get_settings(), "service_palimpsest_enabled", True)
    monkeypatch.setattr("app.services.service_proxy._get_internal_endpoint", _unexpected_catalog)
    headers = {"Authorization": authorization} if authorization else {}
    response = await api_client.get(BASE + "/me", headers=headers)
    assert response.status_code == (403 if authorization else 401)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "ticket,status,body",
    [
        ("valid-ticket", 206, b"chunk1chunk2"),
        ("invalid-ticket", 401, b"invalid ticket"),
        ("expired-ticket", 410, b"expired ticket"),
    ],
)
async def test_palimpsest_token_download_native_authority(api_client, monkeypatch, ticket, status, body):
    """The native ticket result is preserved without importing browser authority."""
    monkeypatch.setattr(get_settings(), "service_palimpsest_enabled", True)
    monkeypatch.setattr(
        "app.services.service_proxy.resolve_service_endpoint",
        AsyncMock(return_value="http://127.0.0.1:8013"),
    )
    monkeypatch.setattr(
        "app.services.project_service.get_project_access",
        AsyncMock(side_effect=AssertionError("Tickets must not resolve browser membership")),
    )
    monkeypatch.setattr(
        "app.api.palimpsest.hub.resolve_token_info",
        AsyncMock(side_effect=AssertionError("Tickets must not validate browser credentials")),
    )
    stream = _UnreadStream(body[:6], body[6:])

    def upstream(request):
        assert request.url.path == f"/v1/image-exports/{SESSION}/download"
        assert request.url.params["dl_token"] == ticket
        assert request.headers["range"] == "bytes=0-11"
        for credential in ("authorization", "cookie", "x-auth-token", "x-project-id", "x-target-project-id"):
            assert credential not in request.headers
        headers = {"content-range": "bytes 0-11/24"} if status == 206 else {}
        return httpx.Response(status, stream=stream, headers=headers)

    client = _use_transport(monkeypatch, httpx.MockTransport(upstream))
    response = await api_client.get(
        f"{BASE}/image-exports/{SESSION}/download",
        params={"dl_token": ticket},
        headers={
            "Range": "bytes=0-11",
            "Authorization": "Bearer untrusted-browser",
            "Cookie": "session=untrusted",
            "X-Auth-Token": "forged-keystone",
            "X-Project-Id": "forged-project",
            "X-Target-Project-Id": "forged-target",
        },
    )

    assert response.status_code == status
    assert response.content == body
    if status == 206:
        assert response.headers["content-range"] == "bytes 0-11/24"
    assert stream.closed
    assert client.is_closed


@pytest.mark.asyncio
async def test_package_key_cannot_use_export_ticket(api_client, monkeypatch):
    monkeypatch.setattr(get_settings(), "service_palimpsest_enabled", True)
    monkeypatch.setattr(
        "app.services.service_proxy.resolve_service_endpoint",
        AsyncMock(side_effect=AssertionError("Package key must not reach ticket transport")),
    )

    response = await api_client.get(
        f"{BASE}/image-exports/{SESSION}/download?dl_token=valid-ticket",
        headers={"Authorization": "Bearer ppk_v1_package-key"},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACTION_DENIED"


@pytest.mark.asyncio
async def test_service_proxy_unavailable_503(monkeypatch, validated_identity, current_access):
    """An authorized caller sees 503 when trusted discovery has no endpoint."""
    request = _make_request(token_info=validated_identity)
    monkeypatch.setattr("app.services.service_proxy._get_internal_endpoint", lambda *_args: None)

    response = await proxy("palimpsest", request, "/v1/layers")

    assert response.status_code == 503
    assert b"palimpsest" in response.body


@pytest.mark.asyncio
async def test_service_proxy_range_download_stream(monkeypatch, validated_identity, current_access):
    current_access["roles"] = ["member"]
    request = _make_request(
        path=f"/layers/{DIGEST}/blob",
        headers={
            "Range": "bytes=6-17",
            "Authorization": "Bearer browser-jwt",
            "Cookie": "session=private",
            "X-Auth-Token": "forged-token",
            "X-Project-Id": "forged-project",
            "X-Target-Project-Id": "forged-target",
        },
        token_info=validated_identity,
    )
    stream = _UnreadStream(b"chunk1", b"chunk2")

    def upstream(outgoing):
        assert outgoing.headers["range"] == "bytes=6-17"
        assert outgoing.headers["x-auth-token"] == validated_identity["token"]
        assert outgoing.headers["x-project-id"] == validated_identity["project_id"]
        for credential in ("authorization", "cookie", "x-target-project-id"):
            assert credential not in outgoing.headers
        return httpx.Response(
            206,
            stream=stream,
            headers={
                "content-type": "application/octet-stream",
                "content-range": "bytes 6-17/24",
                "content-length": "12",
                "connection": "keep-alive",
            },
        )

    client = _use_transport(monkeypatch, httpx.MockTransport(upstream))
    response = await proxy("palimpsest", request, f"/v1/layers/{DIGEST}/blob")

    assert response.status_code == 206
    assert response.headers["content-range"] == "bytes 6-17/24"
    assert response.headers["content-type"] == "application/octet-stream"
    assert "content-length" not in response.headers
    assert "connection" not in response.headers
    assert stream.read_chunks == []
    assert not stream.closed
    assert not client.is_closed
    iterator = response.body_iterator
    assert await anext(iterator) == b"chunk1"
    assert stream.read_chunks == [b"chunk1"]
    assert await anext(iterator) == b"chunk2"
    with pytest.raises(StopAsyncIteration):
        await anext(iterator)
    assert stream.closed
    assert client.is_closed


@pytest.mark.asyncio
async def test_service_proxy_resumable_upload_stream(monkeypatch, validated_identity, current_access):
    current_access["roles"] = ["member"]
    request = _make_request(
        method="PATCH",
        path=f"/uploads/{SESSION}",
        headers={
            "Upload-Offset": "1024",
            "Upload-Length": "2048",
            "Upload-Metadata": "filename bGF5ZXIuc3FzaA==",
            "Tus-Resumable": "1.0.0",
            "Upload-Checksum": "sha256 ZGlnZXN0",
            "Content-Length": "6",
        },
        body_chunks=(b"up", b"load"),
        token_info=validated_identity,
    )
    received = []
    stream = _UnreadStream()

    class UploadTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, outgoing):
            assert outgoing.url.path == f"/v1/uploads/{SESSION}"
            assert outgoing.method == "PATCH"
            assert outgoing.headers["upload-offset"] == "1024"
            assert outgoing.headers["content-length"] == "6"
            assert outgoing.headers["upload-length"] == "2048"
            assert outgoing.headers["upload-metadata"] == "filename bGF5ZXIuc3FzaA=="
            assert outgoing.headers["tus-resumable"] == "1.0.0"
            assert outgoing.headers["upload-checksum"] == "sha256 ZGlnZXN0"
            async for chunk in outgoing.stream:
                if chunk:
                    received.append(chunk)
            # Unlike MockTransport, this transport does not pre-buffer the
            # request; the native offset advances after consuming both chunks.
            assert received == [b"up", b"load"]
            return httpx.Response(204, stream=stream, headers={"upload-offset": "1030", "tus-resumable": "1.0.0"})

    client = _use_transport(monkeypatch, UploadTransport())
    response = await proxy("palimpsest", request, f"/v1/uploads/{SESSION}")

    assert response.status_code == 204
    assert response.headers["upload-offset"] == "1030"
    assert response.headers["tus-resumable"] == "1.0.0"
    assert not hasattr(request, "_body")
    assert [chunk async for chunk in response.body_iterator] == []
    assert stream.closed
    assert client.is_closed


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["missing-identity", "membership-revoked", "provider-outage"])
async def test_browser_authority_fails_closed_before_discovery(
    monkeypatch, validated_identity, current_access, failure
):
    validated_identity["roles"] = ["member"]
    expected = 403
    if failure == "missing-identity":
        validated_identity.pop("user_id")
        expected = 401
    elif failure == "membership-revoked":
        current_access["roles"] = []
    else:
        monkeypatch.setattr(
            "app.services.project_service.get_project_access",
            AsyncMock(side_effect=HTTPException(503, "Current access unavailable")),
        )
        expected = 503
    monkeypatch.setattr("app.services.service_proxy._get_internal_endpoint", _unexpected_catalog)
    request = _make_request(token_info=validated_identity)

    with pytest.raises(HTTPException) as failure:
        await proxy("palimpsest", request, "/v1/layers")

    assert failure.value.status_code == expected


@pytest.mark.asyncio
async def test_verified_system_identity_cannot_use_browser_publication(monkeypatch, validated_identity, current_access):
    current_access["roles"] = ["member"]
    validated_identity["is_system_admin"] = True
    monkeypatch.setattr("app.services.service_proxy._get_internal_endpoint", _unexpected_catalog)
    request = _make_request(method="PATCH", path=f"/uploads/{SESSION}", token_info=validated_identity)

    with pytest.raises(HTTPException) as failure:
        await proxy("palimpsest", request, f"/v1/uploads/{SESSION}")

    assert failure.value.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["projects/current", "projects/owner-namespace/keys"])
async def test_native_owner_routes_reject_ordinary_browser_credentials(api_client, monkeypatch, path):
    monkeypatch.setattr(get_settings(), "service_palimpsest_enabled", True)
    monkeypatch.setattr("app.services.service_proxy._get_internal_endpoint", _unexpected_catalog)

    response = await api_client.get(BASE + "/" + path, headers={"Authorization": "Bearer browser-jwt"})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACTION_DENIED"


@pytest.mark.asyncio
async def test_native_upstream_failure_returns_unavailable(monkeypatch, validated_identity, current_access):
    def unavailable(outgoing):
        raise httpx.ConnectError("native Hub unavailable", request=outgoing)

    client = _use_transport(monkeypatch, httpx.MockTransport(unavailable))
    response = await proxy("palimpsest", _make_request(token_info=validated_identity), "/v1/layers")

    assert response.status_code == 503
    assert b"palimpsest" in response.body
    assert client.is_closed


@pytest.mark.parametrize("root", ["published-images", "image-jobs"])
@pytest.mark.parametrize(
    ("status", "detail", "code"),
    [
        (409, "image is used by an instance", "IMAGE_IN_USE"),
        (409, "image belongs to an image job; delete the image job", "IMAGE_HAS_JOB"),
        (409, "managed images cannot be deleted", "IMAGE_MANAGED"),
        (409, "image is referenced by another resource", "IMAGE_REFERENCED"),
        (409, "image job is still running", "IMAGE_JOB_RUNNING"),
        (409, "private upstream text", "IMAGE_CONFLICT"),
        (409, ["private upstream text"], "IMAGE_CONFLICT"),
        (404, "published image not found", "IMAGE_NOT_FOUND"),
        (403, "private upstream text", "ACTION_DENIED"),
        (401, "private upstream text", "AUTH_REQUIRED"),
        (422, "private upstream text", "REQUEST_FAILED"),
        (429, "30 per 1 minute", "RATE_LIMITED"),
        (500, "private upstream text", "RESULT_UNKNOWN"),
        (504, "private upstream text", "RESULT_UNKNOWN"),
    ],
)
async def test_image_deletion_refusals_have_stable_codes(
    api_client, monkeypatch, browser_hub, root, status, detail, code
):
    stream = _UnreadStream(json.dumps({"detail": detail}).encode())
    calls = []

    def upstream(outgoing):
        calls.append(outgoing.method)
        return httpx.Response(status, headers={"retry-after": "17"}, stream=stream)

    client = _use_transport(monkeypatch, httpx.MockTransport(upstream))
    response = await api_client.delete(f"{BASE}/{root}/{RESOURCE_ID}", headers=browser_hub)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert "upstream" not in response.text
    assert response.headers["retry-after"] == "17"
    assert response.headers["cache-control"] == "private, no-store"
    assert calls == ["DELETE"]
    assert stream.closed
    assert client.is_closed


async def test_published_image_deletion_passes_an_empty_success(api_client, monkeypatch, browser_hub):
    _use_transport(monkeypatch, httpx.MockTransport(lambda _request: httpx.Response(204, stream=_UnreadStream(b""))))
    response = await api_client.delete(f"{BASE}/published-images/{RESOURCE_ID}", headers=browser_hub)
    assert (response.status_code, response.content) == (204, b"")
    assert response.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"detail":"' + b"x" * 20_000 + b'"}'])
async def test_malformed_or_oversized_conflict_stays_generic(api_client, monkeypatch, browser_hub, body):
    client = _use_transport(
        monkeypatch, httpx.MockTransport(lambda _request: httpx.Response(409, stream=_UnreadStream(body)))
    )
    response = await api_client.delete(f"{BASE}/published-images/{RESOURCE_ID}", headers=browser_hub)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IMAGE_CONFLICT"
    assert client.is_closed


async def test_lost_deletion_answer_is_unknown_and_sent_once(api_client, monkeypatch, browser_hub):
    calls = []

    def upstream(outgoing):
        calls.append(outgoing.url.path)
        raise httpx.ReadTimeout("private upstream text", request=outgoing)

    client = _use_transport(monkeypatch, httpx.MockTransport(upstream))
    response = await api_client.delete(f"{BASE}/published-images/{RESOURCE_ID}", headers=browser_hub)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "RESULT_UNKNOWN"
    assert "upstream" not in response.text
    assert calls == [f"/v1/published-images/{RESOURCE_ID}"]
    assert client.is_closed


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "published-images"),
        ("DELETE", f"published-images/{RESOURCE_ID}"),
        ("DELETE", f"image-jobs/{RESOURCE_ID}"),
    ],
)
async def test_hub_images_never_use_another_projects_token(
    api_client, monkeypatch, browser_hub, validated_identity, method, path
):
    validated_identity["connection_project_id"] = "foreign-project"
    monkeypatch.setattr("app.services.service_proxy._get_internal_endpoint", _unexpected_catalog)
    response = await api_client.request(method, f"{BASE}/{path}", headers=browser_hub)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "PROJECT_SCOPE_MISMATCH"


async def test_non_member_cannot_delete_a_published_image(api_client, monkeypatch, browser_hub, current_access):
    current_access["roles"] = []
    monkeypatch.setattr("app.services.service_proxy._get_internal_endpoint", _unexpected_catalog)
    response = await api_client.delete(f"{BASE}/published-images/{RESOURCE_ID}", headers=browser_hub)
    assert response.status_code == 403
    assert response.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize(("method", "path"), [("GET", ""), ("DELETE", f"/{RESOURCE_ID}")])
async def test_package_key_cannot_reach_published_images(api_client, monkeypatch, method, path):
    monkeypatch.setattr(get_settings(), "service_palimpsest_enabled", True)
    monkeypatch.setattr("app.services.service_proxy._get_internal_endpoint", _unexpected_catalog)
    response = await api_client.request(
        method,
        f"{BASE}/published-images{path}",
        headers={"Authorization": "Bearer ppk_v1_" + SESSION + "." + "A" * 43},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACTION_DENIED"
