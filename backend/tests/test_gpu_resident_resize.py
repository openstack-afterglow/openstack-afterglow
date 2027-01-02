"""Changing the vCPU and memory of a resident GPU instance, including a crash at every write."""

import sqlite3
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from unittest.mock import call as expected_call
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import Body, Depends, FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from openstack.exceptions import HttpException
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.compute import gpu_resident_resize as routes
from app.models.activity import ActivityLog
from app.models.db import GpuReservation, GpuReservationDomainSettings, GpuResidentInstance
from app.models.gpu_package_request import GpuPackageRepositoryAnalysis, GpuPackageRequest, GpuResidentPackageInventory
from app.models.gpu_resident_package import GpuResidentPackageOperation
from app.models.gpu_resident_resize import GpuResidentResize as Resize
from app.models.gpu_resident_volume import GpuResidentVolume as Volume
from app.models.gpu_resident_volume import GpuResidentVolumeLoan as Loan
from app.models.gpu_shared_volume import GpuSharedVolume, GpuSharedVolumeMember, GpuSharedVolumeNode
from app.models.instance_usage_governance import InstanceUsageExtensionRequest as Extension
from app.services import (
    flavor_automation_policy,
    flavor_capacity,
    flavor_eligibility,
    gpu_resident,
    gpu_resident_ssh,
    gpu_resident_volumes,
    mail_delivery,
    nova,
)
from app.services import gpu_reservations as base
from app.services import gpu_resident_resize as resize
from app.services import gpu_resident_resize_guest as guest
from app.services import gpu_resident_resize_native as native
from app.services import gpu_resident_resize_worker as worker
from tests.gpu_resident_resize_cloud import (
    BIGGER,
    CURRENT,
    DATA,
    FIP,
    GPU,
    MAC,
    OLD,
    PORT,
    PROJECT,
    RID,
    ROOT,
    SMALLER,
    Cloud,
    Crash,
    flavor,
)

DOMAIN = "domain-1"
MANAGER = {"domain_id": DOMAIN, "project_id": "manager-project", "user_id": "manager"}
NOW = datetime.now(UTC)
CODE = "gpu_resident_resize_"


def _raise(error):
    def call(*args, **kwargs):
        raise error

    return call


