"""Resident GPU instances never expire by default; other instances keep their rules."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.models.instance_usage import UsageScheduleExtension, UsageScheduleRequest, UsageScheduleUpdate
from app.services import gpu_resident, gpu_resident_expiry, gpu_resident_resize, mail_resource_notifications
from app.services import instance_usage as usage
from app.services import instance_usage_governance as governance
from app.services import instance_usage_scheduler as scheduler
from tests.test_gpu_resident import _seed_resident, store  # noqa: F401
from tests.test_instance_usage_scheduler import NOW, PROJECT, SERVER, Native, Redis, adoption_settings  # noqa: F401

CREATED = NOW - timedelta(days=5)
FLAVOR = {"vcpus": 12}


def _legacy(**changes):
    """What 1.58.8 wrote for a resident instance: one calendar month, warning only."""
    data = usage.creation_metadata(
        FLAVOR,
        UsageScheduleRequest.model_construct(
            expires_at=usage.calendar_month_after(CREATED),
            expiry_action="warn",
            delete_volumes=False,
            reason=gpu_resident_expiry.REASON,
        ),
        now=CREATED,
    )
    data[usage.METADATA_PREFIX + "source"] = "gpu-reservation"
    return {**data, **{usage.METADATA_PREFIX + key: value for key, value in changes.items()}}


class Cloud(Native):
    """One Nova server whose owned labels the real services read and write."""

    def __init__(self, labels):
        super().__init__(schedule=False)
        self.server["metadata"].update(labels)
        self._afterglow_project_id = PROJECT
        self._afterglow_authenticated_project_id = PROJECT


@pytest.fixture
def redis(monkeypatch):
    client = Redis()

    async def shared():
        return client

    monkeypatch.setattr(usage, "_get_redis", shared)
    monkeypatch.setattr(gpu_resident_expiry, "invalidate", AsyncMock())
    monkeypatch.setattr(governance, "close_deleted_instance_requests", AsyncMock(return_value=0))
    return client


async def _resident(factory, monkeypatch, **fields):
    from tests import test_gpu_resident

    monkeypatch.setattr(test_gpu_resident, "PROJECT", PROJECT)
    return await _seed_resident(factory, instance_id=SERVER, **fields)


def _label(row):
    return {"afterglow_gpu_resident_id": row.resident_id}


def test_a_resident_is_created_without_expiry_and_ordinary_requests_keep_one_month():
    data, intent = usage.prepare_user_creation(FLAVOR, gpu_resident._resident_usage_schedule(), now=NOW)
    usage.require_creation_schedule_current(data, now=NOW + timedelta(days=900))
    server = {"id": SERVER, "metadata": data}
    schedule = usage.parse_schedule(server)
    assert intent is None and schedule.expires_at is None and schedule.source == "gpu-reservation"
    assert usage.inventory_expiry(server) is None and usage.inventory_never_expires(server)
    usage.require_resume_schedule(server, now=NOW + timedelta(days=900))
    assert not gpu_resident_expiry.is_default(server)

    ordinary, _ = usage.prepare_user_creation(FLAVOR, UsageScheduleRequest(), now=NOW)
    server = {"id": SERVER, "metadata": ordinary}
    assert usage.inventory_expiry(server) == usage.calendar_month_after(NOW).isoformat()
    assert not usage.inventory_never_expires(server)
    assert not usage.inventory_never_expires({"id": SERVER, "metadata": {}})


@pytest.mark.parametrize("changes", [{"action": "shelve"}, {"action": "delete"}, {"source": "created"}])
def test_the_marker_is_an_ordinary_date_for_every_other_schedule(changes):
    data = {**_legacy(expires_at=usage.NEVER), **{usage.METADATA_PREFIX + k: v for k, v in changes.items()}}
    server = {"id": SERVER, "metadata": data}
    assert usage.parse_schedule(server).expires_at == usage.NEVER
    assert not usage.inventory_never_expires(server)


async def test_the_default_is_removed_once_and_only_from_the_registered_instance(store, redis, monkeypatch):  # noqa: F811
    row = await _resident(store, monkeypatch)
    cloud = Cloud({**_legacy(), **_label(row)})
    before = dict(cloud.server["metadata"])

    for _ in range(3):
        await gpu_resident_expiry.remove_default(cloud, row, cloud.get_server(SERVER))

    assert len(cloud.metadata_writes) == 1
    after = cloud.server["metadata"]
    assert usage.parse_schedule(cloud.server).expires_at is None
    changed = {key for key in after if after[key] != before.get(key)}
    assert changed == {usage.METADATA_PREFIX + key for key in ("expires_at", "revision", "last_error")}
    governance.close_deleted_instance_requests.assert_awaited_once_with(cloud, PROJECT, SERVER, status="stale")


async def test_a_reached_default_and_a_removed_schedule_are_corrected(store, redis, monkeypatch):  # noqa: F811
    row = await _resident(store, monkeypatch)
    for labels in (_legacy(state="complete"), {}):
        cloud = Cloud({**labels, **_label(row)})
        await gpu_resident_expiry.remove_default(cloud, row, cloud.get_server(SERVER))
        schedule = usage.parse_schedule(cloud.server)
        assert (schedule.expires_at, schedule.state, schedule.expiry_action) == (None, "active", "warn")


@pytest.mark.parametrize(
    "changes",
    [
        {"expires_at": (NOW + timedelta(days=3)).isoformat()},
        {"action": "shelve"},
        {"reason": "Chosen by an administrator"},
        {"extended_at": NOW.isoformat(), "extended_by": "admin-1"},
        {"source": "created"},
        {"source": "adopted"},
    ],
)
async def test_a_chosen_schedule_is_never_overwritten(store, redis, monkeypatch, changes):  # noqa: F811
    row = await _resident(store, monkeypatch)
    cloud = Cloud({**_legacy(**changes), **_label(row)})
    await gpu_resident_expiry.remove_default(cloud, row, cloud.get_server(SERVER))
    assert cloud.metadata_writes == []


@pytest.mark.parametrize("case", ["linked", "other_label", "other_server", "other_project", "removing", "resizing"])
async def test_an_unproven_or_linked_instance_is_left_alone(store, redis, monkeypatch, case):  # noqa: F811
    row = await _resident(
        store,
        monkeypatch,
        management="linked" if case == "linked" else "managed",
        status="removing" if case == "removing" else "ready",
    )
    cloud = Cloud({**_legacy(), **_label(row)})
    if case == "other_label":
        cloud.server["metadata"]["afterglow_gpu_resident_id"] = "0" * 36
    elif case == "resizing":
        monkeypatch.setattr(gpu_resident_resize, "changing", AsyncMock(return_value=True))
    elif case in {"other_server", "other_project"}:
        async with store() as session:
            stored = await session.get(type(row), row.resident_id)
            setattr(stored, "instance_id" if case == "other_server" else "project_id", "another")
            await session.commit()
    await gpu_resident_expiry.remove_default(cloud, row, cloud.get_server(SERVER))
    assert cloud.metadata_writes == []


async def test_a_failed_correction_is_retried_and_never_blocks_the_worker(store, redis, monkeypatch):  # noqa: F811
    row = await _resident(store, monkeypatch)
    cloud = Cloud({**_legacy(), **_label(row)})
    write = cloud.set_server_metadata
    cloud.set_server_metadata = lambda *_args, **_kwargs: (_ for _ in ()).throw(ConnectionError("Nova is away"))
    await gpu_resident_expiry.remove_default(cloud, row, cloud.get_server(SERVER))
    assert gpu_resident_expiry.is_default(cloud.server)
    cloud.set_server_metadata = write
    await gpu_resident_expiry.remove_default(cloud, row, cloud.get_server(SERVER))
    assert usage.parse_schedule(cloud.server).expires_at is None


async def test_the_scheduler_corrects_a_due_resident_and_ignores_it_afterwards(store, monkeypatch, redis):  # noqa: F811
    row = await _resident(store, monkeypatch, status="error")
    cloud = Cloud({**_legacy(), **_label(row)})
    later = NOW + timedelta(days=400)
    assert scheduler._census(cloud, later) == [f"{PROJECT}:{SERVER}"]
    await scheduler._cycle(cloud, PROJECT, SERVER, later, redis)
    assert usage.parse_schedule(cloud.server).expires_at is None
    assert scheduler._census(cloud, later) == []
    await scheduler._cycle(cloud, PROJECT, SERVER, later, redis)
    assert cloud.actions == [] and len(cloud.metadata_writes) == 1


async def test_a_linked_instance_keeps_ordinary_enrollment_and_expiry(store, monkeypatch, redis):  # noqa: F811
    await _resident(store, monkeypatch, management="linked")
    cloud = Cloud({})
    await scheduler._cycle(cloud, PROJECT, SERVER, NOW, redis)
    schedule = usage.parse_schedule(cloud.server)
    assert (schedule.source, schedule.expiry_action) == ("adopted", "shelve")
    assert schedule.expires_at == usage.calendar_month_after(NOW).isoformat()


async def test_an_administrator_sets_an_expiry_that_stays(store, redis, monkeypatch):  # noqa: F811
    row = await _resident(store, monkeypatch)
    data = usage.creation_metadata(FLAVOR, gpu_resident._resident_usage_schedule(), now=CREATED)
    cloud = Cloud({**data, **_label(row)})
    revision = usage.parse_schedule(cloud.server).revision
    # Even the exact date an earlier release would have filled in is a choice now.
    chosen = usage.calendar_month_after(CREATED)

    with pytest.raises(HTTPException) as extension:
        await usage.extend_schedule(
            cloud,
            cloud.server,
            UsageScheduleExtension(expires_at=chosen, reason="more", revision=revision),
            user_id="user-1",
            now=NOW,
        )
    assert extension.value.status_code == 409
    with pytest.raises(HTTPException) as action:
        await usage.update_schedule(
            cloud,
            cloud.server,
            UsageScheduleUpdate(expiry_action="shelve", revision=revision),
            user_id="admin-1",
            now=NOW,
        )
    assert action.value.status_code == 422
    assert cloud.metadata_writes == []

    schedule = await usage.update_schedule(
        cloud, cloud.server, UsageScheduleUpdate(expires_at=chosen, revision=revision), user_id="admin-1", now=NOW
    )
    assert (schedule.expires_at, schedule.extended_by) == (chosen.isoformat(), "admin-1")
    assert scheduler._census(cloud, chosen) == [f"{PROJECT}:{SERVER}"]
    await gpu_resident_expiry.remove_default(cloud, row, cloud.get_server(SERVER))
    assert usage.parse_schedule(cloud.server).expires_at == chosen.isoformat()


def test_no_expiry_never_produces_a_reminder_mail():
    data = usage.creation_metadata(FLAVOR, gpu_resident._resident_usage_schedule(), now=CREATED)
    schedule = usage.parse_schedule({"id": SERVER, "metadata": data})
    assert mail_resource_notifications._urgency(schedule, datetime(2099, 1, 1, tzinfo=UTC)) is None


async def test_the_worker_corrects_a_ready_instance_while_maintaining_it(store, monkeypatch):  # noqa: F811
    row = await _resident(store, monkeypatch)
    correct = AsyncMock()
    monkeypatch.setattr(gpu_resident.gpu_resident_expiry, "remove_default", correct)
    server = SimpleNamespace(id=SERVER, project_id=PROJECT, status="ERROR", metadata=_label(row))
    monkeypatch.setattr(gpu_resident.nova, "get_server", lambda conn, server_id: server)
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def connection(_row):
        yield "conn"

    monkeypatch.setattr(gpu_resident, "_resident_connection", connection)
    await gpu_resident._maintain_resident(row, NOW)
    correct.assert_awaited_once_with("conn", row, server)
