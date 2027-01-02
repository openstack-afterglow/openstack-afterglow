"""Host capacity and the quota are read while the pool snapshot is read, and never outlive a failed evaluation."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from app.models.compute import FlavorCapacityInfo, FlavorInfo
from app.services import compute_pools
from app.services.flavor_eligibility import evaluate_project_flavors

FLAVOR = FlavorInfo(id="cpu-small", name="cpu.2c_4g", vcpus=2, ram=4096, disk=20, extra_specs={})
QUOTA = {
    "instances": {"limit": 10, "in_use": 1},
    "cores": {"limit": 64, "in_use": 8},
    "ram": {"limit": 262144, "in_use": 8192},
}


@pytest.fixture
def sources(monkeypatch):
    monkeypatch.setattr("app.services.flavor_eligibility.nova.get_project_quota", lambda *_a, **_k: QUOTA)
    monkeypatch.setattr(
        "app.services.resource_policy_store.resolve_policies",
        AsyncMock(return_value={"nova.default_compute_availability_zone": "zone-a"}),
    )


async def test_capacity_is_read_while_the_pool_snapshot_is_still_being_read(monkeypatch, sources):
    capacity_started = asyncio.Event()

    async def capacity(flavors, **_kwargs):
        capacity_started.set()
        return {
            flavor.id: FlavorCapacityInfo(status="available", checked_at="2026-12-13T00:00:00+00:00")
            for flavor in flavors
        }

    async def pool(_conn, _project_id):
        # A serial evaluation reads capacity only after this returns, so it can never be released.
        await asyncio.wait_for(capacity_started.wait(), 2)

    monkeypatch.setattr(compute_pools, "project_pool_snapshot", pool)
    monkeypatch.setattr("app.services.flavor_capacity.evaluate_flavor_capacities", capacity)

    [evaluated] = await evaluate_project_flavors(
        object(), "project-a", [FLAVOR], check_capacity=True, availability_zone="zone-a"
    )

    assert evaluated.eligibility.capacity.status == "available"
    assert evaluated.eligibility.selectable is True


async def test_a_failed_evaluation_cancels_the_capacity_read_it_started(monkeypatch, sources):
    cancelled = asyncio.Event()

    async def capacity(_flavors, **_kwargs):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    async def pool(_conn, _project_id):
        await asyncio.sleep(0.05)
        raise RuntimeError("pool snapshot exploded")

    monkeypatch.setattr(compute_pools, "project_pool_snapshot", pool)
    monkeypatch.setattr("app.services.flavor_capacity.evaluate_flavor_capacities", capacity)

    with pytest.raises(RuntimeError, match="exploded"):
        await evaluate_project_flavors(object(), "project-a", [FLAVOR], check_capacity=True, availability_zone="zone-a")

    await asyncio.wait_for(cancelled.wait(), 1)


async def test_a_capacity_failure_still_blocks_the_flavor_without_failing_the_evaluation(monkeypatch, sources):
    async def pool(_conn, _project_id):
        return None

    monkeypatch.setattr(compute_pools, "project_pool_snapshot", pool)
    monkeypatch.setattr(
        "app.services.flavor_capacity.evaluate_flavor_capacities", AsyncMock(side_effect=RuntimeError("placement down"))
    )

    [evaluated] = await evaluate_project_flavors(
        object(), "project-a", [FLAVOR], check_capacity=True, availability_zone="zone-a"
    )

    assert evaluated.eligibility.selectable is False
    assert [blocker.code for blocker in evaluated.eligibility.blockers] == ["host_capacity_unavailable"]


async def test_the_quota_is_read_while_the_pool_snapshot_is_still_being_read(monkeypatch, sources):
    quota_started = asyncio.Event()

    async def run_native(_func, *_args, **_kwargs):
        quota_started.set()
        return QUOTA

    async def pool(_conn, _project_id):
        # A serial evaluation reads the quota only after this returns, so it can never be released.
        await asyncio.wait_for(quota_started.wait(), 2)

    monkeypatch.setattr("app.services.flavor_eligibility.run_native", run_native)
    monkeypatch.setattr(compute_pools, "project_pool_snapshot", pool)

    [evaluated] = await evaluate_project_flavors(object(), "project-a", [FLAVOR])

    assert evaluated.eligibility.selectable is True


async def test_a_quota_failure_still_blocks_the_flavor_without_failing_the_evaluation(monkeypatch, sources):
    async def run_native(_func, *_args, **_kwargs):
        raise RuntimeError("nova down")

    async def pool(_conn, _project_id):
        return None

    monkeypatch.setattr("app.services.flavor_eligibility.run_native", run_native)
    monkeypatch.setattr(compute_pools, "project_pool_snapshot", pool)

    [evaluated] = await evaluate_project_flavors(object(), "project-a", [FLAVOR])

    assert evaluated.eligibility.selectable is False
    assert [blocker.code for blocker in evaluated.eligibility.blockers] == ["compute_quota_unavailable"]


async def test_a_failed_evaluation_cancels_the_quota_read_it_started(monkeypatch, sources):
    cancelled = asyncio.Event()

    async def run_native(_func, *_args, **_kwargs):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    async def pool(_conn, _project_id):
        await asyncio.sleep(0.05)
        raise RuntimeError("pool snapshot exploded")

    monkeypatch.setattr("app.services.flavor_eligibility.run_native", run_native)
    monkeypatch.setattr(compute_pools, "project_pool_snapshot", pool)

    with pytest.raises(RuntimeError, match="exploded"):
        await evaluate_project_flavors(object(), "project-a", [FLAVOR])

    await asyncio.wait_for(cancelled.wait(), 1)
