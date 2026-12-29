"""Keys that the owner adds to a booking later: who may, what the server gets, and that a failure is said."""

import base64
from datetime import UTC, timedelta

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from app.models.activity import ActivityLog
from app.models.db import GpuReservation
from app.models.gpu_reservations import ResidentAccessKey, ssh_key_identity
from app.services import gpu_booking_keys, gpu_github_keys, gpu_reservation_extension, gpu_resident, gpu_resident_status
from app.services import gpu_reservations as base
from tests.test_gpu_booking_after import (  # noqa: F401
    DOMAIN,
    END,
    OTHER,
    START,
    TOKEN,
    _row,
    _tick,
    lane,
    minutes,
    store,
    vm,
)
from tests.test_gpu_booking_after import _book as _booked
from tests.test_gpu_resident import PROJECT, _access, _api, _call, _reservation_row


def _key(fill: int, kind="ssh-ed25519") -> str:
    blob = len(kind).to_bytes(4, "big") + kind.encode() + (32).to_bytes(4, "big") + bytes([fill]) * 32
    return f"{kind} {base64.b64encode(blob).decode()}"


OWN, NEW, NEWER = _key(9), _key(1), _key(2)


@pytest.fixture
def clock(monkeypatch):
    state = {"now": START - timedelta(hours=1)}
    monkeypatch.setattr(base, "_clock", lambda value=None: value or state["now"])
    return state


async def _book(lane):  # noqa: F811
    booking = await _booked(lane)
    async with base._storage() as session:
        (await session.get(GpuReservation, booking)).ssh_public_key = OWN
        await session.commit()
    return booking


async def _add(booking, key=NEW, who=TOKEN):
    return await gpu_booking_keys.add(None, who, booking, ResidentAccessKey(ssh_public_key=key))


async def _access_of(booking):
    return (await gpu_resident_status.own_reservation(TOKEN, booking))["ssh_access"]


async def _apply(vm, now):  # noqa: F811
    """One pass of the worker for changes of open accounts; what the guest got, as (action, booking, keys)."""
    vm.ssh_commands.clear()
    settled = await gpu_reservation_extension.tick(now=now)
    sent = [(_access(command), stdin) for command, stdin in vm.ssh_commands]
    return settled, [(args[0], args[2], stdin.splitlines()) for args, stdin in sent]


async def _running(lane, vm, clock):  # noqa: F811
    booking = await _book(lane)
    await _tick(vm, START)
    clock["now"] = START + minutes(5)
    return booking


async def test_a_key_for_a_running_booking_reaches_the_server_and_is_then_said_to_work(lane, vm, clock):  # noqa: F811
    booking = await _running(lane, vm, clock)
    before = await _row(booking)
    result = await _add(booking, NEW + " me@laptop")
    assert result["ssh_access"]["update"] == {"state": "pending", "error_code": None}
    first, second = result["ssh_access"]["keys"]
    assert "added" not in first
    assert second["fingerprint"] == ssh_key_identity(NEW)[2]
    assert second["added"] == {"source": "pasted", "added_at": base._iso(clock["now"])}
    assert result["revision"] == before.revision  # A form that is open on this booking can still be saved.

    assert await _apply(vm, clock["now"]) == (True, [("extend", booking, [OWN, NEW])])
    assert (await _access_of(booking))["update"] == {"state": "applied", "error_code": None}
    assert await _apply(vm, clock["now"]) == (True, [])
    # The end of an extension is written together with every key.
    row = await _row(booking)
    assert (row.status, row.ends_at) == ("active", base._db_time(END))