@pytest_asyncio.fixture
async def env(monkeypatch, tmp_path):
    path = tmp_path / "resize.sqlite"
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    async with engine.begin() as conn:
        for model in (
            GpuReservation,
            GpuReservationDomainSettings,
            GpuResidentInstance,
            Volume,
            Loan,
            GpuSharedVolumeNode,
            GpuSharedVolume,
            GpuSharedVolumeMember,
            Resize,
            GpuResidentPackageOperation,
            GpuResidentPackageInventory,
            GpuPackageRepositoryAnalysis,
            GpuPackageRequest,
            ActivityLog,
            Extension,
        ):
            await conn.run_sync(model.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    state = SimpleNamespace(
        cloud=Cloud(), factory=factory, path=path, now=NOW, mails=[], quota=None, capacity="available"
    )

    # A slow run must not reach the end of a booking: only ``env.now`` moves the clock.
    clock = base._clock
    monkeypatch.setattr(base, "_clock", lambda now=None: clock(now or state.now))

    def number(mapper, connection, target):  # SQLite numbers INTEGER keys only, not BIGINT.
        target.id = target.id or uuid4().int >> 80

    event.listen(ActivityLog, "before_insert", number)

    @asynccontextmanager
    async def connection(resident):
        if not resident.trust_id:
            raise gpu_resident.ResidentDelegationMissing
        yield state.cloud

    async def call(function, *args, **kwargs):
        return function(*args, **kwargs)

    async def prepare(resident):
        assert state.cloud.live[OLD].status == "ACTIVE"
        state.cloud.guest_prepared = state.cloud.guest_code == 0
        return state.cloud.guest_code

    async def verify(resident, mounts):
        assert mounts == ["/mnt/afterglow/alice/data"]
        assert state.cloud.guest_prepared, "cloud-init would run again"
        if state.cloud.unreachable:
            raise gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
        return state.cloud.mount_code

    async def eligible(conn, project, target, *, current_flavor):
        assert current_flavor.id in {server.flavor_id for server in state.cloud.live.values()}
        if state.quota:
            raise state.quota

    async def evaluate(conn, project, flavors, *, current_flavor):
        return [
            item.model_copy(update={"eligibility": SimpleNamespace(selectable=item.id != SMALLER.id, blockers=[])})
            for item in flavors
        ]

    async def capacities(flavors, *, project_id, availability_zone, fresh):
        assert (project_id, availability_zone, fresh) == (PROJECT, "nova", True)
        return {item.id: SimpleNamespace(status=state.capacity) for item in flavors}

    async def mail(*, user_id, project_id, event_key, subject, body):
        state.mails.append((user_id, event_key.split(":")[2], body))

    async def profile(conn, project, flavor_id, domain, *, native_flavor):
        return None, native_flavor, {"name": "h100"}, "CUSTOM_H100", 1, "a" * 64, None, None

    monkeypatch.setattr(base, "get_session_factory", lambda: factory)
    monkeypatch.setattr(base, "is_db_available", lambda: True)
    monkeypatch.setattr(base, "_lock_profiles", AsyncMock())
    monkeypatch.setattr(base, "_verify_project_writer", AsyncMock(return_value={"roles": ["member"]}))
    monkeypatch.setattr(base, "_verify_project_domain", AsyncMock())
    monkeypatch.setattr(base, "_profile_for_flavor", profile)
    monkeypatch.setattr(gpu_resident, "_resident_connection", connection)
    for module in (resize, worker, gpu_resident):
        monkeypatch.setattr(module, "run_native", call)
    monkeypatch.setattr(nova, "get_server", lambda conn, sid: state.cloud.info(conn, sid))
    monkeypatch.setattr(nova, "list_flavors", lambda conn: conn.catalog)
    monkeypatch.setattr(
        nova, "find_project_flavor", lambda conn, wanted: next((i for i in conn.catalog if i.id == wanted), None)
    )
    monkeypatch.setattr(flavor_eligibility, "require_flavor_eligible", eligible)
    monkeypatch.setattr(flavor_eligibility, "evaluate_project_flavors", evaluate)
    monkeypatch.setattr(flavor_capacity, "evaluate_flavor_capacities", capacities)
    monkeypatch.setattr(flavor_automation_policy, "load_policy", AsyncMock(return_value={"gpu_profiles": []}))
    monkeypatch.setattr(native, "same_host_capacity", lambda *args: False)
    monkeypatch.setattr(guest, "prepare", prepare)
    monkeypatch.setattr(guest, "verify", verify)
    monkeypatch.setattr(mail_delivery, "enqueue_notification", mail)
    monkeypatch.setattr(worker, "invalidate", AsyncMock())
    monkeypatch.setattr(worker.cache_invalidation, "invalidate_mutation_count", AsyncMock())
    now = base._db_time(NOW)
    async with factory() as session:
        session.add(
            GpuResidentInstance(
                resident_id=RID,
                domain_id=DOMAIN,
                project_id=PROJECT,
                created_by="manager",
                name="lane-a",
                gpu_profile="h100",
                resource_class="CUSTOM_H100",
                gpu_count=1,
                profile_fingerprint="a" * 64,
                instance_request={
                    "instance_name": "lab-gpu",
                    "flavor_id": CURRENT.id,
                    "image_id": "image-1",
                    "boot_volume_size_gb": 100,
                },
                status="ready",
                instance_id=OLD,
                floating_ip="203.0.113.7",
                fixed_ip="10.0.0.5",
                management="managed",
                ssh_user="agm_1",
                ssh_host_key="ssh-ed25519 AAAA",
                trust_id="trust-1",
            )
        )
        session.add(
            Volume(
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
                mount_path="/mnt/afterglow/alice/data",
                operation="create",
                step="mounted",
                status="ready",
                revision=1,
                created_at=now,
                updated_at=now,
                step_at=now,
            )
        )
        await session.commit()
    yield state
    event.remove(ActivityLog, "before_insert", number)
    await engine.dispose()


async def book(env, *, status="active", start=-1.0, hours=4.0, user="alice", **extra):
    values = {
        "reservation_id": str(uuid4()),
        "domain_id": DOMAIN,
        "project_id": "booking-project",
        "user_id": user,
        "gpu_profile": "h100",
        "resource_class": "CUSTOM_H100",
        "profile_fingerprint": "a" * 64,
        "gpu_count": 1,
        "starts_at": base._db_time(NOW + timedelta(hours=start)),
        "ends_at": base._db_time(NOW + timedelta(hours=start + hours)),
        "status": status,
        "instance_request": {"resident_id": RID},
        "revision": "b" * 32,
        "mode": "resident",
        "resident_id": RID,
        "access_user": user,
        "ssh_public_key": "ssh-ed25519 AAAA",
        "instance_id": OLD if status == "active" else None,
        "floating_ip": "203.0.113.7",
        **extra,
    }
    async with env.factory() as session:
        session.add(GpuReservation(**values))
        await session.commit()
    return values["reservation_id"]


async def request(*affected, target=BIGGER.id, confirmation="lab-gpu"):
    body = resize.ResizeRequest(flavor_id=target, confirmation=confirmation, affected_ids=set(affected))
    return await resize.start(MANAGER, RID, body)


async def read(env, model=Resize, key=RID):
    async with env.factory() as session:
        return await session.get(model, key)


async def activities(env):
    async with env.factory() as session:
        return list(await session.scalars(select(ActivityLog)))


async def drive(env, *, until=None, ticks=400):
    """Run the worker every 30 seconds until the change ends or reaches a step."""
    for _ in range(ticks):
        row = await read(env)
        if row.result or row.step == until:
            return row
        env.now += timedelta(seconds=30)
        await worker.tick(now=env.now)
    pytest.fail(f"still at {row.step}")


async def step_to(env, step):
    """Like ``drive``, but stop inside a tick, directly before the first request of ``step``."""
    save = worker._save

    class Reached(BaseException):
        pass

    async def stop(row, now, name=None, **facts):
        await save(row, now, name, **facts)
        if name == step:
            raise Reached

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(worker, "_save", stop)
        with pytest.raises(Reached):
            await drive(env)
    return await read(env)


# --- the change itself --------------------------------------------------------


@pytest.mark.parametrize("target", [BIGGER.id, SMALLER.id])
async def test_moves_the_resident_to_a_new_server_in_a_fixed_order(env, target):
    booking = await book(env)
    done = await book(env, status="completed", start=-9, user="bob", instance_id=OLD, resource_released_at=NOW)
    async with env.factory() as session:
        for status in ("pending", "uncertain", "approved"):
            session.add(
                Extension(
                    id=uuid4().hex,
                    cloud_id="c" * 64,
                    domain_id=DOMAIN,
                    project_id=PROJECT,
                    instance_id=OLD,
                    requested_by="alice",
                    expires_at=NOW,
                    reason="r",
                    schedule_revision="1" * 32,
                    policy_revision="1" * 32,
                    revision="1" * 32,
                    approval="domain",
                    status=status,
                )
            )
        await session.commit()
    accepted = await request(booking, target=target)
    assert (accepted["status"], accepted["step"]) == ("working", "preflight")
    resident = await read(env, GpuResidentInstance)
    assert (resident.status, resident.instance_id) == ("resizing", None)
    assert (await read(env, GpuReservation, booking)).last_error_code == resize.BOOKING_NOTICE

    row = await drive(env)
    assert (row.result, row.error_code) == ("succeeded", None)
    assert env.cloud.events == ["stop", "port:unbind", "delete:old", "create"]
    env.cloud.assert_kept()
    (server,) = env.cloud.live.values()
    assert server.flavor_id == target and server.id != OLD
    resident = await read(env, GpuResidentInstance)
    assert (resident.status, resident.instance_id, resident.floating_ip) == ("ready", server.id, "203.0.113.7")
    assert (resident.instance_request["flavor_id"], resident.ssh_host_key) == (target, "ssh-ed25519 AAAA")
    moved = await read(env, GpuReservation, booking)
    assert (moved.status, moved.instance_id, moved.last_error_code) == ("active", server.id, None)
    assert (await read(env, GpuReservation, done)).instance_id == OLD
    async with env.factory() as session:
        extensions = {item.status: item.instance_id for item in await session.scalars(select(Extension))}
    assert extensions == {"pending": server.id, "uncertain": server.id, "approved": OLD}
    (activity,) = await activities(env)
    assert (activity.status, activity.resource_id, activity.user_id) == ("success", server.id, "manager")
    assert [(user, name) for user, name, _ in env.mails] == [("alice", "started"), ("alice", "succeeded")]
    # The next change starts from the new server.
    assert (await request(booking, target=CURRENT.id))["previous"]["name"] == target


async def test_every_step_is_recorded_before_the_request_it_describes(env, monkeypatch):
    seen, write = [], env.cloud.write

    def observe(name, change):
        with sqlite3.connect(env.path) as conn:
            seen.append((name, conn.execute("SELECT step FROM gpu_resident_resizes").fetchone()[0]))
        return write(name, change)

    monkeypatch.setattr(env.cloud, "write", observe)
    await request()
    await drive(env)
    assert seen == [("stop", "stop"), ("port:unbind", "release"), ("delete:old", "deleting"), ("create", "creating")]


SCENARIOS = {
    "direct": ("succeeded", ["stop", "port:unbind", "delete:old", "create"]),
    # The new server fails: remove it and create the old flavor.
    "restore": (
        "restored",
        ["stop", "port:unbind", "delete:old", "create", "port:unbind", "delete:new", "create"],
    ),
    # Nothing is deleted yet: give the port back and start the same server.
    "resume": ("failed", ["stop", "port:unbind", "port:bind", "start"]),
}


def prepare_scenario(env, monkeypatch, scenario):
    if scenario == "restore":
        env.cloud.outcomes[BIGGER.id] = "ERROR"
    elif scenario == "resume":
        monkeypatch.setattr(native, "assert_deletable", _raise(native.Unsafe("volume_identity")))


@pytest.mark.parametrize("before", [True, False], ids=["before", "after"])
@pytest.mark.parametrize(
    "scenario,index", [(name, index) for name, (_, events) in SCENARIOS.items() for index in range(len(events))]
)
async def test_a_crash_at_any_provider_write_resumes_with_one_server(env, monkeypatch, scenario, index, before):
    prepare_scenario(env, monkeypatch, scenario)
    result, events = SCENARIOS[scenario]
    await request()
    env.cloud.crash_at, env.cloud.crash_before = index, before
    with pytest.raises(Crash):
        await drive(env)
    assert env.cloud.events == events[: index + 1] and len(env.cloud.live) <= 1
    env.cloud.crash_at = None
    row = await drive(env)
    assert row.result == result
    env.cloud.assert_kept()
    # Only the write that did not happen is repeated.
    expected = events[:index] + ([events[index]] if before else []) + events[index:]
    assert env.cloud.events == expected
    assert env.cloud.created == {"direct": [BIGGER.id], "restore": [BIGGER.id, CURRENT.id], "resume": []}[scenario]


@pytest.mark.parametrize("scenario", SCENARIOS)
async def test_a_crash_before_any_checkpoint_resumes_with_one_server(env, monkeypatch, scenario):
    """Every commit of the worker is lost once, whatever happened between it and the one before."""
    checkpoint, count, crash_at = worker.checkpoint, 0, None

    async def counted():
        nonlocal count
        count += 1
        if count == crash_at:
            raise Crash
        await checkpoint()

    monkeypatch.setattr(worker, "checkpoint", counted)
    result, events = SCENARIOS[scenario]
    for crash_at in range(1, 200):
        env.cloud = Cloud()
        prepare_scenario(env, monkeypatch, scenario)
        async with env.factory() as session:
            resident = await session.get(GpuResidentInstance, RID)
            resident.status, resident.instance_id = "ready", OLD
            await session.commit()
        await request()
        count = 0
        try:
            await drive(env)
        except Crash:
            row = await drive(env)
            assert row.result == result, crash_at
            env.cloud.assert_kept()
            assert env.cloud.events.count("create") == events.count("create"), crash_at
        else:
            assert crash_at > 8
            return
    pytest.fail("the change never ended")


async def test_a_lost_reply_finds_the_server_instead_of_creating_another(env):
    await request()
    env.cloud.lose_reply = True
    row = await drive(env)
    assert row.result == "succeeded" and env.cloud.created == [BIGGER.id]


async def test_a_request_that_never_arrived_is_repeated_after_a_pause(env, monkeypatch):
    await request()
    create, calls = env.cloud.create_server, []

    def lost(**body):
        calls.append(env.now)
        if len(calls) == 1:
            raise TimeoutError
        return create(**body)

    monkeypatch.setattr(env.cloud, "create_server", lost)
    row = await drive(env)
    assert row.result == "succeeded" and len(row.facts["attempts"]) == 2
    assert calls[1] - calls[0] >= worker.SETTLE


async def test_requests_that_never_arrive_end_with_everything_kept(env, monkeypatch):
    await request()
    monkeypatch.setattr(env.cloud, "create_server", _raise(TimeoutError()))
    row = await drive(env)
    assert (row.result, row.error_code) == ("attention", CODE + "create_unconfirmed")
    # The old flavor is requested as often as the new one was.
    assert len(row.facts["attempts"]) == 2 * worker.MAX_ATTEMPTS and row.facts["restoring"]
    env.cloud.assert_kept()


async def test_a_new_flavor_that_is_never_confirmed_goes_back_to_the_old_one(env, monkeypatch):
    await request()
    create = env.cloud.create_server

    def unavailable(**body):
        if body["flavorRef"] == BIGGER.id:
            raise HttpException("down", http_status=503)
        return create(**body)

    monkeypatch.setattr(env.cloud, "create_server", unavailable)
    row = await drive(env)
    assert (row.result, row.error_code) == ("restored", CODE + "create_unconfirmed")
    assert env.cloud.created == [CURRENT.id]
    env.cloud.assert_kept()


async def test_a_delete_that_was_lost_is_repeated_for_the_same_server(env, monkeypatch):
    await request()
    delete, calls = env.cloud.delete_server, []

    def lost(sid, **kwargs):
        calls.append(sid)
        if len(calls) == 1:
            raise TimeoutError
        delete(sid, **kwargs)

    monkeypatch.setattr(env.cloud, "delete_server", lost)
    assert (await drive(env)).result == "succeeded"
    assert calls == [OLD, OLD]
    env.cloud.assert_kept()


async def test_a_lost_delete_is_not_repeated_when_a_disk_would_go_with_the_server(env, monkeypatch):
    await request()
    calls = []

    def lost(sid, **kwargs):
        calls.append(sid)
        env.cloud.live[sid].keep = False
        raise TimeoutError

    monkeypatch.setattr(env.cloud, "delete_server", lost)
    row = await drive(env)
    assert (row.result, row.error_code) == ("attention", CODE + "delete_on_termination")
    assert calls == [OLD]
    assert "create" not in env.cloud.events


async def test_two_workers_cannot_both_advance_a_step(env):
    await request()
    stale = await read(env)
    await step_to(env, "stop")
    with pytest.raises(worker.Superseded):
        await worker._save(stale, env.now, "create")
    with pytest.raises(worker.Superseded):
        await worker._finish(stale, env.now, "failed", server_id=OLD)
    assert (await read(env)).step == "stop"


# --- going back ---------------------------------------------------------------


@pytest.mark.parametrize(
    "outcome,code",
    [
        ("ERROR", "create_failed"),
        ("reject", "create_rejected"),
        ("BUILD", "building_timeout"),
        ("unreachable", "verify_timeout"),
        ("unmounted", "verify_timeout"),
    ],
)
async def test_a_failed_new_server_is_replaced_by_the_old_flavor(env, monkeypatch, outcome, code):
    booking = await book(env)
    if outcome in {"unreachable", "unmounted"}:
        verify = guest.verify

        async def broken(resident, mounts):
            (server,) = env.cloud.live.values()
            env.cloud.unreachable = outcome == "unreachable" and server.flavor_id == BIGGER.id
            env.cloud.mount_code = int(outcome == "unmounted" and server.flavor_id == BIGGER.id)
            return await verify(resident, mounts)

        monkeypatch.setattr(guest, "verify", broken)
    else:
        env.cloud.outcomes[BIGGER.id] = outcome
    await request(booking)
    row = await drive(env)
    assert (row.result, row.error_code) == ("restored", CODE + code)
    env.cloud.assert_kept()
    (server,) = env.cloud.live.values()
    resident = await read(env, GpuResidentInstance)
    assert (resident.status, resident.instance_id, server.flavor_id) == ("ready", server.id, CURRENT.id)
    assert resident.instance_request["flavor_id"] == CURRENT.id
    assert (await read(env, GpuReservation, booking)).instance_id == server.id
    assert ("delete:new" in env.cloud.events) == (outcome != "reject")
    (activity,) = await activities(env)
    assert (activity.status, activity.error_message) == ("failed", row.error_code)


async def test_when_the_old_flavor_fails_too_everything_is_kept_and_marked(env, caplog):
    booking = await book(env)
    env.cloud.outcomes = {BIGGER.id: "ERROR", CURRENT.id: "ERROR"}
    await request(booking)
    row = await drive(env)
    assert (row.result, row.error_code) == ("attention", CODE + "create_failed")
    env.cloud.assert_kept()
    assert env.cloud.events.count("delete:new") == 1  # The second failed server is left for a person.
    resident = await read(env, GpuResidentInstance)
    assert (resident.status, resident.instance_id, resident.last_error_code) == ("error", None, resize.ATTENTION)
    assert (await read(env, GpuReservation, booking)).last_error_code == resize.ATTENTION
    assert any(item.levelname == "ERROR" and "needs attention" in item.getMessage() for item in caplog.records)
    assert env.mails[-1][:2] == ("alice", "attention")
    assert [item.status for item in await activities(env)] == ["failed"]
    events = list(env.cloud.events)
    for _ in range(5):
        env.now += timedelta(hours=1)
        await worker.tick(now=env.now)
    assert env.cloud.events == events
    with pytest.raises(HTTPException, match=CODE + "in_progress"):
        await gpu_resident.remove_resident(MANAGER, RID)
    with pytest.raises(HTTPException, match=CODE + "in_progress"):
        await request(booking)

    env.cloud.outcomes = {}
    again = await resize.retry(MANAGER, RID)
    assert (again["status"], again["step"]) == ("working", "recover")
    assert (await read(env, GpuReservation, booking)).last_error_code == resize.BOOKING_NOTICE
    assert (await drive(env)).result == "restored"
    env.cloud.assert_kept()
    assert (await read(env, GpuResidentInstance)).status == "ready"
    with pytest.raises(HTTPException, match=CODE + "nothing_to_retry"):
        await resize.retry(MANAGER, RID)


@pytest.mark.parametrize("fault", ["host_key", "port_gone", "disk_gone", "disk_taken", "foreign_server"])
async def test_after_the_deletion_an_unexpected_resource_stops_everything(env, monkeypatch, fault):
    await request()
    if fault == "host_key":
        error = gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.HOST_KEY_MISMATCH)
        monkeypatch.setattr(guest, "verify", AsyncMock(side_effect=error))
    else:
        delete = env.cloud.delete_server

        def broken(sid, **kwargs):
            delete(sid, **kwargs)
            if fault == "port_gone":
                env.cloud.port = None
            elif fault == "disk_gone":
                del env.cloud.disks[DATA]
            elif fault == "disk_taken":
                env.cloud.disks[DATA].project_id = "foreign"
            else:
                env.cloud.add_server(str(uuid4()), "ACTIVE", BIGGER.id, {native.RESIDENT: RID})

        monkeypatch.setattr(env.cloud, "delete_server", broken)
    row = await drive(env)
    assert row.result == "attention"
    assert env.cloud.events.count("create") == (1 if fault == "host_key" else 0)
    assert "delete:new" not in env.cloud.events


