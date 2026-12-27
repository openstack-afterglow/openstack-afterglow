"""Booking power decisions without a provider or guest connection."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services import gpu_resident_power as power

NOW = datetime(2026, 12, 26, tzinfo=UTC)


def instance(**kwargs):
    return SimpleNamespace(
        **{
            "resident_id": "lane",
            "domain_id": "domain",
            "instance_id": "server",
            "management": "managed",
            "gpu_count": 1,
            "status": "ready",
            "instance_request": {power.MODE_KEY: "on_demand"},
            "last_error_code": None,
            **kwargs,
        }
    )


@pytest.mark.parametrize("management", ["linked", "external"])
async def test_external_and_linked_cannot_switch(management):
    assert not power.switched(instance(management=management))


def test_legacy_and_reboot_protected_stay_resident():
    assert not power.switched(instance(instance_request={}))
    assert not power.switched(instance(instance_request={power.MODE_KEY: "on_demand", "reboot_allowed": False}))


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [(None, power.IDLE), (-20, power.BOOKED), (30, power.BOOKED), (31, power.SOON), (61, power.IDLE)],
)
async def test_booking_keep_on_horizon(minutes, expected):
    start = None if minutes is None else power.base._db_time(NOW + timedelta(minutes=minutes))
    assert await power._demand(SimpleNamespace(scalar=AsyncMock(return_value=start)), instance(), NOW) == expected


async def test_stop_rechecks_after_claim_and_before_guest(monkeypatch):
    row = instance()

    async def save(row, now, status, record, **kwargs):
        row.status = status
        row.instance_request = {**row.instance_request, power.KEY: record}
        return True

    @asynccontextmanager
    async def storage():
        yield SimpleNamespace(get=AsyncMock(return_value=row))

    monkeypatch.setattr(power.base, "_storage", storage)
    monkeypatch.setattr(power.base, "_lock_profiles", AsyncMock())
    monkeypatch.setattr(power, "_save", save)
    monkeypatch.setattr(power, "in_use", AsyncMock(return_value=power.BOOKED))
    shutdown = AsyncMock()
    monkeypatch.setattr(power, "_shutdown_if_idle", shutdown)
    assert not await power._stop(None, row, NOW)
    assert row.status == "ready"
    shutdown.assert_not_awaited()


@pytest.mark.parametrize("status", [0, 42, 43])
async def test_guest_shutdown_results_are_fail_closed(monkeypatch, status):
    row = instance(floating_ip="203.0.113.7", ssh_host_key="pinned")
    from app.services import gpu_resident

    monkeypatch.setattr(gpu_resident, "_server_matches", lambda *_: True)
    monkeypatch.setattr(power, "run_native", AsyncMock(side_effect=[{"status": "ACTIVE"}, False]))
    monkeypatch.setattr(power, "checkpoint", AsyncMock())
    guest = AsyncMock(return_value=status)
    monkeypatch.setattr(power.gpu_resident_ssh, "run_status", guest)
    assert await power._shutdown_if_idle(None, row) == {0: None, 42: "guest_busy", 43: "usage_unknown"}[status]
    command = guest.await_args.args[-1]
    assert "poweroff" in command and "--force" not in command


async def test_start_records_failures_and_has_attempt_limit(monkeypatch):
    row = instance(status="off")

    async def save(row, now, status, record, *, error=None):
        row.status = status
        row.instance_request = {**row.instance_request, power.KEY: record}
        row.last_error_code = error
        return True

    monkeypatch.setattr(power, "_save", save)
    start = AsyncMock(side_effect=TimeoutError)
    monkeypatch.setattr(power, "run_native", start)
    for i in range(power.START_ATTEMPTS + 2):
        await power._start(None, row, NOW + timedelta(minutes=20 * i))
    assert start.await_count == power.START_ATTEMPTS
    assert row.last_error_code == power.FAILED
