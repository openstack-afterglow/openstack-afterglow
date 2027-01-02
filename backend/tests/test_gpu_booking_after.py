"""The scheduler at the end of a booking: GPUs go to the next booking on time, login goes on without them."""

from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio

from app.models.db import GpuBookingAccessWindow
from app.services import (
    gpu_booking_access_window,
    gpu_resident,
    gpu_resident_ssh,
    gpu_resident_status,
    gpu_resident_volume_loan_worker,
    gpu_vpn_reconcile,
)
from app.services import gpu_reservations as base
from tests.test_gpu_resident import (  # noqa: F401
    DOMAIN,
    TOKEN,
    _access,
    _access_calls,
    _pin_vm,
    _request,
    _seed_mode,
    _seed_resident,
    floor_to_step,
    store,
    vm,
)

START = floor_to_step(datetime.now(UTC)) + timedelta(hours=2)
END = START + timedelta(hours=1)
OTHER = {**TOKEN, "user_id": "user-other", "username": "other"}


def minutes(value):
    return timedelta(minutes=value)


class Guest(dict):
    """Answers for the account that was asked about; ``refuse`` has the accounts that cannot be verified."""

    def __init__(self, vm, answers):  # noqa: F811
        super().__init__(answers)
        self.vm, self.refuse = vm, set()

    def get(self, action, default=None):
        args = _access(self.vm.ssh_commands[-1][0])
        if action == "post":
            return f"limit {args[1]} {args[2]} enforced - -\n".encode()
        if action == "sync":
            names = [entry.split(":")[1:3] for entry in args[1:] if entry.startswith("post:")]
            return "".join(f"limit {u} {b} enforced - -\n" for u, b in names if u not in self.refuse).encode()
        return super().get(action, default)


@pytest_asyncio.fixture
async def lane(store, vm):  # noqa: F811
    await _seed_mode(store)
    vm.guest_output = Guest(vm, vm.guest_output)
    return await _pin_vm(await _seed_resident(store, gpu_count=2), vm)


async def _book(lane, who=TOKEN, start=START, hours=1, indices=(0,)):
    body = _request(lane.resident_id, start=start, hours=hours, indices=list(indices))
    return (await gpu_resident.create_resident_reservation(object(), who, body))["reservation_id"]


async def _tick(vm, now):  # noqa: F811
    """What the guest was told to change, in order, as (action, booking)."""
    vm.ssh_commands.clear()
    await gpu_resident.resident_tick(now=now)
    await gpu_resident.access_tick(now=now)
    calls = [_access(command) for command, _ in vm.ssh_commands]
    return [(args[0], args[2]) for args in calls if args[0] in {"grant", "post", "revoke"}]


async def _row(booking):
    return await base._read_reservation(booking)


async def _window(booking, now, who=TOKEN):
    row = await _row(booking)
    dto = base._dto(row, project_id=row.project_id, domain_id=DOMAIN, user_id=who["user_id"], now=now)
    return dto["login_window"], dto["access"]["command"]


async def _policy(store, **changes):  # noqa: F811
    value = {**gpu_booking_access_window.DEFAULT.model_dump(), **changes}
    async with store() as session:
        await session.merge(GpuBookingAccessWindow(domain_id=DOMAIN, **value))
        await session.commit()


async def test_login_goes_on_while_the_next_booking_has_the_gpu(lane, vm):  # noqa: F811
    first = await _book(lane)
    second = await _book(lane, OTHER, start=END)
    assert ("grant", first) in await _tick(vm, START)
    calls = [call for call in await _tick(vm, END) if call[0] != "resolve"]
    # In one pass, and in this order: the GPU is verified as free before anybody else gets it.
    assert calls == [("post", first), ("grant", second)]
    post = _access_calls(vm, "post")[0]
    assert post[3:] == [gpu_resident_ssh._expiry(END + minutes(15)), "0"]
    assert (await _row(second)).status == "active"
    row = await _row(first)
    assert (row.status, row.resource_released_at) == ("completed", None)
    window, command = await _window(first, END + minutes(1))
    assert (window["phase"], window["ends_at"]) == ("post", base._iso(END + minutes(15)))
    assert command
    assert base._session_end_status(row) == "login_open"
    assert await _tick(vm, END + minutes(14)) == []
    sync = _access_calls(vm, "sync")[0]
    assert any(entry == f"post:{row.access_user}:{first}" for entry in sync)
    # The full cleanup must not ask about a GPU that somebody else uses by now.
    assert await _tick(vm, END + minutes(15)) == [("revoke", first)]
    assert _access_calls(vm, "revoke")[0][3] == ""
    row = await _row(first)
    assert row.resource_released_at is not None
    assert (await _window(first, END + minutes(16)))[0]["phase"] == "closed"
    assert (await _row(second)).status == "active"