@pytest.mark.parametrize(
    "fault,code",
    [
        ("port", "network_identity"),
        ("termination", "delete_on_termination"),
        ("disk", "volume_identity"),
        ("labels", "changed"),
        ("server", "not_ready"),
        ("denied", "delete_rejected"),
    ],
)
async def test_a_failure_before_the_deletion_returns_to_the_same_server(env, monkeypatch, fault, code):
    booking = await book(env)
    await request(booking)
    if fault == "denied":
        monkeypatch.setattr(nova, "delete_server", _raise(HttpException("no", http_status=403)))
    stop = env.cloud.stop_server

    def broken(sid):
        stop(sid)
        if fault == "port":
            env.cloud.port.mac_address = "changed"
        elif fault == "termination":
            env.cloud.live[OLD].keep = False
        elif fault == "disk":
            env.cloud.disks[DATA].attachments = []
        elif fault == "labels":  # For example an expiry that was extended meanwhile.
            env.cloud.live[OLD].metadata["note"] = "newer"
        elif fault == "server":
            env.cloud.live[OLD].status = "PAUSED"

    monkeypatch.setattr(env.cloud, "stop_server", broken)
    await step_to(env, "resume")
    env.cloud.port.mac_address = MAC
    if fault == "server":
        env.cloud.live[OLD].status = "SHUTOFF"
    row = await drive(env)
    assert (row.result, row.error_code) == ("failed", CODE + code)
    assert not any(item.startswith("delete") for item in env.cloud.events)
    server = env.cloud.live[OLD]
    assert (server.status, env.cloud.port.device_id, env.cloud.port.device_owner) == ("ACTIVE", OLD, "compute:nova")
    resident = await read(env, GpuResidentInstance)
    assert (resident.status, resident.instance_id) == ("starting", OLD)
    assert resident.instance_request["flavor_id"] == CURRENT.id
    assert (await read(env, GpuReservation, booking)).instance_id == OLD


