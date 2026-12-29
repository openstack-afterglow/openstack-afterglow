from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import UUID

import pytest
from keystoneauth1 import exceptions as auth_exc
from openstack import exceptions as sdk_exc
from pydantic import ValidationError

from app.services import domain_scope, identity_roles, keystone
from app.services.mcp_control_plane.authentication import McpPrincipal
from app.services.mcp_control_plane.registry_types import ConsumerCloudContext
from app.services.mcp_control_plane.tools_identity import ENTRIES

pytestmark = pytest.mark.asyncio

PROJECT = "project-a"
USER = "user-a"
DOMAIN = "workspace-domain"
CREDENTIAL = "ac0056fe5e684c92b344431a08f1b43c"
COLLECTION = f"/users/{USER}/application_credentials"
EXACT = f"{COLLECTION}/{CREDENTIAL}"
CONTEXT, MEMBERS, LIST, DELETE = ENTRIES


def _credential(**overrides):
    return {
        "id": CREDENTIAL,
        "user_id": USER,
        "project_id": PROJECT,
        "name": "automation",
        "description": "Provisioning jobs",
        "expires_at": None,
        "roles": [{"id": "role-reader", "name": "reader", "secret": "nested-sensitive"}],
        "unrestricted": False,
        "secret": "sensitive",
        "access_rules": [{"path": "/auth/sensitive"}],
        "links": {"self": "https://sensitive.example"},
        **overrides,
    }


def _assignment(user, *roles, project=PROJECT):
    return [
        {"scope": {"project": {"id": project}}, "user": {"id": user}, "role": {"id": f"role-{role}"}} for role in roles
    ]


@pytest.fixture
def cloud(monkeypatch):
    access = SimpleNamespace(
        user_id=USER,
        username="caller",
        project_id=PROJECT,
        project_name="project",
        project_domain_id=DOMAIN,
        project_domain_name="workspace",
        role_names=["project_admin", "project_member"],
        email="caller@example.invalid",
        auth_token="sensitive",
    )
    state = SimpleNamespace(
        context=ConsumerCloudContext(
            McpPrincipal("grant-a", USER, PROJECT, 1, frozenset({"mcp:read", "mcp:write"}), "personal_token")
        ),
        access=access,
        identity_requests=[],
        project_requests=[],
        user_requests=[],
        exact=_credential(),
        rows=[_credential()],
        read_status=200,
        delete_status=204,
        read_error=None,
        domain_manager=False,
        domain_kind="organization",
        project_domain_id=DOMAIN,
        effective=_assignment(USER, "project_admin") + _assignment("z-user", "project_member"),
        direct=[],
    )

    def identity_get(path, **kwargs):
        assert path in (COLLECTION, EXACT)
        assert kwargs["redirect"] is False
        state.identity_requests.append(("GET", path))
        if state.read_error is not None:
            raise state.read_error
        body = {"application_credential": state.exact} if path == EXACT else {"application_credentials": state.rows}
        return SimpleNamespace(status_code=state.read_status, json=lambda: body)

    def identity_delete(path, **kwargs):
        assert kwargs["connect_retries"] == kwargs["status_code_retries"] == 0
        assert kwargs["allow_reauth"] is False
        state.identity_requests.append(("DELETE", path))
        return SimpleNamespace(status_code=state.delete_status)

    def read_project(project):
        assert project == PROJECT
        state.project_requests.append(project)
        return {"id": project, "domain_id": state.project_domain_id, "enabled": True}

    def read_user(uid):
        state.user_requests.append(uid)
        return {"id": uid, "name": f"name:{uid}", "email": "sensitive@example.invalid", "password": "sensitive"}

    def assignments(*, project, effective=False):
        assert project == PROJECT
        return state.effective if effective else state.direct

    ks = SimpleNamespace(
        users=SimpleNamespace(get=read_user),
        projects=SimpleNamespace(get=read_project),
        role_assignments=SimpleNamespace(list=assignments),
    )
    catalog = [
        {
            "id": f"role-{name}",
            "name": name,
            "domain_id": None,
            "system_only": False,
            "inherited_role_ids": ["role-project_member"] if name == "project_admin" else [],
            "implied_role_ids": ["role-project_member"] if name == "project_admin" else [],
        }
        for name in ("project_owner", "project_admin", "project_member")
    ]
    monkeypatch.setattr(keystone, "_get_admin_ks_client", lambda: ks)
    monkeypatch.setattr(identity_roles, "_trusted_catalog", lambda: catalog)
    monkeypatch.setattr(
        domain_scope,
        "domain_context",
        lambda *_: {"is_domain_manager": state.domain_manager, "domain_kind": state.domain_kind},
    )

    @asynccontextmanager
    async def connection(context):
        assert context is state.context
        yield SimpleNamespace(
            session=SimpleNamespace(auth=SimpleNamespace(get_access=lambda _: access)),
            identity=SimpleNamespace(get=identity_get, delete=identity_delete),
        )

    monkeypatch.setattr(ConsumerCloudContext, "openstack_connection", connection)
    return state


