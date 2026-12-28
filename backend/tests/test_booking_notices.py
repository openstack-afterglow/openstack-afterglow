"""Exercise the notice route and its real owner/window SQL against SQLite."""

from datetime import timedelta
from uuid import uuid4

import pytest

from app.models.db import GpuReservation
from app.services import gpu_reservations, reservation_compute
from tests.test_gpu_resident import NOW, TOKEN, USER, _api, _call, _naive, store  # noqa: F401

PATH = "/api/v1/gpu-reservations/mine"


def booking(**changes):
    return GpuReservation(
        **{
            "reservation_id": str(uuid4()),
            "domain_id": TOKEN["domain_id"],
            "mode": "resident",
            "project_id": "other-project",
            "user_id": USER,
            "gpu_profile": "h100",
            "resource_class": "GPU",
            "profile_fingerprint": "a" * 64,
            "gpu_count": 1,
            "starts_at": _naive(NOW),
            "ends_at": _naive(NOW + timedelta(hours=2)),
            "status": "active",
            "revision": "b" * 32,
            "access_user": "alice",
            "instance_id": "active-resident",
            "floating_ip": "203.0.113.5",
            "ssh_public_key": "not-in-the-feed",
            "instance_request": reservation_compute.with_size({"ssh_port": 2222}, {"CPU": 16, "MEMORY_MB": 65536}),
            **changes,
        }
    )


async def save(factory, *rows):
    async with factory() as session:
        session.add_all(rows)
        await session.commit()


@pytest.mark.parametrize("manager", [False, True])
async def test_only_own_bookings_in_current_domain_and_vm_project(store, monkeypatch, manager):  # noqa: F811
    monkeypatch.setattr(gpu_reservations, "_clock", lambda: NOW)
    active = booking()
    upcoming = booking(project_id=TOKEN["project_id"], starts_at=_naive(NOW + timedelta(hours=1)), status="scheduled")
    await save(
        store,
        active,
        upcoming,
        booking(user_id="someone-else", project_id=TOKEN["project_id"], domain_id=TOKEN["domain_id"]),
        booking(user_id="someone-else"),
        booking(domain_id="other-domain", project_id=TOKEN["project_id"]),
        booking(mode="on_demand"),
        booking(starts_at=_naive(NOW + timedelta(hours=1, microseconds=1))),
        booking(starts_at=_naive(NOW - timedelta(hours=1)), ends_at=_naive(NOW)),
        *(booking(status=status) for status in ("cancelled", "failed", "completed", "ending")),
    )
    response = await _call(_api(monkeypatch, manager=manager), "GET", PATH, params={"user_id": "someone-else"})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    items = response.json()["items"]
    assert [item["reservation_id"] for item in items] == [active.reservation_id, upcoming.reservation_id]
    assert items[0] == {
        "reservation_id": active.reservation_id,
        "instance_name": None,
        "starts_at": gpu_reservations._iso(active.starts_at),
        "ends_at": gpu_reservations._iso(active.ends_at),
        "gpu_profile": "h100",
        "gpu_count": 1,
        "compute": {"vcpus": 16, "ram_mb": 65536},
        "ssh_command": "ssh -p 2222 alice@203.0.113.5",
        "vpn_required": False,
        "access": {"user": "alice", "host": "203.0.113.5", "command": "ssh -p 2222 alice@203.0.113.5"},
        "login_window": {
            "requested_start": gpu_reservations._iso(active.starts_at),
            "starts_at": gpu_reservations._iso(active.starts_at),
            "ends_at": gpu_reservations._iso(active.ends_at),
            "phase": "compute",
            "pre_limit": None,
            "post_available": False,
        },
    }
    assert items[1]["ssh_command"] is None
    assert items[1]["access"] is None


@pytest.mark.parametrize("missing", ["access_user", "floating_ip"])
async def test_active_booking_without_access_does_not_offer_a_command(store, monkeypatch, missing):  # noqa: F811
    monkeypatch.setattr(gpu_reservations, "_clock", lambda: NOW)
    await save(store, booking(**{missing: None}))
    response = await _call(_api(monkeypatch, manager=False), "GET", PATH)
    assert response.json()["items"][0]["ssh_command"] is None


async def test_feed_is_bounded_with_deterministic_order(store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gpu_reservations, "_clock", lambda: NOW)
    rows = [booking() for _ in range(20)]
    await save(store, *rows)
    response = await _call(_api(monkeypatch, manager=False), "GET", PATH)
    assert [item["reservation_id"] for item in response.json()["items"]] == sorted(row.reservation_id for row in rows)[
        :16
    ]


async def test_anonymous_request_is_rejected(monkeypatch):
    app = _api(monkeypatch, manager=False)
    app.dependency_overrides.clear()
    response = await _call(app, "GET", PATH)
    assert response.status_code == 401