async def test_the_old_server_starts_only_with_its_address_known_to_nova(env, monkeypatch):
    prepare_scenario(env, monkeypatch, "resume")
    await request()
    await step_to(env, "resume")
    env.cloud.live[OLD].addresses = {}
    env.now += timedelta(seconds=30)
    await worker.tick(now=env.now)
    assert env.cloud.events[-1] == "port:bind"
    env.cloud.live[OLD].addresses = {"net": [{"addr": "10.0.0.5"}]}
    assert (await drive(env)).result == "failed"
    assert env.cloud.events[-1] == "start"


async def test_an_old_server_that_vanished_while_going_back_is_recovered_from_its_disks(env, monkeypatch):
    with monkeypatch.context() as patch:
        prepare_scenario(env, patch, "resume")
        await request()
        await step_to(env, "resume")
    env.cloud.live.clear()
    for disk in env.cloud.disks.values():
        disk.attachments, disk.status = [], "available"
    row = await drive(env)
    assert (row.result, row.error_code) == ("attention", CODE + "server_missing")
    await resize.retry(MANAGER, RID)
    assert (await drive(env)).result == "succeeded"
    env.cloud.assert_kept()


@pytest.mark.parametrize("status", ["ACTIVE", "SHUTOFF"])
async def test_recovery_goes_back_to_an_old_server_that_still_exists(env, monkeypatch, status):
    prepare_scenario(env, monkeypatch, "resume")
    await request()
    await step_to(env, "resume")
    with monkeypatch.context() as patch:
        patch.setattr(native, "restore_ports", _raise(native.Unsafe("network_identity")))
        assert (await drive(env)).result == "failed" or (await read(env)).result == "attention"
    env.cloud.live[OLD].status = status
    await resize.retry(MANAGER, RID)
    assert (await drive(env)).result == "failed"
    assert env.cloud.live[OLD].status == "ACTIVE" and env.cloud.port.device_id == OLD


