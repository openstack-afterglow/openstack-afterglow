"""Booking quota scope, admission, and API authorization."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from app.api.compute.gpu_reservations import own_booking_quota, router
from app.models.gpu_reservations import floor_to_step
from app.services import domain_scope, gpu_resident
from app.services import gpu_booking_quota as quota
from tests.test_gpu_reservation_extension import _active, _on_demand, _until
from tests.test_gpu_resident import TOKEN, _request, _seed_mode, _seed_resident
from tests.test_gpu_resident import store as imported_store

quota_store = imported_store

HOUR = timedelta(hours=1)
ROOT = "/api/v1/gpu-reservations"
SETTINGS = f"{ROOT}/settings/booking-quota"


async def test_usage_and_lowering_limit(quota_store):
    now = datetime.now(UTC)
    await _on_demand(quota_store, start=now - HOUR, end=now + HOUR)
    await _on_demand(
        quota_store, start=now + HOUR, end=now + 2 * HOUR, project="other-project", status="scheduled", count=4
    )
    await _on_demand(quota_store, start=now - 2 * HOUR, end=now - HOUR)
    for status in ("cancelled", "completed", "failed"):
        await _on_demand(quota_store, start=now, end=now + HOUR, status=status)
    assert (await quota.own_usage(TOKEN))["limit"] == 4
    assert (await quota.own_usage(TOKEN))["used"] == 2
    assert (await quota.own_usage({**TOKEN, "domain_id": "other-domain"}))["used"] == 0
    assert (await quota.own_usage({**TOKEN, "user_id": "other-user"}))["used"] == 0
    await quota.set_default(TOKEN, 1)
    usage = await quota.own_usage(TOKEN)
    assert usage["used"] == 2 and usage["limit"] == 1
    assert usage["next_release_at"] < usage["next_available_at"]
    async with quota_store() as session:
        with pytest.raises(HTTPException) as refusal:
            await quota.require_available(session, TOKEN["domain_id"], TOKEN["user_id"], now)
    assert refusal.value.detail["used"] == 2
    async with quota_store() as session:
        await quota.require_available(session, TOKEN["domain_id"], TOKEN["user_id"], now + 3 * HOUR)


async def test_resident_zero_and_idempotent_replay(quota_store):
    await _seed_mode(quota_store)
    lane = await _seed_resident(quota_store)
    start = floor_to_step(datetime.now(UTC)) + HOUR
    request = _request(lane.resident_id, start=start)
    created = await gpu_resident.create_resident_reservation(None, TOKEN, request)
    await quota.set_default(TOKEN, 0)
    retry = await gpu_resident.create_resident_reservation(None, TOKEN, request)
    assert retry["reservation_id"] == created["reservation_id"]
    with pytest.raises(HTTPException) as error:
        await gpu_resident.create_resident_reservation(None, TOKEN, _request(lane.resident_id, start=start + 4 * HOUR))
    assert error.value.detail["limit"] == 0
    assert error.value.detail["used"] == 1
    assert error.value.detail["next_available_at"] is None


async def test_active_booking_can_be_extended_at_zero_quota(quota_store):
    from app.services import gpu_reservation_extension as extension

    await _seed_mode(quota_store)
    lane = await _seed_resident(quota_store)
    row = await _active(quota_store, lane)
    await quota.set_default(TOKEN, 0)
    result = await extension.extend(None, TOKEN, row.reservation_id, _until(row.ends_at.replace(tzinfo=UTC) + HOUR))
    assert result["reservation_id"] == row.reservation_id
    assert (await quota.own_usage(TOKEN))["used"] == 1


async def test_quota_routes_require_manager_and_reject_foreign_targets(quota_store, monkeypatch):
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    actor = {**TOKEN, "is_domain_manager": False}
    auth_dependency = own_booking_quota.__defaults__[0].dependency
    app.dependency_overrides[auth_dependency] = lambda: actor
    monkeypatch.setattr(domain_scope, "domain_context", lambda *_: actor)
    foreign = AsyncMock(side_effect=HTTPException(403, "User has not joined this domain"))
    monkeypatch.setattr(quota.domain_iam, "assert_joined_user", foreign)
    directory = AsyncMock(
        return_value=[SimpleNamespace(id=TOKEN["user_id"], name="Local", domain_id=TOKEN["domain_id"], enabled=True)]
    )
    monkeypatch.setattr(quota.domain_iam, "directory_users", directory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
        own = await api.get(f"{ROOT}/booking-quota?user_id=foreign")
        assert own.status_code == 200 and own.json()["limit"] == 4
        assert own.headers["cache-control"] == "no-store"
        assert (await api.get(SETTINGS)).status_code == 403
        assert (await api.put(SETTINGS, json={"limit": 1})).status_code == 403
        target = f"{SETTINGS}/users/foreign"
        assert (await api.put(target, json={"limit": 1})).status_code == 403
        foreign.assert_not_awaited()
        actor["is_domain_manager"] = True
        assert (await api.put(target, json={"limit": 1})).status_code == 403
        foreign.assert_awaited_once_with(TOKEN["domain_id"], "foreign")
        assert (await api.put(SETTINGS, json={"limit": True})).status_code == 422
        assert (await api.put(SETTINGS, json={"limit": -1})).status_code == 422
        assert (await api.put(SETTINGS, json={"limit": 2})).json() == {"default_limit": 2}
        foreign.side_effect = None
        own_target = f"{SETTINGS}/users/{TOKEN['user_id']}"
        assert (await api.put(own_target, json={"limit": 0})).status_code == 200
        result = (await api.get(SETTINGS)).json()
        assert result == {
            "default_limit": 2,
            "system_default": 4,
            "users": [{"user_id": TOKEN["user_id"], "name": "Local", "used": 0, "override": 0, "limit": 0}],
        }
        assert (await api.get(f"{ROOT}/booking-quota")).json()["limit"] == 0
        assert (await api.put(own_target, json={"limit": None})).status_code == 200
        assert (await api.get(f"{ROOT}/booking-quota")).json()["limit"] == 2
        assert (await api.put(SETTINGS, json={"limit": None})).status_code == 200
        assert (await api.get(f"{ROOT}/booking-quota")).json()["limit"] == 4


async def test_on_demand_create_uses_the_same_quota(quota_store, monkeypatch):
    from contextlib import asynccontextmanager

    from app.models.gpu_reservations import CreateGpuReservationRequest
    from app.services import gpu_reservations as base

    @asynccontextmanager
    async def context(*args):
        yield SimpleNamespace(assert_owned=AsyncMock())

    monkeypatch.setattr(base.compute_pools, "_operator", context)
    monkeypatch.setattr(base.identity_roles, "_graph_lock", context)
    monkeypatch.setattr(base, "_claim", AsyncMock(return_value=SimpleNamespace(resource_class="gpu")))
    room = AsyncMock()
    monkeypatch.setattr(base, "_require_room", room)
    await quota.set_default(TOKEN, 0)
    start = floor_to_step(datetime.now(UTC)) + HOUR
    request = CreateGpuReservationRequest.model_validate(
        {
            "starts_at": start,
            "ends_at": start + HOUR,
            "instance": {"image_id": "image-1", "flavor_id": "flavor-1", "github_username": "research-user"},
        }
    )
    with pytest.raises(HTTPException) as error:
        await base.create_reservation(None, TOKEN, request)
    assert error.value.status_code == 409
    assert error.value.detail["used"] == error.value.detail["limit"] == 0
    room.assert_not_awaited()


async def test_default_allows_four_bookings_and_manager_can_raise_it(quota_store):
    await _seed_mode(quota_store)
    lane = await _seed_resident(quota_store)
    start = floor_to_step(datetime.now(UTC)) + HOUR

    async def book(slot):
        request = _request(lane.resident_id, start=start + 4 * slot * HOUR)
        return await gpu_resident.create_resident_reservation(None, TOKEN, request)

    for slot in range(4):
        await book(slot)
    with pytest.raises(HTTPException) as error:
        await book(4)
    assert error.value.detail["code"] == "gpu_booking_quota_exceeded"
    assert error.value.detail["used"] == error.value.detail["limit"] == 4
    await quota.set_default(TOKEN, 5)
    await book(4)
    # Lowering keeps every booking; the user is only refused new ones.
    await quota.set_default(TOKEN, None)
    assert await quota.own_usage(TOKEN) == {**await quota.own_usage(TOKEN), "used": 5, "limit": 4}
    with pytest.raises(HTTPException):
        await book(5)
