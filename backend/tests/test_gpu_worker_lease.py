"""A lost background lease must stop the GPU reservation/resident role instead of leaving it spinning."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services import gpu_reservations, gpu_resident, gpu_resident_resize_worker, keystone
from app.services.work_dispatcher import DispatcherUnavailable, _current_lease


class _Lease:
    """The parts of WorkLease that checkpoint/checkpoint_sync read."""

    def __init__(self):
        self._revoked = False
        self.revoked = asyncio.Event()
        self._deadline = float("inf")
        self.dispatcher = SimpleNamespace(lost=False, _active=True, _member_deadline=float("inf"))
        self.experience_context = None
        self.experience_operation_id = None

    def revoke(self):
        self._revoked = True
        self.revoked.set()

    async def check(self):
        if self._revoked:
            raise DispatcherUnavailable("Background work lease was revoked")


def _resident_cm(conn):
    return gpu_resident._resident_connection(SimpleNamespace(trust_id="trust", project_id="project"))


def _reservation_cm(conn):
    return gpu_reservations._reservation_connection("project")


@pytest.mark.asyncio
@pytest.mark.parametrize("open_cm", [_resident_cm, _reservation_cm], ids=["resident", "reservation"])
async def test_role_cancellation_survives_a_revoked_lease_and_still_closes_the_connection(monkeypatch, open_cm):
    conn = MagicMock()
    monkeypatch.setattr(keystone, "get_trust_connection", lambda _trust: conn, raising=False)
    monkeypatch.setattr(keystone, "get_admin_connection_for_project", lambda _project: conn, raising=False)
    lease = _Lease()
    token = _current_lease.set(lease)
    try:
        with pytest.raises(asyncio.CancelledError):
            async with open_cm(conn):
                # The dispatcher revokes the lease and cancels the role while it works with the connection.
                lease.revoke()
                raise asyncio.CancelledError
    finally:
        _current_lease.reset(token)
    conn.close.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("failing", ["scheduler_tick", "resident_tick"])
async def test_scheduler_loop_ends_on_lease_loss_instead_of_retrying(monkeypatch, failing):
    async def lost(*_args, **_kwargs):
        raise DispatcherUnavailable("Background work ownership is unavailable")

    async def idle(*_args, **_kwargs):
        return 0

    monkeypatch.setattr(gpu_resident, "access_loop", idle)
    monkeypatch.setattr(gpu_resident, "vpn_loop", idle)
    monkeypatch.setattr(gpu_reservations, "scheduler_tick", lost if failing == "scheduler_tick" else idle)
    monkeypatch.setattr(gpu_resident, "resident_tick", lost if failing == "resident_tick" else idle)
    with pytest.raises(DispatcherUnavailable):
        await asyncio.wait_for(gpu_reservations.scheduler_loop(), timeout=2)


@pytest.mark.asyncio
async def test_volume_and_package_steps_go_on_between_full_passes(monkeypatch):
    events, running = [], []

    async def step(name):
        assert not running, "a full pass and the short steps must never overlap"
        running.append(name)
        await asyncio.sleep(0.002)
        running.pop()
        events.append(name)

    async def full(*_args, **_kwargs):
        await step("pass")
        if events.count("pass") == 3:
            raise DispatcherUnavailable("stop")

    async def short(*_args, **_kwargs):
        await step("step")
        if events.count("step") == 1:
            raise RuntimeError("one failed step must not end the loop")

    async def idle(*_args, **_kwargs):
        return 0

    monkeypatch.setattr(gpu_resident, "access_loop", idle)
    monkeypatch.setattr(gpu_resident, "vpn_loop", idle)
    monkeypatch.setattr(gpu_reservations, "scheduler_tick", idle)
    monkeypatch.setattr(gpu_resident, "resident_tick", full)
    monkeypatch.setattr(gpu_resident, "resident_work_tick", short)
    monkeypatch.setattr(gpu_reservations, "_PASS_SECONDS", 0.2)
    monkeypatch.setattr(gpu_reservations, "_STEP_SECONDS", 0.02)
    with pytest.raises(DispatcherUnavailable):
        await asyncio.wait_for(gpu_reservations.scheduler_loop(), timeout=5)
    first, second = (index for index, name in enumerate(events) if name == "pass" and index < len(events) - 1)
    assert second - first > 2, events


@pytest.mark.asyncio
async def test_lease_loss_during_the_short_steps_ends_the_loop(monkeypatch):
    async def lost(*_args, **_kwargs):
        raise DispatcherUnavailable("Background work ownership is unavailable")

    monkeypatch.setattr(gpu_resident, "resident_work_tick", lost)
    monkeypatch.setattr(gpu_reservations, "_STEP_SECONDS", 0.01)
    with pytest.raises(DispatcherUnavailable):
        await asyncio.wait_for(gpu_reservations._between_passes(), timeout=2)


@pytest.mark.asyncio
async def test_resident_tick_stops_at_lease_loss_but_survives_one_resident_failure(monkeypatch):
    residents = [
        SimpleNamespace(resident_id=f"r{index}", domain_id="domain", status="ready", management="linked")
        for index in range(3)
    ]
    seen = []

    calls = iter([["domain"], residents])

    class _Result:
        def scalars(self):
            return self

        def all(self):
            return next(calls)

    class _Storage:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

        async def execute(self, _query):
            return _Result()

        scalars = execute

    async def advance(resident, _now):
        seen.append(resident.resident_id)
        if resident.resident_id == "r0":
            raise RuntimeError("one guest is unreachable")
        if resident.resident_id == "r1":
            raise DispatcherUnavailable("Background work lease was revoked")

    monkeypatch.setattr(gpu_reservations, "_storage", lambda: _Storage())
    monkeypatch.setattr(gpu_resident, "_advance_resident", advance)
    monkeypatch.setattr(gpu_resident_resize_worker, "tick", AsyncMock(return_value=0))
    with pytest.raises(DispatcherUnavailable):
        await gpu_resident.resident_tick()
    assert seen == ["r0", "r1"]