@pytest.mark.parametrize("fault", ["guest", "changed", "capacity", "delegation"])
async def test_nothing_is_touched_when_the_last_check_fails(env, fault):
    await request()
    code = {"guest": CODE + "guest_unsupported", "delegation": "gpu_resident_delegation_missing"}.get(
        fault, CODE + fault
    )
    if fault == "guest":
        env.cloud.guest_code = 71
    elif fault == "changed":
        env.cloud.port.security_group_ids = ["group-1", "group-2"]
    elif fault == "capacity":
        env.capacity = "insufficient"
    else:
        async with env.factory() as session:
            (await session.get(GpuResidentInstance, RID)).trust_id = None
            await session.commit()
    row = await drive(env)
    assert (row.result, row.error_code) == ("failed", code)
    assert env.cloud.events == [] and env.cloud.live[OLD].status == "ACTIVE"
    resident = await read(env, GpuResidentInstance)
    assert (resident.status, resident.instance_id) == ("ready", OLD)


async def test_a_provider_outage_is_waited_for_and_then_given_up(env, monkeypatch):
    await request()
    monkeypatch.setattr(env.cloud, "servers", _raise(TimeoutError()))
    await step_to(env, "create")
    env.now += timedelta(minutes=1)
    await worker.tick(now=env.now)
    assert (await read(env)).result is None
    row = await drive(env)
    assert (row.result, row.error_code) == ("attention", CODE + "create_timeout")
    env.cloud.assert_kept()


def _nothing(*args, **kwargs):
    return None


@pytest.mark.parametrize("step", ["preflight", "prepare", "stop", "release", "delete"])
async def test_a_step_before_the_deletion_that_never_ends_keeps_the_same_server(env, monkeypatch, step):
    booking = await book(env)
    await request(booking)
    outage = _raise(TimeoutError())
    if step == "preflight":
        monkeypatch.setattr(native, "snapshot", outage)
    elif step == "prepare":
        error = gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
        monkeypatch.setattr(guest, "prepare", AsyncMock(side_effect=error))
    elif step == "stop":
        monkeypatch.setattr(env.cloud, "stop_server", _nothing)
    else:
        monkeypatch.setattr(native, {"release": "release_ports", "delete": "assert_deletable"}[step], outage)
    row = await drive(env)
    assert (row.result, row.error_code) == ("failed", f"{CODE}{step}_timeout")
    assert not any(item.startswith(("delete", "create")) for item in env.cloud.events)
    assert env.cloud.live[OLD].status == "ACTIVE"
    env.cloud.assert_kept()
    assert (await read(env, GpuResidentInstance)).instance_id == OLD
    assert (await read(env, GpuReservation, booking)).last_error_code is None


@pytest.mark.parametrize("step", ["resume", "deleting", "creating", "discard", "recover"])
async def test_a_later_step_that_never_ends_keeps_everything_and_can_be_continued(env, monkeypatch, step):
    booking = await book(env)
    await request(booking)
    with monkeypatch.context() as patch:
        if step == "resume":
            prepare_scenario(env, patch, "resume")
            patch.setattr(env.cloud, "start_server", _nothing)
        elif step == "deleting":
            patch.setattr(env.cloud, "delete_server", _nothing)
        elif step == "creating":
            create = env.cloud.create_server

            def lost(**body):
                create(**body)
                patch.setattr(env.cloud, "servers", _raise(TimeoutError()))
                raise TimeoutError

            patch.setattr(env.cloud, "create_server", lost)
        else:
            env.cloud.outcomes[BIGGER.id] = "ERROR"
            delete = env.cloud.delete_server
            patch.setattr(env.cloud, "delete_server", lambda sid, **kw: delete(sid, **kw) if sid == OLD else None)
            if step == "recover":
                await drive(env)
                await resize.retry(MANAGER, RID)
                patch.setattr(env.cloud, "get_server", _raise(TimeoutError()))
        row = await drive(env)
    assert (row.result, row.error_code) == ("attention", f"{CODE}{step}_timeout")
    assert set(env.cloud.disks) == {ROOT, DATA} and env.cloud.port.id == PORT and len(env.cloud.live) == 1
    assert (await read(env, GpuReservation, booking)).last_error_code == resize.ATTENTION
    assert env.mails[-1][:2] == ("alice", "attention")

    await resize.retry(MANAGER, RID)
    expected = {"creating": "succeeded", "discard": "restored", "recover": "restored"}.get(step, "failed")
    assert (await drive(env)).result == expected
    env.cloud.assert_kept()
    (server,) = env.cloud.live.values()
    assert server.status == "ACTIVE" and (server.id == OLD) == (expected == "failed")


@pytest.mark.parametrize("found", ["nothing", "ACTIVE", "SHUTOFF", "ERROR", "old-deleting", "old-ERROR"])
async def test_continuing_decides_from_what_exists(env, monkeypatch, found):
    """Whatever a person did meanwhile, continuing neither creates a second server nor starts over."""
    await request()
    if found.startswith("old"):
        with monkeypatch.context() as patch:
            patch.setattr(env.cloud, "delete_server", _nothing)
            await drive(env)
        env.cloud.live[OLD].status = "ERROR"
        if found == "old-ERROR":  # A deletion that was never requested is not started by continuing.
            async with env.factory() as session:
                row = await session.get(Resize, RID)
                row.facts = {**row.facts, "delete_requested": False}
                await session.commit()
    else:
        with monkeypatch.context() as patch:
            patch.setattr(native, "assert_new_server", _raise(native.Unsafe("port_in_use")))
            assert (await drive(env)).result == "attention"
        (server,) = env.cloud.live.values()
        if found == "nothing":
            env.cloud.delete_server(server.id, force=True) if server.id == OLD else env.cloud.live.clear()
            env.cloud.port.device_id = ""
            for disk in env.cloud.disks.values():
                disk.attachments, disk.status = [], "available"
        else:
            server.status = found
    created = len(env.cloud.created)
    await resize.retry(MANAGER, RID)
    row = await drive(env)
    if found == "old-ERROR":
        assert (row.result, row.error_code) == ("attention", CODE + "server_error")
        assert list(env.cloud.live) == [OLD] and not any(item.startswith("delete") for item in env.cloud.events)
        return
    assert row.result == "succeeded"
    assert len(env.cloud.created) - created == (0 if found in {"ACTIVE", "SHUTOFF"} else 1)
    env.cloud.assert_kept()


@pytest.mark.parametrize("status", ["ACTIVE", "SHUTOFF", "ERROR"])
async def test_continuing_replaces_a_failed_new_server_that_could_not_be_removed(env, monkeypatch, status):
    """Going back had begun: what is left of the new flavor is not the server with the old one."""
    await request()
    with monkeypatch.context() as patch:
        patch.setattr(guest, "verify", AsyncMock(return_value=1))
        delete = env.cloud.delete_server
        patch.setattr(env.cloud, "delete_server", lambda sid, **kw: delete(sid, **kw) if sid == OLD else None)
        row = await drive(env)
    assert (row.result, row.error_code) == ("attention", CODE + "discard_timeout")
    (left,) = env.cloud.live.values()
    assert left.flavor_id == BIGGER.id
    left.status = status
    await resize.retry(MANAGER, RID)
    row = await drive(env)
    assert (row.result, row.error_code) == ("restored", CODE + "verify_timeout")
    env.cloud.assert_kept()
    (server,) = env.cloud.live.values()
    assert (server.flavor_id, env.cloud.created) == (CURRENT.id, [BIGGER.id, CURRENT.id])
    assert (await read(env, GpuResidentInstance)).instance_id == server.id


