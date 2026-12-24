"""Real auth routes, JWT/Redis Lua and v3 token HTTP; synthetic native directory.

No live Keystone, provider, cloud mutation or production data is exercised.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from urllib.parse import urlsplit

import jwt.api_jwt
import pytest
import requests
from keystoneauth1.identity.v3.password import Password as NativePassword
from keystoneauth1.identity.v3.token import Token as NativeToken
from keystoneauth1.session import Session as NativeSession
from requests.adapters import BaseAdapter

from app.api.identity import auth
from app.main import app
from app.services import activity as activity_svc
from app.services import jwt_service, keystone, session_store
from app.services.login_monitoring import _login_method
from tests.ownership_journal import ownership_journal as ownership_journal
from tests.test_admin_events import event_db as event_db
from tests.test_domain_projects import domain_native as domain_native
from tests.test_domain_projects import grant
from tests.test_login_native_operation import login as fresh_login
from tests.test_login_native_operation import native_login as native_login
from tests.test_login_native_operation import provider_login

_REAL_ACTIVITY_RECORD = activity_svc.record
_REFRESH_COOKIE = "afterglow_refresh"


async def organization_login(client, *, method="password", monkeypatch=None):
    """Scope-revocation proofs begin with an explicit authorized organization choice."""
    response = await fresh_login(client) if method == "password" else await provider_login(client, monkeypatch)
    if response.status_code != 200:
        return response
    refresh_claims(response)
    return await client.post(
        "/api/v1/auth/token/workspace",
        json={"domain_id": "tenant-a", "project_id": "work-a"},
        headers=headers(response.json()),
    )


@pytest.fixture
async def login_proof(native_login, monkeypatch, ownership_journal):
    client, state = native_login
    state.revoked = set()
    state.revoked_users = set()
    state.issued = {"native:ordinary:": ("ordinary", "")}
    state.native_requests = []
    state.passwords = {uid: "valid" for uid in state.user_rows}
    state.password_posts = []
    state.password_status = 204
    state.password_response_lost = False
    state.redirect_requests = []
    state.substitute = None
    state.password_substitute = None
    # Keystone token exchanges retain the original root's expiry; they do not
    # turn token authentication into a renewable password/IdP credential.
    state.native_expires = datetime.now(UTC) + timedelta(hours=1)
    state.raw.append(grant("manager", user="ordinary", project="default-a"))
    state.raw.append(grant("project_admin", user="ordinary", project="work-a"))

    def reply(request, status, body, token=None):
        response = requests.Response()
        response.status_code = status
        response.request = request
        response.url = request.url
        response.headers["Content-Type"] = "application/json"
        if token:
            response.headers["X-Subject-Token"] = token
        response._content = json.dumps(body).encode()
        return response

    def roles(uid, pid):
        ids = {row.role["id"] for row in state.assignments(user=uid, project=pid, effective=True)} if pid else set()
        while True:
            expanded = ids | {
                child["id"] for edge in state.edges if edge["prior_role"]["id"] in ids for child in edge["implies"]
            }
            if expanded == ids:
                return [{"id": rid, "name": rid} for rid in sorted(ids)]
            ids = expanded

    class NativeHTTP(BaseAdapter):
        def send(self, request, **kwargs):
            path = urlsplit(request.url).path.rstrip("/")
            state.native_requests.append((request.method, path))
            if urlsplit(request.url).hostname == "sink.test":
                state.redirect_requests.append(request)
                return reply(request, 204, {})
            if path.startswith("/v3/users/"):
                # Default member RBAC denies generic PATCH. Self-service POST
                # validates the old password without RBAC; this fixture also
                # asserts Afterglow's stricter exact proof-token wire contract.
                if request.method != "POST" or not path.endswith("/password"):
                    return reply(request, 403, {"error": {"message": "Admin required"}})
                state.password_posts.append(request)
                uid = path.split("/")[3]
                proof = request.headers.get("X-Auth-Token")
                if proof not in state.issued or state.issued[proof] != (uid, ""):
                    return reply(request, 403, {"error": {"message": "Self identity required"}})
                payload = json.loads(request.body)["user"]
                if payload["original_password"] != state.passwords[uid]:
                    return reply(request, 401, {"error": {"message": "Original password rejected"}})
                if state.password_status != 204:
                    response = reply(request, state.password_status, {"error": {"message": "Credential denied"}})
                    if state.password_status in {301, 302, 303, 305, 307, 308}:
                        response.headers["Location"] = "https://sink.test/credential-sink"
                    return response
                state.passwords[uid] = payload["password"]
                # Keystone identity.Manager.change_password emits a user-wide
                # revocation event after commit (upstream e226ae14f5da354a,
                # identity/core.py:1703 and revoke/core.py:revoke_by_user).
                # Only already-issued tokens are revoked; future login works.
                state.revoked.update(token for token, subject in state.issued.items() if subject[0] == uid)
                if state.password_response_lost:
                    raise requests.ConnectionError("Response lost after commit")
                return reply(request, 204, {})
            assert request.method == "POST" and path == "/v3/auth/tokens", (request.method, request.url)
            data = json.loads(request.body)["auth"]
            identity = data["identity"]
            substitute = (state.password_substitute or state.substitute) if "password" in identity else state.substitute
            if "password" in identity:
                user = identity["password"]["user"]
                uid = user.get("name") or user.get("id")
                if user.get("domain", {}).get("id") != state.user_rows[uid].domain_id:
                    return reply(request, 401, {"error": {"message": "Invalid identity domain"}})
                if user["password"] != state.passwords[uid]:
                    return reply(request, 401, {"error": {"message": "Invalid password"}})
            else:
                proof = identity["token"]["id"]
                if proof not in state.issued:
                    return reply(request, 401, {"error": {"message": "Invalid token"}})
                uid = state.issued[proof][0]
                if proof in state.revoked or uid in state.revoked_users:
                    return reply(request, 401, {"error": {"message": "Invalid token"}})
            pid = data.get("scope", {}).get("project", {}).get("id", "") if isinstance(data.get("scope"), dict) else ""
            if not state.user_rows[uid].enabled or pid and not state.assignments(user=uid, project=pid, effective=True):
                return reply(request, 401, {"error": {"message": "Access denied"}})
            wrong_subject = (substitute == "subject" and pid) or (substitute == "unscoped_subject" and not pid)
            actual_uid = "second" if wrong_subject else uid
            actual_pid = "default-a" if state.substitute == "project" and pid else pid
            wrong_home = (substitute == "identity" and pid) or (substitute == "unscoped_identity" and not pid)
            home = "tenant-b" if wrong_home else state.user_rows[actual_uid].domain_id
            token = f"native:{actual_uid}:{actual_pid}:{len(state.issued)}"
            state.issued[token] = (actual_uid, actual_pid)
            now = datetime.now(UTC)
            body = {
                "methods": ["token"],
                "issued_at": now.isoformat(),
                "expires_at": state.native_expires.isoformat(),
                "user": {"id": actual_uid, "name": actual_uid, "domain": {"id": home, "name": home}},
                "roles": roles(actual_uid, actual_pid),
                "catalog": [],
            }
            if actual_pid:
                project = state.project_rows[actual_pid]
                body["project"] = {
                    "id": actual_pid,
                    "name": project.name,
                    "domain": {
                        "id": "tenant-a" if state.substitute == "project_domain" else project.domain_id,
                        "name": project.domain_id,
                    },
                }
            return reply(request, 201, {"token": body}, token)

        def close(self):
            pass

    def native_session(**kwargs):
        transport = requests.Session()
        transport.mount("https://native.test/", NativeHTTP())
        transport.mount("https://sink.test/", NativeHTTP())
        return NativeSession(session=transport, **kwargs)

    original_revoke = state.roles.revoke

    def revoke(role, **kwargs):
        result = original_revoke(role, **kwargs)
        if kwargs.get("project"):
            state.revoked.update(
                token
                for token, (uid, pid) in state.issued.items()
                if uid == kwargs.get("user") and pid == kwargs["project"]
            )
        return result

    monkeypatch.setattr(state.roles, "revoke", revoke)
    monkeypatch.setattr(keystone.v3, "Password", NativePassword)
    monkeypatch.setattr(keystone.v3, "Token", NativeToken)
    monkeypatch.setattr(keystone.native_transport, "create_session", native_session)
    # Logout's directory boundary is synthetic, but browser/family invalidation
    # and the native credential rejected on future exchanges are real here.
    monkeypatch.setattr(keystone, "revoke_token", lambda token: state.revoked.add(token))
    state.app = app
    yield client, state


def refresh_claims(response):
    assert response.json()["refresh_token"] is None
    return jwt_service.verify_refresh(response.cookies[_REFRESH_COOKIE])


async def stored(response):
    jti = refresh_claims(response)["jti"]
    return jti, await session_store.get_session(jti)


def headers(tokens):
    return {"Authorization": f"Bearer {tokens['token']}"}


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["password", "provider"])
async def test_browser_metadata_survives_refresh_and_scope_switches(login_proof, monkeypatch, method):
    client, _ = login_proof
    original_ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36 Edg/142.0.3595.53"
    )
    client.headers["User-Agent"] = original_ua
    response = await fresh_login(client) if method == "password" else await provider_login(client, monkeypatch)
    assert response.status_code == 200, response.text
    tokens = response.json()
    original_jti, original = await stored(response)
    assert (original["browser_name"], original["browser_major"]) == ("Edge", "142")
    assert "user_agent" not in original
    assert original_ua not in json.dumps(original)

    # A changed refresh/switch request must not rewrite the login's reported client.
    client.headers["User-Agent"] = "Mozilla/5.0 Chrome/143.0.0.0 Safari/537.36"
    transitions = [
        ("/api/v1/auth/refresh", {}),
        ("/api/v1/auth/token/workspace", {"json": {"domain_id": "tenant-a", "project_id": "work-a"}}),
        ("/api/v1/auth/token/project", {"json": {"project_id": "default-a"}}),
    ]
    for path, options in transitions:
        changed = await client.post(path, headers=headers(tokens), **options)
        assert changed.status_code == 200, changed.text
        tokens = changed.json()
        current_jti, current = await stored(changed)
        assert current_jti != original_jti
        assert (current["browser_name"], current["browser_major"]) == ("Edge", "142")
        listed = await client.get("/api/v1/auth/sessions", headers=headers(tokens))
        assert listed.status_code == 200, listed.text
        rows = listed.json()["sessions"]
        assert len(rows) == 1
        assert rows[0]["is_current"] is True
        assert (rows[0]["browser_name"], rows[0]["browser_major"]) == ("Edge", "142")
        assert "keystone_token" not in rows[0] and "user_agent" not in rows[0]


@pytest.fixture
async def selected_domain_login_proof(login_proof):
    client, state = login_proof
    state.raw.append(grant("project_reader", user="ordinary", project="default-b"))
    state.raw.append(grant("project_admin", user="ordinary", project="work-b"))
    response = await organization_login(client)
    assert response.status_code == 200, response.text
    selected = await client.post(
        "/api/v1/auth/token/workspace",
        json={"domain_id": "tenant-b", "project_id": "work-b"},
        headers=headers(response.json()),
    )
    assert selected.status_code == 200, selected.text
    tokens = selected.json()
    assert (tokens["identity_domain_id"], tokens["domain_id"], tokens["project_id"]) == (
        "account",
        "tenant-b",
        "work-b",
    )
    return client, state, selected


@pytest.mark.asyncio
async def test_repeated_projectless_refresh_preserves_selected_domain_and_home(selected_domain_login_proof):
    client, state, response = selected_domain_login_proof
    _, original = await stored(response)
    state.roles.revoke("project_admin", user="ordinary", project="work-b")
    grants, mutations = list(state.raw), list(state.calls)
    for _ in range(3):
        old_jti, _ = await stored(response)
        refreshed = await client.post("/api/v1/auth/refresh")
        assert refreshed.status_code == 200, refreshed.text
        tokens = refreshed.json()
        assert (tokens["domain_id"], tokens["identity_domain_id"], tokens["project_id"]) == (
            "tenant-b",
            "account",
            "",
        )
        assert tokens["roles"] == [] and tokens["can_write"] is False
        assert tokens["is_domain_manager"] is False and tokens["is_system_admin"] is False
        assert jwt_service.verify_access(tokens["token"])["project_id"] == ""
        assert await session_store.get_session(old_jti) is None
        _, current = await stored(refreshed)
        response = refreshed
        assert (current["domain_id"], current["identity_domain_id"], current["project_id"]) == (
            "tenant-b",
            "account",
            "",
        )
        assert state.issued[current["keystone_token"]] == ("ordinary", "")
        for key in ("family_id", "started_at", "origin_ip", "origin_fp", "auth_method"):
            assert current[key] == original[key]
    assert state.raw == grants and state.calls == mutations


@pytest.mark.asyncio
@pytest.mark.parametrize("refresh_first", [False, True])
@pytest.mark.parametrize("scope", ["project", "workspace", "domain"])
async def test_selected_domain_project_loss_allows_context_browse_and_recovery(
    selected_domain_login_proof, refresh_first, scope
):
    client, state, response = selected_domain_login_proof
    _, original = await stored(response)
    tokens = response.json()
    state.roles.revoke("project_admin", user="ordinary", project="work-b")
    grants, mutations = list(state.raw), list(state.calls)
    if refresh_first:
        refreshed = await client.post("/api/v1/auth/refresh")
        assert refreshed.status_code == 200, refreshed.text
        refresh_claims(refreshed)
        tokens = refreshed.json()
    for _ in range(2):
        me = await client.get("/api/v1/auth/me", headers=headers(tokens))
        assert me.status_code == 200, me.text
        assert (me.json()["domain_id"], me.json()["identity_domain_id"], me.json()["project_id"]) == (
            "tenant-b",
            "account",
            "",
        )
        assert me.json()["roles"] == [] and me.json()["can_write"] is False
        assert me.json()["is_domain_manager"] is False and me.json()["is_system_admin"] is False
        browse = await client.get("/api/v1/auth/workspaces", headers=headers(tokens))
        assert browse.status_code == 200, browse.text
        assert browse.json()["domain"]["id"] == "tenant-b"
        assert [project["id"] for project in browse.json()["projects"]] == ["default-b"]
        assert browse.json()["default_project_id"] == "default-b"
    denied = await client.get("/api/v1/auth/me", headers={**headers(tokens), "X-Project-Id": "work-a"})
    assert denied.status_code == 403, denied.text
    denied = await client.get("/api/v1/projects/current/permissions", headers=headers(tokens))
    assert denied.status_code == 403, denied.text
    assert state.raw == grants and state.calls == mutations
    body = {"project_id": "default-b"} if scope == "project" else {"domain_id": "tenant-b"}
    if scope == "workspace":
        body["project_id"] = "default-b"
    recovered = await client.post(f"/api/v1/auth/token/{scope}", json=body, headers=headers(tokens))
    assert recovered.status_code == 200, recovered.text
    tokens = recovered.json()
    assert (tokens["domain_id"], tokens["identity_domain_id"], tokens["project_id"]) == (
        "tenant-b",
        "account",
        "default-b",
    )
    assert "project_admin" not in tokens["roles"] and tokens["can_write"] is False
    _, current = await stored(recovered)
    assert current["family_id"] == original["family_id"] and current["started_at"] == original["started_at"]
    assert state.issued[current["keystone_token"]] == ("ordinary", "")
    assert state.raw == grants and state.calls == mutations


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid,status",
    [
        ("membership", 403),
        ("domain", 403),
        ("home_domain", 403),
        ("home_changed", 403),
        ("native_home", 403),
        ("native_subject", 403),
        ("native_revoked", 401),
        ("user", 401),
    ],
)
async def test_projectless_selected_domain_still_requires_live_identity_and_membership(
    selected_domain_login_proof, invalid, status
):
    client, state, _ = selected_domain_login_proof
    state.roles.revoke("project_admin", user="ordinary", project="work-b")
    refreshed = await client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200, refreshed.text
    refresh_claims(refreshed)
    tokens = refreshed.json()
    if invalid == "membership":
        state.roles.revoke("project_reader", user="ordinary", project="default-b")
    elif invalid in {"domain", "home_domain"}:
        state.domain_rows["tenant-b" if invalid == "domain" else "account"].enabled = False
    elif invalid == "home_changed":
        state.user_rows["ordinary"].domain_id = "home"
    elif invalid == "native_home":
        state.substitute = "unscoped_identity"
    elif invalid == "native_subject":
        state.substitute = "unscoped_subject"
    elif invalid == "native_revoked":
        state.revoked_users.add("ordinary")
    else:
        state.user_rows["ordinary"].enabled = False
    grants, mutations = list(state.raw), list(state.calls)
    for path in ("/api/v1/auth/me", "/api/v1/auth/workspaces"):
        rejected = await client.get(path, headers=headers(tokens))
        assert rejected.status_code == status, rejected.text
    rejected = await client.post(
        "/api/v1/auth/token/workspace",
        json={"domain_id": "tenant-b", "project_id": "default-b"},
        headers=headers(tokens),
    )
    assert rejected.status_code == status, rejected.text
    rejected = await client.post("/api/v1/auth/refresh")
    assert rejected.status_code == status, rejected.text
    assert state.raw == grants and state.calls == mutations


@pytest.mark.asyncio
@pytest.mark.parametrize("tamper", ["subject", "project", "identity", "project_domain"])
async def test_selected_context_cannot_hide_native_project_mismatch(selected_domain_login_proof, tamper):
    client, state, response = selected_domain_login_proof
    tokens = response.json()
    state.substitute = tamper
    grants, mutations = list(state.raw), list(state.calls)
    rejected = await client.get("/api/v1/auth/me", headers=headers(tokens))
    assert rejected.status_code == 403, rejected.text
    rejected = await client.post("/api/v1/auth/refresh")
    assert rejected.status_code == 403, rejected.text
    assert (await stored(response))[1] is not None
    assert state.raw == grants and state.calls == mutations


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["password", "provider"])
async def test_login_publishes_unscoped_proof_not_project_token(login_proof, monkeypatch, method):
    client, state = login_proof
    response = await organization_login(client, method=method, monkeypatch=monkeypatch)
    assert response.status_code == 200, response.text
    _, session = await stored(response)
    assert session["project_id"] == "work-a"
    assert state.issued[session["keystone_token"]] == ("ordinary", "")
    assert state.native_requests


@pytest.mark.asyncio
async def test_own_project_role_edit_renews_current_roles_without_logout(login_proof):
    client, state = login_proof
    response = await organization_login(client)
    assert response.status_code == 200, response.text
    tokens = response.json()
    jti, original = await stored(response)
    changed = await client.put(
        "/api/v1/projects/work-a/members/ordinary/roles",
        json={"role_ids": ["project_reader"]},
        headers=headers(tokens),
    )
    assert changed.status_code == 200, changed.text
    assert {state.issued[token] for token in state.revoked} == {("ordinary", "work-a")}
    me = await client.get("/api/v1/auth/me", headers=headers(tokens))
    assert me.status_code == 200, me.text
    assert "project_admin" not in me.json()["roles"]
    assert "project_reader" in me.json()["roles"]
    # Still a domain manager: the inherited project_member keeps write on every project of the domain.
    assert "project_member" in me.json()["roles"]
    assert me.json()["can_write"] is True
    _, after = await stored(response)
    assert state.issued[after["keystone_token"]] == ("ordinary", "")
    assert after["started_at"] == original["started_at"]
    assert after["family_id"] == original["family_id"]
    refreshed = await client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200, refreshed.text
    assert await session_store.get_session(jti) is None
    _, replacement = await stored(refreshed)
    assert state.issued[replacement["keystone_token"]] == ("ordinary", "")
    assert replacement["started_at"] == original["started_at"]
    assert replacement["family_id"] == original["family_id"]


@pytest.mark.asyncio
async def test_project_token_revocation_is_not_native_login_revocation(login_proof):
    client, state = login_proof
    response = await organization_login(client)
    assert response.status_code == 200, response.text
    tokens = response.json()
    state.revoked.update(token for token, (_, pid) in state.issued.items() if pid)
    me = await client.get("/api/v1/auth/me", headers=headers(tokens))
    assert me.status_code == 200, me.text
    _, session = await stored(response)
    state.revoked.add(session["keystone_token"])
    denied = await client.get("/api/v1/auth/me", headers=headers(tokens))
    assert denied.status_code == 401
    refresh = await client.post("/api/v1/auth/refresh")
    assert refresh.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("refresh_first", [False, True])
async def test_project_loss_is_403_refresh_projectless_and_selection_still_works(login_proof, refresh_first):
    client, state = login_proof
    response = await organization_login(client)
    assert response.status_code == 200, response.text
    tokens = response.json()
    assert tokens["is_domain_manager"] is True
    _, original = await stored(response)
    # Workspace selection migrates the legacy grant to the domain. Revoke that
    # grant as well as direct project access, leaving the projection stale.
    state.roles.revoke("manager", user="ordinary", domain="tenant-a")
    state.raw = [
        row
        for row in state.raw
        if row.scope.get("project", {}).get("id") != "work-a" or getattr(row, "user", {}).get("id") != "ordinary"
    ]
    effective = state.assignments(user="ordinary", project="work-a", effective=True)
    assert {row.role["id"] for row in effective} == {"project_member"}
    grants_after_removal, mutations_after_removal = list(state.raw), list(state.calls)
    # The separate Default reader grant keeps the domain accessible.
    denied = await client.get("/api/v1/projects/current/permissions", headers=headers(tokens))
    assert denied.status_code == 403, denied.text
    context = await client.get("/api/v1/auth/workspaces", headers=headers(tokens))
    assert context.status_code == 200, context.text
    selected = tokens
    if refresh_first:
        refreshed = await client.post("/api/v1/auth/refresh")
        assert refreshed.status_code == 200, refreshed.text
        refresh_claims(refreshed)
        assert refreshed.json()["project_id"] == "" and refreshed.json()["roles"] == []
        selected = refreshed.json()
    # A stale reserved manager projection is not current membership. Read/refresh
    # must reject its authority without silently provisioning or removing grants.
    assert state.raw == grants_after_removal
    assert state.calls == mutations_after_removal
    switched = await client.post(
        "/api/v1/auth/token/project", json={"project_id": "default-a"}, headers=headers(selected)
    )
    assert switched.status_code == 200, switched.text
    _, current = await stored(switched)
    assert state.issued[current["keystone_token"]] == ("ordinary", "")
    assert current["started_at"] == original["started_at"]
    assert current["origin_ip"] == original["origin_ip"]
    assert current["family_id"] == original["family_id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("tamper", ["subject", "project", "identity"])
async def test_native_project_result_cannot_substitute_session_identity(login_proof, tamper):
    client, state = login_proof
    response = await organization_login(client)
    assert response.status_code == 200, response.text
    tokens = response.json()
    state.substitute = tamper
    rejected = await client.get("/api/v1/auth/me", headers=headers(tokens))
    assert rejected.status_code == 403, rejected.text
    assert (await stored(response))[1] is not None


@pytest.mark.asyncio
async def test_broad_native_user_revocation_and_explicit_logout_are_terminal(login_proof):
    client, state = login_proof
    response = await organization_login(client)
    assert response.status_code == 200, response.text
    tokens = response.json()
    old_refresh = response.cookies[_REFRESH_COOKIE]
    state.revoked_users.add("ordinary")
    assert (await client.get("/api/v1/auth/me", headers=headers(tokens))).status_code == 401
    state.revoked_users.clear()
    logged_out = await client.post("/api/v1/auth/logout", headers=headers(tokens))
    assert logged_out.status_code == 200, logged_out.text
    cleared = SimpleCookie(logged_out.headers["set-cookie"])[_REFRESH_COOKIE]
    assert cleared["max-age"] == "0" and cleared["path"] == "/api/v1/auth"
    assert _REFRESH_COOKIE not in client.cookies
    assert (await client.get("/api/v1/auth/me", headers=headers(tokens))).status_code == 401
    assert (await client.post("/api/v1/auth/refresh")).status_code == 401
    replay = await client.post("/api/v1/auth/refresh", headers={"Cookie": f"{_REFRESH_COOKIE}={old_refresh}"})
    assert replay.status_code == 401


@pytest.mark.asyncio
async def test_legacy_scoped_record_is_persisted_unscoped_before_role_write(login_proof, monkeypatch):
    client, state = login_proof
    response = await organization_login(client)
    assert response.status_code == 200, response.text
    tokens = response.json()
    jti, original = await stored(response)
    scoped = next(token for token, (_, pid) in state.issued.items() if pid == "work-a")
    await session_store.update_session_token(jti, scoped)
    checked = []
    original_update = session_store.update_session_token

    async def persist(*args, **kwargs):
        result = await original_update(*args, **kwargs)
        checked.append((await session_store.get_session(jti))["keystone_token"])
        return result

    monkeypatch.setattr(session_store, "update_session_token", persist)
    changed = await client.put(
        "/api/v1/projects/work-a/members/ordinary/roles",
        json={"role_ids": ["project_reader"]},
        headers=headers(tokens),
    )
    assert changed.status_code == 200, changed.text
    assert checked and state.issued[checked[0]] == ("ordinary", "")
    _, current = await stored(response)
    assert current["started_at"] == original["started_at"]
    assert (await client.get("/api/v1/auth/me", headers=headers(tokens))).status_code == 200


@pytest.mark.asyncio
async def test_invalid_login_proof_wins_over_lost_project_authority(login_proof):
    client, state = login_proof
    response = await organization_login(client)
    assert response.status_code == 200, response.text
    tokens = response.json()
    _, session = await stored(response)
    state.revoked.add(session["keystone_token"])
    state.raw = []
    denied = await client.get("/api/v1/projects/current/permissions", headers=headers(tokens))
    assert denied.status_code == 401, denied.text


@pytest.mark.asyncio
async def test_concurrent_proof_renewal_accepts_current_same_family(login_proof, monkeypatch):
    import asyncio

    client, state = login_proof
    response = await organization_login(client)
    assert response.status_code == 200, response.text
    tokens = response.json()
    jti, original = await stored(response)
    update = session_store.update_session_token
    raced = False

    async def concurrent_update(session_id, token, *, expected_token=""):
        nonlocal raced
        if not raced:
            raced = True
            concurrent = await asyncio.to_thread(keystone.validate_session, expected_token)
            assert await update(session_id, concurrent["session_token"], expected_token=expected_token)
        return await update(session_id, token, expected_token=expected_token)

    monkeypatch.setattr(session_store, "update_session_token", concurrent_update)
    result = await client.get("/api/v1/auth/me", headers=headers(tokens))
    assert result.status_code == 200, result.text
    current = await session_store.get_session(jti)
    assert raced and current["family_id"] == original["family_id"]
    assert current["started_at"] == original["started_at"]
    assert state.issued[current["keystone_token"]] == ("ordinary", "")


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["password", "provider"])
async def test_account_home_password_change_keeps_personal_scope_and_replaces_credential(
    login_proof, monkeypatch, method
):
    client, state = login_proof
    state.user_rows["ordinary"].default_project_id = ""
    signed_in = await fresh_login(client) if method == "password" else await provider_login(client, monkeypatch)
    assert signed_in.status_code == 200, signed_in.text
    original = signed_in.json()
    assert original["identity_domain_id"] == "account" and original["domain_id"] == "personal"

    changed = await client.post(
        "/api/v1/profile/password",
        json={"current_password": "valid", "new_password": "ChangedProofPass2026!"},
        headers=headers(original),
    )
    assert changed.status_code == 200, changed.text
    assert len(state.password_posts) == 1
    write = state.password_posts[0]
    assert write.url == "https://native.test/v3/users/ordinary/password"
    assert state.issued[write.headers["X-Auth-Token"]] == ("ordinary", "")
    assert write.headers["X-Auth-Token"] != (await stored(signed_in))[1]["keystone_token"]
    assert json.loads(write.body) == {"user": {"original_password": "valid", "password": "ChangedProofPass2026!"}}
    assert not any(method == "PATCH" for method, _ in state.native_requests)
    assert all(token in state.revoked for token, subject in state.issued.items() if subject[0] == "ordinary")
    old_session = await client.get("/api/v1/auth/me", headers=headers(original))
    assert old_session.status_code == 401, old_session.text
    old = await client.post("/api/v1/auth/login", json={"username": "ordinary", "password": "valid"})
    assert old.status_code == 401
    replacement = await client.post(
        "/api/v1/auth/login", json={"username": "ordinary", "password": "ChangedProofPass2026!"}
    )
    assert replacement.status_code == 200, replacement.text
    assert replacement.json()["user_id"] == original["user_id"]
    assert replacement.json()["identity_domain_id"] == "account"
    assert replacement.json()["project_id"] == original["project_id"]
    assert state.user_rows["ordinary"].domain_id == "account"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rejected_proof,status", [("password", 401), ("unscoped_subject", 403), ("unscoped_identity", 403)]
)
async def test_native_password_change_requires_fresh_exact_home_proof(login_proof, rejected_proof, status):
    client, state = login_proof
    signed_in = await fresh_login(client)
    assert signed_in.status_code == 200, signed_in.text
    state.password_substitute = None if rejected_proof == "password" else rejected_proof
    changed = await client.post(
        "/api/v1/profile/password",
        json={"current_password": "wrong" if rejected_proof == "password" else "valid", "new_password": "New!2026"},
        headers=headers(signed_in.json()),
    )
    assert changed.status_code == status, changed.text
    assert state.password_posts == []
    assert state.passwords["ordinary"] == "valid"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "native_status,status,detail",
    [
        (401, 401, "password_current_invalid"),
        (403, 403, "password_change_forbidden"),
        (400, 400, "password_change_rejected"),
        (409, 400, "password_change_rejected"),
        (422, 400, "password_change_rejected"),
        (200, 502, "password_change_outcome_unknown"),
        (503, 502, "password_change_outcome_unknown"),
        *[(code, 502, "password_change_outcome_unknown") for code in (301, 302, 303, 305, 307, 308)],
    ],
)
async def test_native_password_write_never_replays_or_redirects(login_proof, caplog, native_status, status, detail):
    client, state = login_proof
    signed_in = await fresh_login(client)
    assert signed_in.status_code == 200, signed_in.text
    state.password_status = native_status
    state.native_requests.clear()
    with caplog.at_level("DEBUG", logger="keystoneauth"):
        changed = await client.post(
            "/api/v1/profile/password",
            json={"current_password": "valid", "new_password": "NeverLogNewPassword!2026"},
            headers=headers(signed_in.json()),
        )
    assert changed.status_code == status, changed.text
    if status < 500:
        assert changed.json()["detail"] == detail
    assert len(state.password_posts) == 1
    assert state.redirect_requests == []
    assert state.passwords["ordinary"] == "valid"
    # One session validation exchange plus one fresh password proof; no
    # native reauthentication after the single credential-changing POST.
    write_index = state.native_requests.index(("POST", "/v3/users/ordinary/password"))
    assert state.native_requests[write_index:] == [("POST", "/v3/users/ordinary/password")]
    assert "NeverLogNewPassword!2026" not in caplog.text + changed.text
    assert state.password_posts[0].headers["X-Auth-Token"] not in caplog.text


@pytest.mark.asyncio
async def test_native_password_lost_response_does_not_retry_committed_write(login_proof):
    client, state = login_proof
    signed_in = await fresh_login(client)
    assert signed_in.status_code == 200, signed_in.text
    state.password_response_lost = True
    changed = await client.post(
        "/api/v1/profile/password",
        json={"current_password": "valid", "new_password": "CommittedDespiteLostResponse2026!"},
        headers=headers(signed_in.json()),
    )
    assert changed.status_code == 502
    assert len(state.password_posts) == 1
    assert state.passwords["ordinary"] == "CommittedDespiteLostResponse2026!"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rejected_proof,status", [("password", 401), ("unscoped_subject", 403), ("unscoped_identity", 403)]
)
async def test_personal_recovery_requires_fresh_exact_native_password_before_provisioning(
    login_proof, rejected_proof, status
):
    from app.services import account_spaces

    client, state = login_proof
    original = vars(state.user_rows["ordinary"]).copy()
    state.substitute = None if rejected_proof == "password" else rejected_proof
    response = await client.post(
        "/api/v1/auth/personal-project/recovery",
        json={"username": "ordinary", "password": "incorrect" if rejected_proof == "password" else "valid"},
    )
    assert response.status_code == status, response.text
    assert state.native_requests == [("POST", "/v3/auth/tokens")]
    assert not any(p.domain_id == "personal" for p in state.project_rows.values())
    assert vars(state.user_rows["ordinary"]) == original
    state.substitute = None
    recovered = await client.post(
        "/api/v1/auth/personal-project/recovery",
        json={"username": "ordinary", "password": "valid"},
    )
    assert recovered.status_code == 200, recovered.text
    refresh_claims(recovered)
    primary = account_spaces.personal_project("ordinary", ks=state)
    assert recovered.json()["project_id"] == primary["id"]
    assert recovered.json()["identity_domain_id"] == "account"
    again = await client.post(
        "/api/v1/auth/personal-project/recovery",
        json={"username": "ordinary", "password": "valid"},
    )
    assert again.status_code == 200 and again.json()["project_id"] == primary["id"]
    refresh_claims(again)
    assert len([p for p in state.project_rows.values() if p.domain_id == "personal"]) == 1
    assert vars(state.user_rows["ordinary"]) == original


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["password", "provider"])
async def test_day_session_refresh_slides_until_absolute_deadline(login_proof, monkeypatch, method):
    client, state = login_proof
    absolute_ttl = 86400
    idle_ttl = 12 * 3600
    monkeypatch.setenv("SESSION_TIMEOUT_SECONDS", str(absolute_ttl))
    monkeypatch.setenv("JWT_REFRESH_TTL", str(idle_ttl))
    started_at = now = int(time.time())

    class SessionClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp(now, tz)

    for module in (auth, jwt_service, session_store, jwt.api_jwt):
        monkeypatch.setattr(module, "datetime", SessionClock)
    monkeypatch.setattr(time, "time", lambda: now)
    state.native_expires = datetime.fromtimestamp(started_at + 2 * absolute_ttl, UTC)
    response = await fresh_login(client) if method == "password" else await provider_login(client, monkeypatch)
    assert response.status_code == 200, response.text
    jti, original = await stored(response)
    assert original["started_at"] == started_at
    previous_deadline = refresh_claims(response)["exp"]
    assert previous_deadline == started_at + idle_ttl

    redis = await session_store._get_redis()
    absolute_deadline = started_at + absolute_ttl
    for hours_after_login, expected_deadline in ((6, started_at + 18 * 3600), (15, absolute_deadline)):
        now = started_at + hours_after_login * 3600
        refreshed = await client.post("/api/v1/auth/refresh")
        assert refreshed.status_code == 200, refreshed.text
        refresh = refresh_claims(refreshed)
        assert previous_deadline < refresh["exp"] == expected_deadline
        assert jwt_service.verify_access(refreshed.json()["token"])["exp"] <= absolute_deadline
        cookie = SimpleCookie(refreshed.headers["set-cookie"])[_REFRESH_COOKIE]
        assert int(cookie["max-age"]) == expected_deadline - now
        assert cookie["httponly"] and cookie["samesite"].lower() == "strict" and not cookie["secure"]
        assert cookie["path"] == "/api/v1/auth"
        assert await session_store.get_session(jti) is None
        jti, current = await stored(refreshed)
        assert await redis.ttl(session_store._key(jti)) == expected_deadline - now
        for field in ("started_at", "family_id", "identity_domain_id", "auth_method"):
            assert current[field] == original[field]
        previous_deadline = refresh["exp"]

    now = absolute_deadline
    assert (await client.post("/api/v1/auth/refresh")).status_code == 401


@pytest.mark.asyncio
async def test_short_native_root_bounds_both_browser_credentials(login_proof, monkeypatch):
    client, state = login_proof
    monkeypatch.setenv("SESSION_TIMEOUT_SECONDS", "86400")
    state.native_expires = datetime.now(UTC) + timedelta(minutes=5)
    response = await fresh_login(client)
    assert response.status_code == 200, response.text
    tokens = response.json()
    native_deadline = int(state.native_expires.timestamp())
    assert jwt_service.verify_access(tokens["token"])["exp"] == native_deadline
    assert refresh_claims(response)["exp"] == native_deadline
    old_jti, original = await stored(response)
    refreshed = await client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200, refreshed.text
    assert jwt_service.verify_access(refreshed.json()["token"])["exp"] == native_deadline
    assert refresh_claims(refreshed)["exp"] == native_deadline
    jti, current = await stored(refreshed)
    assert current["started_at"] == original["started_at"]
    assert await session_store.get_session(old_jti) is None
    redis = await session_store._get_redis()
    assert 0 < await redis.ttl(session_store._key(jti)) <= 300
    # A genuinely revoked root is still terminal, never renewed by operator proof.
    state.revoked_users.add("ordinary")
    rejected = await client.post("/api/v1/auth/refresh")
    assert rejected.status_code == 401
    assert await session_store.get_session(jti) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["password", "provider"])
async def test_actual_login_writers_persist_distinct_http_and_authentication_methods(
    login_proof, event_db, monkeypatch, method
):
    from sqlalchemy import select

    from app.models.activity import ActivityLog

    client, _state = login_proof
    # native_login normally isolates the audit writer; restore its real SQL path
    # against this test's separate ActivityLog database, not the ownership journal.
    monkeypatch.setattr(activity_svc, "record", _REAL_ACTIVITY_RECORD)
    response = await fresh_login(client) if method == "password" else await provider_login(client, monkeypatch)
    assert response.status_code == 200, response.text
    async with event_db() as session:
        rows = (await session.execute(select(ActivityLog).where(ActivityLog.action == "login"))).scalars().all()
    assert len(rows) == 1
    row = rows[0]
    expected = "password" if method == "password" else "federated"
    assert row.extra["method"] == "POST"
    assert row.extra["auth_method"] == expected
    assert row.extra["route"] == ("/api/v1/auth/login" if method == "password" else "/api/v1/auth/providers/callback")
    assert _login_method(row) == expected
    projected = await activity_svc.get_event(row.id)
    assert projected["extra"]["method"] == "POST" and projected["extra"]["auth_method"] == expected
