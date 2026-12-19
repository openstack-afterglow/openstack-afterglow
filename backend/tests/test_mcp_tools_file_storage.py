from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import UUID

import pytest
from keystoneauth1.exceptions import EndpointNotFound as CatalogEndpointNotFound
from openstack.exceptions import EndpointNotFound, SDKException, ServiceDisabledException, ServiceDiscoveryException
from pydantic import ValidationError
from requests import Response

from app.services.mcp_control_plane.authentication import McpPrincipal
from app.services.mcp_control_plane.registry_types import ConsumerCloudContext
from app.services.mcp_control_plane.tools_file_storage import ENTRIES

PROJECT = "project-one"
FOREIGN_PROJECT = "project-two"
SHARE = str(UUID(int=1))
NETWORK = str(UUID(int=2))
RULE = str(UUID(int=3))
SNAPSHOT = str(UUID(int=4))
OTHER_SHARE = str(UUID(int=5))
SECRET = "provider-secret-never-published"
PREFIX = "afterglow_file_storage_"
TOOLS = {entry.name.removeprefix(PREFIX): entry for entry in ENTRIES}
MUTATIONS = ["share_create", "share_extend", "share_delete", "access_rule_grant", "access_rule_revoke"]


def arguments(tool, **changes):
    fields = {
        "share_list": {},
        "share_get": {"share_id": SHARE},
        "share_create": {
            "name": "team-share",
            "protocol": "NFS",
            "size_gb": 8,
            "share_network_id": NETWORK,
            "share_type": "team-nfs",
        },
        "share_extend": {"share_id": SHARE, "new_size_gb": 16},
        "share_delete": {"share_id": SHARE},
        "access_rule_list": {"share_id": SHARE},
        "access_rule_grant": {
            "share_id": SHARE,
            "access_to": "team-client",
            "access_type": "cephx",
            "access_level": "ro",
        },
        "access_rule_revoke": {"share_id": SHARE, "access_rule_id": RULE},
    }
    return TOOLS[tool].arguments(**(fields[tool] | changes))


def response(body=None, code=200):
    result = Response()
    result.status_code = code
    if body is not None:
        result.headers["content-type"] = "application/json"
        result._content = json.dumps(body).encode()
    return result


class Manila:
    def __init__(self):
        self.calls = []
        self.share = {
            "id": SHARE,
            "project_id": PROJECT,
            "is_public": False,
            "name": "team-share",
            "size": 8,
            "status": "available",
            "share_proto": "NFS",
            "share_type_name": "team-nfs",
            "share_network_id": NETWORK,
            "access_rules_status": "active",
            "metadata": {"credential": SECRET},
        }
        self.shares = [self.share]
        self.network = {"id": NETWORK, "project_id": PROJECT, "security_service_password": SECRET}
        self.rule = {
            "id": RULE,
            "share_id": SHARE,
            "access_type": "cephx",
            "access_to": "team-client",
            "access_level": "ro",
            "state": "active",
            "access_key": SECRET,
        }
        self.rules = [{key: value for key, value in self.rule.items() if key != "share_id"}]
        self.exports = [
            {"is_admin_only": False, "path": "198.51.100.1:/export/team-share"},
            {"is_admin_only": True, "path": SECRET},
            {"is_admin_only": False, "path": f"https://host/export?token={SECRET}"},
            {"path": SECRET},
        ]
        self.snapshots = []
        self.override = {}

    def get(self, path, *, microversion, params=None):
        assert microversion == "2.65"
        self.calls.append(("get", path, params))
        if path in self.override:
            return self.override[path]
        if path == "/shares/detail":
            return response({"shares": self.shares})
        if path == f"/shares/{SHARE}":
            return response({"share": self.share})
        if path == f"/share-networks/{NETWORK}":
            return response({"share_network": self.network})
        if path == f"/shares/{SHARE}/export_locations":
            return response({"export_locations": self.exports})
        if path == "/share-access-rules":
            assert params == {"share_id": SHARE}
            return response({"access_list": self.rules})
        if path == f"/share-access-rules/{RULE}":
            return response({"access": self.rule})
        if path == "/snapshots/detail":
            assert params == {"share_id": SHARE, "limit": 5}
            return response({"snapshots": self.snapshots})
        raise AssertionError(path)

    def post(self, path, *, microversion, json):
        assert microversion == "2.65"
        self.calls.append(("post", path, json))
        if path == "/shares":
            return response({"share": {"id": SHARE}}, 202)
        if path == f"/shares/{SHARE}/action":
            if "allow_access" in json:
                return response({"access": {"id": RULE, "access_key": SECRET}}, 202)
            return response(code=202)
        raise AssertionError(path)

    def delete(self, path, *, microversion):
        assert microversion == "2.65" and path == f"/shares/{SHARE}"
        self.calls.append(("delete", path, None))
        return response(code=202)

    @property
    def writes(self):
        return [call for call in self.calls if call[0] != "get"]