async def test_a_new_server_that_appears_after_going_back_began_is_removed(env, monkeypatch):
    """Its request was given up, but Nova carried it out late."""
    await request()
    late, create = [], env.cloud.create_server

    def slow(**body):
        if body["flavorRef"] == BIGGER.id:
            late.append(body)
            raise TimeoutError
        return create(**body)

    monkeypatch.setattr(env.cloud, "create_server", slow)
    save = worker._save

    async def appear(row, now, step=None, **facts):
        await save(row, now, step, **facts)
        if step == "create" and row.facts.get("restoring") and late:
            create(**late.pop())
            late.clear()

    monkeypatch.setattr(worker, "_save", appear)
    row = await drive(env)
    assert (row.result, row.error_code) == ("restored", CODE + "create_unconfirmed")
    env.cloud.assert_kept()
    (server,) = env.cloud.live.values()
    assert (server.flavor_id, env.cloud.created) == (CURRENT.id, [BIGGER.id, CURRENT.id])


async def test_a_crash_while_continuing_resumes_with_one_server(env, monkeypatch):
    checkpoint, count, crash_at = worker.checkpoint, 0, None

    async def counted():
        nonlocal count
        count += 1
        if count == crash_at:
            raise Crash
        await checkpoint()

    monkeypatch.setattr(worker, "checkpoint", counted)
    for crash_at in range(1, 50):
        env.cloud = Cloud()
        env.cloud.outcomes = {BIGGER.id: "ERROR", CURRENT.id: "ERROR"}
        async with env.factory() as session:
            resident = await session.get(GpuResidentInstance, RID)
            resident.status, resident.instance_id = "ready", OLD
            await session.commit()
        count = -10_000
        await request()
        assert (await drive(env)).result == "attention"
        env.cloud.outcomes = {}
        await resize.retry(MANAGER, RID)
        count = 0
        try:
            await drive(env)
        except Crash:
            assert (await drive(env)).result == "restored", crash_at
            env.cloud.assert_kept()
            assert env.cloud.created == [BIGGER.id, CURRENT.id, CURRENT.id], crash_at
        else:
            assert crash_at > 5
            return
    pytest.fail("the change never ended")


async def test_a_crash_after_the_end_was_recorded_changes_nothing_more(env, monkeypatch):
    booking = await book(env)
    await request(booking)
    with monkeypatch.context() as patch:
        patch.setattr(worker, "_forget_caches", AsyncMock(side_effect=Crash))
        with pytest.raises(Crash):
            await drive(env)
    events = list(env.cloud.events)
    row = await read(env)
    assert row.result == "succeeded"
    await worker.tick(now=env.now + timedelta(hours=1))
    assert env.cloud.events == events
    assert (await read(env, GpuResidentInstance)).instance_id == row.facts["new_server"]
    assert (await read(env, GpuReservation, booking)).instance_id == row.facts["new_server"]


# --- admission ----------------------------------------------------------------


async def test_only_flavors_with_the_same_gpus_and_room_for_the_disk_are_offered(env):
    env.cloud.catalog.append(flavor("g.local-disk", 16, 131072))
    env.cloud.local["g.local-disk"] = 10
    result = await resize.options(MANAGER, RID)
    assert result["current"] == {"id": "g.8", "name": "g.8", "vcpus": 8, "ram_mb": 65536}
    assert [(item["id"], item["selectable"]) for item in result["flavors"]] == [("g.16", True), ("g.4", False)]
    for refused in ("g.two-gpus", "g.other-gpu", "g.small-disk", "g.hidden", "g.local-disk", "cpu.16", CURRENT.id):
        with pytest.raises(HTTPException, match=CODE + "flavor_unavailable"):
            await request(target=refused)
    env.cloud.local[CURRENT.id] = 10
    with pytest.raises(HTTPException, match=CODE + "local_disk"):
        await resize.options(MANAGER, RID)


@pytest.mark.parametrize(
    "fault,code",
    [
        ("quota", "quota"),
        ("quota_unknown", "quota_unavailable"),
        ("capacity", "capacity"),
        ("capacity_unknown", "capacity_unavailable"),
        ("termination", "delete_on_termination"),
        ("multiattach", "volume_identity"),
        ("foreign_disk", "volume_identity"),
        ("detached_disk", "volume_identity"),
        ("copied_disk", "backup_running"),
        ("other_image", "boot_identity"),
        ("image_boot", "boot_identity"),
        ("foreign_server", "server_identity"),
        ("foreign_port", "network_identity"),
        ("other_address", "network_identity"),
        ("trunk", "network_unsupported"),
        ("no_port", "network_unsupported"),
        ("share", "storage_attached"),
        ("busy", "not_ready"),
        ("old_flavor", "old_flavor_missing"),
        ("old_flavor_changed", "old_flavor_changed"),
    ],
)
async def test_refuses_before_anything_changes(env, fault, code):
    cloud, server = env.cloud, env.cloud.live[OLD]
    if fault == "quota":
        env.quota = flavor_eligibility.FlavorEligibilityDenied(SimpleNamespace(blockers=[]))
    elif fault == "quota_unknown":
        env.quota = flavor_eligibility.FlavorEligibilityUnavailable(SimpleNamespace(blockers=[]))
    elif fault.startswith("capacity"):
        env.capacity = "insufficient" if fault == "capacity" else "unknown"
    elif fault == "termination":
        server.keep = False
    elif fault == "multiattach":
        cloud.disks[DATA].is_multiattach = True
    elif fault == "foreign_disk":
        cloud.disks[DATA].project_id = "foreign"
    elif fault == "detached_disk":
        cloud.disks[DATA].attachments = []
    elif fault == "copied_disk":  # A manual backup, which no schedule knows about.
        cloud.disks[ROOT].status = "backing-up"
    elif fault == "other_image":
        cloud.disks[ROOT].volume_image_metadata = {"image_id": "image-2"}
    elif fault == "image_boot":
        server.image_id = "image-1"
    elif fault == "foreign_server":
        server.metadata = {native.RESIDENT: "other"}
    elif fault == "foreign_port":
        cloud.port.project_id = "foreign"
    elif fault == "other_address":
        cloud.floating = []
    elif fault == "trunk":
        cloud.port.trunk_details = {"trunk_id": "t"}
    elif fault == "no_port":
        cloud.port.device_id = ""
    elif fault == "share":
        server.metadata["afterglow_data_share_ids"] = "share-1"
    elif fault == "busy":
        server.task_state = "rebooting"
    else:
        cloud.catalog.remove(CURRENT)
        if fault == "old_flavor_changed":
            cloud.catalog.append(flavor(CURRENT.name, 8, 65536, specs={**GPU, "hw:cpu_policy": "dedicated"}))
    with pytest.raises(HTTPException) as raised:
        await request()
    assert raised.value.detail == CODE + code
    assert cloud.events == [] and await read(env) is None
    assert (await read(env, GpuResidentInstance)).status == "ready"


