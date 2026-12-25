"""Shared volumes: the real services, journal and worker against a cloud and guests that check the safety rules."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException
from openstack.exceptions import BadRequestException, ResourceNotFound
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_resident_package import GpuResidentPackageOperation
from app.models.gpu_resident_resize import GpuResidentResize
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan
from app.models.gpu_shared_volume import GpuSharedVolume, GpuSharedVolumeMember, GpuSharedVolumeNode
from app.services import (
    domain_scope,
    gpu_resident,
    gpu_resident_packages,
    gpu_resident_removal,
    gpu_resident_volume_loans,
    gpu_shared_volume_guest,
    gpu_shared_volume_network,
    nova,
)
from app.services import gpu_reservations as base
from app.services import gpu_resident_volumes as owned
from app.services import gpu_shared_volume_worker as worker
from app.services import gpu_shared_volumes as api

NOW = datetime.now(UTC)
A, B, C = "a", "b", "c"
RID = {key: str(uuid4()) for key in (A, B, C)}
SERVER = {key: str(uuid4()) for key in (A, B, C)}
KEY = {value: key for key, value in [*((k, v) for k, v in RID.items()), *((k, v) for k, v in SERVER.items())]}
OWNER = dict(domain_id="d", project_id="booking-project", user_id="owner")
OTHER = dict(OWNER, user_id="other")
MANAGER = dict(OWNER, user_id="manager")


class Crash(BaseException):
    pass


class Machine:
    def __init__(self, key):
        self.key = key
        self.power = "ACTIVE"
        self.prepared = True
        self.kernel_old = False
        self.table = None
        self.mounted = False
        self.busy = False
        self.restarts = 0


class Cloud:
    """One multiattach volume, three machines and the rules that keep an OCFS2 file system whole."""

    def __init__(self):
        self.block_storage = self
        self.live = None
        self.machines = {key: Machine(key) for key in (A, B, C)}
        self.formats = 0
        self.contents = "blank"
        self.calls = []
        self.crash = None
        self.reject = {}
        self.groups = []

    def _do(self, name, change):
        """Optionally lose the answer after the change, or crash before or after it."""
        if self.crash == (name, "before"):
            self.crash = None
            raise Crash
        if name in self.reject:
            raise self.reject.pop(name)
        change()
        self.calls.append(name)
        if self.crash == (name, "after"):
            self.crash = None
            raise Crash

    # Cinder
    def get_volume(self, identifier):
        if not self.live or self.live.id != identifier:
            raise ResourceNotFound
        return self.live

    def volumes(self, *, name, all_projects):
        assert not all_projects
        return [self.live] if self.live and self.live.name == name else []

    def create_volume(self, *, name, size, volume_type, **kwargs):
        assert self.live is None and volume_type == "multiattach"
        volume = SimpleNamespace(
            id=str(uuid4()),
            project_id="vm-project",
            name=name,
            size=size,
            attachments=[],
            status="available",
            is_multiattach=True,
            **kwargs,
        )
        self._do("create", lambda: setattr(self, "live", volume))

    def delete_volume(self, identifier, **_):
        assert identifier == self.live.id and self.live.attachments == []
        self._do("delete", lambda: setattr(self, "live", None))

    # Nova
    def server(self, _conn, identifier):
        machine = self.machines[KEY[identifier]]
        if machine.power == "GONE":
            raise ResourceNotFound
        return SimpleNamespace(id=identifier, project_id="vm-project", status=machine.power)

    def attachments(self, _conn, identifier):
        self.server(None, identifier)
        if not self.live:
            return []
        return [
            {"volume_id": self.live.id, "server_id": identifier, "delete_on_termination": False}
            for item in self.live.attachments
            if item["server_id"] == identifier
        ]

    def attach(self, _conn, server, volume):
        assert volume == self.live.id and server not in [item["server_id"] for item in self.live.attachments]

        def change():
            self.live.attachments = [*self.live.attachments, {"server_id": server, "volume_id": volume}]
            self.live.status = "in-use"

        self._do("attach", change)

    def detach(self, _conn, server, volume):
        machine = self.machines[KEY[server]]
        assert volume == self.live.id
        assert not machine.mounted or machine.power != "ACTIVE", "detached a mounted volume"

        def change():
            self.live.attachments = [item for item in self.live.attachments if item["server_id"] != server]
            self.live.status = "in-use" if self.live.attachments else "available"

        self._do("detach", change)

    # Guests
    def _reach(self, resident):
        machine = self.machines[KEY[resident.resident_id]]
        if machine.power != "ACTIVE":
            raise worker.gpu_resident_ssh.ManagementSshError(worker.gpu_resident_ssh.UNAVAILABLE)
        return machine

    async def prepare(self, resident, node, *, replace_kernel):
        machine = self._reach(resident)
        if machine.kernel_old:
            return 80 if replace_kernel else 83
        machine.prepared = True
        return 0

    async def reboot(self, resident):
        machine = self._reach(resident)
        assert not machine.mounted
        machine.restarts += 1
        machine.kernel_old, machine.table = False, None
        return 0

    async def apply(self, resident, node, table):
        machine = self._reach(resident)
        if not machine.prepared:
            return 89
        if machine.table and int(machine.table.split(":")[0]) > int(table.split(":")[0]):
            return 76
        machine.table = table
        return 0

    async def guest(self, resident, node, table, member, volume, action, *, check=""):
        machine = self._reach(resident)
        self.calls.append(f"{action}:{machine.key}")
        if action == "status":
            return 0 if machine.mounted else 70
        if action == "unmount":
            if machine.busy:
                return 75
            machine.mounted = False
            return 0
        assert SERVER[machine.key] in [item["server_id"] for item in self.live.attachments]
        if await self.apply(resident, node, table):
            return 89
        if action == "format":
            if self.contents == volume.id:
                return 0
            if self.contents != "blank":
                return 79
            assert len(self.live.attachments) == 1, "formatted a volume that somebody else uses"

            def change():
                self.contents = volume.id
                self.formats += 1

            self._do("format", change)
            return 0
        if self.contents != volume.id:
            return 79
        number = f"{node.number}="
        for other in self.machines.values():
            if other.mounted and other is not machine and other.power == "ACTIVE":
                numbers = [item.split("=")[0] + "=" for item in other.table.split(":")[1].split(",")]
                assert number in numbers, "mounted next to a member that does not know this instance"
        self._do("mount", lambda: setattr(machine, "mounted", True))
        return 0


@pytest_asyncio.fixture
async def env(monkeypatch, tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'shared.sqlite'}")
    models = (GpuReservation, GpuResidentInstance, GpuResidentResize, GpuResidentVolume, GpuResidentVolumeLoan)
    models += (GpuSharedVolumeNode, GpuSharedVolume, GpuSharedVolumeMember, GpuResidentPackageOperation)
    async with engine.begin() as conn:
        for model in models:
            await conn.run_sync(model.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    cloud = Cloud()
    locks = {}

    @asynccontextmanager
    async def storage():
        async with factory() as session:
            try:
                yield session
            finally:
                for lock in reversed(session.info.get("locks", [])):
                    lock.release()

    async def profiles(session, domain, keys):
        for key in sorted(keys):
            lock = locks.setdefault((domain, key), asyncio.Lock())
            await lock.acquire()
            session.info.setdefault("locks", []).append(lock)

    @asynccontextmanager
    async def connection(resident):
        assert resident.project_id == "vm-project"
        yield cloud

    async def native(call, *args, **kwargs):
        return call(*args, **kwargs)

    async def manager(principal):
        return principal["user_id"] == MANAGER["user_id"]

    settings = SimpleNamespace(
        gpu_resident_shared_volumes_enabled=True,
        gpu_resident_shared_volume_type="multiattach",
        gpu_resident_volume_user_gb_limit=100,
    )
    quota = {key: {"limit": -1, "in_use": 0} for key in ("volumes", "gigabytes")}
    notices = []

    async def notify(**kwargs):
        notices.append(kwargs)

    monkeypatch.setattr(base, "_storage", storage)
    monkeypatch.setattr(base, "_lock_profiles", profiles)
    monkeypatch.setattr(domain_scope, "principal_is_domain_manager", manager)
    monkeypatch.setattr(gpu_resident, "_resident_connection", connection)
    for module in (worker, api, owned):
        monkeypatch.setattr(module, "run_native", native)
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    monkeypatch.setattr(owned.cinder, "get_volume_quota", lambda *a, **k: quota)
    monkeypatch.setattr(worker.mail_delivery, "enqueue_notification", notify)
    monkeypatch.setattr(nova, "get_server", cloud.server)
    monkeypatch.setattr(nova, "list_volume_attachments", cloud.attachments)
    monkeypatch.setattr(nova, "attach_volume", cloud.attach)
    monkeypatch.setattr(nova, "detach_volume", cloud.detach)
    monkeypatch.setattr(
        gpu_shared_volume_network,
        "reconcile",
        lambda conn, server, project, addresses: cloud.groups.append((KEY[server], addresses)),
    )
    monkeypatch.setattr(gpu_shared_volume_guest, "prepare", cloud.prepare)
    monkeypatch.setattr(gpu_shared_volume_guest, "reboot", cloud.reboot)
    monkeypatch.setattr(gpu_shared_volume_guest, "apply_nodes", cloud.apply)
    monkeypatch.setattr(gpu_shared_volume_guest, "run", cloud.guest)
    async with factory() as session:
        for number, key in enumerate((A, B, C), 1):
            session.add(
                GpuResidentInstance(
                    resident_id=RID[key],
                    domain_id="d",
                    project_id="vm-project",
                    instance_id=SERVER[key],
                    created_by="manager",
                    name=f"vm-{key}",
                    gpu_profile="gpu",
                    gpu_count=1,
                    resource_class="gpu",
                    profile_fingerprint="f" * 64,
                    status="ready",
                    instance_request={},
                    management="linked",
                    ssh_host_key="pinned",
                    trust_id="trust",
                    floating_ip=f"192.0.2.{number}",
                )
            )
            session.add(booking(RID[key]))
        await session.commit()
    yield SimpleNamespace(factory=factory, cloud=cloud, settings=settings, notices=notices, now=NOW, quota=quota)
    await engine.dispose()


def booking(resident_id, user="owner", **changes):
    values = dict(
        reservation_id=str(uuid4()),
        domain_id="d",
        user_id=user,
        project_id="booking-project",
        resident_id=resident_id,
        access_user=f"resident_{user}",
        revision="a" * 32,
        status="active",
        mode="resident",
        gpu_profile="gpu",
        resource_class="gpu",
        gpu_count=1,
        profile_fingerprint="f" * 64,
        instance_request={},
        starts_at=base._db_time(NOW - timedelta(minutes=5)),
        ends_at=base._db_time(NOW + timedelta(hours=20)),
    )
    return GpuReservation(**{**values, **changes})


async def tick(env, times=1, minutes=3):
    for _ in range(times):
        env.now += timedelta(minutes=minutes)
        await worker.tick(now=env.now)


async def rows(env, model):
    async with env.factory() as session:
        return list(await session.scalars(select(model)))


async def change(env, model, where, **values):
    async with env.factory() as session:
        row = await session.scalar(select(model).where(where))
        for name, value in values.items():
            setattr(row, name, value)
        await session.commit()


async def bookings_of(env, key):
    view = await api.list_shared(MANAGER, RID[key])
    return {item["id"] for item in view["affected"]}


async def prepare(env, *keys, **options):
    for key in keys:
        request = api.PrepareRequest(affected_ids=await bookings_of(env, key), **options)
        await api.prepare(MANAGER, RID[key], request)
    await tick(env, 4)


async def member(env, key, user=OWNER):
    view = await api.list_shared(user, RID[key])
    return next((row for volume in view["volumes"] for row in volume["members"] if row["here"]), None)


async def shared(env, *keys):
    """A volume mounted on every given instance."""
    await prepare(env, *keys)
    created = await api.create(OWNER, RID[keys[0]], "sets", 10)
    await tick(env, 8)
    for key in keys[1:]:
        await api.join(OWNER, RID[key], created["id"])
    await tick(env, 6)
    assert all(env.cloud.machines[key].mounted for key in keys)
    return created["id"]


def refuses(code, status=409):
    return pytest.raises(HTTPException, match=f"{status}: {api.PREFIX}{code}$")


@pytest.mark.asyncio
async def test_one_volume_is_mounted_on_several_instances_and_formatted_once(env):
    volume = await shared(env, A, B, C)
    view = await api.list_shared(OWNER, RID[B])
    row = view["volumes"][0]
    assert row["formatted"] and [item["step"] for item in row["members"]] == ["mounted"] * 3
    assert (await member(env, B))["home_path"] == "~/data/sets"
    assert env.cloud.formats == 1 and env.cloud.live.is_multiattach
    # Every member allows the two others through the firewall of the project network.
    assert {key: addresses for key, addresses in env.cloud.groups}[A] == {"192.0.2.2", "192.0.2.3"}

    await api.leave(OWNER, RID[A], volume)
    await tick(env, 4)
    assert not env.cloud.machines[A].mounted and env.cloud.machines[B].mounted
    assert await member(env, A) is None
    with refuses("in_use"):
        await api.remove(OWNER, RID[B], volume, "sets")
    for key in (B, C):
        await api.leave(OWNER, RID[key], volume)
    await tick(env, 4)
    with refuses("confirmation_required"):
        await api.remove(OWNER, RID[B], volume, "other")
    assert env.cloud.live is not None
    await api.remove(OWNER, RID[B], volume, "sets")
    await tick(env, 3)
    assert env.cloud.live is None and not await rows(env, GpuSharedVolume)


@pytest.mark.asyncio
@pytest.mark.parametrize("step", ["create", "attach", "format", "mount"])
@pytest.mark.parametrize("moment", ["before", "after"])
async def test_a_crash_at_any_step_continues_without_a_second_format(env, step, moment):
    await prepare(env, A)
    await api.create(OWNER, RID[A], "sets", 10)
    env.cloud.crash = (step, moment)
    for _ in range(12):
        try:
            await tick(env)
        except Crash:
            pass
    assert env.cloud.crash is None
    if (step, moment) == ("create", "before"):
        # Cinder has no idempotency key: a create that may have been sent is never sent again.
        assert (await rows(env, GpuSharedVolume))[0].last_error_code == "gpu_shared_volume_create_unconfirmed"
        assert env.cloud.live is None
        return
    assert env.cloud.machines[A].mounted and env.cloud.formats == 1
    assert env.cloud.calls.count("create") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("moment", ["before", "after"])
async def test_a_crash_while_leaving_never_detaches_a_mounted_volume(env, moment):
    volume = await shared(env, A, B)
    await api.leave(OWNER, RID[A], volume)
    env.cloud.crash = ("detach", moment)
    for _ in range(8):
        try:
            await tick(env)
        except Crash:
            pass
    assert await member(env, A) is None
    assert [item["server_id"] for item in env.cloud.live.attachments] == [SERVER[B]]
    assert env.cloud.machines[B].mounted


@pytest.mark.asyncio
async def test_a_volume_with_any_contents_is_never_formatted(env):
    env.cloud.contents = "ext4"
    await prepare(env, A)
    volume = (await api.create(OWNER, RID[A], "sets", 10))["id"]
    await tick(env, 12)
    row = await member(env, A)
    assert (row["step"], row["last_error_code"]) == ("left", "gpu_shared_volume_not_empty")
    assert env.cloud.formats == 0 and env.cloud.contents == "ext4" and env.cloud.live.attachments == []
    await prepare(env, B)
    with refuses("not_formatted"):
        await change(env, GpuSharedVolumeMember, GpuSharedVolumeMember.shared_id == volume, step="attach")
        await api.join(OWNER, RID[B], volume)


@pytest.mark.asyncio
async def test_an_attachment_made_outside_afterglow_is_refused_and_explained(env):
    volume = await shared(env, A)
    stranger = {"server_id": str(uuid4()), "volume_id": env.cloud.live.id}
    env.cloud.live.attachments = [*env.cloud.live.attachments, stranger]
    await prepare(env, B)
    with refuses("outside_attachment"):
        await api.join(OWNER, RID[B], volume)
    # The member that has it mounted stays, with a warning.
    await tick(env, 2)
    assert (await member(env, A))["last_error_code"] == "gpu_shared_volume_outside_attachment"
    assert env.cloud.machines[A].mounted
    # The same between the request and the attachment.
    env.cloud.live.attachments = env.cloud.live.attachments[:1]
    await api.join(OWNER, RID[B], volume)
    env.cloud.live.attachments = [*env.cloud.live.attachments, stranger]
    await tick(env, 4)
    row = await member(env, B)
    assert (row["step"], row["last_error_code"]) == ("left", "gpu_shared_volume_outside_attachment")
    assert not env.cloud.machines[B].mounted and "attach" not in env.cloud.calls[-3:]


@pytest.mark.asyncio
async def test_a_volume_of_another_type_is_refused(env):
    volume = await shared(env, A)
    await prepare(env, B)
    env.cloud.live.is_multiattach = False
    with refuses("type"):
        await api.join(OWNER, RID[B], volume)


@pytest.mark.asyncio
async def test_a_new_member_waits_until_every_mounted_member_knows_it(env):
    volume = await shared(env, A)
    # The instance is running but its worker connection fails, so nobody can say which members it knows.
    await change(env, GpuResidentInstance, GpuResidentInstance.resident_id == RID[A], status="starting")
    await prepare(env, B)
    await api.join(OWNER, RID[B], volume)
    await tick(env, 6)
    row = await member(env, B)
    assert (row["step"], row["last_error_code"]) == ("mount", "gpu_shared_volume_peer_unreachable")
    assert not env.cloud.machines[B].mounted
    # A server that is off holds nothing mounted and does not block the others.
    env.cloud.machines[A].power, env.cloud.machines[A].mounted = "SHUTOFF", False
    await tick(env, 2)
    assert env.cloud.machines[B].mounted
    # After the start it is mounted again, with the list that has the new member.
    env.cloud.machines[A].power, env.cloud.machines[A].table = "ACTIVE", None
    await change(env, GpuResidentInstance, GpuResidentInstance.resident_id == RID[A], status="ready")
    await tick(env, 4)
    assert env.cloud.machines[A].mounted and ",2=" in env.cloud.machines[A].table


@pytest.mark.asyncio
async def test_the_end_of_the_booking_unmounts_and_waits_for_open_files(env):
    volume = await shared(env, A, B)
    env.cloud.machines[A].busy = True
    await change(env, GpuReservation, GpuReservation.resident_id == RID[A], status="completed")
    await tick(env, 6)
    row = await member(env, A)
    assert (row["step"], row["last_error_code"]) == ("unmount", "gpu_shared_volume_busy")
    assert env.cloud.machines[A].mounted and len(env.cloud.live.attachments) == 2
    env.cloud.machines[A].busy = False
    await tick(env, 4)
    assert await member(env, A) is None and len(env.cloud.live.attachments) == 1
    with refuses("active_booking_required"):
        await api.join(OWNER, RID[A], volume)


@pytest.mark.asyncio
@pytest.mark.parametrize("withdrawn", [True, False])
async def test_the_end_of_a_booking_ends_its_programs_before_the_unmount(env, withdrawn):
    await shared(env, A, B)
    booked = GpuReservation.resident_id == RID[A]
    await change(env, GpuReservation, booked, instance_id=SERVER[A], ends_at=base._db_time(env.now))
    env.cloud.calls.clear()
    await tick(env, 3, minutes=0.5)
    assert f"unmount:{A}" not in env.cloud.calls and env.cloud.machines[A].mounted
    if withdrawn:
        await change(env, GpuReservation, booked, status="completed", resource_released_at=base._db_time(env.now))
    else:
        # A withdrawal that does not finish delays the ordinary unmount for two minutes only.
        env.now += timedelta(minutes=1)
    await tick(env, 2, minutes=0)
    assert f"unmount:{A}" in env.cloud.calls and not env.cloud.machines[A].mounted
    assert env.cloud.machines[B].mounted


@pytest.mark.asyncio
async def test_leaving_during_a_booking_does_not_wait_for_its_end(env):
    volume = await shared(env, A)
    await change(env, GpuReservation, GpuReservation.resident_id == RID[A], instance_id=SERVER[A])
    await api.leave(OWNER, RID[A], volume)
    await tick(env, 2, minutes=0)
    assert not env.cloud.machines[A].mounted


def operation(key, **changes):
    now = base._db_time(NOW)
    values = dict(id=str(uuid4()), resident_id=RID[key], active_resident_id=RID[key], domain_id="d", actor_id="manager")
    values |= dict(kind="run", step="running", request={}, affected=[], created_at=now, due_at=now)
    return GpuResidentPackageOperation(**{**values, **changes})


@pytest.mark.asyncio
async def test_package_work_and_shared_volumes_take_turns(env):
    async with env.factory() as session:
        session.add(operation(A))
        await session.commit()
    for call in (
        api.create(OWNER, RID[A], "sets", 10),
        api.prepare(MANAGER, RID[A], api.PrepareRequest(affected_ids=await bookings_of(env, A))),
    ):
        with pytest.raises(HTTPException, match="gpu_resident_packages_in_progress"):
            await call
    await change(env, GpuResidentPackageOperation, GpuResidentPackageOperation.id.is_not(None), active_resident_id=None)
    volume = await shared(env, A, B)
    async with env.factory() as session:
        for reboot in (False, True):
            assert await gpu_resident_packages.volumes_blocker(session, RID[A], reboot=reboot) == "volumes_shared"
            assert await gpu_resident_packages.volumes_blocker(session, RID[C], reboot=reboot) is None
        assert await gpu_resident_removal.is_data_volume(session, env.cloud.live.id)
        # Not reachable through the requests; the worker still keeps its hands off a guest that is changing.
        session.add(operation(A))
        await session.commit()
    await api.leave(OWNER, RID[A], volume)
    env.cloud.calls.clear()
    await tick(env, 3)
    assert not [call for call in env.cloud.calls if call.endswith(f":{A}")] and env.cloud.machines[A].mounted
    await change(
        env,
        GpuResidentPackageOperation,
        GpuResidentPackageOperation.active_resident_id == RID[A],
        active_resident_id=None,
    )
    await tick(env, 4)
    assert await member(env, A) is None and env.cloud.machines[B].mounted


@pytest.mark.asyncio
async def test_a_member_whose_server_is_gone_or_off_leaves(env):
    volume = await shared(env, A, B)
    env.cloud.machines[A].power = "GONE"
    env.cloud.live.attachments = env.cloud.live.attachments[1:]
    env.cloud.machines[B].power, env.cloud.machines[B].mounted = "SHUTOFF", False
    for key in (A, B):
        await api.leave(OWNER, RID[key], volume)
    await tick(env, 5)
    assert not await rows(env, GpuSharedVolumeMember) and env.cloud.live.attachments == []


@pytest.mark.asyncio
async def test_a_volume_detached_outside_afterglow_leaves_and_says_so(env):
    await shared(env, A)
    env.cloud.live.attachments, env.cloud.live.status = [], "available"
    await tick(env, 6)
    assert (await member(env, A))["last_error_code"] == "gpu_shared_volume_detached_outside"
    assert not env.cloud.machines[A].mounted


@pytest.mark.asyncio
async def test_preparation_needs_the_manager_the_bookings_and_consent_to_a_restart(env):
    machine = env.cloud.machines[A]
    machine.kernel_old = True
    with refuses("booking_confirmation"):
        await api.prepare(MANAGER, RID[A], api.PrepareRequest())
    with refuses("booking_confirmation"):
        await api.prepare(MANAGER, RID[A], api.PrepareRequest(allow_restart=True, affected_ids={str(uuid4())}))
    await prepare(env, A)
    node = (await api.list_shared(OWNER, RID[A]))["node"]
    assert (node["ready"], node["last_error_code"]) == (False, "gpu_shared_volume_kernel_needed")
    assert machine.restarts == 0 and env.notices == []
    with refuses("not_prepared"):
        await api.create(OWNER, RID[A], "sets", 10)

    await prepare(env, A, allow_restart=True)
    assert machine.restarts == 1 and [item["user_id"] for item in env.notices] == ["owner"]
    assert (await api.list_shared(OWNER, RID[A]))["node"]["ready"]
    assert (await api.list_shared(OWNER, RID[A]))["affected"] == []  # Only managers see other people's bookings.


@pytest.mark.asyncio
async def test_a_booking_that_started_meanwhile_stops_the_restart(env):
    env.cloud.machines[A].kernel_old = True
    request = api.PrepareRequest(allow_restart=True, affected_ids=await bookings_of(env, A))
    await api.prepare(MANAGER, RID[A], request)
    async with env.factory() as session:
        session.add(booking(RID[A], "other"))
        await session.commit()
    await tick(env, 3)
    assert (await api.list_shared(OWNER, RID[A]))["node"]["last_error_code"] == "gpu_shared_volume_booking_started"
    assert env.cloud.machines[A].restarts == 0


@pytest.mark.asyncio
async def test_an_instance_without_the_module_is_shown_as_not_ready(env):
    volume = await shared(env, A)
    await prepare(env, B)
    env.cloud.machines[B].prepared = False
    await api.join(OWNER, RID[B], volume)
    await tick(env, 5)
    assert not (await api.list_shared(OWNER, RID[B]))["node"]["ready"]
    await tick(env, 4)
    assert (await member(env, B))["last_error_code"] == "gpu_shared_volume_not_prepared"
    assert env.cloud.machines[A].mounted
    # The module is back, for example after the old kernel was started again.
    env.cloud.machines[B].prepared = True
    await tick(env, 2)
    assert (await api.list_shared(OWNER, RID[B]))["node"]["ready"]


@pytest.mark.asyncio
async def test_a_refused_attachment_ends_with_the_reason(env):
    await prepare(env, A)
    await api.create(OWNER, RID[A], "sets", 10)
    env.cloud.reject["attach"] = BadRequestException(http_status=400)
    await tick(env, 6)
    row = await member(env, A)
    assert (row["step"], row["last_error_code"]) == ("left", "gpu_shared_volume_attach_failed")
    # The volume is still blank, so the same instance may try again and format it then.
    await api.join(OWNER, RID[A], (await rows(env, GpuSharedVolume))[0].id)
    await tick(env, 6)
    assert env.cloud.machines[A].mounted and env.cloud.formats == 1


@pytest.mark.asyncio
async def test_numbers_are_never_used_again(env):
    await prepare(env, A, B)
    async with env.factory() as session:
        await session.delete(await session.get(GpuResidentInstance, RID[B]))
        await session.commit()
    await tick(env, 2)
    # The members may still have to recover the journal of an instance that vanished.
    assert ",2=" in gpu_shared_volume_guest.table(await rows(env, GpuSharedVolumeNode))[1]
    await tick(env, 2, minutes=61)
    generation, table = gpu_shared_volume_guest.table(await rows(env, GpuSharedVolumeNode))
    assert table == f"{generation}:1=192.0.2.1" and generation == 3
    await tick(env)
    assert env.cloud.machines[A].table == table
    await prepare(env, C)
    assert {row.number for row in await rows(env, GpuSharedVolumeNode) if not row.retired} == {1, 3}


@pytest.mark.asyncio
async def test_an_address_changes_only_without_a_mounted_volume(env):
    volume = await shared(env, A, B)
    await change(env, GpuResidentInstance, GpuResidentInstance.resident_id == RID[B], floating_ip="192.0.2.99")
    await tick(env, 2)
    assert "192.0.2.99" not in env.cloud.machines[A].table
    await api.leave(OWNER, RID[B], volume)
    await tick(env, 6)
    assert "2=192.0.2.99" in env.cloud.machines[A].table


@pytest.mark.asyncio
async def test_the_feature_is_off_by_default_and_existing_members_can_still_leave(env):
    from app.config import Settings

    assert Settings.model_fields["gpu_resident_shared_volumes_enabled"].default is False
    volume = await shared(env, A)
    env.settings.gpu_resident_shared_volumes_enabled = False
    for call in (
        api.create(OWNER, RID[B], "more", 1),
        api.join(OWNER, RID[B], volume),
        api.prepare(MANAGER, RID[B], api.PrepareRequest()),
    ):
        with refuses("disabled"):
            await call
    await api.leave(OWNER, RID[A], volume)
    await tick(env, 4)
    assert await member(env, A) is None
    await api.remove(OWNER, RID[A], volume, "sets")
    await tick(env, 3)
    assert env.cloud.live is None


@pytest.mark.asyncio
async def test_only_the_owner_and_managers_reach_a_volume(env):
    volume = await shared(env, A)
    assert (await api.list_shared(OTHER, RID[A]))["volumes"] == []
    for call in (api.leave(OTHER, RID[A], volume), api.remove(OTHER, RID[A], volume, "sets")):
        with refuses("not_found", 404):
            await call
    assert (await api.list_shared(MANAGER, RID[A]))["volumes"][0]["is_owner"] is False
    await api.leave(MANAGER, RID[A], volume)
    # An instance of another project cannot use it, because Nova attaches only inside a project.
    await change(env, GpuResidentInstance, GpuResidentInstance.resident_id == RID[C], project_id="elsewhere")
    async with env.factory() as session:
        session.add(
            GpuSharedVolumeNode(
                id=str(uuid4()),
                resident_id=RID[C],
                domain_id="d",
                project_id="elsewhere",
                number=1,
                address="192.0.2.3",
                enrolled=True,
                status="ready",
                step="ready",
                confirmed_ids=[],
                revision=1,
                created_at=base._db_time(NOW),
                updated_at=base._db_time(NOW),
                step_at=base._db_time(NOW),
            )
        )
        await session.commit()
    with refuses("not_found", 404):
        await api.join(OWNER, RID[C], volume)


@pytest.mark.asyncio
async def test_other_screens_and_volumes_leave_a_shared_volume_alone(env, monkeypatch):
    await shared(env, A)
    monkeypatch.setattr(gpu_resident_volume_loans, "get_session_factory", lambda: env.factory)
    with pytest.raises(HTTPException, match="공유 볼륨"):
        await gpu_resident_volume_loans.assert_not_borrowed(env.cloud.live.id)
    await gpu_resident_volume_loans.assert_not_borrowed(str(uuid4()))
    # An instance that expires with its volumes does not take the shared one along.
    assert await gpu_resident_volume_loans.borrowed_volume_ids("vm-project") == {env.cloud.live.id}
    assert await gpu_resident_volume_loans.borrowed_volume_ids("booking-project") == set()
    with pytest.raises(HTTPException, match="name_taken"):
        await owned.request(OWNER, RID[A], "create", name="sets", size=1)
    with pytest.raises(HTTPException, match="gpu_resident_volume_limit"):
        await owned.request(OWNER, RID[A], "create", name="more", size=91)
    async with env.factory() as session:
        with pytest.raises(HTTPException, match="gpu_resident_has_volumes"):
            await owned.assert_empty(session, RID[A])
        assert await api.busy(session, RID[A]) and not await api.busy(session, RID[B])


@pytest.mark.asyncio
async def test_a_refused_create_can_be_cleaned_up_and_made_again(env):
    await prepare(env, A)
    env.cloud.reject["create"] = BadRequestException(http_status=400)
    volume = (await api.create(OWNER, RID[A], "sets", 10))["id"]
    with refuses("name_taken"):
        await api.create(OWNER, RID[A], "sets", 10)
    await tick(env, 3)
    assert (await member(env, A))["last_error_code"] == "gpu_shared_volume_native_rejected"
    await api.remove(OWNER, RID[A], volume, "sets")
    await tick(env, 2)
    assert not await rows(env, GpuSharedVolume)
    await api.create(OWNER, RID[A], "sets", 10)
    await tick(env, 8)
    assert env.cloud.machines[A].mounted


@pytest.mark.asyncio
async def test_a_restarted_instance_mounts_again(env):
    await shared(env, A, B)
    env.cloud.machines[A].mounted, env.cloud.machines[A].table = False, None
    await tick(env, 3)
    assert env.cloud.machines[A].mounted and env.cloud.formats == 1


def test_network_rules_allow_only_prepared_instances():
    class Network:
        def __init__(self):
            self.groups, self.rules, self.updates = [], [], []
            self.server_ports = [
                SimpleNamespace(id="p1", security_group_ids=["default"], is_port_security_enabled=True),
                SimpleNamespace(id="p2", security_group_ids=[], is_port_security_enabled=False),
            ]

        def security_groups(self, **_):
            return self.groups

        def create_security_group(self, **values):
            self.groups.append(SimpleNamespace(id="g1", project_id="vm-project", **values))
            return self.groups[-1]

        def security_group_rules(self, **_):
            return self.rules

        def create_security_group_rule(self, **values):
            assert values["direction"] == "ingress" and values["port_range_min"] == values["port_range_max"] == 7777
            self.rules.append(SimpleNamespace(id=str(len(self.rules)), **values))

        def delete_security_group_rule(self, identifier, **_):
            self.rules = [rule for rule in self.rules if rule.id != identifier]

        def ports(self, *, device_id):
            assert device_id == "server"
            return self.server_ports

        def update_port(self, identifier, *, security_groups):
            self.updates.append((identifier, security_groups))
            self.server_ports[0].security_group_ids = security_groups

    network = Network()
    conn = SimpleNamespace(network=network)
    for addresses in ({"192.0.2.1", "192.0.2.2"}, {"192.0.2.2", "192.0.2.3"}, {"192.0.2.2", "192.0.2.3"}):
        gpu_shared_volume_network.reconcile(conn, "server", "vm-project", addresses)
        assert {rule.remote_ip_prefix for rule in network.rules} == {f"{item}/32" for item in addresses}
    assert len(network.groups) == 1 and network.updates == [("p1", ["default", "g1"])]
