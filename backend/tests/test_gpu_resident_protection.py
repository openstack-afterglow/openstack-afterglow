"""Periodic recovery points of resident boot disks: consent, quota, start times, and the real schedulers."""

import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select

from app.api import deps, space_deps
from app.api.compute import gpu_reservations as routes
from app.config import get_settings
from app.models.activity import ActivityLog
from app.models.db import GpuResidentInstance
from app.models.gpu_reservations import GpuResidentInstanceRequest, ResidentProtectionChoice
from app.services import auto_backup, auto_snapshot, backup_system_account, gpu_resident, nova, volume_protection
from app.services import gpu_reservations as base
from app.services import gpu_resident_protection as protection
from app.services import gpu_resident_removal as removal
from tests.gpu_resident_resize_cloud import BIGGER, DATA, PROJECT, RID, ROOT
from tests.test_gpu_resident_removal import confirmed, drive, remove, resident
from tests.test_gpu_resident_removal import env as removal_env  # noqa: F401 - fixture
from tests.test_gpu_resident_resize import MANAGER
from tests.test_gpu_resident_resize import env as resize_env  # noqa: F401 - fixture
from tests.test_gpu_resident_resize import request as resize_request

pytestmark = pytest.mark.asyncio
CODE = "gpu_resident_protection_"
SEOUL = timedelta(hours=9)