@pytest.fixture
def cloud(monkeypatch):
    proxy = Manila()

    @asynccontextmanager
    async def connection(self):
        yield SimpleNamespace(shared_file_system=proxy)

    monkeypatch.setattr(ConsumerCloudContext, "openstack_connection", connection)
    principal = McpPrincipal("grant", "user", PROJECT, 1, frozenset({"mcp:read", "mcp:write"}), "personal")
    return ConsumerCloudContext(principal), proxy


def test_manila_entries_follow_registry_policy():
    expected = {
        "share_list": ("mcp:read", "read", "read", False),
        "share_get": ("mcp:read", "read", "read", False),
        "share_create": ("mcp:write", "external_mutation", "create", False),
        "share_extend": ("mcp:write", "external_mutation", "update", False),
        "share_delete": ("mcp:write", "external_mutation", "update", True),
        "access_rule_list": ("mcp:read", "read", "read", False),
        "access_rule_grant": ("mcp:write", "external_mutation", "update", False),
        "access_rule_revoke": ("mcp:write", "external_mutation", "update", True),
    }
    assert len(ENTRIES) == len(expected)
    assert {entry.name for entry in ENTRIES} == {PREFIX + name for name in expected}
    for tool, policy in expected.items():
        entry = TOOLS[tool]
        assert (entry.minimum_scope, entry.effect, entry.operation, entry.destructive) == policy
        assert entry.service_flag == "service_manila_enabled"
        assert "Manila" in entry.description
        assert bool(entry.preview_builder) == (tool in MUTATIONS)


@pytest.mark.asyncio
async def test_share_list_and_access_rule_list_are_bounded_and_redacted(cloud):
    context, proxy = cloud
    proxy.shares = [proxy.share | {"id": str(UUID(int=n))} for n in range(101)]
    proxy.rules = [proxy.rule | {"id": str(UUID(int=n))} for n in range(101)]
    shares = await TOOLS["share_list"].handler(context, arguments("share_list"))
    assert [row.id for row in shares.shares] == [str(UUID(int=n)) for n in range(50)]
    assert proxy.calls == [("get", "/shares/detail", {"limit": 50})]
    rules = await TOOLS["access_rule_list"].handler(context, arguments("access_rule_list", limit=100))
    assert [row.id for row in rules.access_rules] == [str(UUID(int=n)) for n in range(100)]
    assert rules.truncated is True
    assert SECRET not in shares.model_dump_json()
    assert SECRET not in rules.model_dump_json() and "access_key" not in rules.model_dump_json()