@pytest.mark.parametrize("status", [72, 75, 1])
async def test_without_proof_the_account_is_closed_at_once_and_the_gpu_is_not_handed_on(lane, vm, status):  # noqa: F811
    first = await _book(lane)
    second = await _book(lane, OTHER, start=END)
    await _tick(vm, START)
    clean = vm.guest_output["revoke"]
    vm.exit_status = {"post": status, "revoke": 75}
    vm.guest_output["revoke"] = b""
    assert await _tick(vm, END) == [("post", first), ("revoke", first)]
    assert _access_calls(vm, "revoke")[0][3] == "0"
    assert (await _row(second)).status in base._EDITABLE
    assert (await _window(first, END + minutes(1)))[0]["phase"] == "closed"
    # It is never tried again; only the cleanup is.
    vm.exit_status, vm.guest_output["revoke"] = {}, clean
    async with base._storage() as session:
        resident = await session.get(gpu_resident.GpuResidentInstance, lane.resident_id)
        resident.status = "ready"
        await session.commit()
    assert await _tick(vm, END + minutes(1)) == [("revoke", first), ("grant", second)]


async def test_bookings_of_five_minutes_follow_each_other_on_one_gpu(lane, vm):  # noqa: F811
    """Login after a booking outlasts the whole next one; the GPU still goes on at each boundary."""
    step = 5 / 60
    people = [TOKEN, OTHER, {**TOKEN, "user_id": "user-third", "username": "third"}]
    rows = [await _book(lane, who, start=START + i * minutes(5), hours=step) for i, who in enumerate(people)]
    assert ("grant", rows[0]) in await _tick(vm, START)
    assert await _tick(vm, START + minutes(5)) == [("post", rows[0]), ("grant", rows[1])]
    assert await _tick(vm, START + minutes(10)) == [("post", rows[1]), ("grant", rows[2])]
    for row, who in zip(rows[:2], people[:2], strict=True):
        assert (await _window(row, START + minutes(11), who))[0]["phase"] == "post"
    assert (await _row(rows[2])).status == "active"


async def test_a_short_booking_is_lost_rather_than_started_on_a_gpu_without_proof(lane, vm):  # noqa: F811
    first = await _book(lane)
    second = await _book(lane, OTHER, start=END, hours=5 / 60)
    await _tick(vm, START)
    vm.exit_status = {"post": 75, "revoke": 75}
    vm.guest_output["revoke"] = b""
    for offset in range(6):
        assert ("grant", second) not in await _tick(vm, END + minutes(offset))
    row = await _row(second)
    assert (row.status, row.last_error_code) == ("failed", "gpu_reservation_window_elapsed")
    assert (await _row(first)).resource_released_at is None


async def test_an_answer_that_does_not_name_the_account_is_no_proof(lane, vm, monkeypatch):  # noqa: F811
    first = await _book(lane)
    await _tick(vm, START)
    monkeypatch.setattr(vm.guest_output, "get", lambda action, default=None: dict.get(vm.guest_output, action, default))
    assert await _tick(vm, END) == [("post", first), ("revoke", first)]
    assert (await _row(first)).resource_released_at is not None


async def test_an_interrupted_request_is_not_sent_again(lane, vm):  # noqa: F811
    first = await _book(lane)
    await _tick(vm, START)
    row = await base._transition(first, {"active"}, "completed", now=END, ends_at=END)
    await gpu_resident._record_post(
        row, END, "compute", phase="posting", post_until=base._db_time(END + minutes(15)).isoformat()
    )
    assert await _tick(vm, END + minutes(1)) == [("revoke", first)]


@pytest.mark.parametrize("off", [{"post_enabled": False}, {"post_minutes": 0}])
async def test_a_manager_can_turn_it_off(lane, vm, store, off):  # noqa: F811
    first = await _book(lane)
    await _tick(vm, START)
    await _policy(store, **off)
    assert await _tick(vm, END) == [("revoke", first)]
    assert (await _row(first)).resource_released_at is not None


