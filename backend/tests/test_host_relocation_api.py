from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.api.identity.admin import _planned_relocation


def test_unknown_gpu_capacity_skips_without_assigning_target(monkeypatch):
    from app.services import gpu_inventory, host_relocation, nova

    flavor = SimpleNamespace(id="gpu-flavor", vcpus=4, ram=8192, disk=30)
    conn = MagicMock()
    conn.compute.get_flavor.return_value = flavor
    monkeypatch.setattr(nova, "flavor_extra_specs", lambda compute, item: {"pci_passthrough:alias": "RTX4090:1"})
    monkeypatch.setattr(gpu_inventory, "build_alias_to_device_name_map", lambda: {"RTX4090": "RTX 4090"})
    monkeypatch.setattr(
        host_relocation,
        "collect_host_capacities",
        lambda conn, source_host: (
            [
                {
                    "host": "healthy-target",
                    "healthy": True,
                    "enabled": True,
                    "vcpu_free": 16,
                    "memory_free_mb": 32768,
                    "disk_free_gb": 100,
                    "gpu_free": {},
                }
            ],
            {},
        ),
    )

    result = _planned_relocation(
        conn,
        "failed-source",
        [{"id": "gpu-vm", "status": "ERROR", "flavor": {"id": "gpu-flavor"}}],
        "evacuate",
    )

    assert result["gpu-vm"]["outcome"] == "skipped"
    assert result["gpu-vm"]["reason"] == "gpu_unavailable"
    assert result["gpu-vm"]["target_host"] is None


def test_volume_backed_server_does_not_demand_root_disk(monkeypatch):
    from app.services import host_relocation, nova

    conn = MagicMock()
    conn.compute.get_flavor.return_value = SimpleNamespace(id="big-root", vcpus=2, ram=2048, disk=200)
    monkeypatch.setattr(nova, "flavor_extra_specs", lambda compute, item: {})
    target = {
        "host": "healthy-target",
        "healthy": True,
        "enabled": True,
        "vcpu_free": 8,
        "memory_free_mb": 8192,
        "disk_free_gb": 10,
        "gpu_free": {},
    }
    monkeypatch.setattr(host_relocation, "collect_host_capacities", lambda conn, source_host: ([target], {}))
    servers = [
        {"id": "volume-vm", "status": "ACTIVE", "image": "", "flavor": {"id": "big-root"}},
        {"id": "image-vm", "status": "ACTIVE", "image": {"id": "img"}, "flavor": {"id": "big-root"}},
    ]

    result = _planned_relocation(conn, "source", servers, "migrate")

    assert result["volume-vm"]["outcome"] == "planned"
    assert result["image-vm"]["reason"] == "insufficient_capacity"


def test_catalog_flavor_ephemeral_disk_counts_for_volume_backed_server(monkeypatch):
    from app.services import host_relocation, nova

    conn = MagicMock()
    conn.compute.get_flavor.return_value = SimpleNamespace(id="eph", vcpus=2, ram=2048, disk=40, ephemeral=20)
    monkeypatch.setattr(nova, "flavor_extra_specs", lambda compute, item: {})
    target = {
        "host": "healthy-target",
        "healthy": True,
        "enabled": True,
        "vcpu_free": 8,
        "memory_free_mb": 8192,
        "disk_free_gb": 10,
        "gpu_free": {},
    }
    monkeypatch.setattr(host_relocation, "collect_host_capacities", lambda conn, source_host: ([target], {}))
    servers = [{"id": "boot-from-volume", "status": "ACTIVE", "image": "", "flavor": {"id": "eph"}}]

    result = _planned_relocation(conn, "source", servers, "migrate")

    # Root disk lives on Cinder, but the 20 GB local ephemeral disk does not fit 10 GB free.
    assert result["boot-from-volume"]["reason"] == "insufficient_capacity"


@pytest.mark.parametrize(
    ("server", "phase"),
    [
        ({"status": "ACTIVE", "OS-EXT-SRV-ATTR:host": "source", "OS-EXT-STS:task_state": None}, "pending"),
        ({"status": "ACTIVE", "OS-EXT-SRV-ATTR:host": "target", "OS-EXT-STS:task_state": "migrating"}, "pending"),
        ({"status": "VERIFY_RESIZE", "OS-EXT-SRV-ATTR:host": "target", "OS-EXT-STS:task_state": None}, "needs_confirm"),
        ({"status": "ACTIVE", "OS-EXT-SRV-ATTR:host": "target", "OS-EXT-STS:task_state": None}, "completed"),
        ({"status": "SHUTOFF", "OS-EXT-SRV-ATTR:host": "target", "OS-EXT-STS:task_state": None}, "completed"),
        ({"status": "ERROR", "OS-EXT-SRV-ATTR:host": "target", "OS-EXT-STS:task_state": None}, "failed"),
        (None, "unknown"),
    ],
)
def test_relocation_phase_separates_acceptance_from_completion(server, phase):
    from app.api.identity.admin import _relocation_phase

    assert _relocation_phase(server, "source")["phase"] == phase


@pytest.mark.asyncio
async def test_relocation_progress_endpoint_reads_each_server(admin_client, mock_conn):
    def get(url, headers=None):
        response = MagicMock()
        if url.endswith("/missing"):
            response.raise_for_status.side_effect = RuntimeError("404")
        response.json.return_value = {
            "server": {"status": "ACTIVE", "OS-EXT-SRV-ATTR:host": "target", "OS-EXT-STS:task_state": None}
        }
        return response

    mock_conn.compute.get_endpoint.return_value = "http://nova"
    mock_conn.session.get.side_effect = get
    resp = await admin_client.get("/api/v1/admin/relocation-progress?source_host=source&ids=vm-1&ids=missing")
    assert resp.status_code == 200, resp.text
    assert {key: value["phase"] for key, value in resp.json()["items"].items()} == {
        "vm-1": "completed",
        "missing": "unknown",
    }


@pytest.mark.asyncio
async def test_relocation_progress_requires_admin(client):
    resp = await client.get("/api/v1/admin/relocation-progress?source_host=s&ids=vm-1")
    assert resp.status_code in (401, 403)