@pytest.mark.asyncio
async def test_share_get_projects_mount_paths_and_access_summary(cloud):
    context, proxy = cloud
    proxy.rules.append(proxy.rule | {"id": str(UUID(int=6)), "access_level": "rw"})
    result = await TOOLS["share_get"].handler(context, arguments("share_get"))
    assert result.model_dump() == {
        "id": SHARE,
        "name": "team-share",
        "status": "available",
        "size_gb": 8,
        "protocol": "NFS",
        "share_type": "team-nfs",
        "share_network_id": NETWORK,
        "export_locations": ["198.51.100.1:/export/team-share"],
        "export_locations_truncated": False,
        "access_rules": {"status": "active", "read_only": 1, "read_write": 1, "truncated": False},
    }


@pytest.mark.asyncio
async def test_share_get_bounds_nested_collections(cloud):
    context, proxy = cloud
    proxy.exports = [{"is_admin_only": False, "path": f"host:/export/{n}"} for n in range(9)]
    proxy.rules = [proxy.rule | {"id": str(UUID(int=n))} for n in range(101)]
    result = await TOOLS["share_get"].handler(context, arguments("share_get"))
    assert result.export_locations == [f"host:/export/{n}" for n in range(8)]
    assert result.export_locations_truncated is True
    assert result.access_rules.read_only == 100 and result.access_rules.truncated is True


@pytest.mark.parametrize("tool", MUTATIONS)
@pytest.mark.asyncio
async def test_mutations_preview_without_writing_then_dispatch_one_safe_request(cloud, tool):
    context, proxy = cloud
    entry = TOOLS[tool]
    args = arguments(tool)
    preview = await entry.preview_builder(context, args)
    second = await entry.preview_builder(context, args)
    assert preview.fingerprint == second.fingerprint
    assert len(bytes.fromhex(preview.fingerprint)) == 32
    assert preview.destructive == (tool in {"share_delete", "access_rule_revoke"})
    assert SECRET not in preview.model_dump_json()
    assert proxy.writes == []
    proxy.calls.clear()

    output = await entry.handler(context, args)
    action = f"/shares/{SHARE}/action"
    expected = {
        "share_create": (
            (
                "post",
                "/shares",
                {
                    "share": {
                        "name": "team-share",
                        "size": 8,
                        "share_proto": "NFS",
                        "is_public": False,
                        "share_network_id": NETWORK,
                        "share_type": "team-nfs",
                    }
                },
            ),
            {
                "id": SHARE,
                "name": "team-share",
                "status": "available",
                "size_gb": 8,
                "protocol": "NFS",
                "share_type": "team-nfs",
                "share_network_id": NETWORK,
            },
        ),
        "share_extend": (
            ("post", action, {"extend": {"new_size": 16}}),
            {"share_id": SHARE, "requested_size_gb": 16, "status": "accepted"},
        ),
        "share_delete": (("delete", f"/shares/{SHARE}", None), {"share_id": SHARE, "status": "accepted"}),
        "access_rule_grant": (
            (
                "post",
                action,
                {"allow_access": {"access_to": "team-client", "access_type": "cephx", "access_level": "ro"}},
            ),
            {
                "id": RULE,
                "share_id": SHARE,
                "access_to": "team-client",
                "access_type": "cephx",
                "access_level": "ro",
                "state": "active",
            },
        ),
        "access_rule_revoke": (
            ("post", action, {"deny_access": {"access_id": RULE}}),
            {"share_id": SHARE, "access_rule_id": RULE, "status": "accepted"},
        ),
    }
    request, projection = expected[tool]
    assert proxy.writes == [request]
    assert output.model_dump() == projection
    initial_path = f"/share-networks/{NETWORK}" if tool == "share_create" else f"/shares/{SHARE}"
    assert proxy.calls[0] == ("get", initial_path, None)


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.asyncio
async def test_each_tool_rejects_foreign_resource_and_writes_revalidate_after_preview(cloud, tool):
    context, proxy = cloud
    entry = TOOLS[tool]
    args = arguments(tool)
    if entry.preview_builder is not None:
        await entry.preview_builder(context, args)
    target = proxy.network if tool == "share_create" else proxy.share
    target.update(project_id=FOREIGN_PROJECT, is_public=True)
    proxy.calls.clear()
    with pytest.raises(ValueError, match="not found in this project"):
        await entry.handler(context, args)
    assert proxy.writes == []
    if entry.preview_builder is not None:
        with pytest.raises(ValueError, match="not found in this project"):
            await entry.preview_builder(context, args)
    assert all(
        path in {f"/share-networks/{NETWORK}", "/shares/detail", f"/shares/{SHARE}"} for _, path, _ in proxy.calls
    )


