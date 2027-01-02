"""Simultaneous extensions, bookings and ends with the actual row locks of MariaDB."""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.ext.asyncio import create_async_engine

from app.models.activity import ActivityLog
from app.models.db import (
    GpuBookingAccessWindow,
    GpuBookingQuota,
    GpuReservation,
    GpuReservationCapacityLock,
    GpuReservationDomainSettings,
    GpuResidentInstance,
    GpuResidentManagementKey,
    GpuUserSshKey,
)
from app.models.gpu_package_request import GpuPackageRepositoryAnalysis, GpuPackageRequest, GpuResidentPackageInventory
from app.models.gpu_reservations import ResidentAccessKey, floor_to_step
from app.models.gpu_resident_package import GpuResidentPackageOperation
from app.models.gpu_resident_resize import GpuResidentResize
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan, GpuVolumeLoanAccess
from app.models.gpu_shared_volume import GpuSharedVolume, GpuSharedVolumeMember, GpuSharedVolumeNode
from app.models.gpu_vpn import GpuResidentVpn, GpuVpnGateway, GpuVpnProfile
from app.services import gpu_booking_keys, gpu_github_keys, gpu_resident
from app.services import gpu_reservation_extension as extension
from app.services import gpu_reservations as base
from tests import test_gpu_booking_keys as booking_keys
from tests import test_gpu_reservation_extension as scenarios
from tests import test_gpu_resident as resident_tests
from tests.test_gpu_resident import TOKEN, _request, _seed_mode, _seed_resident

pytestmark = [pytest.mark.db, pytest.mark.asyncio]
HOUR = scenarios.HOUR
OTHER = scenarios.OTHER
pool = scenarios.pool
TABLES = (
    ActivityLog,
    GpuReservationCapacityLock,
    GpuBookingQuota,
    GpuReservation,
    GpuResidentInstance,
    GpuResidentVolume,
    GpuResidentVolumeLoan,
    GpuVolumeLoanAccess,
    GpuSharedVolumeNode,
    GpuSharedVolume,
    GpuSharedVolumeMember,
    GpuResidentResize,
    GpuResidentPackageOperation,
    GpuResidentPackageInventory,
    GpuPackageRepositoryAnalysis,
    GpuPackageRequest,
    GpuResidentVpn,
    GpuVpnGateway,
    GpuVpnProfile,
    GpuReservationDomainSettings,
    GpuResidentManagementKey,
    GpuUserSshKey,
)
LOCK = base._lock_profiles  # Before the fixture of the unit tests replaces it.


async def _reset(url):
    """Drop what the shared fixture creates; the referencing tables come after the ones they refer to."""
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: GpuBookingAccessWindow.__table__.drop(sync, checkfirst=True))
        for model in reversed(TABLES):
            await conn.run_sync(lambda sync, table=model.__table__: table.drop(sync, checkfirst=True))
    await engine.dispose()


@pytest_asyncio.fixture
async def store(monkeypatch, tmp_path):
    url = os.environ.get("AFTERGLOW_TEST_DATABASE_URL")
    if not url or not url.startswith(("mysql", "mariadb")):
        pytest.skip("AFTERGLOW_TEST_DATABASE_URL must point to a disposable MariaDB schema")
    await _reset(url)
    monkeypatch.setattr(resident_tests, "create_async_engine", lambda _: create_async_engine(url))
    source = getattr(resident_tests.store, "__wrapped__", None) or resident_tests.store._get_wrapped_function()
    try:
        async for factory in source(tmp_path, monkeypatch):
            async with factory() as session:
                await (await session.connection()).run_sync(
                    lambda sync: GpuReservationCapacityLock.__table__.create(sync, checkfirst=True)
                )
                await session.commit()
            monkeypatch.setattr(base, "_lock_profiles", LOCK)
            yield factory
    finally:
        await _reset(url)


async def _race(*requests) -> list:
    """Results of requests that start together; anything but a result or a clean refusal fails the test."""
    results = await asyncio.gather(*requests, return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException) and not isinstance(result, HTTPException):
            raise result
    return results


def _codes(results) -> list[str]:
    return sorted(result.detail for result in results if isinstance(result, HTTPException))


def _slow_check(monkeypatch, module, name) -> asyncio.Event:
    """Keep every request between its check and its write long enough for another one to do both."""
    original, checked = getattr(module, name), asyncio.Event()

    async def check(*args, **kwargs):
        result = await original(*args, **kwargs)
        checked.set()
        await asyncio.sleep(1)
        return result

    monkeypatch.setattr(module, name, check)
    return checked