@pytest_asyncio.fixture
async def env(removal_env, monkeypatch):  # noqa: F811
    env = removal_env

    async def call(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(protection, "run_native", call)
    monkeypatch.setattr(auto_backup, "_sdk", call)
    protection._tried.clear()
    env.cloud._afterglow_project_id = PROJECT
    monkeypatch.setattr(get_settings(), "backup_system_account_enabled", True)
    monkeypatch.setattr(backup_system_account, "ensure_project", AsyncMock())
    yield env
    protection._tried.clear()


async def protect(*ids, daily=3, weekly=2, **extra):
    body = {"snapshot_daily": daily, "backup_weekly": weekly, "force": True, "resident_ids": ids or [RID], **extra}
    return await protection.configure(MANAGER, protection.ProtectionRequest.model_validate(body))


async def lanes(volume=ROOT, project=PROJECT):
    return (
        await auto_snapshot.get_auto_snapshot_config(project, volume),
        await auto_backup.get_auto_backup_config(project, volume),
    )


async def add_lane(env, index, *, size=1000):
    """Another resident with its own server and boot disk."""
    rid, sid, vid = str(uuid4()), str(uuid4()), str(uuid4())
    env.cloud.add_server(sid, "ACTIVE", BIGGER.id, {"afterglow_gpu_resident_id": rid})
    attached = [{"server_id": sid, "volume_id": vid}]
    env.cloud.disks[vid] = SimpleNamespace(
        **{**vars(env.cloud.disks[ROOT]), "id": vid, "size": size, "attachments": attached}
    )
    env.cloud.roots.add(vid)
    first = await resident(env)
    async with env.factory() as session:
        columns = {column.key: getattr(first, column.key) for column in GpuResidentInstance.__table__.columns}
        columns["instance_request"] = {k: v for k, v in first.instance_request.items() if k != removal.BOOT}
        session.add(GpuResidentInstance(**{**columns, "resident_id": rid, "instance_id": sid, "name": f"lane-{index}"}))
        await session.commit()
    return rid, vid


async def pending(env):
    choice = {"snapshot_daily": 3, "backup_weekly": 2, "force": True, "state": "pending"}
    async with env.factory() as session:
        row = await session.get(GpuResidentInstance, RID)
        row.instance_request = {**row.instance_request, "protection": choice}
        await session.commit()


async def settle(env, minutes=10):
    env.now += timedelta(minutes=minutes)
    await protection.settle(await resident(env), base._clock())


async def shown():
    return (await protection.overview(MANAGER))["residents"][0]


def due(config):
    return datetime.fromisoformat(config["next_run_at"])


# --- consent and choice -------------------------------------------------------


async def test_consent_and_retention_are_never_assumed():
    good = {"snapshot_daily": 3, "backup_weekly": 2, "force": True}
    ResidentProtectionChoice.model_validate(good)
    for change in ({"force": False}, {"force": 1}, {"snapshot_daily": 0, "backup_weekly": 0}, {"monthly": 1}):
        with pytest.raises(ValidationError):
            ResidentProtectionChoice.model_validate({**good, **change})
    with pytest.raises(ValidationError):
        ResidentProtectionChoice.model_validate({"snapshot_daily": 3, "backup_weekly": 2})
    old_client = {"name": "lane", "image_id": "image-1", "flavor_id": "flavor-1"}
    assert GpuResidentInstanceRequest.model_validate(old_client).protection is None
    with pytest.raises(ValidationError):
        GpuResidentInstanceRequest.model_validate(
            {"name": "lane", "management": "linked", "instance_id": "i", "protection": good}
        )


async def test_the_defaults_differ_from_the_generic_policy():
    settings = get_settings()
    assert (settings.gpu_resident_protection_snapshot_daily, settings.gpu_resident_protection_backup_weekly) == (3, 2)


async def test_an_existing_instance_is_never_scheduled_by_itself(env):
    await settle(env)
    assert await lanes() == (None, None)
    assert (await resident(env)).instance_request[removal.BOOT] == ROOT  # Known even if its server disappears.
    entry = await shown()
    assert (entry["state"], entry["snapshot"], entry["backup"]) == ("off", None, None)


# --- creation -----------------------------------------------------------------


async def test_the_choice_made_at_creation_starts_once_the_disk_is_proven(env):
    await pending(env)
    assert (await shown())["state"] == "pending"
    await settle(env)
    snapshot, backup = await lanes()
    assert [snapshot[f"max_{tier}"] for tier in protection.TIERS] == [3, 0, 0]
    assert [backup[f"max_{tier}"] for tier in protection.TIERS] == [0, 2, 0]
    assert snapshot["force"] and backup["force"]
    assert snapshot["queue"] == backup["queue"] == protection.QUEUE
    assert "protection" not in (await resident(env)).instance_request
    await settle(env)
    assert (await lanes())[0]["revision"] == snapshot["revision"]
    assert await lanes(DATA) == (None, None)


async def test_a_crash_after_registration_does_not_register_twice(env, monkeypatch):
    await pending(env)
    settled = protection._settled

    async def crash(*args):
        raise RuntimeError("killed")

    monkeypatch.setattr(protection, "_settled", crash)
    with pytest.raises(RuntimeError):
        await settle(env)
    revision = (await lanes())[0]["revision"]
    monkeypatch.setattr(protection, "_settled", settled)
    await settle(env)
    assert (await lanes())[0]["revision"] == revision
    assert (await shown())["state"] == "on" and "protection" not in (await resident(env)).instance_request


async def test_a_choice_that_no_longer_fits_is_shown_not_dropped(env):
    await pending(env)
    env.cloud.quota["backups"] = 2
    await settle(env)
    assert await lanes() == (None, None)
    entry = await shown()
    assert (entry["state"], entry["error_code"]) == ("failed", "quota")
    env.cloud.quota["backups"] = 10
    assert (await protect())["results"][0]["error_code"] is None
    assert (await shown())["state"] == "on"


@pytest.mark.parametrize("change", ["removed", "off"])
async def test_a_registration_that_lost_against_the_manager_is_taken_back(env, monkeypatch, change):
    await pending(env)
    register = volume_protection.register_volume_protection

    async def meanwhile(*args, **kwargs):
        await (remove() if change == "removed" else protection.turn_off(MANAGER, RID))
        await register(*args, **kwargs)

    monkeypatch.setattr(volume_protection, "register_volume_protection", meanwhile)
    await settle(env)
    assert await lanes() == (None, None)


async def test_creation_is_refused_before_anything_exists_when_the_quota_is_too_small(env):
    request = GpuResidentInstanceRequest.model_validate(
        {
            "name": "lane",
            "image_id": "image-1",
            "flavor_id": "flavor-1",
            "boot_volume_size_gb": 1000,
            "protection": {"snapshot_daily": 3, "backup_weekly": 2, "force": True},
        }
    )
    # 600 GB in use, the disk itself, three snapshots, and the one that is made before the oldest goes.
    env.cloud.quota["gigabytes"] = 600 + 5 * 1000
    await protection.require_creation_fits(env.cloud, PROJECT, request)
    env.cloud.quota["gigabytes"] -= 1
    with pytest.raises(HTTPException, match=CODE + "quota"):
        await protection.require_creation_fits(env.cloud, PROJECT, request)
    await protection.require_creation_fits(env.cloud, PROJECT, request.model_copy(update={"protection": None}))


# --- quota --------------------------------------------------------------------


async def test_six_production_lanes_need_more_backups_than_the_project_may_have(env):
    """Limits of 10 backups, 100 snapshots and 50,000 GB with 22,228 GB in use: twelve backups do not fit."""
    added = [await add_lane(env, index) for index in range(6)]
    ids = [rid for rid, _ in added]
    env.cloud.disks[DATA].size = 22_228 - 6 * 1000 - 100
    request = protection.PlanRequest(resident_ids=ids, snapshot_daily=3, backup_weekly=2)
    plan = await protection.plan(MANAGER, request)
    rows = {row["resource"]: row for row in plan["projects"][0]["rows"]}
    assert (rows["gigabytes"]["used"], rows["gigabytes"]["needed"]) == (22_228, 18_000)
    assert rows["gigabytes"]["fits"] and rows["snapshots"]["fits"]
    assert (rows["backups"]["needed"], rows["backups"]["spare"], rows["backups"]["fits"]) == (12, 1, False)
    with pytest.raises(HTTPException, match=CODE + "quota"):
        await protect(*ids)
    for _, vid in added:
        assert await lanes(vid) == (None, None)  # None of them, rather than the first four.
    assert {row["error_code"] for row in (await protect(*ids, weekly=1))["results"]} == {None}


async def test_the_promises_of_other_policies_are_counted(env):
    _, vid = await add_lane(env, 1, size=100)
    await auto_backup.enable_auto_backup(PROJECT, vid, 2, 2, 1, force=True)
    env.cloud.quota["backups"] = 5 + 2  # Five for the other policy, two here, none to spare.
    with pytest.raises(HTTPException, match=CODE + "quota"):
        await protect()
    env.cloud.quota["backups"] += 1
    assert (await protect())["results"][0]["error_code"] is None


async def test_an_unreadable_quota_is_not_taken_for_an_unlimited_one(env, monkeypatch):
    monkeypatch.setattr(env.cloud, "get_limits", lambda: SimpleNamespace(absolute=SimpleNamespace()))
    with pytest.raises(HTTPException) as caught:
        await protect()
    assert (caught.value.status_code, caught.value.detail) == (503, CODE + "quota_unavailable")
    assert await lanes() == (None, None)


async def test_nothing_is_turned_on_that_could_never_run(env, monkeypatch):
    """The schedulers need the operator's backup account."""
    await protect()
    monkeypatch.setattr(get_settings(), "backup_system_account_enabled", False)
    plan = protection.PlanRequest(resident_ids=[RID], snapshot_daily=3, backup_weekly=2)
    new = GpuResidentInstanceRequest.model_validate(
        {
            "name": "lane",
            "image_id": "image-1",
            "flavor_id": "flavor-1",
            "protection": {"snapshot_daily": 3, "backup_weekly": 2, "force": True},
        }
    )
    for refused in (
        protection.plan(MANAGER, plan),
        protect(),
        protection.require_creation_fits(env.cloud, PROJECT, new),
    ):
        with pytest.raises(HTTPException, match=CODE + "account"):
            await refused
    await protect(enabled=False)  # What is on can still be paused and turned off.
    assert (await shown())["state"] == "paused"


async def test_an_unlimited_quota_is_accepted(env):
    env.cloud.quota = dict.fromkeys(env.cloud.quota, -1)
    assert (await protect())["results"][0]["error_code"] is None


# --- start times --------------------------------------------------------------


async def test_starts_are_spread_and_stay_out_of_the_scrubbing_hours(env):
    env.cloud.quota["backups"] = 100
    added = [await add_lane(env, index) for index in range(6)]
    await protect(*[rid for rid, _ in added])
    snapshots, backups = zip(*[await lanes(vid) for _, vid in added], strict=True)
    minutes = sorted(protection._minutes(config["schedule_time"]) for config in snapshots)
    assert all(7 * 60 < minute < 23 * 60 for minute in minutes)
    assert min(b - a for a, b in zip(minutes, minutes[1:], strict=False)) >= 60
    starts = sorted(
        config["weekly_day"] * protection.DAY + protection._minutes(config["schedule_time"]) for config in backups
    )
    assert min(b - a for a, b in zip(starts, starts[1:], strict=False)) >= 12 * 60
    for config in (*snapshots, *backups):
        assert config["timezone"] == "Asia/Seoul" and f"{due(config) + SEOUL:%H:%M}" == config["schedule_time"]
    assert all(config["schedule_time"] < "19:00" for config in backups)
    assert backups[0]["quiet"] == {"start": "19:00", "end": "07:00", "timezone": "Asia/Seoul"}


async def test_a_change_or_pause_keeps_the_start_time(env):
    await protect()
    before = await lanes()
    await add_lane(env, 1)
    await protect(daily=5, enabled=False)
    snapshot, backup = await lanes()
    assert (snapshot["max_daily"], snapshot["enabled"], snapshot["next_run_at"]) == (5, False, None)
    assert (snapshot["schedule_time"], backup["weekly_day"]) == (before[0]["schedule_time"], before[1]["weekly_day"])
    assert {row["state"] for row in (await protection.overview(MANAGER))["residents"]} == {"off", "paused"}
    env.cloud.quota["backups"] = 0
    await protect(enabled=False)  # Pausing must work in a full project.
    env.cloud.quota["backups"] = 10
    await protect(weekly=0)
    assert (await lanes())[1] is None


async def test_a_window_without_room_for_backups_is_refused(env, monkeypatch):
    monkeypatch.setattr(get_settings(), "gpu_resident_protection_window_end", "12:00")
    with pytest.raises(HTTPException, match=CODE + "window_invalid"):
        await protect()


# --- the schedulers -----------------------------------------------------------


async def test_the_existing_schedulers_run_the_policy_and_the_result_is_visible(env, monkeypatch):
    monkeypatch.setattr(nova, "get_server", env.cloud.info)
    await protect(daily=1, weekly=1)
    configs = await lanes()
    runs = (auto_snapshot.run_snapshot_cycle, env.cloud.points), (auto_backup.run_backup_cycle, env.cloud.copies)
    for config, (run, points) in zip(configs, runs, strict=True):
        env.now = due(config)
        await run(env.cloud, PROJECT, ROOT, now=env.now)
        assert [row.status for row in points.values()] == ["creating"]
        # The change of CPU and memory waits for a copy that Cinder may not show yet.
        with pytest.raises(HTTPException, match="gpu_resident_resize_backup_running"):
            await resize_request(target=BIGGER.id)
        for row in points.values():
            row.status, row.created_at = "available", env.now.isoformat()
        await run(env.cloud, PROJECT, ROOT, now=env.now + timedelta(minutes=5))
    assert env.cloud.created_points == [("snapshot", ROOT), ("backup", ROOT)]
    detail = await protection.detail(MANAGER, RID)
    assert detail["snapshot"]["last_status"] == detail["backup"]["last_status"] == "available"
    assert [len(detail[key]) for key in ("snapshots", "backups")] == [1, 1]
    assert detail["snapshots"][0]["automatic"] and detail["backups"][0]["incremental"] is False
    assert detail["boot_volume"]["id"] == ROOT


async def test_weekly_backups_are_full_copies_so_an_old_one_can_go(env):
    await protect(daily=0, weekly=1)
    seen = set()
    for _ in range(3):
        at = due((await lanes())[1])
        await auto_backup.run_backup_cycle(env.cloud, PROJECT, ROOT, now=at)
        for row in env.cloud.copies.values():
            if row.status == "creating":
                row.status, row.created_at = "available", at.isoformat()
        assert not any(row.is_incremental for row in env.cloud.copies.values())
        await auto_backup.run_backup_cycle(env.cloud, PROJECT, ROOT, now=at + timedelta(hours=5))
        assert len(env.cloud.copies) == 1
        seen |= set(env.cloud.copies)
    assert len(seen) == 3


async def test_a_resize_works_with_snapshots_present_and_the_schedule_yields(env, monkeypatch):
    monkeypatch.setattr(nova, "get_server", env.cloud.info)
    await protect()
    env.cloud.add_point()
    env.cloud.add_point(copy=True)
    assert (await resize_request(target=BIGGER.id))["status"] == "working"
    config = (await lanes())[0]
    await auto_snapshot.run_snapshot_cycle(env.cloud, PROJECT, ROOT, now=due(config))
    assert env.cloud.created_points == []
    assert (await lanes())[0]["last_error_code"] == "instance_changing"


# --- proof and authorization --------------------------------------------------


async def test_nothing_is_scheduled_for_a_disk_that_is_not_proven(env):
    env.cloud.disks[ROOT].project_id = "somebody-else"
    with pytest.raises(HTTPException, match=CODE + "disk_unproven"):
        await protect()
    plan = await protection.plan(MANAGER, protection.PlanRequest(resident_ids=[RID], snapshot_daily=1, backup_weekly=1))
    assert not plan["fits"] and plan["refused"][0]["error_code"] == CODE + "disk_unproven"
    assert await lanes() == (None, None)


async def test_linked_and_foreign_residents_are_refused(env):
    stranger = {**MANAGER, "domain_id": "another-domain"}
    for call in (protection.detail, protection.turn_off):
        with pytest.raises(HTTPException) as caught:
            await call(stranger, RID)
        assert caught.value.status_code == 404
    assert (await protection.overview(stranger))["residents"] == []
    async with env.factory() as session:
        (await session.get(GpuResidentInstance, RID)).management = "linked"
        await session.commit()
    with pytest.raises(HTTPException, match="gpu_resident_disk_linked"):
        await protect()
    await settle(env)
    assert removal.BOOT not in (await resident(env)).instance_request


async def test_turning_off_keeps_the_points_and_works_without_the_server(env):
    await protect()
    point = env.cloud.add_point()
    env.cloud.live.clear()
    assert (await protection.turn_off(MANAGER, RID))["state"] == "off"
    assert await lanes() == (None, None) and point in env.cloud.points
    async with env.factory() as session:
        actions = [row.action for row in await session.scalars(select(ActivityLog))]
    assert actions == ["volume.resident_protection_set", "volume.resident_protection_off"]


async def test_an_unreadable_cinder_still_shows_the_schedule(env, monkeypatch):
    await protect()

    @asynccontextmanager
    async def down(row):
        raise RuntimeError("cinder")
        yield

    monkeypatch.setattr(gpu_resident, "_resident_connection", down)
    detail = await protection.detail(MANAGER, RID)
    assert detail["state"] == "on" and detail["points_available"] is False


# --- with removal -------------------------------------------------------------


@pytest.mark.parametrize("deletes", [False, True])
async def test_removal_ends_the_schedule(env, deletes):
    await protect()
    env.cloud.add_point()
    await remove(**(confirmed(env) if deletes else {}))
    with pytest.raises(HTTPException, match=CODE + "disk_unproven"):
        await protect()
    await drive(env)
    assert await lanes() == (None, None)
    assert bool(env.cloud.points) is not deletes


# --- HTTP ---------------------------------------------------------------------


async def test_the_endpoints(env):
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[deps.require_domain_manager] = lambda: MANAGER
    app.dependency_overrides[space_deps.require_reservation_space] = lambda: None
    app.dependency_overrides[deps.get_os_conn] = lambda: env.cloud
    body = {"resident_ids": [RID], "snapshot_daily": 3, "backup_weekly": 2}
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        path = "/gpu-reservations/resident-protection"
        assert (await client.post(path + "/plan", json=body)).json()["fits"] is True
        assert (await client.post(path + "/plan", json={"snapshot_daily": 1, "backup_weekly": 1})).status_code == 422
        new = await client.post(path + "/plan", json={"snapshot_daily": 5, "backup_weekly": 0, "new_disk_gb": 16_000})
        assert new.json()["fits"] is False
        assert (await client.put(path, json=body)).status_code == 422  # Without consent.
        assert (await client.put(path, json={**body, "force": True})).json()["results"][0]["error_code"] is None
        listed = (await client.get(path)).json()
        assert listed["residents"][0]["state"] == "on" and listed["window"]["timezone"] == "Asia/Seoul"
        one = f"/gpu-reservations/resident-instances/{RID}/protection"
        assert (await client.get(one)).json()["snapshot"]["keep_daily"] == 3
        assert (await client.delete(one)).json()["state"] == "off"
        assert json.dumps((await client.get(one)).json())
