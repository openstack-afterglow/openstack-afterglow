"""Removing a resident keeps its boot disk unless its deletion was confirmed; only that disk is ever deleted."""

import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from openstack.exceptions import HttpException
from sqlalchemy import delete, select

from app.api import deps, space_deps
from app.api.compute import gpu_reservations as routes
from app.models.activity import ActivityLog
from app.models.db import GpuResidentInstance
from app.models.gpu_resident_volume import GpuResidentVolume
from app.models.gpu_vpn import GpuResidentVpn
from app.services import activity, auto_backup, auto_snapshot, gpu_access, gpu_resident, gpu_vpn, nova
from app.services import gpu_reservations as base
from app.services import gpu_resident_removal as removal
from tests.gpu_resident_disk_cloud import LABELS, DiskCloud
from tests.gpu_resident_resize_cloud import DATA, OLD, PROJECT, RID, ROOT, Crash
from tests.test_gpu_resident_resize import DOMAIN, MANAGER
from tests.test_gpu_resident_resize import env as resize_env  # noqa: F401 - fixture

pytestmark = pytest.mark.asyncio


def _raise(error):
    def call(*args, **kwargs):
        raise error

    return call


DOWN = _raise(HttpException("down", http_status=503))


@pytest_asyncio.fixture
async def env(resize_env, monkeypatch):  # noqa: F811
    env = resize_env
    env.cloud = DiskCloud()
    async with env.factory.kw["bind"].begin() as conn:
        await conn.run_sync(GpuResidentVpn.__table__.create)
        await conn.execute(delete(GpuResidentVolume))

    async def call(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(removal, "run_native", call)
    monkeypatch.setattr(nova, "get_server", lambda conn, sid: conn.get_server(sid))
    monkeypatch.setattr(gpu_vpn, "withdrawn", AsyncMock(return_value=True))
    monkeypatch.setattr(gpu_access, "release_floating_ip", AsyncMock())
    monkeypatch.setattr(gpu_resident, "_delete_trust", AsyncMock())
    monkeypatch.setattr(activity, "get_session_factory", lambda: env.factory)
    monkeypatch.setattr(activity, "is_db_available", lambda: True)

    def keep(conn, server, volume, flag):
        assert (server, flag) == (OLD, False)
        conn.write("protect", lambda: setattr(conn.live[server], "keep", True))

    monkeypatch.setattr(nova, "update_volume_attachment_delete_flag", keep)
    return env


async def resident(env):
    async with env.factory() as session:
        return await session.get(GpuResidentInstance, RID)


async def change(env, **fields):
    async with env.factory() as session:
        row = await session.get(GpuResidentInstance, RID)
        for key, value in fields.items():
            setattr(row, key, value)
        await session.commit()


async def tick(env, times=1, seconds=30):
    for _ in range(times):
        env.now += timedelta(seconds=seconds)
        row = await resident(env)
        if row is None:
            return None
        if row.status == "removing":
            await gpu_resident._remove_resident_resources(row, base._clock())
    return await resident(env)


async def drive(env, ticks=200):
    for _ in range(ticks):
        if await tick(env) is None:
            return
    pytest.fail(f"still {(await resident(env)).last_error_code}")


async def remove(**fields):
    body = removal.RemoveResidentRequest(**fields) if fields else None
    return await gpu_resident.remove_resident(MANAGER, RID, body)


def confirmed(env, **changes):
    return {
        "delete_boot_disk": True,
        "confirmation": "lane-a",
        "boot_volume_id": ROOT,
        "snapshot_ids": {row.id for row in env.cloud.points.values() if row.volume_id == ROOT},
        **changes,
    }


async def reports(env):
    async with env.factory() as session:
        return [row.extra for row in await session.scalars(select(ActivityLog))]


async def protect():
    for enable in (auto_snapshot.enable_auto_snapshot, auto_backup.enable_auto_backup):
        await enable(PROJECT, ROOT, force=True)


async def policies():
    return [
        await auto_snapshot.get_auto_snapshot_config(PROJECT, ROOT),
        await auto_backup.get_auto_backup_config(PROJECT, ROOT),
    ]


# --- keeping the disk ---------------------------------------------------------


async def test_the_disk_is_kept_named_and_no_longer_scheduled(env):
    await protect()
    point, copy = env.cloud.add_point(), env.cloud.add_point(copy=True)
    accepted = await remove()  # What an older client sends.
    assert accepted["status"] == "removing" and accepted["removal"]["delete_boot_disk"] is False
    await drive(env)
    disk = env.cloud.disks[ROOT]
    assert disk.name.startswith("lab-gpu-boot-removed-20") and disk.name.endswith(ROOT[:8])
    assert "lab-gpu" in disk.description
    assert disk.labels["afterglow_former_instance"] == "lab-gpu"
    assert disk.labels["afterglow_former_instance_id"] == OLD
    assert disk.labels["afterglow_removed_at"][:4] == str(env.now.year)
    assert (disk.status, disk.project_id) == ("available", PROJECT)
    assert set(env.cloud.points) == {point} and set(env.cloud.copies) == {copy}
    assert await policies() == [None, None]
    assert not env.cloud.live and env.cloud.calls == []
    assert await reports(env) == [{"boot_disk": "kept", "boot_volume_id": ROOT, "boot_volume_name": disk.name}]


async def test_a_disk_that_nova_would_delete_is_protected_first(env):
    env.cloud.live[OLD].keep = False  # Set by an operator, or by an earlier choice.
    await remove()
    await drive(env)
    assert set(env.cloud.disks) == {ROOT, DATA}
    assert env.cloud.events[0] == "protect" and "delete:old" in env.cloud.events


async def test_the_server_stays_when_its_disks_cannot_be_protected(env, monkeypatch):
    env.cloud.live[OLD].keep = False
    monkeypatch.setattr(nova, "update_volume_attachment_delete_flag", lambda *args: None)
    await remove()
    row = await tick(env)
    assert (row.status, row.last_error_code) == ("error", "gpu_resident_disk_not_protected")
    assert OLD in env.cloud.live


async def test_an_unreadable_server_is_not_taken_for_a_removed_one(env, monkeypatch):
    """Before, any Nova failure dropped the row and left the running server behind without an owner."""
    read = nova.get_server
    monkeypatch.setattr(nova, "get_server", DOWN)
    await remove()
    row = await tick(env, 3)
    assert row is not None, "the resident was forgotten"
    assert (row.status, row.last_error_code) == ("removing", removal.RETRYING)
    assert OLD in env.cloud.live
    monkeypatch.setattr(nova, "get_server", read)
    await drive(env)
    assert not env.cloud.live and ROOT in env.cloud.disks


async def test_an_unidentified_boot_disk_is_kept(env):
    env.cloud.disks[ROOT].is_bootable = "false"
    await remove()
    await drive(env)
    assert set(env.cloud.disks) == {ROOT, DATA}
    assert (await reports(env))[0]["boot_disk"] == "unidentified"


async def test_removal_waits_for_a_running_backup(env):
    env.cloud.disks[ROOT].status = "backing-up"
    await remove()
    row = await tick(env, 3)
    assert (row.status, row.last_error_code) == ("removing", removal.BUSY)
    assert OLD in env.cloud.live
    env.cloud.disks[ROOT].status = "in-use"
    await drive(env)
    assert ROOT in env.cloud.disks


async def test_removal_waits_for_a_backup_that_was_just_requested(env):
    from app.services.cache import _get_redis

    redis = await _get_redis()
    key = auto_backup._key("active", PROJECT, ROOT)
    await redis.set(key, json.dumps({"status": "creating", "submitted_at": env.now.isoformat()}))
    await remove()
    assert (await tick(env, 3)).last_error_code == removal.BUSY
    await redis.delete(key)
    await drive(env)


async def test_a_missing_server_leaves_the_recorded_disk(env):
    row = await resident(env)
    await change(env, instance_request={**row.instance_request, removal.BOOT: ROOT})
    env.cloud.delete_server(OLD, force=True)
    assert (await removal.preview(MANAGER, RID))["can_delete_disk"]
    await remove()
    await drive(env)
    assert "removed" in env.cloud.disks[ROOT].name


async def test_a_row_from_the_previous_release_keeps_its_disk(env):
    await change(env, status="removing")
    await drive(env)
    assert "removed" in env.cloud.disks[ROOT].name


# --- deleting the disk --------------------------------------------------------


async def test_a_confirmed_deletion_removes_the_snapshots_and_the_disk_only(env):
    await protect()
    own, foreign = env.cloud.add_point(), env.cloud.add_point(DATA)
    copy = env.cloud.add_point(copy=True)
    shown = await removal.preview(MANAGER, RID)
    assert shown["can_delete_disk"]
    assert shown["boot_volume"] == {"id": ROOT, "name": "lab-gpu-boot-1234", "size_gb": 100}
    assert [row["id"] for row in shown["snapshots"]] == [own]
    assert [row["id"] for row in shown["backups"]] == [copy]
    await remove(**confirmed(env))
    await drive(env)
    assert ROOT not in env.cloud.disks
    assert env.cloud.calls == [("snapshot", own), ("volume", ROOT)]
    assert set(env.cloud.points) == {foreign} and set(env.cloud.copies) == {copy}
    env.cloud.assert_other_disks_kept()
    assert [row["boot_disk"] for row in await reports(env)] == ["deleted"]
    assert await policies() == [None, None]


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"confirmation": None}, "gpu_resident_removal_confirmation"),
        ({"confirmation": "Lane-a"}, "gpu_resident_removal_confirmation"),
        ({"boot_volume_id": DATA}, removal.CHANGED),
        ({"boot_volume_id": None}, removal.CHANGED),
        ({"snapshot_ids": set()}, removal.CHANGED),
        ({"snapshot_ids": {"other"}}, removal.CHANGED),
    ],
)
async def test_a_deletion_that_does_not_match_what_exists_is_refused(env, changes, code):
    env.cloud.add_point()
    with pytest.raises(HTTPException) as caught:
        await remove(**confirmed(env, **changes))
    assert (caught.value.status_code, caught.value.detail) == (409, code)
    assert (await resident(env)).status == "ready" and env.cloud.events == []