async def test_room_on_the_residents_own_host_is_enough(env, monkeypatch):
    env.capacity = "insufficient"
    monkeypatch.setattr(native, "same_host_capacity", lambda *args: True)
    assert (await request())["status"] == "working"


async def test_a_volume_that_is_changing_or_a_linked_instance_is_refused(env):
    async with env.factory() as session:
        (await session.scalars(select(Volume))).one().status = "working"
        await session.commit()
    with pytest.raises(HTTPException, match=CODE + "volume_busy"):
        await request()
    async with env.factory() as session:
        (await session.get(GpuResidentInstance, RID)).management = "linked"
        await session.commit()
    for call in (request(), resize.options(MANAGER, RID)):
        with pytest.raises(HTTPException, match=CODE + "linked"):
            await call


async def test_a_shared_volume_must_leave_first(env):
    """The other members would wait for the journal of a server that disappears."""
    times = {"created_at": NOW, "updated_at": NOW, "step_at": NOW, "revision": 1}
    shared, member = str(uuid4()), str(uuid4())
    async with env.factory() as session:
        session.add(
            GpuSharedVolume(
                id=shared,
                domain_id=DOMAIN,
                project_id=PROJECT,
                user_id="alice",
                name="sets",
                size_gb=10,
                volume_id=str(uuid4()),
                formatted=True,
                status="ready",
                step="ready",
                **times,
            )
        )
        await session.flush()
        session.add(
            GpuSharedVolumeMember(
                id=member,
                shared_id=shared,
                resident_id=RID,
                access_user="alice",
                mount_path=f"/mnt/afterglow/alice/shared-{member}/sets",
                leaving=False,
                status="ready",
                step="mounted",
                **times,
            )
        )
        await session.commit()
    with pytest.raises(HTTPException) as refused:
        await request()
    assert (refused.value.status_code, refused.value.detail) == (409, CODE + "volumes_shared")
    assert await read(env) is None and env.cloud.events == []

    async with env.factory() as session:
        (await session.get(GpuSharedVolumeMember, member)).step = "left"
        await session.commit()
    await request()


@pytest.mark.parametrize("step", ["out_create", "mounted", "back_accept"])
async def test_a_borrowed_volume_must_be_returned_first(env, step):
    """Its return would take a disk away from the change, and it is not mounted again after a boot."""
    async with env.factory() as session:
        loan = Loan(
            id=str(uuid4()),
            resident_id=RID,
            reservation_id=str(uuid4()),
            domain_id=DOMAIN,
            project_id=PROJECT,
            source_project_id="alice-project",
            user_id="alice",
            access_user="alice",
            name="dataset",
            size_gb=10,
            volume_id=str(uuid4()),
            mount_path="/mnt/afterglow/alice/loan-1/data",
            step=step,
            created_at=NOW,
            step_at=NOW,
            next_at=NOW,
        )
        loan.active_volume_id = loan.volume_id
        session.add(loan)
        await session.commit()
    with pytest.raises(HTTPException) as refused:
        await request()
    assert (refused.value.status_code, refused.value.detail) == (409, CODE + "volumes_borrowed")
    assert await read(env) is None and env.cloud.events == []
    assert (await read(env, GpuResidentInstance)).status == "ready"

    async with env.factory() as session:
        loan = await session.get(Loan, loan.id)
        loan.step, loan.active_volume_id = "returned", None
        await session.commit()
    await request()
    assert (await drive(env)).result == "succeeded"


async def test_active_and_imminent_bookings_must_be_named_exactly(env):
    active = await book(env)
    soon = await book(env, status="scheduled", start=1, user="bob")
    later = await book(env, status="scheduled", start=30, user="carol")
    shown = await resize.view(MANAGER, RID)
    assert [(item["id"], item["user"]) for item in shown["affected"]] == [(active, "alice"), (soon, "bob")]
    assert shown["can_start"] and shown["confirmation_name"] == "lab-gpu"
    for affected in ((), (active,), (active, soon, later)):
        with pytest.raises(HTTPException, match=CODE + "confirmation"):
            await request(*affected)
    with pytest.raises(HTTPException, match=CODE + "confirmation"):
        await request(active, soon, confirmation="lab")
    await request(active, soon)
    await step_to(env, "stop")
    assert {user for user, name, _ in env.mails if name == "started"} == {"alice", "bob"}
    assert (await read(env, GpuReservation, soon)).last_error_code == resize.BOOKING_NOTICE
    assert (await read(env, GpuReservation, later)).last_error_code is None


async def test_an_access_grant_with_an_unknown_outcome_blocks_the_change(env):
    pending = await book(env, status="waiting_capacity", instance_id=OLD)
    with pytest.raises(HTTPException, match=CODE + "grant_busy"):
        await request(pending)


async def test_requires_the_residents_domain(env):
    foreign = {**MANAGER, "domain_id": "other"}
    for call in (resize.view(foreign, RID), resize.options(foreign, RID), resize.retry(foreign, RID)):
        with pytest.raises(HTTPException) as raised:
            await call
        assert raised.value.status_code == 404


# --- conflicts while it runs ----------------------------------------------------


async def test_conflicting_actions_are_blocked_until_it_ends(env):
    booking = await book(env, status="scheduled", start=0.01)
    ending = await book(env, start=-3, hours=3.01, user="bob")
    await request(booking, ending)
    for call in (
        request(booking, ending),
        gpu_resident_volumes.request(MANAGER, RID, "create", name="x", size=1),
        gpu_resident.remove_resident(MANAGER, RID),
    ):
        with pytest.raises(HTTPException, match=CODE + "in_progress"):
            await call

    env.now += timedelta(minutes=2)
    await gpu_resident._grant(await read(env, GpuReservation, booking), env.now)
    waiting = await read(env, GpuReservation, booking)
    assert (waiting.status, waiting.last_error_code) == ("waiting_capacity", resize.BOOKING_NOTICE)
    # The booking that ended keeps its cleanup, so that its key is withdrawn from the new server.
    await gpu_resident._revoke(await read(env, GpuReservation, ending), env.now)
    ended = await read(env, GpuReservation, ending)
    assert (ended.status, ended.resource_released_at, ended.instance_id) == ("completed", None, OLD)

    row = await drive(env)
    assert row.result == "succeeded"
    assert (await read(env, GpuReservation, ending)).instance_id == row.facts["new_server"]


async def test_a_grant_that_read_the_resident_before_the_change_is_not_claimed(env):
    booking = await book(env, status="scheduled", start=0.01)
    resident = await read(env, GpuResidentInstance)
    await request(booking)
    assert not await gpu_resident._claim_grant(await read(env, GpuReservation, booking), resident, env.now)


async def test_monitoring_follows_the_server(env, monkeypatch):
    from app.api.compute import instance_metrics

    series = AsyncMock(return_value={"series": []})
    monkeypatch.setattr(instance_metrics, "_metric_series", series)

    async def lane():
        series.reset_mock()
        result = await gpu_resident.resident_metrics(MANAGER, NOW - timedelta(hours=1), NOW)
        assert [item["resident_id"] for item in result["lanes"]] == [RID]
        return {call.args[1] for call in series.await_args_list}

    await request()
    assert await lane() == {OLD}
    row = await drive(env)
    assert await lane() == {row.facts["new_server"]}


