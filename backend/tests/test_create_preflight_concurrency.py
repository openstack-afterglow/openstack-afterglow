"""The SSE create preflight reads independent services together without changing which error wins."""

import threading
from unittest.mock import AsyncMock, patch

import pytest

from app.models.compute import FlavorCapacityInfo, FlavorInfo
from app.services.resource_policy_store import ResourcePolicyStorageUnavailable
from tests.flavor_stubs import project_flavor

FLAVOR = FlavorInfo(id="cpu-small", name="cpu.2c_4g", vcpus=2, ram=4096, disk=20, extra_specs={})
QUOTA = {
    "instances": {"limit": 10, "in_use": 1},
    "cores": {"limit": 64, "in_use": 8},
    "ram": {"limit": 262144, "in_use": 8192},
}
PAYLOAD = {
    "name": "preflight-vm",
    "image_id": "image-a",
    "flavor_id": FLAVOR.id,
    "network_id": "net-a",
    "usage_schedule": {},
}
ENDPOINT = "/api/v1/instances/async"


def insufficient_capacity():
    return FlavorCapacityInfo(
        status="insufficient",
        checked_at="2026-10-01T00:00:00+00:00",
        cpu_resource_class="VCPU",
        candidate_hosts=0,
        remaining_vcpus=0,
        remaining_ram_mb=0,
    )


@pytest.fixture
def preflight(monkeypatch, mock_conn):
    """Everything the preflight reads, ending in a capacity denial so nothing is ever created."""
    monkeypatch.setattr("app.services.nova.find_project_flavor", project_flavor([FLAVOR]))
    monkeypatch.setattr("app.services.nova.get_project_quota", lambda _conn, _pid, **_kwargs: QUOTA)
    monkeypatch.setattr("app.services.gpu_quota.get_effective_gpu_quota_status", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        "app.services.resource_policy_store.resolve_policies",
        AsyncMock(return_value={"nova.default_compute_availability_zone": "zone-a"}),
    )
    monkeypatch.setattr("app.services.instance_names.ensure_unique_instance_name", lambda _conn, name: name)
    monkeypatch.setattr(
        "app.services.instance_orchestration.resolve_availability_zones",
        AsyncMock(return_value=("zone-a", "storage-zone")),
    )
    monkeypatch.setattr(
        "app.services.flavor_capacity.evaluate_flavor_capacities",
        AsyncMock(return_value={FLAVOR.id: insufficient_capacity()}),
    )


async def post(admin_client):
    with (
        patch("app.services.cinder.create_volume_from_image") as volume,
        patch("app.services.nova.create_server") as server,
    ):
        response = await admin_client.post(ENDPOINT, json=PAYLOAD)
    volume.assert_not_called()
    server.assert_not_called()
    return response


@pytest.mark.asyncio
async def test_name_check_and_flavor_list_run_at_the_same_time(admin_client, preflight, monkeypatch):
    # Each call waits for the other: run one after another, the barrier times out and the request fails.
    meeting = threading.Barrier(2, timeout=5)

    def unique_name(_conn, name):
        meeting.wait()
        return name

    def find_project_flavor(_conn, flavor_id, **_kwargs):
        meeting.wait()
        return FLAVOR if FLAVOR.id == flavor_id else None

    monkeypatch.setattr("app.services.instance_names.ensure_unique_instance_name", unique_name)
    monkeypatch.setattr("app.services.nova.find_project_flavor", find_project_flavor)

    response = await post(admin_client)

    assert not meeting.broken
    assert response.status_code == 409
    assert "host_capacity_insufficient" in response.json()["detail"]


@pytest.mark.asyncio
async def test_invalid_name_still_wins_over_an_invalid_flavor(admin_client, preflight, monkeypatch):
    def unique_name(_conn, _name):
        raise ValueError("이름이 올바르지 않습니다")

    monkeypatch.setattr("app.services.instance_names.ensure_unique_instance_name", unique_name)
    monkeypatch.setattr("app.services.nova.find_project_flavor", project_flavor([]))

    response = await post(admin_client)

    assert response.status_code == 400
    assert response.json()["detail"] == "이름이 올바르지 않습니다"


@pytest.mark.asyncio
async def test_invalid_flavor_is_reported_before_placement_is_resolved(admin_client, preflight, monkeypatch):
    # Placement can create the default network, so a rejected request must never reach it.
    resolve_zones = AsyncMock(side_effect=ResourcePolicyStorageUnavailable("policy store down"))
    monkeypatch.setattr("app.services.nova.find_project_flavor", project_flavor([]))
    monkeypatch.setattr("app.services.instance_orchestration.resolve_availability_zones", resolve_zones)

    response = await post(admin_client)

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid flavor ID"
    resolve_zones.assert_not_awaited()


@pytest.mark.asyncio
async def test_placement_failure_alone_is_reported_without_leaking_provider_text(admin_client, preflight, monkeypatch):
    monkeypatch.setattr(
        "app.services.instance_orchestration.resolve_availability_zones",
        AsyncMock(side_effect=ResourcePolicyStorageUnavailable("policy store down")),
    )

    response = await post(admin_client)

    assert response.status_code == 503
    assert "policy store down" not in response.json()["detail"]