@pytest.mark.parametrize("tool", [tool for tool in MUTATIONS if tool != "share_create"])
@pytest.mark.asyncio
async def test_owned_public_shares_are_readable_but_not_mutable(cloud, tool):
    context, proxy = cloud
    proxy.share["is_public"] = True
    assert (await TOOLS["share_get"].handler(context, arguments("share_get"))).id == SHARE
    with pytest.raises(ValueError, match="require a private resource"):
        await TOOLS[tool].handler(context, arguments(tool))
    assert proxy.writes == []


@pytest.mark.asyncio
async def test_snapshots_block_delete_and_are_reported_without_provider_metadata(cloud):
    context, proxy = cloud
    entry = TOOLS["share_delete"]
    args = arguments("share_delete")
    before = await entry.preview_builder(context, args)
    proxy.snapshots = [{"id": SNAPSHOT, "share_id": SHARE, "project_id": PROJECT, "name": SECRET}]
    blocked = await entry.preview_builder(context, args)
    assert blocked.dependent_resources == [f"manila-snapshot:{SNAPSHOT}"]
    assert "blocked" in blocked.estimated_effect and SECRET not in blocked.model_dump_json()
    assert blocked.destructive and blocked.fingerprint != before.fingerprint
    with pytest.raises(ValueError, match=SNAPSHOT):
        await entry.handler(context, args)
    assert proxy.writes == []


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"snapshots": [], "share_snapshots_links": [{"rel": "next"}]},
        {"snapshots": [{"id": SNAPSHOT, "share_id": OTHER_SHARE}]},
    ],
)
@pytest.mark.asyncio
async def test_delete_rejects_unproven_snapshot_inventory(cloud, payload):
    context, proxy = cloud
    proxy.override["/snapshots/detail"] = response(payload)
    with pytest.raises(ValueError, match="snapshot|invalid resource"):
        await TOOLS["share_delete"].handler(context, arguments("share_delete"))
    assert proxy.writes == []


@pytest.mark.asyncio
async def test_extend_rechecks_grow_only_and_preview_binds_requested_size(cloud):
    context, proxy = cloud
    entry = TOOLS["share_extend"]
    args = arguments("share_extend")
    first = await entry.preview_builder(context, args)
    second = await entry.preview_builder(context, arguments("share_extend", new_size_gb=20))
    assert first.fingerprint != second.fingerprint
    proxy.share["size"] = 16
    for invoke in (entry.preview_builder, entry.handler):
        with pytest.raises(ValueError, match="size must increase"):
            await invoke(context, args)
    assert proxy.writes == []


@pytest.mark.parametrize("tool", ["share_get", "access_rule_list", "access_rule_revoke"])
@pytest.mark.asyncio
async def test_rules_must_belong_to_the_exact_share(cloud, tool):
    context, proxy = cloud
    proxy.rule["share_id"] = OTHER_SHARE
    proxy.rules[0]["share_id"] = OTHER_SHARE
    with pytest.raises(ValueError, match="not found in this project"):
        await TOOLS[tool].handler(context, arguments(tool))
    assert proxy.writes == []


@pytest.mark.asyncio
async def test_post_create_foreign_share_is_not_returned(cloud):
    context, proxy = cloud
    proxy.share["project_id"] = FOREIGN_PROJECT
    with pytest.raises(ValueError, match="not found in this project"):
        await TOOLS["share_create"].handler(context, arguments("share_create"))
    assert len(proxy.writes) == 1