async def test_an_expiry_schedule_leaves_both_servers_alone(env, monkeypatch):
    from app.services import instance_usage_scheduler as scheduler

    @asynccontextmanager
    async def lease(*args, **kwargs):
        yield SimpleNamespace(key="lease")

    async def current(conn, lease, project, server_id):
        return env.cloud.live[server_id], None

    due = AsyncMock()
    monkeypatch.setattr(scheduler.usage, "sdk_call", AsyncMock())
    monkeypatch.setattr(scheduler.usage, "usage_lease", lease)
    monkeypatch.setattr(scheduler, "_current", current)
    monkeypatch.setattr(scheduler, "_apply_due", due)
    redis = SimpleNamespace(exists=AsyncMock(return_value=False))

    async def cycle():
        (server_id,) = env.cloud.live
        await scheduler._cycle(None, PROJECT, server_id, NOW, redis)

    await cycle()
    assert due.await_count == 1
    await request()
    await cycle()
    env.cloud.lose_reply = True
    await step_to(env, "creating")
    while (await read(env)).result is None:  # Also a new server whose ID is not known yet.
        if env.cloud.live:
            await cycle()
        env.now += timedelta(seconds=30)
        await worker.tick(now=env.now)
    assert due.await_count == 1
    await cycle()
    assert due.await_count == 2


async def test_writes_that_name_a_held_resource_are_refused(env):
    app = FastAPI()
    guard = [Depends(resize.guard_resources)]

    @app.api_route("/items/{item_id}", methods=["GET", "POST", "DELETE"], dependencies=guard)
    async def item(item_id: str):
        return "ok"

    @app.post("/bulk", dependencies=guard)
    async def bulk(body: dict = Body()):
        return body

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.delete(f"/items/{ROOT}")).status_code == 200
        await request()
        for held in (OLD, ROOT, DATA, PORT, FIP):
            assert (await client.delete(f"/items/{held}")).status_code == 409
            assert (await client.get(f"/items/{held}")).status_code == 200
            assert (await client.post("/items/free", params={"port_id": held})).status_code == 409
            response = await client.post("/bulk", json={"nested": [{"ids": ["free", held]}]})
            assert response.json()["detail"]["code"] == CODE + "in_progress"
            assert await resize.holds({"volume_id": held})
        assert (await client.post("/items/free", content=b"\xff not json")).status_code == 200
        assert (await client.post("/bulk", json={"ids": ["free"]})).json() == {"ids": ["free"]}
        await drive(env)
        assert (await client.delete(f"/items/{ROOT}")).status_code == 200


def test_every_route_that_changes_servers_disks_or_addresses_is_guarded():
    from app.main import app

    kinds = ("instances", "volumes", "volume-snapshots", "networks", "ports", "floating-ips", "orphans")
    prefixes = tuple(f"/api/v1/{scope}{kind}" for scope in ("", "admin/") for kind in kinds)
    guarded, missing = 0, []
    for route in app.routes:
        path, methods = getattr(route, "path", ""), getattr(route, "methods", None) or set()
        # Reports from inside the guest change neither the server nor its disks.
        if not path.startswith(prefixes) or path.endswith(("/health/report", "/rotate-cephx")):
            continue
        if methods <= {"GET", "HEAD", "OPTIONS"}:
            continue
        if any(item.call is resize.guard_resources for item in route.dependant.dependencies):
            guarded += 1
        else:
            missing.append(path)
    assert guarded > 60 and missing == []


async def test_assistant_tools_cannot_change_a_held_resource(env, monkeypatch):
    from app.services.mcp_control_plane import registry

    arguments = SimpleNamespace(model_dump=lambda mode: {"project_id": PROJECT, "volume_id": DATA})
    entry = SimpleNamespace(
        effect="external_mutation",
        preview_builder=AsyncMock(side_effect=LookupError),
        handler=AsyncMock(side_effect=LookupError),
        require_allowed=Mock(),
        timeout_seconds=5,
    )
    monkeypatch.setattr(registry, "bind_entry_target", AsyncMock(return_value=(None, arguments)))
    monkeypatch.setattr(registry, "replace", lambda context, **_: context)
    context = SimpleNamespace(principal=None)
    # An approved change is checked again when it runs.
    for call in (registry.build_mutation_preview, registry.dispatch):
        with pytest.raises(LookupError):
            await call(context, entry=entry, arguments=arguments)
    await request()
    for call in (registry.build_mutation_preview, registry.dispatch):
        with pytest.raises(ValueError, match="being resized"):
            await call(context, entry=entry, arguments=arguments)
    entry.effect = "read"
    with pytest.raises(LookupError):
        await registry.dispatch(context, entry=entry, arguments=arguments)
    assert entry.require_allowed.call_args_list == [expected_call(context.principal)] * 5


async def test_http_contract(env):
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.require_domain_manager] = lambda: MANAGER
    url = f"/gpu-reservations/resident-instances/{RID}/resize"
    booking = await book(env)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        view = (await client.get(url)).json()
        assert view["operation"] is None and view["affected"][0]["id"] == booking
        assert {item["id"] for item in (await client.get(url + "/flavors")).json()["flavors"]} == {"g.16", "g.4"}
        body = {"flavor_id": "g.16", "confirmation": "lab-gpu", "affected_ids": [booking]}
        assert (await client.post(url, json={**body, "extra": 1})).status_code == 422
        assert (await client.post(url, json={**body, "affected_ids": []})).status_code == 409
        response = await client.post(url, json=body)
        assert response.status_code == 202 and response.json()["target"]["vcpus"] == 16
        assert (await client.post(url, json=body)).json()["detail"] == CODE + "in_progress"
        assert (await client.post(url + "/retry")).status_code == 409
        view = (await client.get(url)).json()
        assert (view["operation"]["step"], view["can_start"]) == ("preflight", False)
    for route in routes.router.routes:
        assert any(item.call is routes.require_domain_manager for item in route.dependant.dependencies)


@pytest.mark.parametrize("fails", [False, True])
async def test_a_resident_with_audio_moves_to_flavors_that_lost_it_and_back(env, fails):
    """The server keeps the request it was created with; the flavors were edited since."""
    gpu_only = {"pci_passthrough:alias": "h100:1"}
    env.cloud.catalog = [
        item.model_copy(update={"extra_specs": gpu_only}) if item.id in (CURRENT.id, BIGGER.id) else item
        for item in env.cloud.catalog
    ]
    if fails:
        env.cloud.outcomes[BIGGER.id] = "reject"
    offered = await resize.options(MANAGER, RID)
    assert offered["current"]["id"] == CURRENT.id and BIGGER.id in {item["id"] for item in offered["flavors"]}
    await request()
    row = await drive(env)
    assert row.result == ("restored" if fails else "succeeded")
    assert next(iter(env.cloud.live.values())).flavor_id == (CURRENT.id if fails else BIGGER.id)
    env.cloud.assert_kept()
