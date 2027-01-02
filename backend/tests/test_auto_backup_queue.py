"""Quiet hours, one large copy at a time, readable quota failures and the fence against resident changes."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from openstack.exceptions import HttpException

from app.services import auto_backup as ab
from app.services import auto_snapshot, gpu_resident_resize
from tests.test_auto_backup import PROJECT, START, VOLUME, BackupCloud, current, due, save
from tests.test_auto_backup import policy_redis as policy_redis

QUIET = {"start": "23:00", "end": "07:00", "timezone": "Asia/Seoul"}
LIMITS = {"quiet": QUIET, "queue": "resident"}
OTHER = "volume-87654321-b"

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    "hour,quiet", [(13, False), (14, True), (15, True), (21, True), (22, False), (3, False)]
)  # UTC; Korea is nine hours ahead.
async def test_quiet_hours_follow_their_own_time_zone(hour, quiet):
    assert ab.in_quiet_hours({"quiet": QUIET}, datetime(2026, 6, 1, hour, tzinfo=UTC)) is quiet
    assert not ab.in_quiet_hours({}, datetime(2026, 6, 1, hour, tzinfo=UTC))


async def test_a_slot_that_falls_into_quiet_hours_waits_for_their_end(policy_redis):
    cloud = BackupCloud()
    config = await save(schedule_time="18:00", max_weekly=0, max_monthly=0, extra=LIMITS)
    at = due(config)  # 03:00 in Korea
    await ab.run_backup_cycle(cloud, PROJECT, VOLUME, now=at)
    assert cloud.submissions == [] and due(await current()) == at
    await ab.run_backup_cycle(cloud, PROJECT, VOLUME, now=at + timedelta(hours=4))
    assert len(cloud.submissions) == 1
    # An edit in the volume screen, which does not know these limits, keeps them.
    assert (await save(max_daily=1))["quiet"] == QUIET


async def test_two_large_backups_never_run_together(policy_redis):
    clouds = {VOLUME: BackupCloud(), OTHER: BackupCloud()}
    clouds[OTHER].volume = SimpleNamespace(id=OTHER, project_id=PROJECT, status="in-use")
    for volume in clouds:
        config = await ab.enable_auto_backup(PROJECT, volume, now=START, force=True, extra=LIMITS)
    at = due(config)
    for volume in (VOLUME, OTHER):
        await ab.run_backup_cycle(clouds[volume], PROJECT, volume, now=at)
    assert [len(cloud.submissions) for cloud in clouds.values()] == [1, 0]
    assert await ab._waiting(policy_redis, f"{PROJECT}:{OTHER}", config, at)
    assert due(await ab.get_auto_backup_config(PROJECT, OTHER)) == at
    clouds[VOLUME].records["new-backup"].status = "available"
    await ab.run_backup_cycle(clouds[VOLUME], PROJECT, VOLUME, now=at)
    await ab.run_backup_cycle(clouds[OTHER], PROJECT, OTHER, now=at)
    assert [len(cloud.submissions) for cloud in clouds.values()] == [1, 1]


async def test_a_quota_refusal_is_named_in_the_policy(policy_redis):
    cloud = BackupCloud()
    cloud.submit_error = HttpException("VolumeSizeExceedsAvailableQuota", http_status=413)
    config = await save()
    await ab.run_backup_cycle(cloud, PROJECT, VOLUME, now=due(config))
    failed = await current()
    assert (failed["last_status"], failed["last_error_code"]) == ("error", "quota")
    assert "quota" in failed["last_error"]
    assert due(failed) > due(config)  # The schedule goes on.


async def test_a_running_change_of_the_instance_wins_over_a_claimed_slot(policy_redis, monkeypatch):
    cloud = BackupCloud()
    config = await save()

    async def holds(volumes):
        # The claim is already visible to the change that looks for it.
        assert await ab.in_flight(PROJECT, VOLUME, now=due(config))
        return volumes == [VOLUME]

    monkeypatch.setattr(gpu_resident_resize, "holds", holds)
    await ab.run_backup_cycle(cloud, PROJECT, VOLUME, now=due(config))
    assert cloud.submissions == []
    assert (await current())["last_error_code"] == "instance_changing"
    assert not await ab.in_flight(PROJECT, VOLUME, now=due(config))


async def test_in_flight_covers_both_lanes_and_forgets_an_unconfirmed_request(policy_redis, monkeypatch):
    monkeypatch.setattr(auto_snapshot, "_PREFIX", ab._PREFIX + ":snapshots")
    key = f"{auto_snapshot._PREFIX}:active:{PROJECT}:{VOLUME}"
    for status, minutes, expected in (
        ("creating", 600, True),
        ("unknown", 5, True),
        ("unknown", 11, False),
        ("available", 1, False),
    ):
        await policy_redis.set(key, json.dumps({"status": status, "submitted_at": START.isoformat()}))
        assert await ab.in_flight(PROJECT, VOLUME, now=START + timedelta(minutes=minutes)) is expected
