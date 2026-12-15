"""Owned-instance resize discovery and mutation contracts."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from openstack.compute.v2.server import Server

from app.models.compute import FlavorInfo, InstanceInfo
from app.services import nova

pytest_plugins = ("tests.test_rbac_project_roles",)

BASE = "/api/v1/instances/inst-1"
PROJECT = "test-project-123"


def _server(*, status="ACTIVE", project_id=PROJECT, flavor_id="small", image_id="image-1"):
    return InstanceInfo(
        id="inst-1", name="vm", status=status, project_id=project_id, flavor_id=flavor_id, image_id=image_id
    )


def _flavors():
    return [
        FlavorInfo(id="small", name="small", vcpus=2, ram=2048, disk=20),
        FlavorInfo(id="large", name="large", vcpus=4, ram=4096, disk=20),
        FlavorInfo(id="shrinking", name="shrinking", vcpus=4, ram=4096, disk=10),
        FlavorInfo(
            id="hidden",
            name="hidden",
            vcpus=4,
            ram=4096,
            disk=20,
            extra_specs={"afterglow:frontend_visible": "false"},
        ),
    ]


def _quota(*, used_cores=8, limit_cores=10):
    return {
        "instances": {"limit": 1, "in_use": 1},
        "cores": {"limit": limit_cores, "in_use": used_cores},
        "ram": {"limit": 4096, "in_use": 2048},
    }


@pytest.fixture(autouse=True)
def available_resize_capacity(monkeypatch):
    """Resize discovery projects an advisory host bound; isolate it from Placement here."""
    from app.models.compute import FlavorCapacityInfo

    async def capacity(flavors, **_kwargs):
        return {
            flavor.id: FlavorCapacityInfo(status="available", checked_at="2026-11-01T00:00:00+00:00")
            for flavor in flavors
        }

    monkeypatch.setattr("app.services.flavor_capacity.evaluate_flavor_capacities", AsyncMock(side_effect=capacity))
    monkeypatch.setattr(
        "app.services.resource_policy_store.resolve_policies",
        AsyncMock(return_value={"nova.default_compute_availability_zone": "nova"}),
    )


@pytest.mark.asyncio
async def test_resize_flavors_reports_delta_and_excludes_hidden_for_member(client):
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=_server()),
        patch("app.api.compute.instances.nova.list_flavors", return_value=_flavors()),
        patch("app.services.flavor_eligibility.nova.get_project_quota", return_value=_quota()),
    ):
        resp = await client.get(f"{BASE}/resize-flavors")

    assert resp.status_code == 200
    flavors = {item["id"]: item for item in resp.json()}
    assert set(flavors) == {"small", "large", "shrinking"}
    assert flavors["large"]["eligibility"]["selectable"] is True
    assert flavors["large"]["eligibility"]["requirements"] == {
        "instances": 0,
        "cores": 2,
        "ram_mb": 2048,
        "gpus": {},
    }
    assert [b["code"] for b in flavors["small"]["eligibility"]["blockers"]] == ["same_flavor"]
    assert [b["code"] for b in flavors["shrinking"]["eligibility"]["blockers"]] == ["disk_shrink"]


@pytest.mark.asyncio
async def test_volume_backed_resize_allows_smaller_flavor_disk(client):
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=_server(image_id=None)),
        patch("app.api.compute.instances.nova.list_flavors", return_value=_flavors()),
        patch("app.services.flavor_eligibility.nova.get_project_quota", return_value=_quota()),
        patch("app.api.compute.instances.nova.resize_server") as resize,
    ):
        discovery = await client.get(f"{BASE}/resize-flavors")
        candidate = next(flavor for flavor in discovery.json() if flavor["id"] == "shrinking")
        accepted = await client.post(f"{BASE}/resize", json={"flavor_id": "shrinking"})
    assert candidate["eligibility"]["selectable"] is True
    assert accepted.status_code == 200
    resize.assert_called_once()


@pytest.mark.asyncio
async def test_name_only_current_flavor_is_resolved_for_incremental_demand(client):
    server = _server(flavor_id=None).model_copy(update={"flavor_name": "small"})
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=server),
        patch("app.api.compute.instances.nova.list_flavors", return_value=_flavors()),
        patch("app.services.flavor_eligibility.nova.get_project_quota", return_value=_quota()),
    ):
        resp = await client.get(f"{BASE}/resize-flavors")
    assert resp.status_code == 200
    large = next(item for item in resp.json() if item["id"] == "large")
    assert large["eligibility"]["requirements"]["cores"] == 2


@pytest.mark.asyncio
async def test_gpu_resize_uses_additional_gpu_demand_for_discovery_and_submission(client):
    current = FlavorInfo(
        id="gpu-small",
        name="gpu.small",
        vcpus=2,
        ram=2048,
        disk=40,
        extra_specs={"pci_passthrough:alias": "RTX-3090:1"},
    )
    target = current.model_copy(
        update={
            "id": "gpu-large",
            "name": "gpu.large",
            "extra_specs": {"pci_passthrough:alias": "RTX-3090:2"},
        }
    )
    status = [{"gpu_type": "RTX3090", "limit": 2, "in_use": 1, "available": 1}]
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=_server(flavor_id="gpu-small")),
        patch("app.api.compute.instances.nova.list_flavors", return_value=[current, target]),
        patch("app.services.flavor_eligibility.nova.get_project_quota", return_value=_quota()),
        patch(
            "app.services.flavor_eligibility.gpu_quota.get_effective_gpu_quota_status",
            new_callable=AsyncMock,
        ) as gpu_quota,
        patch("app.api.compute.instances.nova.resize_server") as resize,
    ):
        gpu_quota.return_value = status
        discovery = await client.get(f"{BASE}/resize-flavors")
        result = next(item for item in discovery.json() if item["id"] == "gpu-large")
        assert result["eligibility"]["selectable"] is True
        assert result["eligibility"]["requirements"]["gpus"] == {"RTX3090": 1}
        status[0]["available"] = 0
        denied = await client.post(f"{BASE}/resize", json={"flavor_id": "gpu-large"})
    assert denied.status_code == 409
    assert "gpu_insufficient" in denied.json()["detail"]
    resize.assert_not_called()


@pytest.mark.asyncio
async def test_resize_rechecks_quota_at_submission_and_invalidates_on_success(client):
    quota = _quota()
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=_server()),
        patch("app.api.compute.instances.nova.list_flavors", return_value=_flavors()),
        patch("app.services.flavor_eligibility.nova.get_project_quota", side_effect=lambda *_, **__: quota),
        patch("app.api.compute.instances.nova.resize_server") as resize,
        patch("app.api.compute.instances.invalidate", new_callable=AsyncMock),
        patch("app.api.compute.instances.cache_invalidation.invalidate_mutation_count", new_callable=AsyncMock),
    ):
        discovery = await client.get(f"{BASE}/resize-flavors")
        assert {f["id"]: f for f in discovery.json()}["large"]["eligibility"]["selectable"] is True
        quota = _quota(used_cores=9)
        denied = await client.post(f"{BASE}/resize", json={"flavor_id": "large"})
        assert denied.status_code == 409
        assert "cores_insufficient" in denied.json()["detail"]
        resize.assert_not_called()
        quota = _quota()
        accepted = await client.post(f"{BASE}/resize", json={"flavor_id": "large"})
        assert accepted.status_code == 200
        assert accepted.json() == {"status": "resizing"}
        assert resize.call_args.args[1:] == ("inst-1", "large")
        assert resize.call_args.args[0]._afterglow_project_id == PROJECT


@pytest.mark.asyncio
async def test_stopped_instance_can_resize(client):
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=_server(status="SHUTOFF")),
        patch("app.api.compute.instances.nova.list_flavors", return_value=_flavors()),
        patch("app.services.flavor_eligibility.nova.get_project_quota", return_value=_quota()),
        patch("app.api.compute.instances.nova.resize_server") as resize,
    ):
        resp = await client.post(f"{BASE}/resize", json={"flavor_id": "large"})
    assert resp.status_code == 200
    resize.assert_called_once()


@pytest.mark.asyncio
async def test_resize_flavors_rejects_nonresizable_instance(client):
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=_server(status="ERROR")),
        patch("app.api.compute.instances.nova.list_flavors") as flavors,
    ):
        resp = await client.get(f"{BASE}/resize-flavors")
    assert resp.status_code == 409
    flavors.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", ["foreign", None])
@pytest.mark.parametrize(
    "method,suffix,body",
    [
        ("get", "resize-flavors", None),
        ("post", "resize", {"flavor_id": "large"}),
        ("post", "confirm-resize", None),
        ("post", "revert-resize", None),
    ],
)
async def test_resize_routes_reject_foreign_or_missing_owner(client, method, suffix, body, project_id):
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=_server(project_id=project_id)),
        patch("app.api.compute.instances.nova.list_flavors") as flavors,
        patch("app.api.compute.instances.nova.resize_server") as resize,
    ):
        resp = await getattr(client, method)(f"{BASE}/{suffix}", **({"json": body} if body else {}))
    assert resp.status_code == 404
    flavors.assert_not_called()
    resize.assert_not_called()


@pytest.mark.asyncio
async def test_reader_can_discover_owned_resize_targets(reader_client):
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=_server()),
        patch("app.api.compute.instances.nova.list_flavors", return_value=_flavors()),
        patch("app.services.flavor_eligibility.nova.get_project_quota", return_value=_quota()),
    ):
        resp = await reader_client.get(f"{BASE}/resize-flavors")
    assert resp.status_code == 200
    assert next(item for item in resp.json() if item["id"] == "large")["eligibility"]["selectable"]


@pytest.mark.asyncio
async def test_admin_owner_bypass_uses_instance_project_quota(admin_client):
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=_server(project_id="foreign")),
        patch("app.api.compute.instances.nova.list_flavors", return_value=_flavors()),
        patch("app.services.flavor_eligibility.nova.get_project_quota", return_value=_quota()) as quota,
        patch("app.api.compute.instances.nova.resize_server") as resize,
        patch("app.api.compute.instances.invalidate", new_callable=AsyncMock) as invalidate,
    ):
        resp = await admin_client.post(f"{BASE}/resize", json={"flavor_id": "large"})
    assert resp.status_code == 200
    assert quota.call_args.args[1] == "foreign"
    resize.assert_called_once()
    assert all(":foreign:" in call.args[0] for call in invalidate.await_args_list)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "suffix,body",
    [
        ("resize", {"flavor_id": "large"}),
        ("confirm-resize", None),
        ("revert-resize", None),
    ],
)
async def test_reader_cannot_mutate_resize(reader_client, suffix, body):
    with patch("app.api.compute.instances.nova.get_server") as get_server:
        resp = await reader_client.post(f"{BASE}/{suffix}", **({"json": body} if body else {}))
    assert resp.status_code == 403
    get_server.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "flavor_id,status,expected",
    [
        ("small", "ACTIVE", 409),
        ("shrinking", "ACTIVE", 409),
        ("hidden", "ACTIVE", 400),
        ("missing", "ACTIVE", 400),
        ("large", "ERROR", 409),
        ("large", "VERIFY_RESIZE", 409),
    ],
)
async def test_resize_rejects_invalid_target_or_status(client, flavor_id, status, expected):
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=_server(status=status)),
        patch("app.api.compute.instances.nova.list_flavors", return_value=_flavors()),
        patch("app.api.compute.instances.nova.resize_server") as resize,
    ):
        resp = await client.post(f"{BASE}/resize", json={"flavor_id": flavor_id})
    assert resp.status_code == expected
    resize.assert_not_called()


@pytest.mark.asyncio
async def test_resize_fails_closed_when_current_flavor_cannot_be_resolved(client):
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=_server(flavor_id="deleted")),
        patch("app.api.compute.instances.nova.list_flavors", return_value=_flavors()),
        patch("app.api.compute.instances.nova.resize_server") as resize,
    ):
        discovery = await client.get(f"{BASE}/resize-flavors")
        submission = await client.post(f"{BASE}/resize", json={"flavor_id": "large"})
    assert discovery.status_code == submission.status_code == 409
    resize.assert_not_called()


@pytest.mark.asyncio
async def test_resize_quota_unavailable_and_nova_failure_do_not_invalidate(client):
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=_server()),
        patch("app.api.compute.instances.nova.list_flavors", return_value=_flavors()),
        patch("app.services.flavor_eligibility.nova.get_project_quota", side_effect=RuntimeError("offline")) as quota,
        patch("app.api.compute.instances.nova.resize_server", side_effect=RuntimeError("nova failed")) as resize,
        patch("app.api.compute.instances.invalidate", new_callable=AsyncMock) as invalidate,
    ):
        unavailable = await client.post(f"{BASE}/resize", json={"flavor_id": "large"})
        assert unavailable.status_code == 503
        resize.assert_not_called()
        quota.side_effect = None
        quota.return_value = _quota()
        failure = await client.post(f"{BASE}/resize", json={"flavor_id": "large"})
    assert failure.status_code == 400
    invalidate.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "suffix,operation,expected",
    [
        ("confirm-resize", "confirm_resize_server", "confirmed"),
        ("revert-resize", "revert_resize_server", "reverting"),
    ],
)
async def test_finish_resize_requires_verify_and_invalidates(client, suffix, operation, expected):
    with (
        patch("app.api.compute.instances.nova.get_server", side_effect=[_server(), _server(status="VERIFY_RESIZE")]),
        patch(f"app.api.compute.instances.nova.{operation}") as nova_action,
        patch("app.api.compute.instances.invalidate", new_callable=AsyncMock),
    ):
        denied = await client.post(f"{BASE}/{suffix}")
        assert denied.status_code == 409
        nova_action.assert_not_called()
        accepted = await client.post(f"{BASE}/{suffix}")
    assert accepted.status_code == 200
    assert accepted.json() == {"status": expected}
    nova_action.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "suffix,operation",
    [
        ("confirm-resize", "confirm_resize_server"),
        ("revert-resize", "revert_resize_server"),
    ],
)
async def test_finish_resize_nova_failure_does_not_invalidate(client, suffix, operation):
    with (
        patch("app.api.compute.instances.nova.get_server", return_value=_server(status="VERIFY_RESIZE")),
        patch(f"app.api.compute.instances.nova.{operation}", side_effect=RuntimeError("nova failed")),
        patch("app.api.compute.instances.invalidate", new_callable=AsyncMock) as invalidate,
    ):
        resp = await client.post(f"{BASE}/{suffix}")
    assert resp.status_code == 400
    invalidate.assert_not_awaited()


def _sdk_server(*, name="small", project_id=PROJECT, **resources):
    return Server(
        id="inst-1",
        name="vm",
        status="SHUTOFF",
        tenant_id=project_id,
        image={"id": "image-1"},
        flavor={"original_name": name, "vcpus": 2, "ram": 2048, "disk": 20, "extra_specs": {}, **resources},
        addresses={},
        metadata={},
    )


def test_modern_sdk_flavor_alias_is_not_projected_as_native_id_or_public_snapshot():
    server = _sdk_server()
    assert server.flavor.id == "small"  # SDK synthesizes an ID absent from the Nova response.
    info = nova._server_to_info(server)
    assert info.flavor_id is None
    assert info.flavor_name == "small"
    assert info._flavor_snapshot == {"vcpus": 2, "ram": 2048, "disk": 20, "extra_specs": {}}
    assert "_flavor_snapshot" not in info.model_dump()
    assert "_flavor_snapshot" not in InstanceInfo.model_json_schema()["properties"]


def test_legacy_sdk_flavor_retains_native_id():
    server = _sdk_server()
    server.flavor = {"id": "small", "links": []}
    info = nova._server_to_info(server)
    assert info.flavor_id == "small"
    assert info.flavor_name is None
    assert info._flavor_snapshot is None


@pytest.fixture(params=["client", "admin_client"])
def resize_client(request):
    return request.param, request.getfixturevalue(request.param)


@pytest.mark.asyncio
@pytest.mark.parametrize("current_name", ["small", "deleted-or-private", "old-name-before-rename"])
async def test_modern_sdk_resize_uses_instance_snapshot_not_catalog(mock_conn, resize_client, current_name):
    client_name, http = resize_client
    project_id = "foreign" if client_name == "admin_client" else PROJECT
    mock_conn.compute.get_server.return_value = _sdk_server(name=current_name, project_id=project_id)
    flavors = _flavors()
    # The same catalog name can now describe a different allocation.
    flavors[0] = flavors[0].model_copy(update={"vcpus": 8, "ram": 8192})
    with (
        patch("app.api.compute.instances.nova.list_flavors", return_value=flavors),
        patch("app.services.flavor_eligibility.nova.get_project_quota", return_value=_quota()) as quota,
        patch("app.api.compute.instances.nova.resize_server") as resize,
    ):
        discovery = await http.get(f"{BASE}/resize-flavors")
        assert discovery.status_code == 200
        result = {item["id"]: item for item in discovery.json()}
        assert result["large"]["eligibility"]["selectable"] is True
        assert result["large"]["eligibility"]["requirements"]["cores"] == 2
        assert result["large"]["eligibility"]["requirements"]["ram_mb"] == 2048
        assert "disk_shrink" in [b["code"] for b in result["shrinking"]["eligibility"]["blockers"]]
        if current_name == "small":
            assert "same_flavor" in [b["code"] for b in result["small"]["eligibility"]["blockers"]]
        accepted = await http.post(f"{BASE}/resize", json={"flavor_id": "large"})
    assert accepted.status_code == 200
    assert quota.call_args.args[1] == project_id
    resize.assert_called_once_with(mock_conn, "inst-1", "large")


@pytest.mark.asyncio
@pytest.mark.parametrize("target,blocker", [("small", "same_flavor"), ("shrinking", "disk_shrink")])
async def test_modern_sdk_resize_rejects_same_flavor_and_disk_shrink(mock_conn, resize_client, target, blocker):
    _, http = resize_client
    mock_conn.compute.get_server.return_value = _sdk_server()
    with (
        patch("app.api.compute.instances.nova.list_flavors", return_value=_flavors()),
        patch("app.api.compute.instances.nova.resize_server") as resize,
    ):
        response = await http.post(f"{BASE}/resize", json={"flavor_id": target})
    assert response.status_code == 409
    assert blocker in response.json()["detail"]
    resize.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("resources", [{"vcpus": 0}, {"ram": 0}, {"disk": -1}])
async def test_modern_sdk_resize_fails_closed_on_invalid_allocation(client, mock_conn, resources):
    mock_conn.compute.get_server.return_value = _sdk_server(**resources)
    with (
        patch("app.api.compute.instances.nova.list_flavors", return_value=_flavors()),
        patch("app.api.compute.instances.nova.resize_server") as resize,
    ):
        discovery = await client.get(f"{BASE}/resize-flavors")
        submission = await client.post(f"{BASE}/resize", json={"flavor_id": "large"})
    assert discovery.status_code == submission.status_code == 409
    resize.assert_not_called()


@pytest.mark.asyncio
async def test_modern_sdk_resize_uses_embedded_gpu_allocation_and_rechecks_quota(client, mock_conn):
    mock_conn.compute.get_server.return_value = _sdk_server(
        name="removed-gpu-flavor", extra_specs={"pci_passthrough:alias": "RTX-3090:1"}
    )
    target = _flavors()[1].model_copy(update={"extra_specs": {"pci_passthrough:alias": "RTX-3090:2"}})
    status = [{"gpu_type": "RTX3090", "limit": 2, "in_use": 1, "available": 1}]
    with (
        patch("app.api.compute.instances.nova.list_flavors", return_value=[target]),
        patch("app.services.flavor_eligibility.nova.get_project_quota", return_value=_quota()),
        patch(
            "app.services.flavor_eligibility.gpu_quota.get_effective_gpu_quota_status",
            new_callable=AsyncMock,
            return_value=status,
        ),
        patch("app.api.compute.instances.nova.resize_server") as resize,
    ):
        discovery = await client.get(f"{BASE}/resize-flavors")
        assert discovery.status_code == 200
        eligibility = discovery.json()[0]["eligibility"]
        assert eligibility["selectable"] is True
        assert eligibility["requirements"]["gpus"] == {"RTX3090": 1}
        status[0]["available"] = 0
        denied = await client.post(f"{BASE}/resize", json={"flavor_id": "large"})
    assert denied.status_code == 409
    assert "gpu_insufficient" in denied.json()["detail"]
    resize.assert_not_called()


@pytest.mark.asyncio
async def test_modern_sdk_volume_backed_resize_allows_smaller_flavor_disk(client, mock_conn):
    server = _sdk_server(name="deleted-or-private")
    server.image = {}
    mock_conn.compute.get_server.return_value = server
    with (
        patch("app.api.compute.instances.nova.list_flavors", return_value=_flavors()),
        patch("app.services.flavor_eligibility.nova.get_project_quota", return_value=_quota()),
        patch("app.api.compute.instances.nova.resize_server") as resize,
    ):
        discovery = await client.get(f"{BASE}/resize-flavors")
        assert discovery.status_code == 200
        target = next(item for item in discovery.json() if item["id"] == "shrinking")
        assert target["eligibility"]["selectable"] is True
        accepted = await client.post(f"{BASE}/resize", json={"flavor_id": "shrinking"})
    assert accepted.status_code == 200
    resize.assert_called_once_with(mock_conn, "inst-1", "shrinking")


# --- owned_resize_allocation: the composer routes read the catalog only for a server without a snapshot --------


def _allocation_probe(monkeypatch, *, server, catalog_error=None):
    """Patch the server and catalog reads; ``reads`` records which of them ran."""
    from app.api.compute import instances

    reads = []

    async def read_server(conn, token_info, instance_id):
        reads.append("server")
        if isinstance(server, Exception):
            raise server
        return server

    def read_catalog(conn):
        reads.append("catalog")
        if catalog_error is not None:
            raise catalog_error
        return [FlavorInfo(id="f", name="m1.f", vcpus=2, ram=4096, disk=10)]

    monkeypatch.setattr(instances, "_owned_resize_server", read_server)
    monkeypatch.setattr(instances.nova, "list_flavors", read_catalog)
    return instances, reads


def _a_resizable_server(*, snapshot=True):
    server = SimpleNamespace(
        id="vm",
        status="ACTIVE",
        flavor_id="f",
        flavor_name="m1.f",
        image_id=None,
        project_id="p1",
        _flavor_snapshot=None,
    )
    if snapshot:
        server._flavor_snapshot = {"vcpus": 8, "ram": 16384, "disk": 40, "extra_specs": {}}
    return server


async def test_a_server_with_an_embedded_flavor_never_reads_the_catalog(monkeypatch):
    instances, reads = _allocation_probe(monkeypatch, server=_a_resizable_server())

    target = await instances.owned_resize_allocation(SimpleNamespace(), {}, "vm")

    # The instance's own allocation, not the catalog's flavor of the same id.
    assert (target.current.vcpus, target.current.ram, target.current.disk) == (8, 16384, 40)
    assert reads == ["server"]


async def test_a_server_without_a_snapshot_reads_the_catalog_for_its_flavor(monkeypatch):
    instances, reads = _allocation_probe(monkeypatch, server=_a_resizable_server(snapshot=False))

    target = await instances.owned_resize_allocation(SimpleNamespace(), {}, "vm")

    assert (target.current.id, target.current.vcpus) == ("f", 2)
    assert reads == ["server", "catalog"]


async def test_a_denied_or_unresizable_server_is_refused_before_any_catalog_read(monkeypatch):
    instances, reads = _allocation_probe(
        monkeypatch, server=HTTPException(status_code=404, detail="gone"), catalog_error=RuntimeError("nova down")
    )
    with pytest.raises(HTTPException) as denied:
        await instances.owned_resize_allocation(SimpleNamespace(), {}, "vm")
    assert denied.value.status_code == 404

    building = _a_resizable_server(snapshot=False)
    building.status = "BUILD"
    instances, reads = _allocation_probe(monkeypatch, server=building, catalog_error=RuntimeError("nova down"))
    with pytest.raises(HTTPException) as refused:
        await instances.owned_resize_allocation(SimpleNamespace(), {}, "vm")
    assert refused.value.status_code == 409
    assert reads == ["server"]


async def test_a_catalog_failure_surfaces_for_an_owned_resizable_server_without_a_snapshot(monkeypatch):
    instances, _ = _allocation_probe(
        monkeypatch, server=_a_resizable_server(snapshot=False), catalog_error=RuntimeError("nova down")
    )

    with pytest.raises(RuntimeError, match="nova down"):
        await instances.owned_resize_allocation(SimpleNamespace(), {}, "vm")


async def test_an_invalid_embedded_flavor_fails_closed_without_the_catalog(monkeypatch):
    server = _a_resizable_server()
    server._flavor_snapshot["vcpus"] = 0
    instances, reads = _allocation_probe(monkeypatch, server=server)

    with pytest.raises(HTTPException) as refused:
        await instances.owned_resize_allocation(SimpleNamespace(), {}, "vm")

    assert refused.value.status_code == 409
    assert reads == ["server"]