async def test_identity_registry_metadata_and_strict_arguments():
    assert [entry.name for entry in ENTRIES] == [
        "afterglow_identity_context_get",
        "afterglow_identity_project_member_list",
        "afterglow_identity_application_credential_list",
        "afterglow_identity_application_credential_delete",
    ]
    assert [entry.minimum_scope for entry in ENTRIES] == ["mcp:read"] * 3 + ["mcp:write"]
    assert [entry.effect for entry in ENTRIES] == ["read"] * 3 + ["external_mutation"]
    assert [entry.operation for entry in ENTRIES] == ["read"] * 3 + ["update"]
    assert [entry.destructive for entry in ENTRIES] == [False] * 3 + [True]
    assert all(entry.service_flag is None for entry in ENTRIES)
    for entry in (MEMBERS, LIST):
        assert entry.arguments().limit == 50
        for limit in (0, 101, "1", True):
            with pytest.raises(ValidationError):
                entry.arguments(limit=limit)
    with pytest.raises(ValidationError):
        DELETE.arguments(credential_id="not-a-uuid")
    with pytest.raises(ValidationError):
        DELETE.arguments(credential_id=CREDENTIAL, user_id="other-user")


async def test_context_projects_only_live_scoped_token_metadata(cloud):
    result = await CONTEXT.handler(cloud.context, CONTEXT.arguments())
    assert result.model_dump() == {
        "user_id": USER,
        "username": "caller",
        "project_id": PROJECT,
        "project_name": "project",
        "project_domain_id": DOMAIN,
        "project_domain_name": "workspace",
        "roles": ["project_admin", "project_member"],
    }
    assert cloud.identity_requests == cloud.project_requests == []


@pytest.mark.parametrize("field", ["project_id", "user_id"])
@pytest.mark.parametrize("entry", [CONTEXT, MEMBERS], ids=["context", "members"])
async def test_context_and_members_refuse_token_scope_mismatch(cloud, field, entry):
    setattr(cloud.access, field, "foreign")
    with pytest.raises(ValueError, match="caller scope cannot be verified"):
        await entry.handler(cloud.context, entry.arguments())
    assert cloud.project_requests == cloud.user_requests == []


async def test_members_only_expose_effective_roles_and_bound_user_reads(cloud):
    result = await MEMBERS.handler(cloud.context, MEMBERS.arguments(limit=1))
    assert result.model_dump() == {
        "members": [{"user_id": USER, "username": f"name:{USER}", "roles": ["project_admin", "project_member"]}]
    }
    assert cloud.user_requests == [USER]


@pytest.mark.parametrize("kind", ["personal", "account"])
async def test_members_refuse_a_system_workspace_even_with_project_admin(cloud, kind):
    cloud.domain_kind = kind
    with pytest.raises(ValueError, match="Keystone access is denied"):
        await MEMBERS.handler(cloud.context, MEMBERS.arguments())
    assert cloud.project_requests == [PROJECT]
    assert cloud.user_requests == []


@pytest.mark.parametrize("roles", [["member"], ["admin"], ["project_member"], ["PROJECT_ADMIN"]])
async def test_members_refuse_non_management_grant_even_for_browser_domain_manager(cloud, roles):
    cloud.access.role_names = roles
    cloud.domain_manager = True
    with pytest.raises(ValueError, match="Project management role required"):
        await MEMBERS.handler(cloud.context, MEMBERS.arguments())
    assert cloud.project_requests == cloud.user_requests == []


async def test_members_require_live_project_manager_even_with_management_token(cloud):
    cloud.effective = _assignment(USER, "project_member")
    cloud.domain_manager = True
    with pytest.raises(ValueError, match="Keystone access is denied"):
        await MEMBERS.handler(cloud.context, MEMBERS.arguments())
    assert cloud.user_requests == []