@pytest.mark.parametrize("wrong", ["project", "attached-elsewhere", "image", "multiattach", "two-roots", "borrowed"])
async def test_a_disk_that_is_not_proven_to_be_this_boot_disk_cannot_be_chosen(env, monkeypatch, wrong):
    disk = env.cloud.disks[ROOT]
    if wrong == "project":
        disk.project_id = "another-project"
    elif wrong == "attached-elsewhere":
        disk.attachments = [{"server_id": "other", "volume_id": ROOT}, *disk.attachments]
    elif wrong == "image":
        setattr(disk, "volume_image_" + LABELS, {"image_id": "image-2"})
    elif wrong == "multiattach":
        disk.is_multiattach = True
    elif wrong == "two-roots":
        monkeypatch.setattr(removal, "ROOT_DEVICES", {"/dev/vda", "/dev/vdb"})
    else:
        monkeypatch.setattr(removal, "is_data_volume", AsyncMock(return_value=True))
    assert (await removal.preview(MANAGER, RID))["can_delete_disk"] is False
    with pytest.raises(HTTPException, match=removal.UNPROVEN):
        await remove(**confirmed(env))
    assert (await resident(env)).status == "ready"


async def test_a_resident_data_volume_is_recognised(env):
    now = base._db_time(env.now)
    async with env.factory() as session:
        session.add(
            GpuResidentVolume(
                id=str(uuid4()),
                resident_id=RID,
                domain_id=DOMAIN,
                project_id=PROJECT,
                user_id="alice",
                access_user="alice",
                name="data",
                size_gb=500,
                volume_id=DATA,
                fs_uuid=str(uuid4()),
                mount_path="/mnt",
                operation="create",
                step="mounted",
                status="ready",
                created_at=now,
                updated_at=now,
                step_at=now,
            )
        )
        await session.commit()
        assert await removal.is_data_volume(session, DATA)
        assert not await removal.is_data_volume(session, ROOT)
    # And a resident with data volumes cannot be removed at all.
    with pytest.raises(HTTPException, match="gpu_resident_has_volumes"):
        await remove(**confirmed(env))