@pytest.mark.parametrize("first", ["extension", "booking"])
async def test_an_extension_and_a_new_booking_never_both_get_the_time(store, monkeypatch, first):
    await _seed_mode(store)
    lane = await _seed_resident(store)
    row = await scenarios._active(store, lane)
    end = scenarios._end(row)
    module, name = (extension, "_latest_end") if first == "extension" else (gpu_resident, "_check_lane_overlap")
    checked = _slow_check(monkeypatch, module, name)

    async def extend(wait):
        if wait:
            await checked.wait()
        return await extension.extend(None, TOKEN, row.reservation_id, scenarios._until(end + 2 * HOUR))

    async def book(wait):
        if wait:
            await checked.wait()
        return await gpu_resident.create_resident_reservation(None, OTHER, _request(lane.resident_id, start=end + HOUR))

    extended, booked = await _race(extend(first == "booking"), book(first == "extension"))
    won, lost = (extended, booked) if first == "extension" else (booked, extended)
    assert isinstance(won, dict) and _codes([lost]) == ["gpu_resident_window_taken"]


async def test_two_extensions_into_the_same_pool_never_both_succeed(store, pool, monkeypatch):
    """Both bookings run now; from the old end on another booking leaves room for only one of them."""
    now = floor_to_step(datetime.now(UTC))
    ours = await scenarios._on_demand(store, start=now - HOUR, end=now + HOUR)
    theirs = await scenarios._on_demand(store, start=now - HOUR, end=now + HOUR, project="project-2", user="user-2")
    await scenarios._on_demand(
        store, start=now + HOUR, end=now + 9 * HOUR, status="scheduled", project="project-3", user="c", count=2
    )
    _slow_check(monkeypatch, extension, "_latest_end")
    until = scenarios._until(now + 3 * HOUR)
    results = await _race(
        extension.extend(None, TOKEN, ours.reservation_id, until),
        extension.extend(None, {**OTHER, "project_id": "project-2"}, theirs.reservation_id, until),
    )
    assert _codes(results) == ["gpu_reservation_domain_window_full"]


async def test_the_same_request_twice_at_once_extends_once(store):
    await _seed_mode(store)
    row = await scenarios._active(store, await _seed_resident(store))
    end = scenarios._end(row) + 2 * HOUR
    results = await _race(*(extension.extend(None, TOKEN, row.reservation_id, scenarios._until(end)) for _ in range(4)))
    assert _codes(results) == [] and len({result["revision"] for result in results}) == 1
    stored = await base._read_reservation(row.reservation_id)
    assert scenarios._end(stored) == end


@pytest.mark.parametrize("attempt", range(8))
async def test_the_end_and_an_extension_exclude_each_other(store, attempt):
    """The worker claims the end one clock tick after an owner extends, or the other way round; never both."""
    await _seed_mode(store)
    row = await scenarios._active(store, await _seed_resident(store))
    old = scenarios._end(row)
    results = await _race(
        extension.extend(None, TOKEN, row.reservation_id, scenarios._until(old + HOUR)),
        base._claim_end(row, old + timedelta(seconds=1)),
    )
    stored = await base._read_reservation(row.reservation_id)
    if isinstance(results[0], HTTPException):
        assert _codes(results) == ["gpu_reservation_extension_ended"]
        assert (stored.status, scenarios._end(stored)) == ("completed", old) and results[1] is not None
    else:
        assert (stored.status, scenarios._end(stored)) == ("active", old + HOUR) and results[1] is None


async def test_the_state_of_an_extension_survives_in_the_database(store):
    await _seed_mode(store)
    row = await scenarios._active(store, await _seed_resident(store))
    end = scenarios._end(row) + HOUR
    await extension.extend(None, TOKEN, row.reservation_id, scenarios._until(end))
    assert extension.pending(await base._read_reservation(row.reservation_id))
    await extension.confirm(row.reservation_id, end.replace(tzinfo=None))
    stored = await base._read_reservation(row.reservation_id)
    assert not extension.pending(stored) and stored.instance_request["resident_id"] == row.resident_id


