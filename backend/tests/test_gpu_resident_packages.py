"""Package operations in resident GPU instances: admission, the durable journal, the worker and the API."""

import asyncio
import copy
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.compute import gpu_resident_packages as routes
from app.models.activity import ActivityLog
from app.models.db import GpuReservation, GpuReservationDomainSettings, GpuResidentInstance
from app.models.gpu_package_request import GpuPackageRepositoryAnalysis, GpuPackageRequest, GpuResidentPackageInventory
from app.models.gpu_resident_package import GpuResidentPackageOperation as Operation
from app.models.gpu_resident_resize import GpuResidentResize as Resize
from app.models.gpu_resident_volume import GpuResidentVolume as Volume
from app.models.gpu_resident_volume import GpuResidentVolumeLoan as Loan
from app.models.gpu_shared_volume import GpuSharedVolume, GpuSharedVolumeMember, GpuSharedVolumeNode
from app.services import gpu_reservations as base
from app.services import gpu_resident, gpu_resident_resize, gpu_resident_ssh, gpu_resident_volumes, mail_delivery
from app.services import gpu_resident_package_guest as guest
from app.services import gpu_resident_package_worker as worker
from app.services import gpu_resident_packages as packages

DOMAIN = "packages-domain"
MANAGER = {"domain_id": DOMAIN, "project_id": "manager-project", "user_id": "manager", "username": "Kim"}
NOW = datetime.now(UTC)
CODE = packages.PREFIX
LANES = [str(uuid4()) for _ in range(6)]
RID = LANES[0]

REPORT = {
    "warnings": [],
    "steps": {},
    "pending": [{"name": "openssl", "old": "1", "new": "2", "security": True, "hold": None}],
    "changed": [],
    "plan": [],
    "removals": [],
    "blocked": [],
    "unknown": [],
    "totals": {"pending": 1, "security": 1, "held": 0, "changed": 0},
    "os": {"id": "ubuntu", "version": "24.04"},
    "kernel": "6.8.0-1-generic",
    "gpu": {"state": "ok", "kernel_version": "550.1", "library_version": "550.1", "devices": 1},
    "reboot_required": False,
}


class Guests:
    """Remembers what each guest was told, and answers with what a test prepared."""

    def __init__(self):
        self.started: list[tuple[str, str, dict]] = []
        self.known: set[str] = set()
        self.calls: list[tuple[str, bool, bool]] = []
        self.phase = "upgrade"
        self.report: dict = {}
        self.outcome: str | None = "succeeded"
        self.code: str | None = None
        self.fail: dict[str, Exception] = {}
        self.busy = self.most_busy = 0
        self.meet = 1

    async def sync(self, resident, row, *, cancel, started, permitted=None):
        self.calls.append((row.id, cancel, started))
        self.busy += 1
        self.most_busy = max(self.most_busy, self.busy)
        for _ in range(500):  # A test that expects guests to work at the same time lets them meet here.
            if self.most_busy >= self.meet:
                break
            await asyncio.sleep(0.01)
        self.busy -= 1
        if resident.resident_id in self.fail:
            raise self.fail[resident.resident_id]
        if row.id not in self.known:
            assert not started, "an operation the guest confirmed must never start again"
            self.known.add(row.id)
            self.started.append((resident.resident_id, row.kind, dict(row.request)))
        report = {**copy.deepcopy(REPORT), **copy.deepcopy(self.report)}
        if self.outcome is None:
            return self.phase, report, "working\n"
        report["outcome"] = self.outcome
        if self.code:
            report["code"] = self.code
        return "done", report, "finished\n"


MODELS = (
    GpuReservation,
    GpuReservationDomainSettings,
    GpuResidentInstance,
    Volume,
    Loan,
    GpuSharedVolumeNode,
    GpuSharedVolume,
    GpuSharedVolumeMember,
    Resize,
    Operation,
    GpuResidentPackageInventory,
    GpuPackageRepositoryAnalysis,
    GpuPackageRequest,
    ActivityLog,
)