async def test_linked_instances_never_offer_or_accept_the_option(env):
    await change(env, management="linked")
    shown = await removal.preview(MANAGER, RID)
    assert (shown["can_delete_disk"], shown["boot_volume"]) == (False, None)
    with pytest.raises(HTTPException) as caught:
        await remove(**confirmed(env))
    assert (caught.value.status_code, caught.value.detail) == (422, "gpu_resident_disk_linked")
    await remove()
    await drive(env)
    assert OLD in env.cloud.live and env.cloud.events == []


async def test_a_server_whose_disk_no_longer_matches_is_not_deleted(env):
    await remove(**confirmed(env))
    row = await resident(env)
    # As if the disk had been swapped between the confirmation and the worker.
    swapped = {**row.instance_request["removal"], "volume_id": DATA}
    await change(env, instance_request={**row.instance_request, "removal": swapped})
    row = await tick(env)
    assert (row.status, row.last_error_code) == ("error", removal.UNPROVEN)
    assert OLD in env.cloud.live and set(env.cloud.disks) == {ROOT, DATA}
    # The manager can still remove the instance and keep the disk.
    await remove()
    await drive(env)
    assert set(env.cloud.disks) == {ROOT, DATA} and "removed" in env.cloud.disks[ROOT].name


async def test_a_snapshot_that_nobody_agreed_to_delete_stops_the_deletion(env):
    await remove(**confirmed(env))
    point = env.cloud.add_point(name="before-upgrade")
    row = await tick(env, 2)
    assert (row.status, row.last_error_code) == ("error", "gpu_resident_disk_snapshots_changed")
    assert point in env.cloud.points and ROOT in env.cloud.disks
    # The server is gone, but its disk is still proven: confirm again with the snapshot.
    assert [item["id"] for item in (await removal.preview(MANAGER, RID))["snapshots"]] == [point]
    await remove(**confirmed(env))
    await drive(env)
    assert ROOT not in env.cloud.disks