async def test_a_key_for_a_booking_that_has_not_started_comes_with_its_access(lane, vm, clock):  # noqa: F811
    booking = await _book(lane)
    result = await _add(booking)
    assert result["ssh_access"]["update"] == {"state": "scheduled", "error_code": None}
    assert not any(name.startswith("_") for name in result["instance_request"])
    assert await _apply(vm, clock["now"]) == (True, [])
    # The early login has the key; one added during it is written at once.
    early = START - minutes(10)
    vm.guest_output["grant"] = f"limit {(await _row(booking)).access_user} {booking} enforced - -\n".encode()
    await _tick(vm, early)
    assert _keys(vm) == [OWN, NEW]
    clock["now"] = early
    assert (await _access_of(booking))["update"]["state"] == "applied"
    assert (await _add(booking, NEWER))["ssh_access"]["update"]["state"] == "pending"
    assert await _apply(vm, early) == (True, [("grant", booking, [OWN, NEW, NEWER])])
    assert (await _access_of(booking))["update"]["state"] == "applied"
    await _tick(vm, START)
    assert _keys(vm) == [OWN, NEW, NEWER]
    assert (await _row(booking)).status == "active"


def _keys(vm):  # noqa: F811
    return next(stdin.splitlines() for command, stdin in vm.ssh_commands if _access(command)[0] == "grant")


async def test_a_failure_is_said_and_tried_again(lane, vm, clock):  # noqa: F811
    booking = await _running(lane, vm, clock)
    await _add(booking)
    vm.exit_status = {"extend": 66}
    assert (await _apply(vm, clock["now"]))[0] is False
    update = (await _access_of(booking))["update"]
    assert update == {"state": "pending", "error_code": "gpu_resident_ssh_config_invalid"}
    vm.exit_status = {"extend": 65}  # The account is not open for this booking.
    assert (await _apply(vm, clock["now"]))[0] is False
    assert (await _access_of(booking))["update"]["error_code"] == "gpu_resident_access_unavailable"
    vm.exit_status = {}
    assert (await _apply(vm, clock["now"]))[0] is True
    assert (await _access_of(booking))["update"] == {"state": "applied", "error_code": None}


async def test_an_older_write_that_finishes_later_is_noticed(lane, vm, clock):  # noqa: F811
    booking = await _running(lane, vm, clock)
    old = gpu_github_keys.granted_keys(await _row(booking))
    await _add(booking)
    new = gpu_github_keys.granted_keys(await _row(booking))
    # Whichever of two overlapping writes reports first, the older one leaves the booking waiting.
    async with gpu_booking_keys.writing(booking, new):
        async with gpu_booking_keys.writing(booking, old):
            pass
    assert (await _access_of(booking))["update"]["state"] == "pending"
    async with gpu_booking_keys.writing(booking, old):
        async with gpu_booking_keys.writing(booking, new):
            pass
        assert (await _access_of(booking))["update"]["state"] == "applied"
    assert (await _access_of(booking))["update"]["state"] == "pending"
    with pytest.raises(RuntimeError):
        async with gpu_booking_keys.writing(booking, new):
            raise RuntimeError
    assert (await _access_of(booking))["update"]["state"] == "pending"


async def test_the_same_key_again_changes_nothing_and_is_audited_once(lane, store, vm, clock):  # noqa: F811
    booking = await _running(lane, vm, clock)
    await _add(booking)
    await _apply(vm, clock["now"])
    assert (await _add(booking))["ssh_access"]["update"]["state"] == "applied"
    assert len((await _add(booking, OWN))["ssh_access"]["keys"]) == 2
    async with store() as session:
        (entry,) = await session.scalars(select(ActivityLog).where(ActivityLog.action == "gpu.reservation_add_key"))
    assert (entry.resource_id, entry.user_id) == (booking, TOKEN["user_id"])
    assert entry.extra["fingerprints"] == [ssh_key_identity(NEW)[2]] and entry.extra["source"] == "pasted"
    assert NEW.split()[1] not in str(entry.extra)


