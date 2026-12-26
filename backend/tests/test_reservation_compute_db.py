"""Simultaneous bookings that share CPU and memory, with the actual row locks of MariaDB."""

import asyncio
from datetime import timedelta

import pytest

from app.models.gpu_reservations import ExtendGpuReservationRequest, UpdateGpuReservationRequest
from app.services import gpu_reservation_extension as extension
from app.services import gpu_reservations as base
from tests import test_gpu_reservation_extension_db as races
from tests import test_reservation_compute as scenarios
from tests.test_reservation_compute import OTHER, TOKEN, _active, _book, later

pytestmark = [pytest.mark.db, pytest.mark.asyncio]
store = races.store
cloud = scenarios.cloud
FULL = "gpu_reservation_domain_window_full"


@pytest.fixture
def slow(monkeypatch):
    """Leave every request time between its check and its write for the others to do both."""
    checked = base._require_room

    async def check(*args, **kwargs):
        await checked(*args, **kwargs)
        await asyncio.sleep(0.3)

    monkeypatch.setattr(base, "_require_room", check)


def _principal(number):
    return {**OTHER, "user_id": f"user-{number}", "username": f"u{number}", "project_id": f"project-{number}"}


async def test_simultaneous_bookings_never_promise_more_cpu_than_there_is(store, cloud, slow):
    results = await races._race(*(_book(_principal(number)) for number in range(6)))
    assert sum(isinstance(result, dict) for result in results) == 2  # 32 vCPU, 16 each.
    assert races._codes(results) == [FULL] * 4


async def test_simultaneous_bookings_never_promise_more_memory_than_there_is(store, cloud, slow):
    cloud.pool["limits"] = {"CPU": -1, "MEMORY_MB": 3 * 65536}
    results = await races._race(*(_book(_principal(number)) for number in range(5)))
    assert sum(isinstance(result, dict) for result in results) == 3
    assert races._codes(results) == [FULL] * 2


async def test_a_gpu_booking_and_a_system_take_the_same_lock(store, cloud, slow):
    cloud.pool["limits"]["CPU"] = 23  # Room for one of them.
    for hours in (1, 5, 9):
        results = await races._race(_book(start=hours), _book(OTHER, flavor="gpu8", start=hours))
        assert races._codes(results) == [FULL]


async def test_two_bookings_that_grow_at_once_never_both_get_the_room(store, cloud, slow):
    cloud.pool["limits"]["CPU"] = 28
    booked = [await _book(_principal(number), flavor="cpu12") for number in range(2)]

    def grown(row):
        return UpdateGpuReservationRequest(
            revision=row["revision"],
            starts_at=row["starts_at"],
            ends_at=row["ends_at"],
            instance={**row["instance_request"], "flavor_id": "cpu16"},
        )

    results = await races._race(
        *(
            base.update_reservation(None, _principal(number), row["reservation_id"], grown(row))
            for number, row in enumerate(booked)
        )
    )
    assert races._codes(results) == [FULL]


async def test_an_extension_and_a_new_booking_never_both_get_the_cpu(store, cloud, slow):
    cloud.pool["limits"]["CPU"] = 16
    booked = await _book()
    cloud.servers = [await _active(store, booked, "srv-1")]
    cloud.pool["usage"]["CPU"] = 16
    until = ExtendGpuReservationRequest(ends_at=later(1) + timedelta(hours=2))
    results = await races._race(
        extension.extend(None, TOKEN, booked["reservation_id"], until), _book(OTHER, start=2, hours=1)
    )
    assert races._codes(results) == [FULL]


async def test_the_same_request_twice_at_once_books_once(store, cloud, slow):
    request = scenarios._booking()
    results = await races._race(*(base.create_reservation(None, TOKEN, request) for _ in range(4)))
    assert races._codes(results) == [] and len({result["revision"] for result in results}) == 1
