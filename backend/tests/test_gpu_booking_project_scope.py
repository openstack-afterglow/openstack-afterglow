"""The request project authorizes the action; it does not own the resident guest."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models.activity import ActivityLog
from app.models.db import GpuReservation
from app.models.gpu_reservations import floor_to_step
from app.services import gpu_access, gpu_reservation_extension, gpu_reservations, project_service
from tests.test_gpu_resident import (  # noqa: F401
    TOKEN,
    USER,
    _api,
    _call,
    _reservation_row,
    _seed_mode,
    _seed_resident,
    store,
)

PREFIX = "/api/v1/gpu-reservations"
OTHER_PROJECT = "project-2"


@pytest.mark.parametrize("action", ["cancel", "finish", "extend", "edit", "options", "detail"])
@pytest.mark.parametrize(
    ("scope", "expected"),
    [("same-domain", 200), ("reader", 403), ("other-user", 404), ("other-domain", 404), ("on-demand", 404)],
)
async def test_own_booking_routes(store, monkeypatch, action, scope, expected):  # noqa: F811
    lane = await _seed_resident(store)
    now = floor_to_step(gpu_reservations._clock())
    active = action in {"finish", "extend", "options", "detail"}
    start = now + timedelta(minutes=-15 if active else 15)
    end = now + timedelta(hours=1)
    row = await _reservation_row(
        store,
        lane,
        status="active" if active else "scheduled",
        start=start,
        end=end,
        instance_id=lane.instance_id if active else None,
    )
    actor = {**TOKEN, "project_id": OTHER_PROJECT, "roles": ["member"]}
    if scope == "reader":
        actor["roles"] = ["reader"]
        # Detail uses the existing read role, never the mutation gate.
        expected = 200 if action == "detail" else expected
    elif scope == "other-user":
        actor["user_id"] = "another-user"
    elif scope == "other-domain":
        actor["domain_id"] = "another-domain"
    elif scope == "on-demand":
        async with store() as session:
            stored = await session.get(GpuReservation, row.reservation_id)
            stored.mode = "on_demand"
            await session.commit()

    conn = object()
    resolve = AsyncMock(return_value=row.ssh_public_key + " new-key-test")
    claim = AsyncMock(side_effect=AssertionError("must not inspect another project's quota"))
    monkeypatch.setattr(gpu_access, "resolve_public_key", resolve)
    monkeypatch.setattr(gpu_reservation_extension, "_pool_claim", claim)
    app = _api(monkeypatch, manager=False, principal=actor, conn=conn)
    url = f"{PREFIX}/{row.reservation_id}"
    if action == "edit":
        response = await _call(
            app,
            "PUT",
            f"{PREFIX}/resident/{row.reservation_id}",
            json={
                "revision": row.revision,
                "starts_at": start.isoformat(),
                "ends_at": end.isoformat(),
                "key_name": "new-key",
            },
        )
    elif action in {"extend", "options"}:
        response = await _call(
            app,
            "POST" if action == "extend" else "GET",
            url + "/extension",
            json={
                "ends_at": (end + timedelta(hours=1)).isoformat(),
            },
        )
    elif action == "detail":
        response = await _call(app, "GET", url)
    else:
        response = await _call(app, "POST", f"{url}/{action}")

    assert response.status_code == expected, response.text
    claim.assert_not_awaited()
    async with store() as session:
        saved = await session.get(GpuReservation, row.reservation_id)
        events = (await session.scalars(select(ActivityLog))).all()
    if expected == 200 and action not in {"options", "detail"}:
        assert response.json()["can_manage"]
        assert saved.project_id == TOKEN["project_id"]
        assert len(events) == 1
        assert events[0].project_id == OTHER_PROJECT
        assert events[0].extra == {"booking_project_id": TOKEN["project_id"]}
        assert events[0].action == f"gpu.reservation_{action}"
        gpu_reservations._verify_project_writer.assert_awaited_once_with(OTHER_PROJECT, USER)
    else:
        assert not events
        assert saved.revision == row.revision
    if expected == 200 and action == "detail":
        assert response.json()["access"]["command"].startswith("ssh ")
        assert response.json()["instance_id"] is None  # no cross-project Nova link
    if expected == 200 and action == "edit":
        resolve.assert_awaited_once_with(conn, "new-key")  # read the requesting project's keypair, not the resident's
        assert saved.ssh_public_key.endswith(" new-key-test")
    else:
        resolve.assert_not_awaited()


async def test_create_on_registered_resident_from_another_project(store, monkeypatch):  # noqa: F811
    await _seed_mode(store)
    lane = await _seed_resident(store)
    actor = {**TOKEN, "project_id": OTHER_PROJECT, "roles": ["member"]}
    conn = object()
    start = floor_to_step(gpu_reservations._clock()) + timedelta(hours=1)
    from tests.test_gpu_resident import _request

    request = _request(lane.resident_id, start=start).model_dump(mode="json")
    response = await _call(
        _api(monkeypatch, manager=False, principal=actor, conn=conn), "POST", PREFIX + "/resident", json=request
    )
    assert response.status_code == 201, response.text
    assert response.json()["can_manage"]
    saved = await gpu_reservations._read_reservation(response.json()["reservation_id"])
    assert saved.project_id == OTHER_PROJECT != lane.project_id
    gpu_reservations._verify_project_writer.assert_awaited_once_with(OTHER_PROJECT, USER)


@pytest.mark.parametrize(
    ("writable", "kept"),
    [({TOKEN["project_id"]}, True), ({OTHER_PROJECT}, True), ({"foreign"}, False), (set(), False)],
)
async def test_worker_keeps_a_resident_booking_only_with_a_writer_role_in_its_domain(
    store,  # noqa: F811
    monkeypatch,
    writable,
    kept,
):
    lane = await _seed_resident(store)
    now = gpu_reservations._clock()
    row = await _reservation_row(store, lane, status="scheduled", start=now, end=now + timedelta(hours=1))

    async def writer(project_id, user_id):
        if project_id not in writable:
            raise HTTPException(403, "gpu_reservation_project_write_required")
        return {"roles": ["member"]}

    async def in_domain(project_id, domain_id):
        if project_id == "foreign":
            raise HTTPException(403, "gpu_reservation_domain_mismatch")

    monkeypatch.setattr(gpu_reservations, "_verify_project_writer", writer)
    monkeypatch.setattr(gpu_reservations, "_verify_project_domain", in_domain)
    monkeypatch.setattr(
        project_service, "assigned_project_ids", AsyncMock(return_value=["foreign", OTHER_PROJECT, TOKEN["project_id"]])
    )
    if kept:
        await gpu_reservations._verify_booking_owner(row)
    else:
        with pytest.raises(HTTPException) as refused:
            await gpu_reservations._verify_booking_owner(row)
        assert refused.value.status_code == 403


async def test_assigned_projects_are_the_users_own_project_scopes(monkeypatch):
    rows = [
        {"user": {"id": USER}, "scope": {"project": {"id": "b"}}},
        {"user": {"id": USER}, "scope": {"project": {"id": "a"}}},
        {"user": {"id": "another"}, "scope": {"project": {"id": "c"}}},
        {"user": {"id": USER}, "scope": {"domain": {"id": "d"}}},
    ]
    ks = SimpleNamespace(role_assignments=SimpleNamespace(list=lambda **query: rows))
    monkeypatch.setattr(project_service, "_provider_call", AsyncMock(side_effect=[ks, rows]))
    assert await project_service.assigned_project_ids(USER) == ["a", "b"]