async def test_only_the_owner_adds_keys_and_only_while_the_booking_lasts(lane, store, vm, clock):  # noqa: F811
    booking = await _running(lane, vm, clock)
    for who in (OTHER, {**TOKEN, "domain_id": "domain-2"}):
        with pytest.raises(HTTPException) as error:
            await _add(booking, who=who)
        assert (error.value.status_code, error.value.detail) == (404, "gpu_reservation_not_found")
    base._verify_project_writer.side_effect = HTTPException(403, "gpu_reservation_project_write_required")
    with pytest.raises(HTTPException, match="write_required"):
        await _add(booking)
    base._verify_project_writer.side_effect = None
    others = base._dto(await _row(booking), project_id=PROJECT, domain_id=DOMAIN, user_id="user-other")
    assert others["ssh_access"] is None
    await base.finish_reservation(None, TOKEN, booking)
    with pytest.raises(HTTPException, match="gpu_booking_keys_ended"):
        await _add(booking)

    row = await _reservation_row(store, lane, status="active", start=START, end=END, instance_id="vm")
    async with store() as session:
        (await session.get(GpuReservation, row.reservation_id)).mode = "on_demand"
        await session.commit()
    with pytest.raises(HTTPException, match="gpu_booking_keys_resident_only"):
        await _add(row.reservation_id)


async def test_a_line_that_is_no_key_and_too_many_keys_are_refused(lane, vm, clock):  # noqa: F811
    booking = await _running(lane, vm, clock)
    wrong = "ssh-ed25519 " + _key(3, "ssh-rsa").split()[1]
    for key in (wrong, "ssh-ed25519 " + "A" * 17):
        with pytest.raises(HTTPException, match="gpu_reservation_key_invalid"):
            await _add(booking, key)
    for text in ('command="id" ' + NEW, NEW + "\n" + NEWER, "ssh-dss AAAAB3NzaC1kc3MAAACB"):
        with pytest.raises(ValidationError):
            ResidentAccessKey(ssh_public_key=text)
    for fill in range(10, 10 + gpu_booking_keys.MAX_KEYS - 1):
        await _add(booking, _key(fill))
    with pytest.raises(HTTPException, match="gpu_booking_key_limit"):
        await _add(booking, _key(200))


async def test_keys_of_a_github_account_stay_when_the_booking_is_edited(lane, vm, clock, monkeypatch):  # noqa: F811
    from app.models.gpu_reservations import UpdateResidentReservationRequest

    async def account(username, **_):
        assert username == "octocat"
        keys = [{"public_key": key, "comment": ""} for key in (NEW, NEWER)]
        return {"id": 1, "login": "OctoCat", "keys": keys, "skipped": []}

    monkeypatch.setattr(gpu_github_keys.github_ssh, "resolve_keys", account)
    booking = await _book(lane)
    before = await _row(booking)
    result = await gpu_booking_keys.add(None, TOKEN, booking, ResidentAccessKey(github_username="octocat"))
    assert [key.get("added", {}).get("github_login") for key in result["ssh_access"]["keys"]] == [
        None,
        "OctoCat",
        "OctoCat",
    ]
    edited = await gpu_resident.update_resident_reservation(
        None,
        TOKEN,
        booking,
        UpdateResidentReservationRequest(
            revision=before.revision,
            starts_at=START,
            ends_at=END + minutes(15),
            gpu_indices=[0],
            ssh_public_key=NEW,  # Now the booking's own key as well; it is installed once.
        ),
    )
    assert [key["fingerprint"] for key in edited["ssh_access"]["keys"]] == [
        ssh_key_identity(NEW)[2],
        ssh_key_identity(NEWER)[2],
    ]
    assert gpu_github_keys.granted_keys(await _row(booking)).splitlines() == [NEW, NEWER]


async def test_the_endpoint_takes_exactly_one_key(lane, vm, clock, monkeypatch):  # noqa: F811
    booking = await _running(lane, vm, clock)
    app = _api(monkeypatch, manager=False)
    path = f"/api/v1/gpu-reservations/{booking}/keys"
    for body in ({}, {"ssh_public_key": NEW, "github_username": "octocat"}, {"ssh_public_key": NEW, "user_id": "x"}):
        assert (await _call(app, "POST", path, json=body)).status_code == 422
    response = await _call(app, "POST", path, json={"ssh_public_key": NEW})
    assert response.status_code == 200, response.text
    assert response.json()["ssh_access"]["update"]["state"] == "pending"
    assert NEW.split()[1] not in response.text
    assert START.tzinfo is UTC
