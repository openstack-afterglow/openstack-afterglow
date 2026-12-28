"""Access policy authority and strict interval validation."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.compute.gpu_reservations import own_booking_quota, router
from app.services import domain_scope, gpu_resident, gpu_resident_ssh, gpu_resident_status
from app.services import gpu_reservations as base
from tests.test_gpu_resident import TOKEN, _request, _seed_mode, _seed_resident
from tests.test_gpu_resident import store as imported_store

window_store = imported_store
SETTINGS = "/api/v1/gpu-reservations/settings/booking-access-window"


async def test_settings_are_domain_scoped_and_manager_only(window_store, monkeypatch):
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    actor = {**TOKEN, "is_domain_manager": False}
    app.dependency_overrides[own_booking_quota.__defaults__[0].dependency] = lambda: actor
    monkeypatch.setattr(domain_scope, "domain_context", lambda *_: actor)
    default = {"pre_enabled": True, "pre_minutes": 15, "post_enabled": True, "post_minutes": 15}
    modified = {"pre_enabled": False, "pre_minutes": 0, "post_enabled": True, "post_minutes": 120}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
        assert (await api.get(SETTINGS)).status_code == 403
        assert (await api.put(SETTINGS, json=modified)).status_code == 403
        actor["is_domain_manager"] = True
        result = await api.get(SETTINGS)
        assert result.status_code == 200, result.text
        assert result.headers["cache-control"] == "no-store"
        assert result.json() == {
            **default,
            "post_available": False,
            "post_unavailable_reason": "gpu_booking_post_access_unverified",
        }
        for invalid in ({"pre_minutes": -1}, {"post_minutes": 121}, {"pre_enabled": 1}, {"post_minutes": "5"}):
            assert (await api.put(SETTINGS, json={**default, **invalid})).status_code == 422
        assert (await api.put(SETTINGS, json={**modified, "domain_id": "another-domain"})).status_code == 422
        result = await api.put(SETTINGS, json=modified)
        assert result.status_code == 200
        assert (await api.get(SETTINGS)).json() == result.json()
        actor["domain_id"] = "another-domain"
        assert (await api.get(SETTINGS)).json()["pre_minutes"] == 15


async def test_early_grant_omits_gpus_and_does_not_block_neighbor(window_store, monkeypatch):
    await _seed_mode(window_store)
    resident = await _seed_resident(window_store)
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=2)
    user = {**TOKEN, "user_id": "neighbor", "username": "neighbor"}
    normal = await gpu_resident.create_resident_reservation(
        None, user, _request(resident.resident_id, start=start - timedelta(hours=1), hours=1)
    )
    early = await gpu_resident.create_resident_reservation(None, TOKEN, _request(resident.resident_id, start=start))
    assert early["login_window"]["requested_start"] == base._iso(start - timedelta(minutes=15))
    assert early["access"]["command"] is None
    assert "_booking_access_window" not in early["instance_request"]

    async def resolve(_resident, _address, name, *_args, **_kwargs):
        return name

    monkeypatch.setattr(base, "_verify_booking_owner", AsyncMock())
    monkeypatch.setattr(gpu_resident, "_server_blocker", AsyncMock(return_value=None))
    monkeypatch.setattr(gpu_resident_ssh, "resolve_account", resolve)
    monkeypatch.setattr(gpu_resident_ssh, "grant", standard := AsyncMock(return_value=None))
    monkeypatch.setattr(gpu_resident_ssh, "grant_pre_access", pre := AsyncMock())

    @asynccontextmanager
    async def mock_connection(_):
        yield object()

    monkeypatch.setattr(gpu_resident, "_resident_connection", mock_connection)
    monkeypatch.setattr(gpu_resident.nova, "get_server", lambda *_: object())
    monkeypatch.setattr(gpu_resident, "_server_matches", lambda *_: True)
    monkeypatch.setattr(gpu_resident_ssh, "revoke", revoke := AsyncMock(return_value={"clean": True}))
    monkeypatch.setattr(base, "_clock", lambda now=None: now or start - timedelta(minutes=15))
    first = await base._read_reservation(normal["reservation_id"])
    second = await base._read_reservation(early["reservation_id"])
    await gpu_resident._grant(first, first.starts_at.replace(tzinfo=UTC))
    await gpu_resident._grant(second, start - timedelta(minutes=15), pre=True)
    assert standard.await_count == pre.await_count == 1
    assert pre.call_args.args[-1] == second.starts_at
    result = await gpu_resident_status.own_reservation(TOKEN, second.reservation_id)
    assert result["access"]["command"]
    assert result["login_window"]["phase"] == "pre"
    assert result["login_window"]["ends_at"] == base._iso(start)
    await base.cancel_reservation(None, TOKEN, second.reservation_id)
    revoke.assert_awaited_once()
    assert revoke.call_args.kwargs == {"pre_only": True}
    assert (await base._read_reservation(second.reservation_id)).status == "cancelled"
    assert (await base._read_reservation(first.reservation_id)).status == "active"


async def test_unverified_early_login_stays_closed_but_compute_can_start(window_store, monkeypatch):
    await _seed_mode(window_store)
    resident = await _seed_resident(window_store)
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=2)
    booking = await gpu_resident.create_resident_reservation(None, TOKEN, _request(resident.resident_id, start=start))
    row = await base._read_reservation(booking["reservation_id"])
    refusal = gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.PRE_ACCESS_UNVERIFIED)
    refusal.limit_observation = {"state": "not_enforced", "reason": "verify", "ways": []}
    monkeypatch.setattr(base, "_verify_booking_owner", AsyncMock())
    monkeypatch.setattr(gpu_resident, "_server_blocker", AsyncMock(return_value=None))
    monkeypatch.setattr(gpu_resident_ssh, "resolve_account", AsyncMock(return_value=row.access_user))
    monkeypatch.setattr(gpu_resident_ssh, "grant_pre_access", AsyncMock(side_effect=refusal))
    monkeypatch.setattr(gpu_resident_ssh, "grant", compute := AsyncMock(return_value=None))
    monkeypatch.setattr(base, "_clock", lambda now=None: now or start - timedelta(minutes=15))
    await gpu_resident._grant(row, start - timedelta(minutes=15), pre=True)
    result = await gpu_resident_status.own_reservation(TOKEN, row.reservation_id)
    assert result["access"]["command"] is None
    assert result["login_window"]["pre_limit"]["reason"] == "verify"
    row = await base._read_reservation(row.reservation_id)
    await gpu_resident._grant(row, start)
    compute.assert_awaited_once()
    assert (await base._read_reservation(row.reservation_id)).status == "active"


async def test_adjacent_bookings_of_same_user_do_not_open_parallel_keys(window_store, monkeypatch):
    await _seed_mode(window_store)
    resident = await _seed_resident(window_store)
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=2)
    before = await gpu_resident.create_resident_reservation(
        None, TOKEN, _request(resident.resident_id, start=start - timedelta(hours=1), hours=1)
    )
    after = await gpu_resident.create_resident_reservation(None, TOKEN, _request(resident.resident_id, start=start))
    monkeypatch.setattr(base, "_verify_booking_owner", AsyncMock())
    monkeypatch.setattr(gpu_resident, "_server_blocker", AsyncMock(return_value=None))
    monkeypatch.setattr(gpu_resident_ssh, "resolve_account", AsyncMock(return_value=before["booked_by"]))
    monkeypatch.setattr(gpu_resident_ssh, "grant", compute := AsyncMock(return_value=None))
    monkeypatch.setattr(gpu_resident_ssh, "grant_pre_access", pre := AsyncMock())
    first = await base._read_reservation(before["reservation_id"])
    second = await base._read_reservation(after["reservation_id"])
    await gpu_resident._grant(first, start - timedelta(hours=1))
    await gpu_resident._grant(second, start - timedelta(minutes=10), pre=True)
    pre.assert_not_awaited()
    await base._transition(first.reservation_id, {"active"}, "completed", now=start, released=True)
    await gpu_resident._grant(second, start)
    assert compute.await_count == 2
    assert (await base._read_reservation(second.reservation_id)).status == "active"