async def test_a_scheduled_snapshot_added_meanwhile_goes_with_the_disk(env):
    await remove(**confirmed(env))
    env.cloud.add_point(
        name=f"afterglow_auto_snapshot_{PROJECT}_{ROOT}_daily_20260601T030000Z",
        labels={
            "afterglow_policy_kind": "auto_snapshot",
            "afterglow_project_id": PROJECT,
            "afterglow_volume_id": ROOT,
            "afterglow_tier": "daily",
            "afterglow_revision": "r",
            "afterglow_slot": f"afterglow:auto_snapshot:slot:{PROJECT}:{ROOT}:2026-06-01T03:00:00+00:00",
        },
    )
    await drive(env)
    assert not env.cloud.points and ROOT not in env.cloud.disks


@pytest.mark.parametrize("stuck", ["snapshot", "volume"])
async def test_a_disk_that_cinder_keeps_is_shown_and_retried_never_reported_as_deleted(env, stuck):
    point = env.cloud.add_point()
    env.cloud.stuck = {point if stuck == "snapshot" else ROOT}
    await remove(**confirmed(env))
    assert (await tick(env)).last_error_code == removal.PENDING
    row = await tick(env, 120, seconds=60)
    assert (row.status, row.last_error_code) == ("removing", removal.FAILED)
    assert ROOT in env.cloud.disks and await reports(env) == []
    assert 5 < len(env.cloud.calls) < 15  # Two hours: it slows down and goes on.
    env.cloud.stuck = set()
    await drive(env)
    assert ROOT not in env.cloud.disks


async def test_a_cinder_outage_is_survived(env):
    await remove(**confirmed(env))
    env.cloud.get_volume = DOWN
    row = await tick(env, 5)
    assert (row.status, row.last_error_code) == ("removing", removal.RETRYING)
    assert OLD in env.cloud.live
    del env.cloud.get_volume
    await drive(env)
    assert ROOT not in env.cloud.disks


async def test_the_choice_can_go_back_to_keeping_until_the_deletion_was_sent(env):
    env.cloud.stuck = {env.cloud.add_point()}
    await remove(**confirmed(env))
    await tick(env, 2)
    assert (await remove())["removal"]["delete_boot_disk"] is False
    await drive(env)
    assert "removed" in env.cloud.disks[ROOT].name


async def test_a_sent_disk_deletion_is_not_reported_as_kept(env):
    env.cloud.stuck = {ROOT}
    await remove(**confirmed(env))
    await tick(env, 2)
    assert (await remove())["removal"]["delete_boot_disk"] is True


