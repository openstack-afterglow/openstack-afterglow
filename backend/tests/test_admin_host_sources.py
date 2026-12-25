"""The admin host table joins two sources; these fields are the join and freshness contract."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

HYPERVISOR = {
    "id": "hyp-uuid",
    "hypervisor_hostname": "compute-1.cloud.example",
    "host_ip": "10.0.0.11",
    "state": "up",
    "status": "enabled",
    "service": {"id": "svc-uuid", "host": "compute-1", "disabled_reason": None},
    "vcpus": 16,
    "vcpus_used": 4,
}


def _reply(data):
    response = MagicMock()
    response.json.return_value = data
    return response


@pytest.mark.asyncio
async def test_hypervisor_rows_carry_the_identity_host_health_uses(admin_client, mock_conn, monkeypatch):
    from app.api.identity import admin
    from app.services.host_health import discover_from_nova

    monkeypatch.setattr(admin, "_fetch_hypervisors_raw", lambda conn: [HYPERVISOR])
    response = await admin_client.get("/api/v1/admin/hypervisors")
    assert response.status_code == 200, response.text
    row = response.json()[0]
    assert row["name"] == "compute-1.cloud.example"
    assert datetime.fromisoformat(row["collected_at"]).tzinfo is not None

    nova = MagicMock()
    nova.compute.services.return_value = [
        SimpleNamespace(binary="nova-compute", host="compute-1", state="up", updated_at="2026-12-25T00:00:00Z")
    ]
    nova.compute.hypervisors.return_value = [
        SimpleNamespace(service_details={"host": "compute-1"}, host_ip="10.0.0.11", name="compute-1.cloud.example")
    ]
    target = discover_from_nova(nova)[0]
    # The full hypervisor name is not the observed name; the service host and address are.
    assert target.name != row["name"]
    assert (target.name, target.address) == (row["service_host"], row["host_ip"])


def test_hypervisor_without_a_service_mapping_reports_no_identity(mock_conn, monkeypatch):
    from app.api.identity import admin

    monkeypatch.setattr(admin, "_fetch_hypervisors_raw", lambda conn: [{"id": "x", "hypervisor_hostname": "x"}])
    row = admin._collect_hypervisors(mock_conn)[0]
    assert row["service_host"] is None and row["host_ip"] is None


def test_gpu_inventory_names_hosts_it_could_not_read(monkeypatch):
    from app.services import gpu_inventory

    conn = MagicMock()
    conn.placement.get_endpoint.return_value = "https://placement.example"

    def get(url, **_kwargs):
        if url.endswith("/resource_providers"):
            return _reply(
                {
                    "resource_providers": [
                        {"uuid": "root-a", "name": "gpu-a", "parent_provider_uuid": None},
                        {"uuid": "root-b", "name": "gpu-b", "parent_provider_uuid": None},
                    ]
                }
            )
        if "/root-a/" in url:
            raise RuntimeError("placement unavailable")
        return _reply({"inventories": {}})

    conn.session.get.side_effect = get
    data = gpu_inventory._collect_gpu_hosts(conn)
    assert data["aggregated_hosts"] == []
    assert data["unread_hosts"] == ["gpu-a"]
    assert datetime.fromisoformat(data["collected_at"]).tzinfo is not None
