"""Bookings start and end on the quarter hour, 15 minutes at the shortest."""

from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.models.gpu_reservations import floor_to_step, on_step
from app.services import gpu_reservations as base

KST = timezone(timedelta(hours=9))
QUARTER = timedelta(minutes=15)
AT = datetime(2027, 3, 14, 1, 0, tzinfo=UTC)


def _refused(start, end, row=None) -> bool:
    try:
        base.require_step(start, end, row)
    except HTTPException as exc:
        assert (exc.status_code, exc.detail) == (422, "gpu_reservation_time_step_invalid")
        return True
    return False


@pytest.mark.parametrize("minute", [0, 15, 30, 45])
def test_every_quarter_hour_can_start_a_booking_of_a_quarter_hour(minute):
    assert not _refused(AT.replace(minute=minute), AT.replace(minute=minute) + QUARTER)


@pytest.mark.parametrize("off", [timedelta(seconds=1), timedelta(minutes=1), timedelta(minutes=14)])
def test_times_off_the_grid_are_refused(off):
    assert _refused(AT + off, AT + timedelta(hours=1))
    assert _refused(AT, AT + timedelta(hours=1) + off)


@pytest.mark.parametrize("end", [AT, AT - QUARTER])
def test_a_booking_is_at_least_a_quarter_hour(end):
    assert _refused(AT, end)


@pytest.mark.parametrize("zone", [UTC, KST, timezone(timedelta(hours=5, minutes=45))])
def test_the_grid_is_the_same_on_every_local_clock(zone):
    local = AT.astimezone(zone)
    assert on_step(local) and local.minute % 15 == 0
    assert floor_to_step(local + timedelta(minutes=14, seconds=59)) == local


def test_a_quarter_hour_across_a_clock_change_is_still_fifteen_minutes():
    """Times carry their offset, so a skipped or repeated local hour does not change a length."""
    before = datetime(2027, 3, 14, 1, 45, tzinfo=timezone(timedelta(hours=-5)))
    after = datetime(2027, 3, 14, 3, 0, tzinfo=timezone(timedelta(hours=-4)))
    assert after - before == QUARTER and not _refused(before, after)


def test_an_older_booking_keeps_its_times_but_new_ones_are_on_the_grid():
    start, end = AT + timedelta(minutes=7), AT + timedelta(hours=1, minutes=7)
    row = SimpleNamespace(starts_at=start.replace(tzinfo=None), ends_at=end.replace(tzinfo=None))
    assert not _refused(start, end, row)
    assert not _refused(start, AT + timedelta(hours=2), row)
    assert not _refused(AT, end, row)
    assert _refused(start + timedelta(minutes=1), end, row)
    assert _refused(start, AT + QUARTER, row)  # Only 8 minutes.
