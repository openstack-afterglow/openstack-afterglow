"""Background reconciliation of exporter security groups on every GPU server."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services import gpu_monitoring

SETTINGS = SimpleNamespace(
    node_exporter_sg_name="node_exporter",
    dcgm_exporter_sg_name="dcgm_exporter",
    gpu_flavor_prefix="gpu.",
    monitoring_scrape_cidr="10.0.0.0/24",
)


def _server(server_id, *, flavor, groups=(), status="ACTIVE", project_id="project-a"):
    return SimpleNamespace(
        id=server_id,
        project_id=project_id,
        status=status,
        flavor=flavor,
        security_groups=[{"name": name} for name in groups],
    )


GPU_BY_SPECS = {"original_name": "custom.a100", "extra_specs": {"pci_passthrough:alias": "a100:1"}}
GPU_BY_PREFIX = {"original_name": "gpu.small", "extra_specs": {}}
CPU = {"original_name": "m1.large", "extra_specs": {}}


def test_missing_groups_are_found_on_gpu_servers_of_every_project_and_state():
    conn = MagicMock()
    conn.compute.servers.return_value = [
        _server("specs", flavor=GPU_BY_SPECS, groups=["default", "node_exporter"]),
        _server("prefix", flavor=GPU_BY_PREFIX, project_id="project-b"),
        _server("shelved", flavor=GPU_BY_SPECS, status="SHELVED_OFFLOADED"),
        _server("complete", flavor=GPU_BY_SPECS, groups=["node_exporter", "dcgm_exporter"]),
        _server("cpu", flavor=CPU),
        _server("building", flavor=GPU_BY_SPECS, status="BUILD"),
        _server("failed", flavor=GPU_BY_SPECS, status="ERROR"),
    ]

    missing = gpu_monitoring.gpu_servers_missing_exporter_groups(conn, SETTINGS)

    assert missing == [("specs", "project-a"), ("prefix", "project-b"), ("shelved", "project-a")]
    conn.compute.servers.assert_called_once_with(details=True, all_projects=True)


def test_attach_adds_only_the_missing_groups_by_id_in_the_server_project(monkeypatch):
    conn = MagicMock()
    server = _server("specs", flavor=GPU_BY_SPECS, groups=["node_exporter"])
    conn.compute.get_server.return_value = server
    ensured = []
    monkeypatch.setattr(
        gpu_monitoring.neutron,
        "ensure_gpu_monitoring_sg_ids",
        lambda _conn, project_id, _settings: ensured.append(project_id) or ["node-id", "dcgm-id"],
    )

    added = gpu_monitoring.attach_exporter_groups(conn, SETTINGS, "specs", "project-a")

    assert added == ["dcgm_exporter"]
    assert ensured == ["project-a"]
    conn.compute.add_security_group_to_server.assert_called_once_with(server, {"name": "dcgm-id"})


@pytest.mark.asyncio
async def test_reconcile_continues_after_one_server_fails(monkeypatch):
    async def checkpoint():
        return None

    async def run_native(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(gpu_monitoring, "checkpoint", checkpoint)
    monkeypatch.setattr(gpu_monitoring, "run_native", run_native)
    monkeypatch.setattr(
        gpu_monitoring,
        "gpu_servers_missing_exporter_groups",
        lambda _conn, _settings: [("broken", "project-a"), ("fixed", "project-b")],
    )
    attempts = []

    def attach(_conn, _settings, server_id, project_id):
        attempts.append(server_id)
        if server_id == "broken":
            raise RuntimeError("port security disabled")
        return ["dcgm_exporter"]

    monkeypatch.setattr(gpu_monitoring, "attach_exporter_groups", attach)

    assert await gpu_monitoring.reconcile(MagicMock(), SETTINGS) == 1
    assert attempts == ["broken", "fixed"]
