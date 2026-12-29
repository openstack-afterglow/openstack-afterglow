"""Cancelling: before the start a booking vanishes, after it the booking ends like one that its user finished."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from app.models.activity import ActivityLog
from app.models.db import GpuReservation
from app.services import gpu_booking_quota, gpu_resident_status
from app.services import gpu_reservations as base
from tests.test_gpu_booking_after import (  # noqa: F401
    DOMAIN,
    END,
    OTHER,
    START,
    TOKEN,
    _book,
    _row,
    _tick,
    _window,
    lane,
    minutes,
    store,
    vm,
)
from tests.test_gpu_resident import PROJECT, _reservation_row


@pytest.fixture
def clock(monkeypatch):
    state = {"now": START - timedelta(hours=1)}
    monkeypatch.setattr(base, "_clock", lambda value=None: value or state["now"])
    return state


async def _listed(who=TOKEN, start=START - timedelta(days=1), **extra):
    page = await base.list_reservations(None, who, starts_at=start, ends_at=END + timedelta(days=1), **extra)
    return {row["reservation_id"]: row for row in page["items"]}


async def test_a_booking_cancelled_before_its_start_is_shown_to_nobody(lane, vm, clock):  # noqa: F811
    booking = await _book(lane)
    assert booking in await _listed()
    before = await gpu_booking_quota.own_usage(TOKEN)
    result = await base.cancel_reservation(None, TOKEN, booking)
    assert result["status"] == "cancelled"
    for who in (TOKEN, OTHER, {**OTHER, "project_id": "project-2"}):
        assert booking not in await _listed(who)
        assert booking not in await _listed(who, include_session_end_reports=True, resident_id=lane.resident_id)
    assert (await gpu_resident_status.my_current_and_upcoming(TOKEN, include_future=True))["items"] == []
    with pytest.raises(HTTPException, match="gpu_reservation_not_found"):
        await gpu_resident_status.own_reservation(TOKEN, booking)
    row = await _row(booking)  # Kept with its plan, for the history.
    assert (row.status, row.ends_at) == ("cancelled", base._db_time(END))
    assert (await gpu_booking_quota.own_usage(TOKEN))["used"] == before["used"] - 1
    # Later changes of the row, such as the end of an early login, do not make it appear.
    await base._transition(booking, {"cancelled"}, "cancelled", now=START + minutes(30), released=True)
    clock["now"] = START + minutes(31)
    assert booking not in await _listed()


async def test_an_early_login_ends_with_the_cancellation(lane, vm, clock):  # noqa: F811
    booking = await _book(lane)
    now = clock["now"] = START - minutes(10)
    assert await _tick(vm, now) == [("grant", booking)]
    await base.cancel_reservation(None, TOKEN, booking)
    row = await _row(booking)
    assert (row.status, row.resource_released_at) == ("cancelled", base._db_time(now))
    assert booking not in await _listed()
    assert (await gpu_resident_status.my_current_and_upcoming(TOKEN))["items"] == []


@pytest.mark.parametrize("action", ["cancel", "finish"])
async def test_cancelling_a_running_booking_does_on_the_guest_what_finishing_does(lane, vm, clock, action):  # noqa: F811
    booking = await _book(lane)
    await _tick(vm, START)
    now = clock["now"] = START + minutes(20)
    result = await getattr(base, f"{action}_reservation")(None, TOKEN, booking)
    status = "cancelled" if action == "cancel" else "completed"
    assert (result["status"], result["ends_at"]) == (status, base._iso(now))
    assert await _tick(vm, now) == [("post", booking)]
    window, command = await _window(booking, now + minutes(1))
    assert window["phase"] == "post" and window["ends_at"] == base._iso(now + minutes(15)) and command
    clock["now"] = now + minutes(1)
    (notice, *_) = (await gpu_resident_status.my_current_and_upcoming(TOKEN))["items"]
    assert notice["reservation_id"] == booking and notice["access"]["command"]
    # The regular check of the instance knows that this login may stay open.
    await _tick(vm, now + minutes(2))
    assert (await _row(booking)).resource_released_at is None
    assert await _tick(vm, now + minutes(15)) == [("revoke", booking)]
    row = await _row(booking)
    assert row.status == status and row.resource_released_at is not None
    clock["now"] = now + minutes(16)
    mine, others = (await _listed())[booking], (await _listed({**OTHER, "project_id": "project-2"}))[booking]
    assert (mine["status"], mine["ends_at"]) == (status, base._iso(now))
    assert mine["session_end_status"] == "ended" and not (mine["access"] or {}).get("command")
    assert (others["status"], others["ends_at"]) == ("cancelled" if action == "cancel" else "closed", base._iso(now))
    assert (await gpu_resident_status.my_current_and_upcoming(TOKEN))["items"] == []


async def test_a_booking_that_still_waits_for_its_login_keeps_only_the_time_it_held(lane, vm, clock):  # noqa: F811
    booking = await _book(lane)
    now = clock["now"] = START + minutes(5)
    result = await base.cancel_reservation(None, TOKEN, booking)
    assert (result["status"], result["ends_at"]) == ("cancelled", base._iso(now))
    assert (await _row(booking)).resource_released_at == base._db_time(now)
    assert await _tick(vm, now) == []
    assert (await base.cancel_reservation(None, TOKEN, booking))["ends_at"] == base._iso(now)


async def test_a_new_booking_may_start_where_a_cancelled_one_ended(lane, vm, clock):  # noqa: F811
    booking = await _book(lane)
    await _tick(vm, START)
    clock["now"] = START + minutes(15)
    await base.cancel_reservation(None, TOKEN, booking)
    assert await _book(lane, OTHER, start=START + minutes(15))


@pytest.mark.parametrize("logged", [True, False])
async def test_rows_of_earlier_releases_show_the_time_until_their_cancellation(lane, store, clock, logged):  # noqa: F811
    at = START + minutes(12)

    async def old(start, cancelled):
        row = await _reservation_row(store, lane, status="cancelled", start=start, end=start + timedelta(hours=4))
        async with store() as session:
            stored = await session.get(GpuReservation, row.reservation_id)
            # The later change is what the cleanup of the worker left there.
            stored.updated_at = base._db_time(cancelled + (timedelta(days=1) if logged else timedelta()))
            if logged:
                session.add(
                    ActivityLog(
                        project_id=PROJECT,
                        user_id="user",
                        username="user",
                        resource_type="gpu_reservation",
                        resource_id=row.reservation_id,
                        action="gpu.reservation_cancel",
                        status="success",
                        created_at=cancelled,
                    )
                )
            await session.commit()
        return row.reservation_id

    ran, never = await old(START, at), await old(START + timedelta(hours=5), at)
    clock["now"] = START + timedelta(days=1)
    rows = await _listed()
    assert never not in rows
    assert (rows[ran]["status"], rows[ran]["ends_at"]) == ("cancelled", base._iso(at))
    assert (await gpu_resident_status.own_reservation(TOKEN, ran))["ends_at"] == base._iso(at)
    # A window after the cancellation has nothing of it, although the stored end lies in that window.
    assert ran not in await _listed(start=START + timedelta(hours=1))
    assert (await _row(ran)).ends_at == base._db_time(START + timedelta(hours=4))


@pytest.mark.parametrize(
    ("status", "instance", "allowed"),
    [("active", "vm", True), ("starting", "vm", True), ("waiting_capacity", None, True), ("provisioning", None, False)],
)
async def test_on_demand_bookings_end_the_same_way(lane, store, clock, status, instance, allowed):  # noqa: F811
    row = await _reservation_row(store, lane, status=status, start=START, end=END, instance_id=instance)
    async with store() as session:
        stored = await session.get(GpuReservation, row.reservation_id)
        stored.mode, stored.resident_id = "on_demand", None
        await session.commit()
    now = clock["now"] = START + minutes(3)
    if not allowed:
        with pytest.raises(HTTPException, match="gpu_reservation_not_active"):
            await base.cancel_reservation(None, TOKEN, row.reservation_id)
        return
    result = await base.cancel_reservation(None, TOKEN, row.reservation_id)
    assert (result["status"], result["ends_at"]) == ("cancelled", base._iso(now))
    assert result["running_after_end"] is bool(instance)