async def test_booking_quota_serializes_creates_across_projects(store, monkeypatch):
    from app.services import gpu_booking_quota as quota

    await _seed_mode(store)
    # Two servers: only the domain lock, not a per-server lock, can serialize these.
    lane = await _seed_resident(store)
    other = await _seed_resident(store, name="lane-b", instance_id="srv-b", floating_ip="203.0.113.8")
    await quota.set_default(TOKEN, 1)
    checked = _slow_check(monkeypatch, quota, "require_available")
    now = floor_to_step(datetime.now(UTC))
    a = _request(lane.resident_id, start=now + HOUR)
    b = _request(other.resident_id, start=now + 4 * HOUR)

    async def first():
        return await gpu_resident.create_resident_reservation(None, TOKEN, a)

    async def second():
        await checked.wait()
        return await gpu_resident.create_resident_reservation(None, {**TOKEN, "project_id": "project-2"}, b)

    winner, loser = await _race(first(), second())
    assert winner["reservation_id"] == str(a.reservation_id)
    assert loser.status_code == 409
    assert loser.detail["code"] == "gpu_booking_quota_exceeded"
    assert loser.detail["used"] == loser.detail["limit"] == 1
    assert (await quota.own_usage(TOKEN))["used"] == 1


async def test_booking_quota_serializes_on_demand_creates(store, monkeypatch):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.models.gpu_reservations import CreateGpuReservationRequest
    from app.services import gpu_booking_quota as quota

    @asynccontextmanager
    async def context(*args):
        yield SimpleNamespace(assert_owned=AsyncMock())

    claim = SimpleNamespace(
        profile="gpu", resource_class="gpu", fingerprint="0" * 32, gpu_count=2, recorded_in=lambda request: request
    )
    monkeypatch.setattr(base.compute_pools, "_operator", context)
    monkeypatch.setattr(base.identity_roles, "_graph_lock", context)
    monkeypatch.setattr(base, "_claim", AsyncMock(return_value=claim))
    monkeypatch.setattr(base, "_require_room", AsyncMock())
    await quota.set_default(TOKEN, 1)
    checked = _slow_check(monkeypatch, quota, "require_available")
    start = floor_to_step(datetime.now(UTC)) + HOUR

    def book(project):
        request = CreateGpuReservationRequest.model_validate(
            {
                "starts_at": start,
                "ends_at": start + HOUR,
                "instance": {"image_id": "image-1", "flavor_id": "flavor-1", "github_username": "research-user"},
            }
        )
        return base.create_reservation(None, {**TOKEN, "project_id": project}, request)

    async def second():
        await checked.wait()
        return await book("project-2")

    winner, loser = await _race(book(TOKEN["project_id"]), second())
    assert isinstance(winner, dict)
    assert loser.detail["code"] == "gpu_booking_quota_exceeded"
    # A booking of two GPUs is still one booking.
    assert (await quota.own_usage(TOKEN))["used"] == 1


async def test_keys_added_at_the_same_time_are_all_kept(store):
    """Two requests, and a worker that wrote the keys from before both of them."""
    await _seed_mode(store)
    row = await scenarios._active(store, await _seed_resident(store))
    old = gpu_github_keys.granted_keys(row)
    keys = [booking_keys._key(fill) for fill in (1, 2, 3)]
    async with gpu_booking_keys.writing(row.reservation_id, old):
        await _race(
            *(
                gpu_booking_keys.add(None, TOKEN, row.reservation_id, ResidentAccessKey(ssh_public_key=key))
                for key in keys
            )
        )
    stored = await base._read_reservation(row.reservation_id)
    assert sorted(gpu_github_keys.granted_keys(stored).splitlines()) == sorted([old, *keys])
    assert gpu_booking_keys.waiting(stored)


async def test_a_finish_and_a_cancellation_end_a_booking_once(store):
    await _seed_mode(store)
    row = await scenarios._active(store, await _seed_resident(store))
    first, second = await _race(
        base.cancel_reservation(None, TOKEN, row.reservation_id),
        base.finish_reservation(None, TOKEN, row.reservation_id),
    )
    stored = await base._read_reservation(row.reservation_id)
    assert stored.ends_at <= base._db_time(datetime.now(UTC)) < row.ends_at
    assert stored.status == (first["status"] if isinstance(first, dict) else second["status"])


async def test_a_cancellation_of_an_earlier_release_is_dated_by_the_activity_log(store):
    await _seed_mode(store)
    lane = await _seed_resident(store)
    now = floor_to_step(datetime.now(UTC))
    row = await resident_tests._reservation_row(store, lane, status="cancelled", start=now - 3 * HOUR, end=now + HOUR)
    async with store() as session:
        base._log_booking_change(session, {**TOKEN}, row, "cancel")
        await session.flush()
        await session.execute(update(ActivityLog).values(created_at=now - 2 * HOUR))
        await session.commit()
    page = await base.list_reservations(None, TOKEN, starts_at=now - timedelta(days=1), ends_at=now + HOUR)
    assert [(item["status"], item["ends_at"]) for item in page["items"]] == [("cancelled", base._iso(now - 2 * HOUR))]
