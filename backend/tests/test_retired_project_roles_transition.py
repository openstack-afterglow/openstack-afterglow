"""Deploying the role removal before the data migration changes nobody's access (#210).

The graph below is the one a deployment has before ``scripts/retire_project_roles.py``:
``project_admin`` reaches ``member`` only through ``project_member``.
"""

from types import SimpleNamespace

import pytest

from app.services import domain_projects, identity_roles, project_service
from app.services.retired_project_roles import current_catalog

NAMES = (
    "admin",
    "manager",
    "member",
    "reader",
    "project_owner",
    "project_admin",
    "project_member",
    "project_reader",
)
EDGES = {
    "admin": ["manager"],
    "manager": ["member", "project_admin"],
    "project_owner": ["project_admin"],
    "project_admin": ["project_member"],
    "project_member": ["project_reader", "member"],
    "project_reader": ["reader"],
    "member": ["reader"],
}


def _catalog():
    return identity_roles._catalog(
        [SimpleNamespace(id=f"{name}-id", name=name, domain_id=None, description="") for name in NAMES],
        [
            {"prior_role": {"id": f"{prior}-id"}, "implies": [{"id": f"{child}-id"} for child in children]}
            for prior, children in EDGES.items()
        ],
    )


def _grant(name):
    return {"role": {"id": f"{name}-id"}, "user": {"id": "u"}, "scope": {"project": {"id": "p"}}}


@pytest.mark.parametrize("graph", [_catalog, lambda: current_catalog(_catalog())])
@pytest.mark.parametrize("name", ["project_owner", "project_admin", "member", "reader"])
def test_standard_grades_stay_assignable_on_the_old_graph(graph, name):
    assert project_service._required_project_role(graph(), name, require_hierarchy=True)["name"] == name


def test_old_roles_are_not_offered():
    catalog = _catalog()
    offered = {row["name"] for row in project_service._managed_roles(current_catalog(catalog)).values()}
    assert offered == {"manager", "member", "reader", "project_owner", "project_admin"}
    assert domain_projects._projection_role(catalog)["name"] == "member"


@pytest.mark.parametrize(
    "old,current,expected",
    [("project_member", "member", ["member", "reader"]), ("project_reader", "reader", ["reader"])],
)
async def test_an_old_assignment_keeps_its_access_and_its_credential_identity(monkeypatch, old, current, expected):
    catalog = _catalog()
    monkeypatch.setattr(project_service.keystone, "_get_admin_ks_client", lambda: object())
    monkeypatch.setattr(identity_roles, "_trusted_catalog", _catalog)
    monkeypatch.setattr(project_service, "_assignment_rows", lambda *_args, **_kwargs: [_grant(old)])

    # What people and policies see.
    assert project_service._access([_grant(old)], catalog, "u")["roles"] == expected
    # What an already issued credential is compared with: Keystone's own IDs and names.
    delegated = {row["id"]: row["name"] for row in await project_service.get_project_delegation_roles("p", "u")}
    assert delegated[f"{old}-id"] == old
    assert delegated[f"{current}-id"] == current


def test_an_old_manager_projection_is_read_as_the_member_projection():
    catalog = _catalog()
    grant = {"role_id": "project_member-id", "kind": "domain", "scope_id": "d", "inherited": True, "group_id": "g"}
    assert domain_projects._current_grants([grant], catalog) == [{**grant, "role_id": "member-id"}]
