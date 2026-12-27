"""Extending an active GPU booking: who, how far, exactly once, and without a gap in access."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.models.db import GpuReservation
from app.models.gpu_reservations import ExtendGpuReservationRequest
from app.models.gpu_resident_resize import GpuResidentResize
from app.services import compute_pools, gpu_resident, gpu_resident_ssh, identity_roles, nova, reservation_compute
from app.services import gpu_reservation_extension as extension
from app.services import gpu_reservations as base
from app.services import instance_usage as usage
from tests import test_gpu_resident as resident_tests
from tests.test_gpu_resident import (
    DOMAIN,
    ED25519,
    PROJECT,
    TOKEN,
    USER,
    _access_calls,
    _api,
    _call,
    _naive,
    _pin_vm,
    _request,
    _reservation_row,
    _seed_mode,
    _seed_resident,
)

pytestmark = pytest.mark.asyncio
store, vm = resident_tests.store, resident_tests.vm
OTHER = {**TOKEN, "user_id": "user-2", "username": "bob"}
HOUR = timedelta(hours=1)


def _until(end: datetime) -> ExtendGpuReservationRequest:
    return ExtendGpuReservationRequest(ends_at=end)


async def _active(store, lane, *, start=None, end=None, **extra):
    """A running booking whose access was granted until its end."""
    now = datetime.now(UTC).replace(microsecond=0)
    return await _reservation_row(
        store,
        lane,
        status="active",
        start=start or now - HOUR,
        end=end or now + HOUR,
        instance_id=lane.instance_id,
        **extra,
    )


async def _change(store, row, **values):
    async with store() as session:
        stored = await session.get(GpuReservation, row.reservation_id)
        for name, value in values.items():
            setattr(stored, name, value)
        await session.commit()


def _end(row) -> datetime:
    return row.ends_at.replace(tzinfo=UTC)


async def _refused(principal, row, end) -> tuple[int, str]:
    with pytest.raises(HTTPException) as error:
        await extension.extend(None, principal, row.reservation_id, _until(end))
    return error.value.status_code, error.value.detail


async def test_only_the_owner_extends_an_active_booking(store):
    await _seed_mode(store)
    row = await _active(store, await _seed_resident(store))
    end = _end(row) + 2 * HOUR
    # A manager who is not the owner (TOKEN carries the manager flag) see no booking.
    for principal in (OTHER, {**TOKEN, "domain_id": "domain-2"}):
        assert await _refused(principal, row, end) == (404, "gpu_reservation_not_found")
        with pytest.raises(HTTPException, match="gpu_reservation_not_found"):
            await extension.options(None, principal, row.reservation_id)

    owner = {**TOKEN, "project_id": "project-2"}
    assert (await extension.options(None, owner, row.reservation_id))["extendable"]
    result = await extension.extend(None, owner, row.reservation_id, _until(end))
    base._verify_project_writer.assert_awaited_once_with("project-2", USER)
    assert result["ends_at"] == base._iso(end)
    # Nobody has moved the keys yet, and the reply says so.
    assert result["extension"] == {"state": "pending", "access_until": base._iso(row.ends_at), "error_code": None}
    stored = await base._read_reservation(row.reservation_id)
    assert (_end(stored), stored.status) == (end, "active")
    assert base._dto(stored, project_id=PROJECT, domain_id=DOMAIN, user_id="user-2")["extension"] is None


@pytest.mark.parametrize("status", ["scheduled", "waiting_capacity", "starting", "cancelled", "failed"])
async def test_a_booking_that_is_not_active_is_edited_instead(store, status):
    await _seed_mode(store)
    row = await _active(store, await _seed_resident(store))
    await _change(store, row, status=status)
    assert await _refused(TOKEN, row, _end(row) + HOUR) == (409, "gpu_reservation_not_active")


async def test_a_repeated_request_extends_once(store):
    await _seed_mode(store)
    row = await _active(store, await _seed_resident(store))
    end = _end(row) + 2 * HOUR
    first = await extension.extend(None, TOKEN, row.reservation_id, _until(end))
    second = await extension.extend(None, TOKEN, row.reservation_id, _until(end))
    assert first == second
    assert _end(await base._read_reservation(row.reservation_id)) == end
    # A late older request never shortens the booking.
    assert await _refused(TOKEN, row, end - HOUR) == (409, "gpu_reservation_extension_not_later")
    assert _end(await base._read_reservation(row.reservation_id)) == end


async def test_a_booking_directly_after_refuses_every_extension(store):
    await _seed_mode(store)
    lane = await _seed_resident(store)
    row = await _active(store, lane)
    await gpu_resident.create_resident_reservation(None, OTHER, _request(lane.resident_id, start=_end(row)))
    assert await _refused(TOKEN, row, _end(row) + timedelta(minutes=1)) == (409, "gpu_resident_window_taken")
    options = await extension.options(None, TOKEN, row.reservation_id)
    assert (options["extendable"], options["blocked_code"]) == (False, "gpu_resident_window_taken")
    assert options["latest_ends_at"] == options["ends_at"] == base._iso(row.ends_at)
    # Neither who booked it nor how long.
    assert "user-2" not in str(options) and "bob" not in str(options)


async def test_the_free_time_up_to_the_next_booking_can_be_used_to_the_last_second(store):
    await _seed_mode(store)
    lane = await _seed_resident(store)
    row = await _active(store, lane)
    following = _end(row) + 3 * HOUR
    later = await gpu_resident.create_resident_reservation(None, OTHER, _request(lane.resident_id, start=following))
    options = await extension.options(None, TOKEN, row.reservation_id)
    assert (options["latest_ends_at"], options["limit"], options["extendable"]) == (
        base._iso(following),
        "next_booking",
        True,
    )
    assert await _refused(TOKEN, row, following + timedelta(seconds=1)) == (409, "gpu_resident_window_taken")
    await extension.extend(None, TOKEN, row.reservation_id, _until(following))
    # And the other way round: the extended time is taken for a new booking.
    await _change(store, SimpleNamespace(reservation_id=later["reservation_id"]), status="cancelled")
    with pytest.raises(HTTPException, match="gpu_resident_window_taken"):
        await gpu_resident.create_resident_reservation(
            None, OTHER, _request(lane.resident_id, start=following - HOUR, hours=1)
        )


@pytest.mark.parametrize(
    ("ours", "theirs", "limit"),
    [([0], [1], "max_length"), ([0], [0, 1], "next_booking"), ([0], None, "next_booking"), (None, [1], "next_booking")],
)
async def test_only_bookings_of_the_same_gpus_count(store, ours, theirs, limit):
    await _seed_mode(store)
    lane = await _seed_resident(store, gpu_count=2)
    row = await _active(store, lane)
    await _change(store, row, gpu_indices=ours)
    await gpu_resident.create_resident_reservation(
        None, OTHER, _request(lane.resident_id, start=_end(row) + HOUR, indices=theirs)
    )
    options = await extension.options(None, TOKEN, row.reservation_id)
    assert options["limit"] == limit
    if limit == "next_booking":
        assert await _refused(TOKEN, row, _end(row) + 2 * HOUR) == (409, "gpu_resident_window_taken")
    else:
        await extension.extend(None, TOKEN, row.reservation_id, _until(_end(row) + 2 * HOUR))


async def test_the_owners_own_next_booking_is_a_limit_on_any_gpu(store):
    """One account per person and instance: two bookings of a person never overlap on it."""
    await _seed_mode(store)
    lane = await _seed_resident(store, gpu_count=2)
    row = await _active(store, lane)
    await _change(store, row, gpu_indices=[0])
    await gpu_resident.create_resident_reservation(
        None, TOKEN, _request(lane.resident_id, start=_end(row) + HOUR, indices=[1])
    )
    assert (await extension.options(None, TOKEN, row.reservation_id))["limit"] == "own_booking"
    assert await _refused(TOKEN, row, _end(row) + 2 * HOUR) == (409, "gpu_resident_user_window_taken")


async def test_the_length_limit_applies_to_the_whole_booking(store):
    await _seed_mode(store)
    row = await _active(store, await _seed_resident(store))
    latest = row.starts_at.replace(tzinfo=UTC) + timedelta(hours=48)
    options = await extension.options(None, TOKEN, row.reservation_id)
    assert (options["latest_ends_at"], options["limit"], options["max_hours"]) == (
        base._iso(latest),
        "max_length",
        48,
    )
    assert await _refused(TOKEN, row, latest + timedelta(seconds=1)) == (422, "gpu_reservation_extension_too_long")
    await extension.extend(None, TOKEN, row.reservation_id, _until(latest))
    options = await extension.options(None, TOKEN, row.reservation_id)
    assert (options["extendable"], options["blocked_code"]) == (False, "gpu_reservation_extension_too_long")


async def test_a_resize_or_a_removed_instance_refuses_an_extension(store):
    await _seed_mode(store)
    lane = await _seed_resident(store)
    row = await _active(store, lane)
    async with store() as session:
        session.add(
            GpuResidentResize(
                resident_id=lane.resident_id,
                id=str(uuid4()),
                actor_id=USER,
                step="prepare",
                revision=1,
                facts={},
                step_at=_naive(datetime.now(UTC)),
                due_at=_naive(datetime.now(UTC)),
            )
        )
        await session.commit()
    code = "gpu_resident_resize_in_progress"
    assert await _refused(TOKEN, row, _end(row) + HOUR) == (409, code)
    assert (await extension.options(None, TOKEN, row.reservation_id))["blocked_code"] == code


# --- the old end ---------------------------------------------------------------


@pytest.mark.parametrize("noticed", [False, True])
async def test_after_the_end_has_begun_an_extension_is_refused(store, vm, noticed):
    await _seed_mode(store)
    now = datetime.now(UTC).replace(microsecond=0)
    row = await _active(store, await _pin_vm(await _seed_resident(store), vm), end=now - timedelta(seconds=1))
    if noticed:
        await gpu_resident.resident_tick(now=now)
    assert await _refused(TOKEN, row, now + HOUR) == (409, "gpu_reservation_extension_ended")
    options = await extension.options(None, TOKEN, row.reservation_id)
    assert (options["extendable"], options["blocked_code"]) == (False, "gpu_reservation_extension_ended")


async def test_the_worker_does_not_end_a_booking_that_was_extended_after_it_was_listed(store, vm, monkeypatch):
    """The worker read the booking as ended, and the extension was stored before it acted."""
    await _seed_mode(store)
    lane = await _pin_vm(await _seed_resident(store), vm)
    row = await _active(store, lane)
    claim = base._claim_end

    async def extended_meanwhile(*args):
        await _change(store, row, ends_at=_naive(_end(row) + HOUR))
        return await claim(*args)

    monkeypatch.setattr(base, "_claim_end", extended_meanwhile)
    vm.ssh_commands.clear()
    await gpu_resident.resident_tick(now=_end(row) + timedelta(seconds=1))
    assert _access_calls(vm, "revoke") == []
    assert (await base._read_reservation(row.reservation_id)).status == "active"


async def test_an_end_is_final_before_access_is_withdrawn(store, vm, monkeypatch):
    await _seed_mode(store)
    lane = await _pin_vm(await _seed_resident(store), vm)
    now = datetime.now(UTC).replace(microsecond=0)
    row = await _active(store, lane, end=now - timedelta(seconds=1))
    seen = []

    async def revoke(*_):
        seen.append((await base._read_reservation(row.reservation_id)).status)

    monkeypatch.setattr(gpu_resident_ssh, "revoke", revoke)
    await gpu_resident.resident_tick(now=now)
    assert seen == ["completed"]


async def test_an_extension_that_waited_until_the_old_end_is_refused(store, monkeypatch):
    await _seed_mode(store)
    row = await _active(store, await _seed_resident(store))

    async def late(*_):
        monkeypatch.setattr(base, "_clock", lambda now=None: _end(row))

    monkeypatch.setattr(base, "_lock_profiles", late)
    assert await _refused(TOKEN, row, _end(row) + HOUR) == (409, "gpu_reservation_extension_ended")
    assert _end(await base._read_reservation(row.reservation_id)) == _end(row)


# --- access --------------------------------------------------------------------


async def test_the_keys_get_the_new_end_and_only_then_it_is_complete(store, vm):
    await _seed_mode(store)
    lane = await _pin_vm(await _seed_resident(store), vm)
    row = await _active(store, lane)
    end = _end(row) + 2 * HOUR
    await extension.extend(None, TOKEN, row.reservation_id, _until(end))
    vm.ssh_commands.clear()
    assert await extension.tick() is True
    assert _access_calls(vm, "extend") == [
        ["extend", row.access_user, row.reservation_id, end.strftime("%Y%m%d%H%M%SZ"), "off"]
    ]
    assert vm.ssh_commands[0][1].strip() == ED25519
    # Nothing is withdrawn or granted anew: open sessions are not touched.
    assert _access_calls(vm, "revoke") == _access_calls(vm, "grant") == []
    dto = base._dto(
        await base._read_reservation(row.reservation_id), project_id=PROJECT, domain_id=DOMAIN, user_id=USER
    )
    assert dto["extension"] == {"state": "applied", "access_until": base._iso(end), "error_code": None}
    vm.ssh_commands.clear()
    assert await extension.tick() is True
    assert vm.ssh_commands == []


async def test_an_unreachable_guest_stays_visible_and_is_retried(store, vm):
    await _seed_mode(store)
    lane = await _pin_vm(await _seed_resident(store), vm)
    row = await _active(store, lane)
    end = _end(row) + 2 * HOUR
    vm.reject_command = True
    await extension.extend(None, TOKEN, row.reservation_id, _until(end))
    assert await extension.tick() is False
    waiting = {
        "state": "pending",
        "access_until": base._iso(row.ends_at),
        "error_code": "gpu_resident_management_ssh_unavailable",
    }
    assert (await extension.options(None, TOKEN, row.reservation_id))["extension"] == waiting
    # Also after the old end: the booking goes on, and it is still tried.
    after = _end(row) + timedelta(minutes=5)
    assert await extension.tick(now=after) is False
    stored = await base._read_reservation(row.reservation_id)
    assert (stored.status, base._extension_dto(stored)) == ("active", waiting)
    vm.reject_command = False
    assert await extension.tick(now=after) is True
    assert base._extension_dto(await base._read_reservation(row.reservation_id))["state"] == "applied"


async def test_a_closed_account_is_not_reported_as_extended(store, vm):
    await _seed_mode(store)
    lane = await _pin_vm(await _seed_resident(store), vm)
    row = await _active(store, lane)
    end = _end(row) + 2 * HOUR
    await extension.extend(None, TOKEN, row.reservation_id, _until(end))
    vm.exit_status = {"extend": 65, "sync": 65}
    assert await extension.tick() is False
    assert base._extension_dto(await base._read_reservation(row.reservation_id))["state"] == "pending"
    # The regular check of the instance grants again, with the new end, and that confirms it.
    vm.server = resident_tests._server(lane)
    await gpu_resident._sync_accounts(lane, "203.0.113.7", "unused", datetime.now(UTC))
    assert _access_calls(vm, "grant")[-1][3] == end.strftime("%Y%m%d%H%M%SZ")
    assert base._extension_dto(await base._read_reservation(row.reservation_id))["state"] == "applied"


async def test_a_late_confirmation_of_an_older_end_does_not_complete_a_newer_one(store):
    await _seed_mode(store)
    row = await _active(store, await _seed_resident(store))
    first, second = _end(row) + HOUR, _end(row) + 2 * HOUR
    await extension.extend(None, TOKEN, row.reservation_id, _until(first))
    await extension.extend(None, TOKEN, row.reservation_id, _until(second))
    await extension.confirm(row.reservation_id, _naive(first))
    dto = base._extension_dto(await base._read_reservation(row.reservation_id))
    assert (dto["state"], dto["access_until"]) == ("pending", base._iso(first))
    await extension.confirm(row.reservation_id, _naive(second))
    await extension.confirm(row.reservation_id, _naive(first))
    assert base._extension_dto(await base._read_reservation(row.reservation_id))["state"] == "applied"


async def test_an_ended_booking_is_never_opened_again(store, vm):
    await _seed_mode(store)
    lane = await _pin_vm(await _seed_resident(store), vm)
    row = await _active(store, lane)
    await extension.extend(None, TOKEN, row.reservation_id, _until(_end(row) + HOUR))
    await base.finish_reservation(object(), TOKEN, row.reservation_id)
    vm.ssh_commands.clear()
    assert await extension.tick() is True
    assert vm.ssh_commands == []


async def test_an_owner_ends_a_resident_booking_from_another_project(store):
    await _seed_mode(store)
    row = await _active(store, await _seed_resident(store))
    result = await base.finish_reservation(object(), {**TOKEN, "project_id": "project-2"}, row.reservation_id)
    assert (result["status"], result["can_manage"]) == ("completed", True)
    base._verify_project_writer.assert_awaited_with("project-2", TOKEN["user_id"])


# --- the pool mode ---------------------------------------------------------------


@pytest.fixture
def pool(monkeypatch):
    """The pool snapshot and graph lock of the on-demand mode."""
    snapshot = {
        "state": "active",
        "policy_ready": True,
        "domain_id": DOMAIN,
        "gpu_profiles": [{"enabled": True, "resource_class": "CUSTOM_PCI_10DE_2330", "name": "h100"}],
        "limits": {"CUSTOM_PCI_10DE_2330": 3},
        "project_limits": {"CUSTOM_PCI_10DE_2330": 2},
        "usage": {},
        "project_usage": {},
    }
    unlimited = {"limit": -1, "in_use": 0}
    monkeypatch.setattr(nova, "get_project_quota", lambda *_, **__: {"cores": unlimited, "ram": unlimited})
    monkeypatch.setattr(reservation_compute, "running", AsyncMock(return_value={}))
    lease = SimpleNamespace(assert_owned=AsyncMock())

    @asynccontextmanager
    async def operator():
        yield object()

    @asynccontextmanager
    async def graph_lock(_):
        yield lease

    monkeypatch.setattr(compute_pools, "_operator", operator)
    monkeypatch.setattr(identity_roles, "_graph_lock", graph_lock)
    monkeypatch.setattr(compute_pools, "project_pool_snapshot", AsyncMock(return_value=snapshot))
    return snapshot


async def _on_demand(store, *, start, end, status="active", project=PROJECT, user=USER, count=1):
    row = GpuReservation(
        reservation_id=str(uuid4()),
        domain_id=DOMAIN,
        project_id=project,
        user_id=user,
        gpu_profile="h100",
        resource_class="CUSTOM_PCI_10DE_2330",
        profile_fingerprint="a" * 64,
        gpu_count=count,
        starts_at=_naive(start),
        ends_at=_naive(end),
        status=status,
        instance_id="srv-1" if status == "active" else None,
        instance_request={"flavor_id": "flavor-1", "name": "work"},
        revision="b" * 32,
        mode="on_demand",
    )
    async with store() as session:
        session.add(row)
        await session.commit()
    return row


@pytest.mark.parametrize(
    ("project", "counts", "limit", "code"),
    [
        ("project-2", (2, 1), "domain_capacity", "gpu_reservation_domain_window_full"),
        (PROJECT, (1, 1), "project_capacity", "gpu_reservation_project_window_full"),
    ],
)
async def test_the_pool_must_have_room_in_the_added_time(store, pool, project, counts, limit, code):
    now = datetime.now(UTC).replace(microsecond=0)
    row = await _on_demand(store, start=now - HOUR, end=now + HOUR)
    # One other booking alone leaves room; both together do not, from the third hour on.
    await _on_demand(
        store, start=now + HOUR, end=now + 9 * HOUR, status="scheduled", project=project, user="b", count=counts[0]
    )
    await _on_demand(
        store, start=now + 3 * HOUR, end=now + 5 * HOUR, status="scheduled", project=project, user="c", count=counts[1]
    )
    options = await extension.options(None, TOKEN, row.reservation_id)
    assert (options["latest_ends_at"], options["limit"]) == (base._iso(now + 3 * HOUR), limit)
    assert await _refused(TOKEN, row, now + 4 * HOUR) == (409, code)
    result = await extension.extend(None, TOKEN, row.reservation_id, _until(now + 3 * HOUR))
    assert result["extension"]["state"] == "pending"


async def test_a_paused_pool_refuses_an_extension(store, pool):
    now = datetime.now(UTC).replace(microsecond=0)
    row = await _on_demand(store, start=now - HOUR, end=now + HOUR)
    pool["state"] = "paused"
    assert await _refused(TOKEN, row, now + 2 * HOUR) == (409, "gpu_reservation_pool_inactive")
    assert (await extension.options(None, TOKEN, row.reservation_id))["blocked_code"] == "gpu_reservation_pool_inactive"


async def test_the_schedule_of_an_instance_follows_the_new_end(store, pool, monkeypatch):
    now = datetime.now(UTC).replace(microsecond=0)
    row = await _on_demand(store, start=now - HOUR, end=now + HOUR)
    end = now + 3 * HOUR
    server = SimpleNamespace(
        project_id=PROJECT, **{"meta" + "data": {"afterglow_gpu_reservation_id": row.reservation_id}}
    )

    @asynccontextmanager
    async def connection(_project):
        yield object()

    async def native(fn, *args, **_):
        return server

    extended = AsyncMock(side_effect=RuntimeError("Nova does not answer"))
    monkeypatch.setattr(base, "_reservation_connection", connection)
    monkeypatch.setattr(extension, "run_native", native)
    monkeypatch.setattr(usage, "parse_schedule", lambda _: SimpleNamespace(expires_at=now + HOUR, revision="d" * 32))
    monkeypatch.setattr(usage, "extend_schedule", extended)
    await extension.extend(None, TOKEN, row.reservation_id, _until(end))
    assert await extension.tick() is False
    dto = base._extension_dto(await base._read_reservation(row.reservation_id))
    assert (dto["state"], dto["error_code"]) == ("pending", "gpu_reservation_schedule_unavailable")
    extended.side_effect = None
    assert await extension.tick() is True
    assert extended.await_args.args[2].expires_at == end
    assert base._extension_dto(await base._read_reservation(row.reservation_id))["state"] == "applied"


async def test_the_end_of_an_on_demand_booking_respects_a_new_end(store):
    now = datetime.now(UTC).replace(microsecond=0)
    row = await _on_demand(store, start=now - HOUR, end=now)
    await _change(store, row, ends_at=_naive(now + HOUR))
    await base._advance_reservation(row, now)
    assert (await base._read_reservation(row.reservation_id)).status == "active"
    await base._advance_reservation(row, now + HOUR)
    assert (await base._read_reservation(row.reservation_id)).status == "completed"


# --- the API -----------------------------------------------------------------------


async def test_the_endpoints_take_an_end_and_nothing_else(monkeypatch):
    extend = AsyncMock(return_value={"extension": {"state": "pending"}})
    options = AsyncMock(return_value={"extendable": True})
    monkeypatch.setattr(extension, "extend", extend)
    monkeypatch.setattr(extension, "options", options)
    app, path = _api(monkeypatch, manager=False), f"/api/v1/gpu-reservations/{uuid4()}/extension"
    end = datetime.now(UTC).replace(microsecond=0) + HOUR
    response = await _call(app, "POST", path, json={"ends_at": end.isoformat()})
    assert (response.status_code, response.json()["extension"]["state"]) == (200, "pending")
    assert response.headers["cache-control"] == "no-store"
    assert extend.await_args.args[3].ends_at == end
    assert (await _call(app, "GET", path)).json() == {"extendable": True}
    for body in ({"hours": 2}, {"ends_at": "2030-01-01T00:00:00"}, {"ends_at": end.isoformat(), "user_id": "x"}, {}):
        assert (await _call(app, "POST", path, json=body)).status_code == 422
    assert extend.await_count == 1
    with pytest.raises(ValidationError):
        ExtendGpuReservationRequest.model_validate({"ends_at": None})
