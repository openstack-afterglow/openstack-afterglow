"""Fixed Hub quota routes with simulated caller and Hub; no external connections."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api import deps
from app.api.palimpsest import catalog, hub, quota_admin
from app.services import service_proxy

BASE = "/api/v1/admin/palimpsest/image-quota"
AUTH = {
    "Authorization": "Bearer " + "fixture" + ".jwt",
    "X-Project-Id": "browser-project",
    "X-Target-Project-Id": "ignored",
}
NATIVE_IDENTITY = "fixture" + "-native"
LIMITS = {"max_images": "0", "max_chain_bytes": "9223372036854775807", "max_source_bytes": None}
NATIVE = {"max_images": 0, "max_chain_bytes": 2**63 - 1, "max_source_bytes": None}


@pytest.fixture
def setup(monkeypatch):
    app = FastAPI()
    app.include_router(quota_admin.router, prefix=BASE)
    identity = {
        "token": NATIVE_IDENTITY,
        "project_id": "browser-project",
        "connection_project_id": "original-project",
        "_live_system_admin": True,
    }
    # Exercise the actual browser admin dependency; replace only its JWT and
    # Keystone grant checks.
    resolver = AsyncMock(return_value=identity)
    monkeypatch.setattr(deps, "_resolve_jwt_token_info", resolver)
    guard = AsyncMock(return_value=identity)
    monkeypatch.setattr(catalog, "require_admin", guard)
    monkeypatch.setattr(hub, "get_settings", lambda: SimpleNamespace(service_palimpsest_enabled=True))
    monkeypatch.setattr(service_proxy, "_configured_internal_endpoint", lambda _: "https://hub.invalid")
    upstream = AsyncMock()
    monkeypatch.setattr(service_proxy, "_package_request", upstream)
    return TestClient(app), identity, resolver, guard, upstream


def policy(tier, visibility, scope, source="stored"):
    return {"tier": tier, "visibility": visibility, "scope": scope, "source": source, **NATIVE, "unknown": "omit"}


def test_default_read_and_write_preserve_exact_limits_and_native_identity(setup):
    client, _, resolver, guard, upstream = setup
    upstream.return_value = JSONResponse(
        {
            "items": [
                policy(tier, visibility, scope)
                for tier in ("free", "paid")
                for visibility, scope in (("public", "user"), ("internal", "project"), ("private", "user"))
            ],
        }
    )
    response = client.get(f"{BASE}/policies", headers=AUTH)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert len(response.json()["items"]) == 4
    assert response.json()["items"][0] == {"tier": "free", "visibility": "public", "source": "stored", **LIMITS}
    upstream.return_value = JSONResponse(policy("paid", "public", "user"))
    response = client.put(f"{BASE}/policies/paid/public", headers=AUTH, json=LIMITS)
    assert response.status_code == 200
    assert upstream.await_args.args[1] == "/v1/admin/image-quota/policies/paid/public"
    assert upstream.await_args.kwargs == {
        "endpoint": "https://hub.invalid",
        "method": "PUT",
        "query": None,
        "headers": {
            "x-auth-token": NATIVE_IDENTITY,
            "x-project-id": "original-project",
            "accept": "application/json",
        },
        "stream": False,
        "forward_body": False,
        "json_body": NATIVE,
    }
    assert resolver.await_args.kwargs == {"preserve_original": True}
    assert guard.await_count == 2


@pytest.mark.parametrize(("kind", "visibility"), [("user", "public"), ("project", "internal")])
def test_effective_scope_and_override_reset(setup, kind, visibility):
    client, _, _, _, upstream = setup
    subject = "Exact-Keystone.ID"
    target = {"subject_kind": kind, "subject_id": subject}
    scope = {
        "visibility": visibility,
        "scope": kind,
        "subject_id": subject,
        "tier": "free",
        "source": "override",
        **NATIVE,
    }
    scopes = [scope, {**scope, "visibility": "private"}] if kind == "user" else [scope]
    upstream.return_value = JSONResponse({**target, "tier": "free", "scopes": scopes})
    response = client.get(f"{BASE}/usage/{kind}/{subject}", headers=AUTH)
    assert response.json() == {"tier": "free", "visibility": visibility, "source": "override", **LIMITS}
    assert upstream.await_args.args[1] == "/v1/admin/image-quota/usage"
    assert upstream.await_args.kwargs["query"] == target
    path = f"/overrides/{kind}/{subject}/{visibility}"
    upstream.return_value = JSONResponse({**target, "visibility": visibility, "new_limits": NATIVE})
    assert client.put(BASE + path, headers=AUTH, json=LIMITS).json() == {"ok": True}
    assert upstream.await_args.args[1] == "/v1/admin/image-quota" + path
    assert upstream.await_args.kwargs["json_body"] == NATIVE
    upstream.return_value = JSONResponse({**target, "visibility": visibility, "new_limits": None})
    assert client.delete(BASE + path, headers=AUTH).json() == {"ok": True}
    assert upstream.await_args.kwargs["method"] == "DELETE"
    assert upstream.await_args.kwargs["json_body"] is None


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {**LIMITS, "extra": 0},
        *[{**LIMITS, "max_images": value} for value in (True, 1, 1.5, "-1", "1.5", "00", "9223372036854775808", "1\n")],
    ],
)
def test_invalid_limits_never_reach_hub(setup, bad):
    client, _, _, _, upstream = setup
    assert client.put(f"{BASE}/overrides/user/subject/public", headers=AUTH, json=bad).status_code == 422
    upstream.assert_not_awaited()


def test_scope_identity_and_body_bounds_fail_closed(setup):
    client, _, _, _, upstream = setup
    for path in (
        "/overrides/user/S/internal",
        "/overrides/project/S/public",
        "/overrides/project/S/private",
        "/overrides/user/S/private",
        "/overrides/user/_bad/public",
        "/policies/free/private",
    ):
        assert client.put(BASE + path, headers=AUTH, json=LIMITS).status_code == 422
    assert client.put(f"{BASE}/policies/free/public", headers=AUTH, content=b" " * 4097).status_code == 413
    upstream.assert_not_awaited()


def test_requires_live_human_admin_and_original_project_scope(setup):
    client, identity, resolver, guard, upstream = setup
    assert client.get(f"{BASE}/policies").status_code == 401
    package_headers = {"Authorization": "Bearer " + "ppk_v1_" + "fixture"}
    assert client.get(f"{BASE}/policies", headers=package_headers).status_code == 401
    assert client.get(f"{BASE}/policies", headers={**AUTH, "X-Auth-Token": NATIVE_IDENTITY}).status_code == 401
    resolver.assert_not_awaited()
    guard.side_effect = HTTPException(403, "no current system grant")
    assert client.get(f"{BASE}/policies", headers=AUTH).status_code == 403
    assert client.delete(f"{BASE}/overrides/user/S/public", headers=AUTH).status_code == 403
    guard.side_effect = None
    identity["_live_system_admin"] = False
    assert client.get(f"{BASE}/policies", headers=AUTH).status_code == 403
    identity["_live_system_admin"] = True
    identity["connection_project_id"] = ""
    assert client.get(f"{BASE}/policies", headers=AUTH).status_code == 403
    upstream.assert_not_awaited()


@pytest.mark.parametrize("status", [200, 403, 404, 503])
def test_unknown_or_unavailable_hub_is_not_a_value_and_does_not_leak(setup, status):
    client, _, _, _, upstream = setup
    upstream.return_value = JSONResponse(
        {"detail": "untrusted upstream text"}, status_code=status, headers={"x-upstream-only": "omit"}
    )
    response = client.get(f"{BASE}/policies", headers=AUTH)
    assert response.status_code == (403 if status == 403 else 503)
    assert response.headers["cache-control"] == "private, no-store"
    assert "x-upstream-only" not in response.headers
    assert "untrusted upstream text" not in response.text


ROUTES = [
    ("GET", "/policies"),
    ("PUT", "/policies/free/public"),
    ("GET", "/usage/user/S"),
    ("PUT", "/overrides/user/S/public"),
    ("DELETE", "/overrides/project/S/internal"),
]


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_every_route_refuses_anonymous_and_non_admin_callers(setup, method, path):
    client, _, _, guard, upstream = setup
    body = {"json": LIMITS} if method == "PUT" else {}
    assert client.request(method, BASE + path, **body).status_code == 401
    guard.side_effect = HTTPException(403, "no current system grant")
    assert client.request(method, BASE + path, headers=AUTH, **body).status_code == 403
    upstream.assert_not_awaited()


def test_the_application_serves_exactly_the_checked_routes_and_audits_them():
    from app.main import _resource_for_path, app

    served = {
        (method, route.path)
        for route in app.routes
        if getattr(route, "path", "").startswith(BASE)
        for method in route.methods
    }
    assert served == {
        ("GET", BASE + "/policies"),
        ("PUT", BASE + "/policies/{tier}/{visibility}"),
        ("GET", BASE + "/usage/{kind}/{subject_id}"),
        ("PUT", BASE + "/overrides/{kind}/{subject_id}/{visibility}"),
        ("DELETE", BASE + "/overrides/{kind}/{subject_id}/{visibility}"),
    }
    assert _resource_for_path(BASE + "/overrides/user/S/public") == ("palimpsest_image_quota", "overrides")