@pytest.mark.asyncio
async def test_post_grant_rule_on_wrong_share_is_not_returned(cloud):
    context, proxy = cloud
    proxy.rule["share_id"] = OTHER_SHARE
    with pytest.raises(ValueError, match="not found in this project"):
        await TOOLS["access_rule_grant"].handler(context, arguments("access_rule_grant"))
    assert len(proxy.writes) == 1


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (EndpointNotFound, "Manila is unavailable for this project"),
        (CatalogEndpointNotFound, "Manila is unavailable for this project"),
        (ServiceDisabledException, "Manila is unavailable for this project"),
        (ServiceDiscoveryException, "Manila is unavailable for this project"),
        (SDKException, "Manila could not complete the request"),
    ],
)
@pytest.mark.asyncio
async def test_provider_failures_never_expose_native_errors(cloud, failure, message, monkeypatch):
    context, proxy = cloud

    def broken(*args, **kwargs):
        raise failure(SECRET)

    monkeypatch.setattr(proxy, "get", broken)
    with pytest.raises(ValueError, match=f"^{message}$") as caught:
        await TOOLS["share_get"].handler(context, arguments("share_get"))
    assert caught.value.__cause__ is None


@pytest.mark.parametrize(
    ("tool", "changes"),
    [
        ("share_list", {"limit": 101}),
        ("access_rule_list", {"limit": 0}),
        ("share_get", {"share_id": "not-uuid"}),
        ("share_create", {"share_network_id": "not-uuid"}),
        ("share_create", {"name": "malicious\x00name"}),
        ("share_create", {"protocol": "nfs"}),
        ("share_create", {"size_gb": "8"}),
        ("share_create", {"size_gb": 16385}),
        ("share_create", {"is_public": True}),
        ("access_rule_grant", {"access_type": "ip", "access_to": "999.1.2.3"}),
        ("access_rule_grant", {"access_type": "ip", "access_to": "fe80::1%en0"}),
        ("access_rule_grant", {"access_type": "ip", "access_to": "192.0.2.1/24"}),
        ("access_rule_grant", {"access_type": "cephx", "access_to": "invalid/key"}),
        ("access_rule_grant", {"access_type": "cephx", "access_to": "client.name"}),
        ("access_rule_grant", {"access_type": "user", "access_to": "DOMAIN\\username"}),
        ("access_rule_grant", {"access_type": "user", "access_to": "user;command"}),
        ("access_rule_grant", {"access_level": "admin"}),
        ("access_rule_revoke", {"access_rule_id": "not-uuid"}),
    ],
)
def test_manila_rejects_invalid_consumer_arguments(tool, changes):
    with pytest.raises(ValidationError):
        arguments(tool, **changes)


@pytest.mark.parametrize(
    ("access_type", "access_to"), [("ip", "198.51.100.0/24"), ("ip", "2001:db8::1"), ("user", "user@example.test")]
)
def test_manila_accepts_valid_access_target_forms(access_type, access_to):
    assert arguments("access_rule_grant", access_type=access_type, access_to=access_to).access_to == access_to


@pytest.mark.asyncio
async def test_share_create_leaves_optional_network_and_share_type_to_manila(cloud):
    context, proxy = cloud
    proxy.share.update(share_proto="CEPHFS", share_network_id=None, share_type_name="default")
    args = arguments("share_create", protocol="CEPHFS", share_network_id=None, share_type=None)
    result = await TOOLS["share_create"].handler(context, args)
    assert result.share_type == "default"
    assert result.share_network_id is None
    assert proxy.calls == [
        ("post", "/shares", {"share": {"name": "team-share", "size": 8, "share_proto": "CEPHFS", "is_public": False}}),
        ("get", f"/shares/{SHARE}", None),
    ]
