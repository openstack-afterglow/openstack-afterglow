"""Isolated provider contracts for the v3 sibling-service adapters."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.services.mcp_control_plane import tools_palimpsest, tools_project_services
from app.services.mcp_control_plane.registry import entry_by_name, output_payload


class BoundProject:
    project_id = "project"
    user_id = "user"

    @asynccontextmanager
    async def openstack_connection(self):
        yield SimpleNamespace(
            session=SimpleNamespace(
                auth=SimpleNamespace(
                    get_access=Mock(
                        return_value=SimpleNamespace(
                            project_id=self.project_id, user_id=self.user_id, auth_token="test-subject"
                        )
                    )
                )
            )
        )


def reply(payload):
    return SimpleNamespace(status_code=200, content=True, json=lambda: payload)


@pytest.mark.asyncio
async def test_waygate_client_preview_and_confirmed_dispatch_redact_native_profile(monkeypatch):
    native = AsyncMock()
    monkeypatch.setattr(tools_project_services, "require_native_service_permission", native)
    proxy = Mock()
    proxy.request.side_effect = [
        reply({"project_id": "project", "id": "gateway"}),
        reply({"project_id": "project", "id": "gateway"}),
        reply({"project_id": "project", "server_id": "gateway", "id": "vpn", "tunnel_conf": "private profile"}),
    ]
    monkeypatch.setattr(tools_project_services, "get_waygate_proxy", lambda conn: proxy)
    item = entry_by_name("afterglow_waygate_client_create")
    args = item.arguments(server_id="gateway", name="laptop")
    preview = await item.preview_builder(BoundProject(), args)
    assert preview.dependent_resources == ["gateway"]
    assert [call.args[1] for call in proxy.request.call_args_list] == ["GET"]
    assert output_payload(item, await item.handler(BoundProject(), args)) == {
        "accepted": True,
        "resource_id": "vpn",
        "native_operation_id": None,
    }
    assert [call.args[:2] for call in proxy.request.call_args_list] == [
        ("/v1/servers/gateway", "GET"),
        ("/v1/servers/gateway", "GET"),
        ("/v1/servers/gateway/clients", "POST"),
    ]
    assert proxy.request.call_args.kwargs["json"] == {"name": "laptop"}
    assert [call.args[-1] for call in native.await_args_list] == ["waygate-clients_editor"] * 2


@pytest.mark.asyncio
async def test_drover_foreign_parent_and_native_policy_denial_prevent_delete(monkeypatch):
    native = AsyncMock(side_effect=[None, PermissionError("policy denied")])
    monkeypatch.setattr(tools_project_services, "require_native_service_permission", native)
    proxy = Mock()
    proxy.request.return_value = reply({"project_id": "another", "id": "cluster"})
    monkeypatch.setattr(tools_project_services, "get_drover_proxy", lambda conn: proxy)
    item = entry_by_name("afterglow_k3s_nodegroup_delete")
    args = item.arguments(cluster_id="cluster", nodegroup_id="group")
    with pytest.raises(ValueError, match="cannot be previewed"):
        await item.preview_builder(BoundProject(), args)
    with pytest.raises(ValueError, match="unavailable"):
        await item.handler(BoundProject(), args)
    assert [call.args[:2] for call in proxy.request.call_args_list] == [("/v1/clusters/cluster", "GET")]
    assert [call.args[-1] for call in native.await_args_list] == ["drover-clusters_admin"] * 2


@pytest.mark.asyncio
async def test_palimpsest_key_revocation_does_not_accept_foreign_owner(monkeypatch):
    native = AsyncMock()
    monkeypatch.setattr(tools_palimpsest, "require_native_service_permission", native)
    endpoint_getter = next(key for key in vars(tools_palimpsest) if key.endswith("_internal_endpoint"))
    monkeypatch.setattr(tools_palimpsest, endpoint_getter, lambda service: "https://hub.invalid")
    target = {"project_id": "project", "namespace": "demo"}
    key_id = "12345678-1234-1234-1234-123456789abc"
    calls = []
    owner = "another"

    async def request(client, endpoint, headers, method, path, query=None):
        calls.append((method, path))
        assert headers["x-project-id"] == "project"
        if path == "/v1/projects/current":
            return target
        if method == "GET":
            return {
                **target,
                "items": [{**target, "owner_user_id": owner, "key_id": key_id, "name": "key", "secret": "never shown"}],
            }
        return None

    monkeypatch.setattr(tools_palimpsest, "_request", request)
    item = entry_by_name("afterglow_palimpsest_key_revoke")
    args = item.arguments(key_id=key_id)
    with pytest.raises(ValueError, match="unavailable"):
        await item.handler(BoundProject(), args)
    assert all(method == "GET" for method, _ in calls)
    owner = "user"
    preview = await item.preview_builder(BoundProject(), args)
    assert "never shown" not in preview.model_dump_json()
    result = await item.handler(BoundProject(), args)
    assert output_payload(item, result) == {"revoked_key_id": key_id}
    assert calls[-1] == ("DELETE", f"/v1/projects/demo/keys/{key_id}")
    assert [call.args[-1] for call in native.await_args_list] == ["palimpsest-keys_admin"] * 3