@asynccontextmanager
async def prepared(monkeypatch, engine):
    """Also used with a real MariaDB by ``test_gpu_resident_packages_db``."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    state = SimpleNamespace(factory=factory, now=NOW, guests=Guests(), mails=[])
    clock = base._clock
    monkeypatch.setattr(base, "_clock", lambda now=None: clock(now or state.now))

    def number(mapper, connection, target):  # SQLite numbers INTEGER keys only, not BIGINT.
        if engine.dialect.name == "sqlite":
            target.id = target.id or uuid4().int >> 80

    async def mail(*, user_id, project_id, event_key, subject, body):
        state.mails.append((user_id, event_key.split(":")[2], body))

    event.listen(ActivityLog, "before_insert", number)
    monkeypatch.setattr(base, "get_session_factory", lambda: factory)
    monkeypatch.setattr(base, "is_db_available", lambda: True)
    if engine.dialect.name == "sqlite":
        monkeypatch.setattr(base, "_lock_profiles", AsyncMock())
    monkeypatch.setattr(guest, "sync", state.guests.sync)
    monkeypatch.setattr(mail_delivery, "enqueue_notification", mail)
    async with factory() as session:
        for index, resident_id in enumerate(LANES):
            session.add(
                GpuResidentInstance(
                    resident_id=resident_id,
                    domain_id=DOMAIN,
                    project_id="resident-project",
                    created_by="manager",
                    name=f"lane-{index}",
                    gpu_profile="h100",
                    resource_class="CUSTOM_H100",
                    gpu_count=1,
                    profile_fingerprint="a" * 64,
                    instance_request={"instance_name": f"lab-{index}"},
                    status="ready",
                    instance_id=str(uuid4()),
                    floating_ip=f"203.0.113.{index + 1}",
                    management="managed" if index % 2 == 0 else "linked",
                    ssh_user=gpu_resident_ssh.management_account(DOMAIN),
                    ssh_host_key="ssh-ed25519 AAAA",
                    trust_id="trust-1",
                )
            )
        await session.commit()
    try:
        yield state
    finally:
        event.remove(ActivityLog, "before_insert", number)


@pytest_asyncio.fixture
async def env(monkeypatch, tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'packages.sqlite'}")
    async with engine.begin() as conn:
        for model in MODELS:
            await conn.run_sync(model.__table__.create)
    async with prepared(monkeypatch, engine) as state:
        yield state
    await engine.dispose()


async def book(env, *, status="active", start=-1.0, hours=4.0, user="alice", resident=RID):
    key = str(uuid4())
    async with env.factory() as session:
        session.add(
            GpuReservation(
                reservation_id=key,
                domain_id=DOMAIN,
                project_id="booking-project",
                user_id=user,
                gpu_profile="h100",
                resource_class="CUSTOM_H100",
                profile_fingerprint="a" * 64,
                gpu_count=1,
                starts_at=base._db_time(env.now + timedelta(hours=start)),
                ends_at=base._db_time(env.now + timedelta(hours=start + hours)),
                status=status,
                instance_request={"resident_id": resident},
                revision="b" * 32,
                mode="resident",
                resident_id=resident,
                access_user=user,
                ssh_public_key="ssh-ed25519 AAAA",
            )
        )
        await session.commit()
    return key


async def change(env, model, key, **values):
    async with env.factory() as session:
        row = await session.get(model, key)
        for name, value in values.items():
            setattr(row, name, value)
        await session.commit()


async def read(env, model, key):
    async with env.factory() as session:
        return await session.get(model, key)


async def tick(env, seconds=5):
    env.now += timedelta(seconds=seconds)
    return await worker.tick(now=env.now)


async def lane(resident=RID):
    return next(row for row in (await packages.view(MANAGER))["instances"] if row["resident_id"] == resident)


async def ask(call, resident=RID):
    """The answer for one instance; a refusal is raised like an endpoint would show it."""
    (item,) = (await call)["items"]
    assert item["resident_id"] == resident
    if item["error_code"]:
        raise HTTPException(409, item["error_code"])
    return item["operation"]


async def check(env, resident=RID, **request):
    request = {"update": "all", **request}
    accepted = await ask(packages.check(MANAGER, packages.CheckRequest(resident_ids=[resident], **request)), resident)
    await tick(env)
    assert (await packages.read(MANAGER, accepted["id"]))["status"] != "working"
    return accepted["id"]


def run(check_id, *affected, resident=RID, removals=()):
    item = {"resident_id": resident, "check_id": check_id, "affected_ids": affected, "removals": list(removals)}
    return ask(packages.run(MANAGER, packages.RunRequest(instances=[item])), resident)


def reboot(*affected, resident=RID):
    item = {"resident_id": resident, "affected_ids": affected}
    return ask(packages.reboot(MANAGER, packages.RebootRequest(instances=[item])), resident)


def refused(code):
    return pytest.raises(HTTPException, match=f"^409: {CODE}{code}$")


# --- the request ----------------------------------------------------------------


@pytest.mark.parametrize(
    "request_",
    [
        {"packages": ["-y"]},
        {"packages": ["htop; reboot"]},
        {"packages": ["./x.deb"]},
        {"packages": ["https://example.org/x.deb"]},
        {"packages": ["htop", "htop=1.0"]},
        {"packages": [f"pkg{n}" for n in range(packages.MAX_PACKAGES + 1)]},
        {"packages": ["nvidia-driver-550"]},
        {"packages": ["linux-generic"]},
        {"update": "everything"},
        {"account": "root"},
        {"resident_ids": []},
    ],
)
def test_refuses_requests_that_are_not_exactly_understood(request_):
    with pytest.raises(ValueError):
        packages.CheckRequest(**{"resident_ids": [RID], **request_})


def test_gpu_packages_are_a_separate_choice():
    assert packages.CheckRequest(resident_ids=[RID], packages=["nvidia-driver-550"], include_gpu=True).include_gpu


# --- check, then run --------------------------------------------------------------


async def test_a_run_repeats_what_its_check_showed(env):
    checked = await check(env, packages=["htop=3.0"], include_gpu=False)
    shown = await lane()
    assert shown["check_id"] == checked and shown["blocker"] is None
    assert shown["reported"]["report"]["os"] == {"id": "ubuntu", "version": "24.04"}
    assert shown["reported"]["report"]["totals"]["security"] == 1
    env.guests.report = {
        "changed": [{"action": "upgraded", "name": "openssl", "old": "1", "new": "2"}],
        "totals": {"pending": 0, "security": 0, "held": 0, "changed": 1},
    }
    accepted = await run(checked)
    assert (accepted["status"], accepted["step"], accepted["actor"]) == ("working", "queued", "Kim")
    await tick(env)
    result = await packages.read(MANAGER, accepted["id"])
    assert (result["status"], result["error_code"], result["log"]) == ("succeeded", None, "finished\n")
    assert result["changed"] == [{"action": "upgraded", "name": "openssl", "old": "1", "new": "2"}]
    request = env.guests.started[-1][2]
    assert (request["update"], request["packages"], request["include_gpu"]) == ("all", ["htop=3.0"], False)
    # A second run needs a new look at the guest.
    assert (await lane())["check_id"] is None
    with refused("check_required"):
        await run(checked)

    async with env.factory() as session:
        logs = list(await session.scalars(select(ActivityLog)))
    assert sorted((row.extra["kind"], row.status) for row in logs) == [
        ("check", "started"),
        ("check", "success"),
        ("run", "started"),
        ("run", "success"),
    ]
    assert {row.user_id for row in logs} == {"manager"}
    assert {tuple(row.extra["packages"]) for row in logs} == {("htop=3.0",)}
    assert "openssl" not in str([row.extra for row in logs]), "guest output does not belong into the activity log"


@pytest.mark.parametrize("fault", ["foreign", "old", "failed", "none"])
async def test_a_run_needs_a_recent_check_of_the_same_instance(env, fault):
    if fault == "failed":
        env.guests.outcome, env.guests.code = "failed", "dpkg_interrupted"
    checked = await check(
        env, LANES[1] if fault == "foreign" else RID, **({"update": "none"} if fault == "none" else {})
    )
    if fault == "old":
        env.now += packages.CHECK_VALID
        assert (await lane())["check_id"] is None
    with refused("nothing_requested" if fault == "none" else "check_required"):
        await run(checked)


async def test_removals_need_the_exact_list(env):
    env.guests.report = {
        "removals": [{"step": "install", "name": "old-a"}, {"step": "install", "name": "old-b"}],
        "steps": {"install": {"state": "planned", "code": "removal_required"}},
    }
    checked = await check(env, update="none", packages=["new-a"])
    assert (await lane())["removals"] == ["old-a", "old-b"]
    with refused("removal_required"):
        await run(checked)
    for wrong in (["old-a"], ["old-a", "old-b", "libc6"]):
        with refused("removals_changed"):
            await run(checked, removals=wrong)
    await run(checked, removals=["old-b", "old-a"])
    await tick(env)
    assert env.guests.started[-1][2]["removals"] == ["old-a", "old-b"]


async def test_bookings_must_be_named_exactly_and_are_told(env):
    active = await book(env)
    soon = await book(env, status="scheduled", start=0.2, user="bob")
    later = await book(env, status="scheduled", start=30, user="carol")
    checked = await check(env)  # Looking needs no confirmation and disturbs nobody.
    assert (await read(env, GpuReservation, active)).last_error_code is None and env.mails == []
    assert [row["id"] for row in (await lane())["affected"]] == [active, soon]
    for wrong in ([], [active], [active, soon, later]):
        with refused("confirmation"):
            await run(checked, *wrong)
    env.guests.outcome = None
    await run(checked, active, soon)
    await tick(env)
    for booking in (active, soon):
        assert (await read(env, GpuReservation, booking)).last_error_code == packages.BOOKING_NOTICE
    assert (await read(env, GpuReservation, later)).last_error_code is None
    assert [(user, name) for user, name, _ in env.mails] == [("alice", "started"), ("bob", "started")]
    # A booking that begins while the work is still going on is told as well.
    late = await book(env, status="scheduled", start=0.1, user="dave")
    await tick(env)
    assert (await read(env, GpuReservation, late)).last_error_code == packages.BOOKING_NOTICE
    env.guests.outcome = "succeeded"
    await tick(env)
    for booking in (active, soon, late):
        assert (await read(env, GpuReservation, booking)).last_error_code is None


async def test_a_booking_that_nobody_confirmed_stops_a_waiting_run(env):
    checked = await check(env)
    accepted = await run(checked)
    await book(env)
    await tick(env)
    result = await packages.read(MANAGER, accepted["id"])
    assert (result["status"], result["error_code"]) == ("failed", CODE + "confirmation")
    assert [kind for _, kind, _ in env.guests.started] == ["check"]


async def test_a_restart_is_never_automatic_and_needs_confirmation(env):
    await check(env)
    with refused("reboot_not_required"):
        await reboot()
    env.guests.report = {"reboot_required": True}
    checked = await check(env)
    await run(checked)
    await tick(env)
    assert [kind for _, kind, _ in env.guests.started] == ["check", "check", "run"]
    booking = await book(env)
    with refused("confirmation"):
        await reboot()
    env.guests.outcome, env.guests.phase = None, "reboot"
    accepted = await reboot(booking)
    await tick(env)
    assert (await read(env, GpuReservation, booking)).last_error_code == packages.REBOOT_NOTICE
    # The guest is away for a moment.
    env.guests.fail[RID] = gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
    await tick(env)
    assert (await packages.read(MANAGER, accepted["id"]))["error_code"] is None
    env.guests.fail.clear()
    env.guests.outcome, env.guests.report = "succeeded", {}
    await tick(env, 60)
    assert (await packages.read(MANAGER, accepted["id"]))["status"] == "succeeded"
    assert (await read(env, GpuReservation, booking)).last_error_code is None
    assert [name for _, name, _ in env.mails] == ["started", "finished"]
    assert [kind for _, kind, _ in env.guests.started].count("reboot") == 1


async def test_a_broken_gpu_is_reported(env):
    broken = {"state": "mismatch", "kernel_version": "550.1", "library_version": "550.2", "devices": 0}
    env.guests.report = {"gpu": broken, "gpu_before": REPORT["gpu"], "warnings": ["gpu_broken"]}
    env.guests.outcome, env.guests.code = "partial", "gpu_broken"
    checked = await check(env, include_gpu=True)
    operation = (await lane())["operation"]
    assert (operation["id"], operation["status"], operation["error_code"]) == (checked, "partial", CODE + "gpu_broken")
    assert operation["report"]["gpu"] == broken and operation["report"]["gpu_before"]["state"] == "ok"


# --- who may do it -----------------------------------------------------------------


async def test_requires_the_residents_domain(env):
    checked = await check(env)
    foreign = {**MANAGER, "domain_id": "other"}
    assert (await packages.view(foreign))["instances"] == []
    for call in (packages.read(foreign, checked), packages.cancel(foreign, checked)):
        with pytest.raises(HTTPException) as raised:
            await call
        assert raised.value.status_code == 404
    answer = await packages.check(foreign, packages.CheckRequest(resident_ids=[RID]))
    assert answer["items"] == [{"resident_id": RID, "operation": None, "error_code": "gpu_resident_not_found"}]


@pytest.mark.parametrize(
    "values, code",
    [
        ({"ssh_user": "ubuntu"}, "account"),
        ({"ssh_host_key": None}, "not_ready"),
        ({"floating_ip": None}, "not_ready"),
        ({"status": "error"}, "not_ready"),
    ],
)
async def test_only_the_management_account_of_a_ready_instance_is_used(env, values, code):
    await change(env, GpuResidentInstance, RID, **values)
    assert (await lane())["blocker"] == CODE + code
    with refused(code):
        await check(env)
    assert env.guests.calls == []


async def test_http_contract(env):
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.require_domain_manager] = lambda: MANAGER
    url = "/gpu-reservations/resident-packages"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        view = (await client.get(url)).json()
        assert [row["name"] for row in view["instances"]] == [f"lane-{index}" for index in range(6)]
        assert (await client.post(url + "/check", json={"resident_ids": [RID], "packages": ["-y"]})).status_code == 422
        unknown = str(uuid4())
        response = await client.post(url + "/check", json={"resident_ids": [RID, unknown], "update": "security"})
        first, second = response.json()["items"]
        assert response.status_code == 202 and first["operation"]["request"]["update"] == "security"
        assert second["error_code"] == "gpu_resident_not_found"
        operation = first["operation"]["id"]
        assert (await client.post(f"{url}/{operation}/cancel")).json()["cancel_requested"] is True
        await tick(env)
        shown = (await client.get(f"{url}/{operation}")).json()
        assert (shown["status"], shown["error_code"]) == ("cancelled", CODE + "cancelled")
        item = {"resident_id": RID, "check_id": operation, "affected_ids": []}
        answer = (await client.post(url + "/run", json={"instances": [item]})).json()["items"][0]
        assert answer["error_code"] == CODE + "check_required"
        assert (await client.post(url + "/run", json={"instances": [item, item]})).status_code == 422
        body = {"instances": [{"resident_id": RID, "affected_ids": []}]}
        answer = (await client.post(url + "/reboot", json=body)).json()["items"][0]
        assert answer["error_code"] == CODE + "reboot_not_required"
        assert (await client.get(f"{url}/{unknown}")).status_code == 404
        assert (await client.get(url + "/not-an-id")).status_code == 422
    # What people with a booking may call; everything else is for managers. ``test_gpu_package_requests`` has the roles.
    people = {"/instances/{resident_id}", "/instances/{resident_id}/search", "/requests/mine", "/requests"}
    people |= {"/requests/{request_id}/cancel", "/templates", "/instances/{resident_id}/apt-cache"}
    for route in routes.router.routes:
        manager = any(item.call is routes.require_domain_manager for item in route.dependant.dependencies)
        path = route.path.removeprefix(routes.router.prefix)
        admin = any(item.call is routes.require_admin for item in route.dependant.dependencies)
        assert admin or manager or path in people and (path != "/requests" or route.methods == {"POST"})


# --- one at a time --------------------------------------------------------------------


async def test_one_operation_excludes_every_other_change(env):
    env.guests.outcome = None
    request = packages.CheckRequest(resident_ids=[RID], update="all")
    await ask(packages.check(MANAGER, request))
    await tick(env)
    for call in (
        ask(packages.check(MANAGER, request)),
        gpu_resident_volumes.request(MANAGER, RID, "create", name="x", size=1),
        gpu_resident.remove_resident(MANAGER, RID),
    ):
        with refused("in_progress"):
            await call
    async with env.factory() as session:
        resident = await session.get(GpuResidentInstance, RID)
        with refused("in_progress"):
            body = gpu_resident_resize.ResizeRequest(flavor_id="f", confirmation="lab-0")
            await gpu_resident_resize._admit(session, resident, body, base._db_time(env.now))


async def test_waits_for_volume_steps_and_a_resize(env):
    checked = await check(env)
    now = base._db_time(NOW)
    volume = str(uuid4())
    async with env.factory() as session:
        session.add(
            Volume(
                id=volume,
                resident_id=RID,
                domain_id=DOMAIN,
                project_id="resident-project",
                user_id="alice",
                access_user="alice",
                name="data",
                size_gb=5,
                fs_uuid=str(uuid4()),
                mount_path="/mnt/afterglow/alice/data",
                operation="create",
                step="mounting",
                status="working",
                revision=1,
                created_at=now,
                updated_at=now,
                step_at=now,
            )
        )
        await session.commit()
    with refused("volume_busy"):
        await run(checked)
    await change(env, Volume, volume, status="ready", step="mounted")
    accepted = await run(checked)
    await change(env, Volume, volume, status="working")
    await tick(env)
    assert (await packages.read(MANAGER, accepted["id"]))["step"] == "queued"
    await change(env, Volume, volume, status="ready")
    await tick(env, 31)
    assert (await packages.read(MANAGER, accepted["id"]))["status"] == "succeeded"
    checked = await check(env)
    await change(env, GpuResidentInstance, RID, status="resizing", last_error_code="gpu_resident_resizing")
    with pytest.raises(HTTPException) as raised:
        await run(checked)
    assert raised.value.status_code == 409


async def test_a_dead_guest_can_still_be_removed_after_a_while(env):
    env.guests.outcome = None
    await ask(packages.check(MANAGER, packages.CheckRequest(resident_ids=[RID])))
    await tick(env)
    env.guests.fail[RID] = gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
    for minutes, free in ((5, False), (30, False), (40, True)):
        await tick(env, minutes * 60)
        async with env.factory() as session:
            released = packages.release_for_removal(session, RID, base._db_time(env.now))
            if free:
                await released
            else:
                with refused("in_progress"):
                    await released
    async with env.factory() as session:
        await packages.forget(session, RID)
        await session.commit()
        assert (await session.scalars(select(Operation))).all() == []


# --- interruptions ---------------------------------------------------------------------


async def test_a_lost_reply_or_a_restart_of_afterglow_starts_nothing_twice(env):
    checked = await check(env)
    accepted = await run(checked)
    env.guests.outcome = None
    real = env.guests.sync

    async def lost(*args, **kwargs):
        await real(*args, **kwargs)
        raise gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(guest, "sync", lost)
        await tick(env)
    # The guest has begun, which Afterglow does not know: it asks again without claiming to know.
    assert (await packages.read(MANAGER, accepted["id"]))["step"] == "starting"
    await tick(env)
    assert env.guests.calls[-1][2] is False
    await tick(env)
    # Once it was confirmed, a guest without the operation must answer with an error instead of starting it.
    assert env.guests.calls[-1][2] is True
    env.guests.outcome = "succeeded"
    await tick(env)
    assert [kind for _, kind, _ in env.guests.started] == ["check", "run"]


async def test_two_workers_cannot_both_record_a_step(env):
    accepted = await ask(packages.check(MANAGER, packages.CheckRequest(resident_ids=[RID])))
    row = await read(env, Operation, accepted["id"])
    stale = await read(env, Operation, accepted["id"])
    assert await worker._save(row, env.now, phase="plan")
    assert not await worker._save(stale, env.now, phase="download")
    await worker._finish(stale, env.now, "failed", code="apt_failed")
    assert (await read(env, Operation, accepted["id"])).outcome is None


async def test_unreachable_and_foreign_guests_keep_the_operation(env, caplog):
    booking = await book(env)
    accepted = await run(await check(env), booking)
    env.guests.outcome = None
    await tick(env)
    env.guests.fail[RID] = gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.HOST_KEY_MISMATCH)
    await tick(env)
    shown = await packages.read(MANAGER, accepted["id"])
    assert (shown["status"], shown["error_code"]) == ("working", gpu_resident_ssh.HOST_KEY_MISMATCH)
    env.guests.fail[RID] = guest.GuestReplyInvalid("<script>")
    await tick(env, 300)
    assert (await packages.read(MANAGER, accepted["id"]))["error_code"] == CODE + "reply_invalid"
    assert "<script>" not in caplog.text
    env.guests.fail[RID] = gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
    await tick(env, 700)
    assert (await packages.read(MANAGER, accepted["id"]))["error_code"] == packages.UNREACHABLE
    env.guests.fail.clear()
    await tick(env, 300)
    shown = await packages.read(MANAGER, accepted["id"])
    assert (shown["error_code"], shown["phase"]) == (None, "upgrade")
    await tick(env, worker.SLOW_AFTER.total_seconds())
    assert (await packages.read(MANAGER, accepted["id"]))["error_code"] == CODE + "slow"


async def test_a_cancellation_is_passed_on_and_the_guest_decides(env):
    accepted = await run(await check(env))
    env.guests.outcome = None
    await tick(env)
    shown = await packages.cancel(MANAGER, accepted["id"])
    assert (shown["cancel_requested"], shown["status"]) == (True, "working")
    await tick(env)
    assert env.guests.calls[-1][1] is True
    assert (await packages.read(MANAGER, accepted["id"]))["status"] == "working", "dpkg is still at work"
    env.guests.outcome, env.guests.code = "partial", "cancelled"
    await tick(env)
    shown = await packages.read(MANAGER, accepted["id"])
    assert (shown["status"], shown["error_code"]) == ("partial", CODE + "cancelled")
    # A cancellation of something that has ended changes nothing.
    assert (await packages.cancel(MANAGER, accepted["id"]))["status"] == "partial"


# --- several instances --------------------------------------------------------------------


async def test_instances_work_in_parallel_with_a_limit_and_do_not_stop_each_other(env):
    await change(env, GpuResidentInstance, LANES[5], status="error")
    answer = await packages.check(MANAGER, packages.CheckRequest(resident_ids=LANES[:4], update="all"))
    assert all(item["operation"] for item in answer["items"])
    env.now += timedelta(seconds=1)
    first, second = (await packages.check(MANAGER, packages.CheckRequest(resident_ids=LANES[:3:-1])))["items"]
    assert (first["error_code"], bool(second["operation"])) == (CODE + "not_ready", True)
    env.guests.outcome = None
    env.guests.fail[LANES[1]] = RuntimeError("boom")
    env.guests.meet = 4
    await tick(env)
    # Four at once, one of which cannot be asked; the fifth waits.
    assert {resident for resident, _, _ in env.guests.started} == {LANES[0], LANES[2], LANES[3]}
    assert env.guests.most_busy == worker.PARALLEL
    env.guests.outcome = "succeeded"
    await tick(env)
    await tick(env)
    view = await packages.view(MANAGER)
    states = {row["resident_id"]: (row["operation"] or {}).get("status") for row in view["instances"]}
    assert states == {LANES[1]: "working", LANES[5]: None} | dict.fromkeys(LANES[:1] + LANES[2:5], "succeeded")


async def test_a_lost_guest_does_not_keep_the_others_waiting(env):
    env.guests.outcome = None
    for resident in LANES[:4]:
        env.guests.fail[resident] = gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
    await packages.check(MANAGER, packages.CheckRequest(resident_ids=LANES[:4]))
    env.now += timedelta(seconds=1)
    await packages.check(MANAGER, packages.CheckRequest(resident_ids=[LANES[4]]))
    await tick(env)
    assert env.guests.started == []
    for _ in range(4):
        await tick(env, 300)
    assert [resident for resident, _, _ in env.guests.started] == [LANES[4]]


async def test_only_the_last_operations_are_kept(env):
    for _ in range(packages.KEEP + 3):
        await check(env)
    async with env.factory() as session:
        assert len((await session.scalars(select(Operation))).all()) == packages.KEEP
