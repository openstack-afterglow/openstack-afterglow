from types import SimpleNamespace
from unittest.mock import MagicMock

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
        lambda conn, source_host: [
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
    monkeypatch.setattr(host_relocation, "collect_host_capacities", lambda conn, source_host: [target])
    servers = [
        {"id": "volume-vm", "status": "ACTIVE", "image": "", "flavor": {"id": "big-root"}},
        {"id": "image-vm", "status": "ACTIVE", "image": {"id": "img"}, "flavor": {"id": "big-root"}},
    ]

    result = _planned_relocation(conn, "source", servers, "migrate")

    assert result["volume-vm"]["outcome"] == "planned"
    assert result["image-vm"]["reason"] == "insufficient_capacity"