@pytest.mark.parametrize("source", ["effective", "direct"])
async def test_members_reject_foreign_project_assignment(cloud, source):
    getattr(cloud, source).extend(_assignment("foreign-user", "project_member", project="foreign"))
    with pytest.raises(ValueError, match="Keystone identity data is unavailable"):
        await MEMBERS.handler(cloud.context, MEMBERS.arguments())
    assert cloud.user_requests == []


async def test_credential_list_skips_other_projects_and_bounds_projection(cloud):
    cloud.rows = [
        _credential(project_id="foreign"),
        _credential(),
        _credential(roles="invalid beyond the limit"),
    ]
    result = await LIST.handler(cloud.context, LIST.arguments(limit=1))
    assert result.model_dump() == {
        "credentials": [
            {
                "id": CREDENTIAL,
                "name": "automation",
                "description": "Provisioning jobs",
                "project_id": PROJECT,
                "expires_at": None,
                "roles": [{"id": "role-reader", "name": "reader"}],
                "unrestricted": False,
            }
        ]
    }
    assert cloud.identity_requests == [("GET", COLLECTION)]
    assert cloud.project_requests == []


@pytest.mark.parametrize("changes", [{"user_id": "other"}, {"user_id": None}, {"project_id": None}])
async def test_credential_list_refuses_unproven_ownership(cloud, changes):
    cloud.rows.append(_credential(**changes))
    with pytest.raises(ValueError, match="ownership cannot be verified"):
        await LIST.handler(cloud.context, LIST.arguments())


async def test_delete_preview_fingerprint_and_dispatch_exact_credential(cloud):
    args = DELETE.arguments(credential_id=str(UUID(hex=CREDENTIAL)))
    preview = await DELETE.preview_builder(cloud.context, args)
    again = await DELETE.preview_builder(cloud.context, DELETE.arguments(credential_id=CREDENTIAL))
    assert again == preview
    assert preview.destructive and preview.intended_transition == "delete"
    assert preview.resource_identity == f"keystone-application-credential:{CREDENTIAL}"
    assert len(preview.fingerprint) == 64
    assert "sensitive" not in preview.model_dump_json()
    assert cloud.identity_requests == [("GET", EXACT)] * 2

    out = await DELETE.handler(cloud.context, args)
    assert out.model_dump() == {"id": CREDENTIAL, "project_id": PROJECT, "requested_action": "delete"}
    assert cloud.identity_requests == [("GET", EXACT)] * 3 + [("DELETE", EXACT)]


@pytest.mark.parametrize("changes", [{"project_id": "foreign"}, {"user_id": "foreign"}, {"id": "foreign"}])
async def test_delete_rechecks_ownership_after_preview_and_never_dispatches_foreign_credential(cloud, changes):
    args = DELETE.arguments(credential_id=CREDENTIAL)
    await DELETE.preview_builder(cloud.context, args)
    cloud.exact.update(changes)
    for call in (DELETE.handler, DELETE.preview_builder):
        with pytest.raises(ValueError, match="ownership cannot be verified"):
            await call(cloud.context, args)
    assert cloud.identity_requests == [("GET", EXACT)] * 3


async def test_delete_reports_policy_denial_without_privileged_retry(cloud):
    cloud.delete_status = 403
    with pytest.raises(ValueError, match="Keystone policy does not permit"):
        await DELETE.handler(cloud.context, DELETE.arguments(credential_id=CREDENTIAL))
    assert cloud.identity_requests == [("GET", EXACT), ("DELETE", EXACT)]
    assert cloud.project_requests == []


@pytest.mark.parametrize("error_type", [sdk_exc.EndpointNotFound, auth_exc.EndpointNotFound])
async def test_list_handles_absent_keystone_catalog_without_provider_detail(cloud, error_type):
    cloud.read_error = error_type("https://do-not-echo.example")
    with pytest.raises(ValueError, match="^Keystone is unavailable for this project$"):
        await LIST.handler(cloud.context, LIST.arguments())


async def test_credential_list_reports_policy_denial(cloud):
    cloud.read_status = 403
    with pytest.raises(ValueError, match="Keystone policy does not permit"):
        await LIST.handler(cloud.context, LIST.arguments())
    assert cloud.identity_requests == [("GET", COLLECTION)]