async def test_finish_now_counts_from_now_and_frees_the_gpu(lane, vm, store, monkeypatch):  # noqa: F811
    await _policy(store, post_minutes=30)
    first = await _book(lane)
    await _tick(vm, START)
    now = START + minutes(30)
    monkeypatch.setattr(base, "_clock", lambda value=None: value or now)
    await base.finish_reservation(object(), TOKEN, first)
    second = await _book(lane, OTHER, start=now)
    assert await _tick(vm, now) == [("post", first), ("grant", second)]
    assert (await _window(first, now))[0]["ends_at"] == base._iso(now + minutes(30))
    assert await _tick(vm, now + minutes(30)) == [("revoke", first)]


async def test_the_same_person_back_to_back_gets_compute_without_a_window(lane, vm):  # noqa: F811
    first = await _book(lane)
    second = await _book(lane, start=END)
    await _tick(vm, START)
    assert await _tick(vm, END) == [("revoke", first), ("grant", second)]
    assert (await _row(second)).status == "active"


async def test_the_next_booking_of_the_same_person_ends_the_window(lane, vm, store):  # noqa: F811
    await _policy(store, post_minutes=30)
    first = await _book(lane)
    second = await _book(lane, start=END + minutes(15))
    await _tick(vm, START)
    assert await _tick(vm, END) == [("post", first)]
    assert (await _window(first, END))[0]["ends_at"] == base._iso(END + minutes(15))
    assert await _tick(vm, END + minutes(14)) == []  # Nor does the early login of the next one touch the account.
    assert await _tick(vm, END + minutes(15)) == [("revoke", first), ("grant", second)]


async def test_a_booking_made_during_the_window_ends_it_too(lane, vm, store, monkeypatch):  # noqa: F811
    await _policy(store, post_minutes=30)
    first = await _book(lane)
    await _tick(vm, START)
    await _tick(vm, END)
    now = END + minutes(15)
    monkeypatch.setattr(base, "_clock", lambda value=None: value or now)
    second = await _book(lane, start=now, indices=(1,))
    assert await _tick(vm, now) == [("revoke", first), ("grant", second)]


async def test_an_account_the_guest_no_longer_vouches_for_is_closed(lane, vm):  # noqa: F811
    first = await _book(lane)
    await _tick(vm, START)
    await _tick(vm, END)
    vm.guest_output.refuse.add((await _row(first)).access_user)
    await _tick(vm, END + minutes(1))
    assert await _tick(vm, END + minutes(2)) in ([("revoke", first)], [])
    row = await _row(first)
    assert row.resource_released_at is not None
    assert (await _window(first, END + minutes(2)))[0]["phase"] == "closed"


async def test_an_ended_booking_stays_in_the_notices_only_while_login_is_open(lane, vm, monkeypatch):  # noqa: F811
    first = await _book(lane)
    await _tick(vm, START)
    await _tick(vm, END)
    now = END + minutes(1)
    monkeypatch.setattr(base, "_clock", lambda value=None: value or now)
    (item,) = (await gpu_resident_status.my_current_and_upcoming(TOKEN))["items"]
    assert (item["reservation_id"], item["login_window"]["phase"]) == (first, "post")
    assert item["access"]["command"]
    now = END + minutes(15)
    assert (await gpu_resident_status.my_current_and_upcoming(TOKEN))["items"] == []


async def test_vpn_and_borrowed_volumes_stay_for_copying(lane, vm, store):  # noqa: F811
    first = await _book(lane)
    await _tick(vm, START)
    await _tick(vm, END)
    row = await _row(first)
    loan = type("Loan", (), {"step": "mounted", "release_requested": False})()
    closing = gpu_resident_volume_loan_worker._access_closing
    assert closing(loan, row, END + minutes(14))
    assert not closing(loan, row, END + minutes(18))
    for offset, expected in ((1, 1), (15, 0)):
        stamp = base._db_time(END + minutes(offset))
        async with store() as session:
            found = await session.scalars(
                gpu_vpn_reconcile.select(base.GpuReservation).where(gpu_booking_access_window.may_log_in(stamp))
            )
            assert sum(gpu_booking_access_window.open_post(item, stamp) for item in found) == expected
