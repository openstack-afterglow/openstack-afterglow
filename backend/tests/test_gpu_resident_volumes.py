"""Persisted operation recovery and authorization without contacting OpenStack."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from openstack.exceptions import BadRequestException, ResourceNotFound
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.compute import gpu_resident_volumes as routes
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_package_request import GpuPackageRepositoryAnalysis, GpuPackageRequest, GpuResidentPackageInventory
from app.models.gpu_resident_package import GpuResidentPackageOperation
from app.models.gpu_resident_resize import GpuResidentResize
from app.models.gpu_resident_volume import GpuResidentVolume as Volume
from app.models.gpu_resident_volume import GpuResidentVolumeLoan as Loan
from app.models.gpu_resident_volume import GpuVolumeLoanAccess
from app.models.gpu_shared_volume import GpuSharedVolume, GpuSharedVolumeMember, GpuSharedVolumeNode
from app.services import domain_scope, gpu_resident, gpu_resident_volume_guest, nova
from app.services import gpu_reservations as base
from app.services import gpu_resident_volume_worker as worker
from app.services import gpu_resident_volumes as api

NOW = datetime.now(UTC)
RID, SERVER = str(uuid4()), str(uuid4())
OWNER = dict(domain_id="d", project_id="booking-project", user_id="owner")
OTHER = dict(OWNER, user_id="other")
MANAGER = dict(OWNER, user_id="manager")


class Crash(BaseException):
    pass


class Cloud:
    def __init__(self):
        self.block_storage = self
        self.live = None
        self.writes = []
        self.guest_calls = []
        self.mounted = False
        self.busy = False
        self.reject_extend = False
        self.crash_step = None
        self.crash_before = False

    def write(self, step, change):
        if self.crash_step == step and self.crash_before:
            raise Crash
        self.writes.append(step)
        change()
        if self.crash_step == step:
            raise Crash

    def get_volume(self, volume_id):
        if not self.live or self.live.id != volume_id:
            raise ResourceNotFound
        return self.live

    def volumes(self, *, name, all_projects):
        assert not all_projects
        return [self.live] if self.live and self.live.name == name else []

    def create_volume(self, *, name, size, metadata):
        assert self.live is None
        self.write(
            "create",
            lambda: setattr(
                self,
                "live",
                SimpleNamespace(
                    id=str(uuid4()),
                    project_id="vm-project",
                    name=name,
                    size=size,
                    metadata=metadata,
                    attachments=[],
                    status="available",
                ),
            ),
        )

    def attach(self, conn, server, volume):
        assert server == SERVER and volume == self.live.id and not self.live.attachments

        def change():
            self.live.attachments = [{"server_id": server, "volume_id": volume}]
            self.live.status = "in-use"

        self.write("attach", change)

    def detach(self, conn, server, volume):
        assert server == SERVER and volume == self.live.id and not self.mounted

        def change():
            self.live.attachments = []
            self.live.status = "available"

        self.write("detach", change)

    def extend_volume(self, volume, size):
        assert volume == self.live.id and self.live.status == "available"
        if self.reject_extend:
            raise BadRequestException()
        self.write("extend", lambda: setattr(self.live, "size", size))

    def delete_volume(self, volume, **kwargs):
        assert volume == self.live.id and self.live.status == "available" and not self.mounted
        self.write("delete", lambda: setattr(self, "live", None))

    async def guest(self, resident, row, volume, action, size):
        assert volume == self.live.id and len(self.live.attachments) == 1
        self.guest_calls.append(action)
        if action in {"unmount", "cleanup"} and self.busy:
            return 75
        if action not in {"unmount", "cleanup"}:
            assert size == self.live.size
        if self.crash_step == f"guest:{action}" and self.crash_before:
            raise Crash
        self.mounted = action not in {"unmount", "cleanup"}
        if self.crash_step == f"guest:{action}":
            raise Crash
        return 0


@pytest_asyncio.fixture
async def environment(monkeypatch, tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'volumes.sqlite'}")
    async with engine.begin() as conn:
        for model in (
            GpuReservation,
            GpuResidentInstance,
            GpuResidentResize,
            GpuResidentPackageOperation,
            GpuResidentPackageInventory,
            GpuPackageRepositoryAnalysis,
            GpuPackageRequest,
            Volume,
            Loan,
            GpuVolumeLoanAccess,
            GpuSharedVolumeNode,
            GpuSharedVolume,
            GpuSharedVolumeMember,
        ):
            await conn.run_sync(model.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    cloud = Cloud()
    quota = {key: {"limit": -1, "in_use": 0} for key in ("volumes", "gigabytes")}

    @asynccontextmanager
    async def connection(resident):
        assert resident.project_id == "vm-project"
        yield cloud

    async def native(call, *args, **kwargs):
        return call(*args, **kwargs)

    async def manager(principal):
        return principal["user_id"] == MANAGER["user_id"]

    # SQLite has no row locks. Model the original profile lock for ordinary unit
    # tests; the separate schema test verifies the MySQL DDL contract.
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

    monkeypatch.setattr(base, "_storage", storage)
    monkeypatch.setattr(base, "_lock_profiles", profiles)
    monkeypatch.setattr(domain_scope, "principal_is_domain_manager", manager)
    monkeypatch.setattr(gpu_resident, "_resident_connection", connection)
    monkeypatch.setattr(worker, "run_native", native)
    monkeypatch.setattr(api, "run_native", native)
    monkeypatch.setattr(api.cinder, "get_volume_quota", lambda *a, **k: quota)
    monkeypatch.setattr(
        nova, "get_server", lambda *_: SimpleNamespace(id=SERVER, project_id="vm-project", status="ACTIVE")
    )
    monkeypatch.setattr(nova, "list_volume_attachments", lambda *_: cloud.live.attachments)
    monkeypatch.setattr(nova, "attach_volume", cloud.attach)
    monkeypatch.setattr(nova, "detach_volume", cloud.detach)
    monkeypatch.setattr(gpu_resident_volume_guest, "run", cloud.guest)
    async with factory() as session:
        session.add(
            GpuResidentInstance(
                resident_id=RID,
                domain_id="d",
                project_id="vm-project",
                instance_id=SERVER,
                created_by="manager",
                name="vm",
                gpu_profile="gpu",
                gpu_count=1,
                resource_class="gpu",
                profile_fingerprint="f" * 64,
                status="ready",
                instance_request={},
                management="linked",
                ssh_host_key="pinned",
                trust_id="trust",
                floating_ip="192.0.2.1",
            )
        )
        session.add(
            GpuReservation(
                reservation_id=str(uuid4()),
                domain_id="d",
                user_id="owner",
                project_id="booking-project",
                resident_id=RID,
                access_user="resident_owner",
                revision="a" * 32,
                status="active",
                mode="resident",
                gpu_profile="gpu",
                resource_class="gpu",
                gpu_count=1,
                profile_fingerprint="f" * 64,
                instance_request={},
                starts_at=base._db_time(NOW - timedelta(minutes=5)),
                ends_at=base._db_time(NOW + timedelta(hours=6)),
            )
        )
        await session.commit()
    yield SimpleNamespace(factory=factory, cloud=cloud, quota=quota, offset=0)
    await engine.dispose()


async def read(env, identifier):
    async with env.factory() as session:
        return await session.get(Volume, identifier)


async def tick(env):
    # Call the per-row worker directly so the simulated crash propagates.
    env.offset += 3
    now = NOW + timedelta(minutes=env.offset)
    listing = await api.list_volumes(OWNER, RID)
    for item in listing["volumes"]:
        if item["status"] != "working":
            continue
        async with env.factory() as session:
            resident = await session.get(GpuResidentInstance, RID)
        await worker._one(await read(env, item["id"]), resident, now)


async def drive(env, ident, *, until=None):
    for _ in range(30):
        row = await read(env, ident)
        if not row or row.status != "working" or row.step == until:
            return row
        await tick(env)
    pytest.fail("worker never reached a terminal state")


async def create():
    return (await api.request(OWNER, RID, "create", name="data", size=10))["id"]


async def extend(row):
    await api.request(OWNER, RID, "extend", volume=row.id, size=20, revision=row.revision)


@pytest.mark.asyncio
async def test_lifecycle(environment):
    env = environment
    ident = await create()
    row = await drive(env, ident)
    assert row.status == "ready" and row.mount_path == "/mnt/afterglow/resident_owner/data"
    await extend(row)
    row = await drive(env, ident)
    assert (row.status, row.size_gb, row.target_size_gb) == ("ready", 20, None)
    await api.request(OWNER, RID, "remove", volume=ident, name="data")
    assert await drive(env, ident) is None
    assert env.cloud.writes == ["create", "attach", "detach", "extend", "attach", "detach", "delete"]
    assert env.cloud.guest_calls == ["create", "unmount", "grow", "cleanup"]


@pytest.mark.asyncio
@pytest.mark.parametrize("result", [0, 1, "unreachable"])
async def test_volumes_of_an_earlier_release_are_linked_once_for_each_booking(environment, monkeypatch, result):
    env, linked = environment, []

    async def link(resident, user):
        linked.append((resident.resident_id, user))
        if result == "unreachable":
            raise worker.gpu_resident_ssh.ManagementSshError(worker.gpu_resident_ssh.UNAVAILABLE)
        return result

    monkeypatch.setattr(gpu_resident_volume_guest, "link_home", link)
    monkeypatch.setattr(worker, "_linked", set())
    ident = await create()
    await worker.tick(now=NOW)
    assert not linked  # Nothing is mounted yet.
    assert (await drive(env, ident)).status == "ready"
    await worker.tick(now=NOW)
    assert not linked  # The access is not granted yet.

    async def change(**values):
        async with env.factory() as session:
            for row in await session.scalars(select(GpuReservation)):
                for name, value in values.items():
                    setattr(row, name, value)
            await session.commit()

    await change(instance_id=SERVER)
    for _ in range(3):
        await worker.tick(now=NOW)
    assert linked == [(RID, "resident_owner")]
    await change(status="completed")
    await worker.tick(now=NOW)
    await change(status="active", reservation_id=str(uuid4()))
    await worker.tick(now=NOW)
    assert len(linked) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("before", [False, True])
@pytest.mark.parametrize("action", ["create", "attach", "detach", "extend", "delete"])
async def test_crash_checkpoints(environment, action, before):
    env = environment
    ident = await create()
    if action in {"detach", "extend", "delete"}:
        row = await drive(env, ident)
        if action == "delete":
            await api.request(OWNER, RID, "remove", volume=ident, name="data")
        else:
            await extend(row)
    env.cloud.crash_step, env.cloud.crash_before = action, before
    with pytest.raises(Crash):
        await drive(env, ident)
    assert (await read(env, ident)).step == action + "_pending"
    env.cloud.crash_step = None
    row = await drive(env, ident)
    if action == "create" and before:
        assert row.last_error_code == "gpu_resident_volume_create_unconfirmed"
        await api.request(OWNER, RID, "retry", volume=ident)
        assert (await drive(env, ident)).last_error_code == row.last_error_code
        assert env.cloud.writes == []
    elif action == "extend" and before:
        assert (row.step, row.size_gb, env.cloud.mounted) == ("restored", 10, True)
    elif action == "delete":
        assert row is None
    else:
        assert row.status == "ready"
        assert env.cloud.writes.count("create") == 1
    assert env.cloud.writes.count("extend") <= 1
    assert env.cloud.writes.count("delete") <= 1


@pytest.mark.asyncio
@pytest.mark.parametrize("before", [False, True])
@pytest.mark.parametrize("action", ["create", "unmount", "grow", "cleanup", "mount"])
async def test_guest_steps_repeat_after_crash(environment, action, before):
    env = environment
    ident = await create()
    if action != "create":
        row = await drive(env, ident)
        if action == "cleanup":
            await api.request(OWNER, RID, "remove", volume=ident, name="data")
        else:
            env.cloud.reject_extend = action == "mount"
            await extend(row)
    env.cloud.crash_step, env.cloud.crash_before = f"guest:{action}", before
    with pytest.raises(Crash):
        await drive(env, ident)
    previous = await read(env, ident)
    env.cloud.crash_step = None
    row = await drive(env, ident)
    if action == "cleanup":
        assert previous.step == "cleanup" and row is None
    elif action == "mount":
        assert previous.step == "restore_mount" and row.step == "restored"
    else:
        assert previous.step == ("unmount" if action == "unmount" else "mount")
        assert row.status == "ready" and env.cloud.mounted


@pytest.mark.asyncio
async def test_missing_cinder_owner_requires_scoped_list(environment, monkeypatch):
    env = environment
    ident = await create()
    row = await drive(env, ident)
    env.cloud.live.project_id = None
    monkeypatch.setattr(env.cloud, "volumes", lambda **_: [])
    await extend(row)
    assert (await drive(env, ident)).last_error_code == "gpu_resident_volume_identity_unverified"
    assert env.cloud.writes == ["create", "attach"]


@pytest.mark.asyncio
@pytest.mark.parametrize("corrupt", ["project", "tag", "attachment"])
async def test_refuses_foreign_volume(environment, corrupt):
    ident = await create()
    env = environment
    row = await drive(env, ident)
    if corrupt == "project":
        env.cloud.live.project_id = "foreign"
    elif corrupt == "tag":
        env.cloud.live.metadata = {}
    else:
        env.cloud.live.attachments.append({"server_id": "foreign"})
    await extend(row)
    assert (await drive(env, ident)).last_error_code == "gpu_resident_volume_identity_unverified"
    assert env.cloud.writes == ["create", "attach"] and env.cloud.mounted


@pytest.mark.asyncio
async def test_busy_retry_and_provider_failure_restores_filesystem(environment):
    env = environment
    ident = await create()
    row = await drive(env, ident)
    await extend(row)
    env.cloud.busy = True
    row = await drive(env, ident)
    assert row.last_error_code == "gpu_resident_volume_busy" and env.cloud.mounted
    assert env.cloud.writes == ["create", "attach"]
    env.cloud.busy = False
    env.cloud.reject_extend = True
    a = await api.request(OWNER, RID, "retry", volume=ident)
    assert a == await api.request(OWNER, RID, "retry", volume=ident)
    row = await drive(env, ident)
    assert (row.step, row.size_gb, row.status) == ("restored", 10, "error")
    assert env.cloud.guest_calls[-1] == "mount" and env.cloud.mounted
    a = await api.request(OWNER, RID, "retry", volume=ident)
    assert a["status"] == "ready" and a == await api.request(OWNER, RID, "retry", volume=ident)


@pytest.mark.asyncio
async def test_serialized_limits_and_quota(environment, monkeypatch):
    monkeypatch.setattr(api, "get_settings", lambda: SimpleNamespace(gpu_resident_volume_user_gb_limit=15))
    results = await asyncio.gather(
        *(api.request(OWNER, RID, "create", name=n, size=10) for n in ["a", "b"]), return_exceptions=True
    )
    errors = [item.detail for item in results if isinstance(item, HTTPException)]
    assert errors == ["gpu_resident_volume_limit"]
    environment.quota["gigabytes"]["limit"] = 10
    with pytest.raises(HTTPException, match="gpu_resident_volume_quota"):
        await api.request(OWNER, RID, "create", name="c", size=5)
    monkeypatch.setattr(api, "MAX_USER_VOLUMES", 1)
    with pytest.raises(HTTPException, match="gpu_resident_volume_count_limit"):
        await api.request(OWNER, RID, "create", name="c", size=1)


@pytest.mark.asyncio
async def test_http_scope_authorization_confirmation_and_resident_guard(environment):
    app = FastAPI()
    app.include_router(routes.router)
    principal = OWNER
    app.dependency_overrides[routes.get_token_info] = lambda: principal
    app.dependency_overrides[routes.require_project_write] = lambda: principal
    url = f"/gpu-reservations/resident-instances/{RID}/volumes"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(url, json={"name": "data", "size_gb": 16})
        assert response.status_code == 202
        ident = response.json()["id"]
        row = await drive(environment, ident)
        principal = OTHER
        assert (await client.get(url)).json()["volumes"] == []
        assert (await client.post(url, json={"name": "other", "size_gb": 1})).json()["detail"] == (
            "gpu_resident_volume_active_booking_required"
        )
        assert (await client.request("DELETE", f"{url}/{ident}", json={"confirmation": "data"})).status_code == 404
        principal = MANAGER
        assert not (await client.get(url)).json()["volumes"][0]["is_owner"]
        assert (
            await client.post(f"{url}/{ident}/extend", json={"size_gb": 32, "revision": row.revision})
        ).status_code == 404
        assert (await client.request("DELETE", f"{url}/{ident}", json={"confirmation": "wrong"})).status_code == 409
        with pytest.raises(HTTPException, match="gpu_resident_has_volumes"):
            await gpu_resident.remove_resident(MANAGER, RID)
        assert (await client.request("DELETE", f"{url}/{ident}", json={"confirmation": "data"})).status_code == 202
