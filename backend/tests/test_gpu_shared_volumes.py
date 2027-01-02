"""Shared volumes: the real services, journal and worker against a cloud and guests that check the safety rules."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from itertools import count
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException
from openstack.exceptions import BadRequestException, ConflictException, ResourceNotFound
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_resident_package import GpuResidentPackageOperation
from app.models.gpu_resident_resize import GpuResidentResize
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan
from app.models.gpu_shared_volume import (
    GpuSharedVolume,
    GpuSharedVolumeClient,
    GpuSharedVolumeFence,
    GpuSharedVolumeMember,
    GpuSharedVolumeNode,
)
from app.services import (
    domain_scope,
    gpu_resident,
    gpu_resident_packages,
    gpu_resident_removal,
    gpu_resident_volume_loans,
    gpu_shared_volume_fence,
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


FLOATING = {A: "192.0.2.1", B: "192.0.2.2", C: "192.0.2.3"}
FIXED = {A: "10.0.0.1", B: "10.0.0.2", C: "10.0.0.3"}


class Network:
    """Neutron as far as shared volumes use it. Every instance is behind a floating IP."""

    def __init__(self):
        self.groups, self.rules, self.numbers = [], [], count()
        self.server_ports = {key: [self.port(key, {FIXED[key]: "subnet"})] for key in (A, B, C)}

    def port(self, key, addresses, **changes):
        fixed = [dict(ip_address=address, subnet_id=subnet) for address, subnet in addresses.items()]
        values = dict(id=f"port-{key}-{'-'.join(addresses)}", device_id=SERVER.get(key, key), project_id="vm-project")
        values |= dict(fixed_ips=fixed, security_group_ids=["default"], is_port_security_enabled=True)
        return SimpleNamespace(**{**values, **changes})

    def move(self, key, address, subnet="subnet"):
        self.server_ports[key] = [self.port(key, {address: subnet})]

    def ports(self, *, device_id):
        return [port for ports in self.server_ports.values() for port in ports if port.device_id == device_id]

    def update_port(self, identifier, *, security_groups):
        port = next(port for ports in self.server_ports.values() for port in ports if port.id == identifier)
        port.security_group_ids = security_groups

    def ips(self, *, floating_ip_address):
        return []

    def security_groups(self, *, name, project_id):
        return self.groups

    def create_security_group(self, **values):
        self.groups.append(SimpleNamespace(id=f"g{next(self.numbers)}", project_id="vm-project", **values))
        return self.groups[-1]

    def security_group_rules(self, *, security_group_id, direction):
        assert direction == "ingress"
        return [rule for rule in self.rules if rule.security_group_id == security_group_id]

    def create_security_group_rule(self, **values):
        assert values["direction"] == "ingress" and values["port_range_min"] == values["port_range_max"] == 7777
        if any(rule.remote_ip_prefix == values["remote_ip_prefix"] for rule in self.rules):
            raise ConflictException(http_status=409)
        self.rules.append(SimpleNamespace(id=str(next(self.numbers)), **values))

    def delete_security_group_rule(self, identifier, *, ignore_missing):
        self.rules = [rule for rule in self.rules if rule.id != identifier]

    @property
    def open(self):
        return {rule.remote_ip_prefix.removesuffix("/32") for rule in self.rules}

    def reaches(self, source, target):
        """Whether the kernel of ``source`` can open TCP 7777 of ``target`` with its fixed address."""
        port = self.server_ports[target][0]
        return self.server_ports[source][0].fixed_ips[0]["ip_address"] in self.open and bool(
            {group.id for group in self.groups} & set(port.security_group_ids)
        )


class Machine:
    def __init__(self, key):
        self.key = key
        self.addresses = {FIXED[key]}
        self.nodes = {}
        self.power = "ACTIVE"
        self.prepared = True
        self.kernel_old = False
        self.table = None
        self.mounted = False
        self.busy = False
        self.restarts = 0
        self.reachable = True
        self.silent = None  # Since when its heartbeat stands still, by the simulated clock.
        self.host = f"host-{key}"
        self.client = None  # Its QEMU process, as Ceph names it.
        self.generation = None
        self.guarded = True
        self.guard = set()  # The confirmations that its guard got.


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
        self.network = Network()
        self.numbers = count(1000)
        self.now = NOW
        self.blocked = set()
        self.strangers = set()
        self.heartbeats = {}  # On the disk: {node number: (generation, machine key)}
        self.ceph_down = False

    # Ceph
    def clients(self, volume):
        assert volume == self.live.id
        if self.ceph_down:
            raise gpu_shared_volume_fence.FenceError("fence_unavailable")
        attached = {KEY[item["server_id"]] for item in self.live.attachments}
        # Ceph forgets a client that does not answer.
        return frozenset(
            machine.client
            for key, machine in self.machines.items()
            if key in attached
            and machine.power == "ACTIVE"
            and not machine.silent
            and machine.client not in self.blocked
        ) | frozenset(self.strangers)

    def block(self, address):
        if self.ceph_down:
            raise gpu_shared_volume_fence.FenceError("fence_unavailable")
        self.calls.append(f"block:{address}")
        self.blocked.add(address)

    def blocked_client(self, volume, address):
        return address in self.blocked and address not in self.clients(volume)

    def stop(self, key):
        """The storage of one machine stops answering. Its management network does not."""
        self.machines[key].silent = self.now

    def restart(self, key):
        """The guest starts again; the QEMU process and its Ceph client stay."""
        machine = self.machines[key]
        machine.mounted, machine.silent, machine.table, machine.nodes, machine.guard = False, None, None, {}, set()

    def age(self, key):
        machine = self.machines[key]
        dead = not machine.mounted or machine.power != "ACTIVE"
        since = machine.silent or (self.now - timedelta(days=1) if dead else self.now)
        return (self.now - since).total_seconds()

    async def report(self, resident, member, volume, confirmed):
        machine = self.machines[KEY[resident.resident_id]]
        if machine.power != "ACTIVE" or not machine.reachable:
            raise worker.gpu_resident_ssh.ManagementSshError(worker.gpu_resident_ssh.UNAVAILABLE)
        if not machine.mounted:
            return gpu_shared_volume_fence.Report(mounted=False)
        if not machine.guarded:
            return gpu_shared_volume_fence.Report(mounted=True)
        machine.guard = set(confirmed.split(","))
        slots = {number: (generation, self.age(key)) for number, (generation, key) in self.heartbeats.items()}
        read_age = (self.now - machine.silent).total_seconds() if machine.silent else 1.0
        return gpu_shared_volume_fence.Report(True, True, False, read_age, slots)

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
        return SimpleNamespace(id=identifier, project_id="vm-project", status=machine.power, host_id=machine.host)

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
            self.machines[KEY[server]].client = f"10.0.0.1:0/{next(self.numbers)}"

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
        machine.kernel_old, machine.table, machine.nodes = False, None, {}
        return 0

    async def apply(self, resident, node, table):
        machine = self._reach(resident)
        if not machine.prepared:
            return 89
        if machine.table and int(machine.table.split(":")[0]) > int(table.split(":")[0]):
            return 76
        wanted = dict(item.split("=") for item in table.partition(":")[2].split(","))
        assert len(set(wanted.values())) == len(wanted), "the kernel knows an address only once"
        stale = any(machine.nodes.get(number, address) != address for number, address in wanted.items())
        if wanted[str(node.number)] not in machine.addresses or stale and machine.mounted:
            return 93 if machine.mounted else 92
        machine.table, machine.nodes = table, wanted
        return 0

    async def guest(self, resident, node, table, member, volume, action, *, check="", confirmed="-"):
        machine = self._reach(resident)
        self.calls.append(f"{action}:{machine.key}")
        if action == "status":
            return 0 if machine.mounted else 70
        if action == "unmount":
            if machine.busy:
                return 75
            machine.mounted = False
            self.heartbeats.pop(node.number, None)
            return 0
        assert SERVER[machine.key] in [item["server_id"] for item in self.live.attachments]
        if rc := await self.apply(resident, node, table):
            return rc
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
                higher, lower = sorted((machine, other), key=lambda item: item.key, reverse=True)
                if not self.network.reaches(higher.key, lower.key) or not self.network.reaches(machine.key, other.key):
                    return 91
                if other.nodes != machine.nodes:
                    return 94  # dlm_match_nodes in the kernel
        if machine.mounted:
            return 0
        assert machine.client not in self.blocked, "mounted through a blocked client"
        for other, (generation, key) in self.heartbeats.items():
            accepted = {f"{other}:{generation}", f"{other}:*"} & set(confirmed.split(","))
            if other != node.number and self.age(key) > 5 and not accepted:
                return 95

        def change():
            machine.mounted, machine.generation = True, f"{next(self.numbers):016x}"
            self.heartbeats[node.number] = (machine.generation, machine.key)

        self._do("mount", change)
        return 0


@pytest_asyncio.fixture
async def env(monkeypatch, tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'shared.sqlite'}")
    models = (GpuReservation, GpuResidentInstance, GpuResidentResize, GpuResidentVolume, GpuResidentVolumeLoan)
    models += (GpuSharedVolumeNode, GpuSharedVolume, GpuSharedVolumeMember, GpuResidentPackageOperation)
    models += (GpuSharedVolumeClient, GpuSharedVolumeFence)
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
        ceph_fence_keyring_path="/etc/ceph/fence.keyring",
        ceph_fence_pool="volumes",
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
    monkeypatch.setattr(gpu_shared_volume_guest, "prepare", cloud.prepare)
    monkeypatch.setattr(gpu_shared_volume_guest, "reboot", cloud.reboot)
    monkeypatch.setattr(gpu_shared_volume_guest, "apply_nodes", cloud.apply)
    monkeypatch.setattr(gpu_shared_volume_guest, "run", cloud.guest)
    monkeypatch.setattr(gpu_shared_volume_guest, "report", cloud.report)
    ceph = SimpleNamespace(clients=cloud.clients, block=cloud.block, blocked=cloud.blocked_client)
    monkeypatch.setattr(gpu_shared_volume_fence, "current", lambda settings: ceph)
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
        env.cloud.now = env.now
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


async def join(env, key, volume):
    """A request at the time of the simulated clock."""
    await api.join(OWNER, RID[key], volume)
    where, now = GpuSharedVolumeMember.resident_id == RID[key], base._db_time(env.now)
    await change(env, GpuSharedVolumeMember, where, created_at=now, updated_at=now, step_at=now)


async def shared(env, *keys):
    """A volume mounted on every given instance."""
    await prepare(env, *keys)
    created = await api.create(OWNER, RID[keys[0]], "sets", 10)
    await tick(env, 11)
    for key in keys[1:]:
        await api.join(OWNER, RID[key], created["id"])
    await tick(env, 6 + 5 * len(keys[1:]))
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
    # Every kernel has the same list, and the group of the project lets all members in.
    nodes = {str(number): FIXED[key] for number, key in enumerate((A, B, C), 1)}
    assert [env.cloud.machines[key].nodes for key in (A, B, C)] == [nodes] * 3
    assert env.cloud.network.open == set(FIXED.values())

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
    await tick(env, 8)
    row = await member(env, B)
    assert (row["step"], row["last_error_code"]) == ("mount", "gpu_shared_volume_peer_unreachable")
    assert not env.cloud.machines[B].mounted
    # A server that is off holds nothing mounted and does not block the others.
    env.cloud.machines[A].power, env.cloud.machines[A].mounted = "SHUTOFF", False
    await tick(env, 6)
    assert env.cloud.machines[B].mounted
    # After the start it is mounted again, with the list that has the new member.
    env.cloud.machines[A].power, env.cloud.machines[A].table = "ACTIVE", None
    await change(env, GpuResidentInstance, GpuResidentInstance.resident_id == RID[A], status="ready")
    # Its Ceph client was blocked while it was off, so with that client it never mounts.
    assert env.cloud.machines[A].client in env.cloud.blocked
    await tick(env, 7)
    assert not env.cloud.machines[A].mounted
    # The start made another QEMU process, which is a new client.
    env.cloud.machines[A].client = "10.0.0.1:0/4242"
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
    await tick(env, 8)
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
    await tick(env, 8)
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
    await tick(env, 9)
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
    assert table == f"{generation}:1=10.0.0.1" and generation == 3
    await tick(env)
    assert env.cloud.machines[A].table == table
    await prepare(env, C)
    assert {row.number for row in await rows(env, GpuSharedVolumeNode) if not row.retired} == {1, 3}


@pytest.mark.asyncio
async def test_an_address_changes_only_without_a_mounted_volume(env):
    volume = await shared(env, A, B)
    # Another floating IP changes nothing: no list holds one.
    await change(env, GpuResidentInstance, GpuResidentInstance.resident_id == RID[B], floating_ip="192.0.2.99")
    before = env.cloud.machines[A].table
    await tick(env, 2)
    assert env.cloud.machines[A].table == before
    env.cloud.network.move(B, "10.0.0.99")
    env.cloud.machines[B].addresses = {"10.0.0.99"}
    await tick(env, 2)
    assert env.cloud.machines[A].table == before
    assert await node_error(env, B) == "address_pending"
    await api.leave(OWNER, RID[B], volume)
    await tick(env, 6)
    assert env.cloud.machines[A].mounted and env.cloud.machines[A].nodes == {"1": "10.0.0.1", "2": "10.0.0.2"}
    # The kernel of the first member still has the old address, so nobody joins until it let the volume go once.
    assert await node_error(env, A) == "address_pending"
    with refuses("peer_address_pending"):
        await api.join(OWNER, RID[B], volume)
    await api.leave(OWNER, RID[A], volume)
    await tick(env, 6)
    for key in (B, A):
        await api.join(OWNER, RID[key], volume)
        await tick(env, 6)
    assert env.cloud.machines[A].mounted and env.cloud.machines[B].mounted
    assert env.cloud.machines[A].nodes == env.cloud.machines[B].nodes == {"1": "10.0.0.1", "2": "10.0.0.99"}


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
    await tick(env, 11)
    assert env.cloud.machines[A].mounted


@pytest.mark.asyncio
async def test_a_restarted_instance_mounts_again(env):
    await shared(env, A, B)
    env.cloud.machines[A].mounted, env.cloud.machines[A].table = False, None
    await tick(env, 3)
    assert env.cloud.machines[A].mounted and env.cloud.formats == 1


async def node_error(env, key):
    code = (await api.list_shared(OWNER, RID[key]))["node"]["last_error_code"]
    return code and code.removeprefix(api.PREFIX)


async def earlier_release(env, *keys, mounted=()):
    """The state that 1.58.17 left: floating IPs in the journal, and in every kernel its own fixed address."""
    volume = await shared(env, *keys)
    for number, key in enumerate(keys, 1):
        await change(env, GpuSharedVolumeNode, GpuSharedVolumeNode.resident_id == RID[key], address=FLOATING[key])
        machine = env.cloud.machines[key]
        machine.nodes = {str(other): FLOATING[item] for other, item in enumerate(keys, 1)}
        machine.nodes[str(number)] = FIXED[key]
        if key not in mounted:
            machine.mounted = False
            left = [item for item in env.cloud.live.attachments if item["server_id"] != SERVER[key]]
            env.cloud.live.attachments, env.cloud.live.status = left, "in-use" if left else "available"
            async with env.factory() as session:
                await session.execute(
                    delete(GpuSharedVolumeMember).where(GpuSharedVolumeMember.resident_id == RID[key])
                )
                await session.commit()
    # The last instance that set the rules had removed its own.
    env.cloud.network.rules = []
    gpu_shared_volume_network.reconcile(env.cloud, SERVER[A], "vm-project", {FLOATING[B]})
    return volume


@pytest.mark.asyncio
async def test_a_member_of_the_earlier_release_keeps_its_list_until_it_leaves(env):
    volume = await earlier_release(env, A, B, mounted=(A,))
    before = dict(env.cloud.machines[A].nodes)
    await tick(env, 5)
    assert env.cloud.machines[A].mounted and env.cloud.machines[A].nodes == before
    assert await node_error(env, A) == "address_pending" and await node_error(env, B) is None
    with refuses("peer_address_pending"):
        await api.join(OWNER, RID[B], volume)
    assert len(env.cloud.live.attachments) == 1
    await api.leave(OWNER, RID[A], volume)
    await tick(env, 6)
    assert await node_error(env, A) is None
    for key in (B, A):
        await api.join(OWNER, RID[key], volume)
        await tick(env, 6)
    assert env.cloud.machines[A].mounted and env.cloud.machines[B].mounted and env.cloud.formats == 1
    assert env.cloud.network.open == {FIXED[A], FIXED[B]}


@pytest.mark.asyncio
async def test_instances_of_the_earlier_release_without_a_mount_move_at_once(env):
    volume = await earlier_release(env, A, B)
    await tick(env, 5)
    assert [env.cloud.machines[key].nodes for key in (A, B)] == [{"1": FIXED[A], "2": FIXED[B]}] * 2
    for key in (B, A):
        await join(env, key, volume)
    await tick(env, 16)
    assert env.cloud.machines[A].mounted and env.cloud.machines[B].mounted


@pytest.mark.asyncio
async def test_the_only_instance_of_the_earlier_release_need_not_leave(env):
    volume = await earlier_release(env, A, mounted=(A,))
    await prepare(env, B)
    await api.join(OWNER, RID[B], volume)
    await tick(env, 6)
    assert env.cloud.machines[A].mounted and env.cloud.machines[B].mounted


@pytest.mark.asyncio
async def test_a_request_that_waits_ends_when_a_peer_turns_out_to_be_outdated(env):
    volume = await earlier_release(env, A, B, mounted=(A,))
    await join(env, B, volume)  # Before the first check of the new release.
    env.cloud.calls.clear()
    await tick(env, 8, minutes=0.25)
    await tick(env, 3)
    assert "attach" not in env.cloud.calls
    row = await member(env, B)
    assert (row["step"], row["last_error_code"]) == ("left", "gpu_shared_volume_peer_address_pending")
    assert len(env.cloud.live.attachments) == 1 and env.cloud.machines[A].mounted


@pytest.mark.asyncio
async def test_an_instance_on_another_network_is_refused_before_anything_changes(env):
    await prepare(env, A)
    env.cloud.network.move(B, "10.9.0.2", "elsewhere")
    env.cloud.machines[B].kernel_old = True
    await prepare(env, B, allow_restart=True)
    assert await node_error(env, B) == "other_network" and env.cloud.machines[B].restarts == 0
    with refuses("other_network"):
        await api.create(OWNER, RID[B], "sets", 10)
    assert env.cloud.network.open == {FIXED[A]}
    # A second interface in the common network is enough, and it is the one that counts.
    env.cloud.network.server_ports[B].append(env.cloud.network.port(B, {FIXED[B]: "subnet"}))
    await prepare(env, B, allow_restart=True)
    assert await node_error(env, B) is None
    assert env.cloud.machines[A].nodes == {"1": FIXED[A], "2": FIXED[B]}


@pytest.mark.asyncio
async def test_an_instance_that_moved_away_leaves_the_lists(env):
    await prepare(env, A, B)
    env.cloud.network.move(B, "10.9.0.2", "elsewhere")
    await tick(env, 3)
    assert await node_error(env, B) == "other_network" and await node_error(env, A) is None
    assert env.cloud.machines[A].nodes == {"1": FIXED[A]}
    env.cloud.network.move(B, FIXED[B])
    await prepare(env, B)
    assert await node_error(env, B) is None
    assert env.cloud.machines[A].nodes == {"1": FIXED[A], "2": FIXED[B]}


@pytest.mark.asyncio
async def test_two_instances_prepared_at_once_on_different_networks_do_not_exclude_each_other(env):
    env.cloud.network.move(B, "10.9.0.2", "elsewhere")
    await prepare(env, A, B)
    assert await node_error(env, A) is None and await node_error(env, B) == "other_network"


@pytest.mark.asyncio
async def test_the_address_of_a_removed_instance_is_not_used_twice(env):
    await prepare(env, A, B)
    async with env.factory() as session:
        await session.delete(await session.get(GpuResidentInstance, RID[B]))
        await session.commit()
    env.cloud.network.server_ports[B] = []
    env.cloud.network.move(C, FIXED[B])
    env.cloud.machines[C].addresses = {FIXED[B]}
    await prepare(env, C)
    assert await node_error(env, C) == "address_in_use"
    await tick(env, 2, minutes=61)
    await prepare(env, C)
    assert await node_error(env, C) is None
    assert env.cloud.machines[A].nodes == {"1": FIXED[A], "3": FIXED[B]}


@pytest.mark.asyncio
async def test_a_second_member_names_the_missing_connection_and_can_join_again(env, monkeypatch):
    volume = await shared(env, A)
    await prepare(env, B)
    reconcile = gpu_shared_volume_network.reconcile
    monkeypatch.setattr(gpu_shared_volume_network, "reconcile", lambda *_: None)
    env.cloud.network.rules = []
    await join(env, B, volume)
    await tick(env, 8, minutes=0.5)
    row = await member(env, B)
    assert (row["step"], row["last_error_code"]) == ("mount", "gpu_shared_volume_no_connection")
    await tick(env, 5)
    row = await member(env, B)
    assert (row["step"], row["last_error_code"]) == ("left", "gpu_shared_volume_no_connection")
    assert env.cloud.machines[A].mounted and len(env.cloud.live.attachments) == 1
    # The worker repairs the rules by itself, also when no list changes.
    monkeypatch.setattr(gpu_shared_volume_network, "reconcile", reconcile)
    await tick(env, 2)
    await api.join(OWNER, RID[B], volume)
    await tick(env, 8)
    assert env.cloud.machines[B].mounted and (await member(env, B))["last_error_code"] is None


@pytest.mark.asyncio
async def test_a_different_list_is_named_and_a_short_difference_does_no_harm(env):
    volume = await shared(env, A)
    await prepare(env, B)
    nodes, env.cloud.machines[A].nodes = env.cloud.machines[A].nodes, {"1": FIXED[A], "2": FLOATING[B]}
    await join(env, B, volume)
    await tick(env, 6, minutes=0.5)
    assert (await member(env, B))["last_error_code"] == "gpu_shared_volume_address_table"
    env.cloud.machines[A].nodes = nodes
    await tick(env, 2, minutes=0.5)
    assert env.cloud.machines[B].mounted and (await member(env, B))["last_error_code"] is None


@pytest.mark.asyncio
async def test_an_address_that_the_guest_does_not_have_is_named(env):
    await prepare(env, A)
    env.cloud.machines[B].addresses = {"10.0.0.77"}
    await prepare(env, B)
    assert await node_error(env, B) == "address_missing"
    env.cloud.machines[B].addresses = {FIXED[B]}
    await tick(env, 2)
    assert await node_error(env, B) is None


def network_with(servers):
    network = Network()
    addresses = {f"server-{number}": f"10.0.0.{number}" for number in range(1, servers + 1)}
    network.server_ports = {key: [network.port(key, {address: "subnet"})] for key, address in addresses.items()}
    return network, SimpleNamespace(network=network), addresses


@pytest.mark.parametrize("members", [2, 3, 8])
@pytest.mark.parametrize("backwards", [False, True])
def test_network_rules_converge_from_any_order(members, backwards):
    network, conn, addresses = network_with(members)
    # What 1.58.17 left behind: every instance removed what the one before had added.
    for number in range(1, members + 1):
        gpu_shared_volume_network.reconcile(conn, f"server-{number}", "vm-project", {f"192.0.2.{number}"})
    for server in sorted(addresses, reverse=backwards):
        gpu_shared_volume_network.reconcile(conn, server, "vm-project", set(addresses.values()))
        assert network.open == set(addresses.values())
    assert len(network.groups) == 1 and len(network.rules) == members
    for ports in network.server_ports.values():
        assert ports[0].security_group_ids == ["default", network.groups[0].id]


def test_two_members_that_add_the_same_rule_at_once_do_not_fail():
    network, conn, addresses = network_with(2)
    create, other = network.create_security_group_rule, []

    def race(**values):
        if not other:
            other.append(create(**values))
        create(**values)

    network.create_security_group_rule = race
    gpu_shared_volume_network.reconcile(conn, "server-1", "vm-project", set(addresses.values()))
    assert network.open == set(addresses.values())

    def full(**_):
        raise ConflictException(http_status=409)

    network.create_security_group_rule = full
    with pytest.raises(ConflictException):
        gpu_shared_volume_network.reconcile(conn, "server-1", "vm-project", {"10.0.0.77"})


def test_a_port_without_security_is_left_alone():
    network, conn, _ = network_with(1)
    network.server_ports["server-1"][0].is_port_security_enabled = False
    gpu_shared_volume_network.reconcile(conn, "server-1", "vm-project", {"10.0.0.1"})
    assert network.server_ports["server-1"][0].security_group_ids == ["default"]


def test_the_address_of_a_member_comes_from_its_port():
    network, conn, _ = network_with(3)

    def address(server, peers=(), known=(None,), floating=None):
        peers = [(peer, recorded, False) for peer, recorded in peers]
        return gpu_shared_volume_network.member_address(conn, "vm-project", server, peers, "", list(known), floating)

    assert address("server-1") == "10.0.0.1"
    assert address("server-1", known=["192.0.2.1"]) == "10.0.0.1"
    # Two interfaces: the subnet of the others decides, then what is known, then the target of the floating IP.
    network.server_ports["server-2"].append(network.port("server-2", {"10.5.0.2": "second"}))
    assert address("server-2", [("server-1", "10.0.0.1")]) == "10.0.0.2"
    assert address("server-2", known=["10.5.0.2"]) == "10.5.0.2"
    with pytest.raises(gpu_shared_volume_network.Refused, match="address_unknown"):
        address("server-2")
    network.ips = lambda *, floating_ip_address: [SimpleNamespace(fixed_ip_address="10.5.0.2")]
    assert address("server-2", known=["192.0.2.2"], floating="192.0.2.2") == "10.5.0.2"
    # A peer whose recorded address is not on its port says nothing about the network.
    assert address("server-3", [("server-1", "192.0.2.1"), ("server-2", "10.0.0.2")]) == "10.0.0.3"
    with pytest.raises(gpu_shared_volume_network.Refused, match="other_network"):
        address("server-3", [("server-2", "10.5.0.2")])
    # Ports of another project and IPv6 do not count.
    network.server_ports["server-3"][0].project_id = "foreign"
    with pytest.raises(gpu_shared_volume_network.Refused, match="address_unknown"):
        address("server-3")
    network.server_ports["server-3"] = [network.port("server-3", {"2001:db8::3": "subnet"})]
    with pytest.raises(gpu_shared_volume_network.Refused, match="address_unknown"):
        address("server-3")


# Fencing: nobody may recover the journal of a member that could still write.


async def client(env, key):
    member = await member_row(env, key)
    async with env.factory() as session:
        return await session.get(GpuSharedVolumeClient, member.id)


async def member_row(env, key):
    return next((row for row in await rows(env, GpuSharedVolumeMember) if row.resident_id == RID[key]), None)


def blocks(env):
    return [call.removeprefix("block:") for call in env.cloud.calls if call.startswith("block:")]


def confirmation(env, key, machine=None):
    number = next(number for number, (_, owner) in env.cloud.heartbeats.items() if owner == key)
    return f"{number}:{(machine or env.cloud.machines[key]).generation}"


@pytest.mark.asyncio
async def test_a_member_without_storage_is_blocked_before_the_others_hear_of_it(env):
    volume = await shared(env, A, B, C)
    victim = env.cloud.machines[B]
    assert (await client(env, B)).address == victim.client
    env.cloud.stop(B)
    await tick(env, 3)  # 9 minutes: it may still come back.
    assert not blocks(env) and (await member(env, B))["step"] == "mounted"
    await tick(env, 2)
    assert blocks(env) == [victim.client]
    await tick(env, 2)
    assert (await member(env, B))["step"] == "fenced"
    assert (await member(env, B))["last_error_code"] == api.PREFIX + "fenced"
    assert all(confirmation(env, B) in env.cloud.machines[key].guard for key in (A, C))
    assert (await member(env, A))["step"] == "mounted" and env.cloud.machines[A].mounted
    # Nothing is taken from the machine while it may have the volume mounted.
    assert SERVER[B] in [item["server_id"] for item in env.cloud.live.attachments]

    env.cloud.restart(B)
    await tick(env, 4)
    row = await member(env, B)
    assert (row["step"], row["last_error_code"]) == ("left", api.PREFIX + "fenced")
    assert SERVER[B] not in [item["server_id"] for item in env.cloud.live.attachments]
    await join(env, B, volume)
    await tick(env, 6)
    assert (await member(env, B))["step"] == "mounted" and victim.client not in env.cloud.blocked


@pytest.mark.asyncio
async def test_a_broken_management_network_never_blocks_a_member(env):
    await shared(env, A, B)
    env.cloud.machines[B].reachable = False
    await tick(env, 20)
    assert not blocks(env) and (await member(env, B))["step"] == "mounted"


@pytest.mark.asyncio
async def test_nobody_is_blocked_when_the_storage_of_all_members_is_away(env):
    await shared(env, A, B)
    env.cloud.stop(A)
    env.cloud.stop(B)
    await tick(env, 20)
    assert not blocks(env) and not await rows(env, GpuSharedVolumeFence)


@pytest.mark.asyncio
@pytest.mark.parametrize("doubt", ["stranger", "moved", "ceph"])
async def test_what_cannot_be_proven_is_never_confirmed(env, doubt):
    await shared(env, A, B)
    await tick(env)
    env.cloud.stop(B)
    if doubt == "stranger":
        env.cloud.strangers.add("10.0.0.9:0/77")
    elif doubt == "moved":
        env.cloud.machines[B].host = "another-host"
    else:
        env.cloud.ceph_down = True
    await tick(env, 12)
    row = await member(env, B)
    assert row["step"] == "fence" and not await rows(env, GpuSharedVolumeFence)
    reason = "fence_unavailable" if doubt == "ceph" else "fence_unknown_client"
    assert row["last_error_code"] == api.PREFIX + reason
    assert confirmation(env, B) not in env.cloud.machines[A].guard
    env.cloud.strangers.clear()
    env.cloud.ceph_down = False
    env.cloud.machines[B].host = f"host-{B}"
    await tick(env, 4)
    assert (await member(env, B))["step"] == "fenced" and confirmation(env, B) in env.cloud.machines[A].guard


@pytest.mark.asyncio
async def test_a_server_that_is_off_is_blocked_too_and_mounts_again_with_a_new_client(env):
    await shared(env, A, B)
    machine = env.cloud.machines[B]
    address = machine.client
    machine.power = "SHUTOFF"
    await tick(env, 3)
    assert blocks(env) == [address] and confirmation(env, B) in env.cloud.machines[A].guard
    assert (await member(env, B))["step"] == "off" and (await member(env, A))["step"] == "mounted"
    env.cloud.restart(B)
    machine.power, machine.client = "ACTIVE", "10.0.0.1:0/4242"
    await tick(env, 6)
    assert (await member(env, B))["step"] == "mounted" and (await client(env, B)).address == "10.0.0.1:0/4242"
    assert (await client(env, B)).blocked_at is None


@pytest.mark.asyncio
async def test_after_a_failure_of_all_the_first_one_waits_until_the_other_is_cut_off(env):
    await shared(env, A, B)
    env.cloud.stop(B)
    env.cloud.machines[B].reachable = False
    env.cloud.restart(A)
    await tick(env, 3)
    assert not env.cloud.machines[A].mounted and not blocks(env)
    assert (await member(env, A))["last_error_code"] == api.PREFIX + "peer_unreachable"
    env.cloud.machines[B].power = "SHUTOFF"
    await tick(env, 8)
    assert blocks(env) and env.cloud.machines[A].mounted


@pytest.mark.asyncio
async def test_a_new_member_waits_while_another_one_is_silent(env):
    volume = await shared(env, A, B)
    await prepare(env, C)
    env.cloud.stop(B)
    env.cloud.strangers.add("10.0.0.9:0/77")  # So that nothing can be confirmed.
    await tick(env, 6)
    await join(env, C, volume)
    env.cloud.strangers.clear()
    env.cloud.ceph_down = True
    await tick(env, 3)
    assert not env.cloud.machines[C].mounted
    env.cloud.ceph_down = False
    await tick(env, 12)
    assert env.cloud.machines[C].mounted and confirmation(env, B) in env.cloud.machines[A].guard


@pytest.mark.asyncio
async def test_a_migrated_member_gets_its_new_client_recorded(env):
    await shared(env, A, B)
    env.cloud.machines[B].client = "10.0.0.2:0/5"
    env.cloud.machines[B].host = "another-host"
    await tick(env)
    assert (await client(env, B)).address is None and (await client(env, B)).seen_at is None
    await tick(env, 2)
    row = await client(env, B)
    assert (row.address, row.host_id) == ("10.0.0.2:0/5", "another-host") and not blocks(env)


@pytest.mark.asyncio
async def test_without_the_fencing_account_the_switch_alone_allows_nothing(env):
    volume = await shared(env, A)
    env.settings.ceph_fence_keyring_path = ""
    view = await api.list_shared(OWNER, RID[A])
    assert view["enabled"] and not view["protected"]
    with refuses("fence_missing"):
        await api.create(OWNER, RID[A], "more", 10)
    with refuses("fence_missing"):
        await api.join(OWNER, RID[B], volume)
    with refuses("fence_missing"):
        await api.prepare(MANAGER, RID[B], api.PrepareRequest())
    await api.leave(OWNER, RID[A], volume)
    await tick(env, 4)
    assert await member(env, A) is None


@pytest.mark.asyncio
async def test_nobody_joins_a_member_that_an_earlier_release_mounted(env):
    volume = await shared(env, A)
    await prepare(env, B)
    async with env.factory() as session:
        await session.execute(delete(GpuSharedVolumeClient))
        await session.commit()
    await join(env, B, volume)
    await tick(env, 4)
    assert (await member(env, B))["last_error_code"] == api.PREFIX + "peer_unguarded"
    assert not env.cloud.machines[B].mounted and env.cloud.machines[A].mounted


@pytest.mark.asyncio
async def test_a_missing_guard_is_shown_and_keeps_others_out(env):
    volume = await shared(env, A)
    await prepare(env, B)
    env.cloud.machines[A].guarded = False
    await tick(env, 2)
    assert (await member(env, A))["last_error_code"] == api.PREFIX + "guard_missing"
    await join(env, B, volume)
    await tick(env, 6)
    assert not env.cloud.machines[B].mounted
    env.cloud.machines[A].guarded = True
    await tick(env, 4)
    assert (await member(env, A))["last_error_code"] is None and env.cloud.machines[B].mounted


@pytest.mark.asyncio
async def test_a_member_that_stops_right_after_its_mount_is_cut_off_as_well(env):
    await shared(env, A)
    await prepare(env, B)
    await join(env, B, (await rows(env, GpuSharedVolume))[0].id)
    while not env.cloud.machines[B].mounted:
        await tick(env)
    env.cloud.stop(B)
    await tick(env, 10)
    assert (await client(env, B)).generation is None
    assert (await member(env, B))["step"] == "fenced" and confirmation(env, B) in env.cloud.machines[A].guard