@pytest.mark.parametrize("before", [True, False], ids=["before", "after"])
@pytest.mark.parametrize("deletes", [True, False], ids=["delete", "keep"])
async def test_a_crash_at_any_provider_write_ends_the_same(env, deletes, before):
    env.cloud.live[OLD].keep = False
    env.cloud.add_point()
    writes = {"protect", "delete:old", *(["delete:snapshot", "delete:volume"] if deletes else ["label", "rename"])}
    await remove(**(confirmed(env) if deletes else {}))
    env.cloud.kill, env.cloud.kill_before = set(writes), before
    crashes = 0
    while await resident(env):
        try:
            await drive(env)
        except Crash:
            crashes += 1
            assert (await resident(env)).status == "removing"
            assert await reports(env) == []
    assert crashes == len(writes)
    assert (ROOT in env.cloud.disks) is not deletes
    assert set(env.cloud.events) == writes
    env.cloud.assert_other_disks_kept()


# --- HTTP ---------------------------------------------------------------------


async def test_the_endpoint_accepts_no_body_and_refuses_a_loose_one(env):
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[deps.require_domain_manager] = lambda: MANAGER
    app.dependency_overrides[space_deps.require_reservation_space] = lambda: None
    path = f"/gpu-reservations/resident-instances/{RID}"
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        shown = (await client.get(path + "/removal")).json()
        assert shown["boot_volume"]["id"] == ROOT and shown["project_id"] == PROJECT
        for body in ({"delete_boot_disk": "true"}, {"delete_boot_disk": 1}, {"delete_disk": True}):
            assert (await client.request("DELETE", path, json=body)).status_code == 422
        assert (await resident(env)).status == "ready"
        response = await client.delete(path)
        assert response.status_code == 200 and response.json()["removal"]["delete_boot_disk"] is False


# --- deleting a linked instance -------------------------------------------------


@pytest_asyncio.fixture
async def linked(env, monkeypatch):
    """Somebody's own instance: no label of ours, linked with the delegation of another manager."""
    await change(env, management="linked", ssh_user="ops")
    server = env.cloud.live[OLD]
    labels = getattr(server, LABELS_OF)
    labels.pop(removal.native.RESIDENT)
    server.image, server.image_id = SimpleNamespace(id=None), None
    env.trusts = AsyncMock(return_value="trust-2")
    monkeypatch.setattr(gpu_resident, "_create_trust", env.trusts)
    return env


LABELS_OF = "meta" + "data"


OWNER = {**MANAGER, "project_id": PROJECT}


async def erase(env, who=OWNER, **fields):
    body = removal.DeleteInstanceRequest(**{"confirmation": "lane-a", **fields})
    return await removal.delete(env.cloud, who, RID, body)


@pytest.mark.parametrize("delete_boot_disk", [False, True])
async def test_a_linked_instance_only_offers_disconnect(linked, delete_boot_disk):
    shown = await removal.preview(OWNER, RID)
    assert not shown["can_delete_instance"] and not shown["can_delete_disk"]
    with pytest.raises(HTTPException, match="gpu_resident_external_unsupported"):
        await erase(linked, delete_boot_disk=delete_boot_disk, boot_volume_id=ROOT)
    assert (await resident(linked)).status == "ready"
    assert linked.trusts.await_count == 0 and not linked.cloud.events
    assert OLD in linked.cloud.live and set(linked.cloud.disks) == {ROOT, DATA}


async def test_older_clients_only_unlink(linked):
    with pytest.raises(HTTPException) as caught:
        await remove(**confirmed(linked))
    assert (caught.value.status_code, caught.value.detail) == (422, "gpu_resident_disk_linked")
    accepted = await remove()
    assert accepted["removal"] is None
    with pytest.raises(HTTPException, match="gpu_resident_external_unsupported"):
        await erase(linked)
    await drive(linked)
    assert OLD in linked.cloud.live and set(linked.cloud.disks) == {ROOT, DATA}
    assert linked.cloud.events == []


async def test_the_new_action_deletes_a_managed_instance_like_before(env):
    accepted = await erase(env)
    assert accepted["removal"]["delete_boot_disk"] is False
    await drive(env)
    assert not env.cloud.live and ROOT in env.cloud.disks
