"""Exercise transaction boundaries on real InnoDB, with native APIs stubbed."""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.compute import FlavorInfo
from app.models.db import GpuQuota
from app.models.gpu_admission import GpuAdmissionLock
from app.models.gpu_admission import GpuAdmissionReservation as Reservation
from app.services import compute_pools, gpu_quota, gpu_reservations
from app.services import gpu_admission as admission
from scripts.bootstrap_schema import _verify_sql143, ensure_sql143

pytestmark = pytest.mark.db
GPU_A = "CUSTOM_PCI_10DE_2204"
GPU_B = "CUSTOM_PCI_10DE_2330"


@pytest.fixture
async def database(monkeypatch):
    url = os.environ.get("AFTERGLOW_TEST_DATABASE_URL")
    if not url:
        pytest.skip("isolated MariaDB functional URL required")
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(GpuQuota.__table__.create, checkfirst=True)
        await conn.run_sync(Reservation.__table__.drop, checkfirst=True)
        await conn.run_sync(GpuAdmissionLock.__table__.drop, checkfirst=True)
        await ensure_sql143(conn)
        await ensure_sql143(conn)
        await conn.execute(delete(GpuQuota).where(GpuQuota.project_id.in_(["admission-a", "admission-b"])))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(admission, "get_session_factory", lambda: factory)
    monkeypatch.setattr(admission, "is_db_available", lambda: True)
    async with factory.begin() as sess:
        for project in ("admission-a", "admission-b"):
            sess.add_all([GpuQuota(project_id=project, gpu_type=alias, limit=10) for alias in ("RTX3090", "H100")])
    try:
        yield factory
    finally:
        async with engine.begin() as conn:
            await conn.execute(delete(GpuQuota).where(GpuQuota.project_id.in_(["admission-a", "admission-b"])))
            await conn.run_sync(Reservation.__table__.drop)
            await conn.run_sync(GpuAdmissionLock.__table__.drop)
        await engine.dispose()


@pytest.fixture
async def native(monkeypatch):
    caps = {GPU_A: 1, GPU_B: 2}
    projects = {"admission-a", "admission-b"}
    project_cap = {GPU_A: 1, GPU_B: 2}
    by_project = {pid: {} for pid in projects}
    servers = {pid: [] for pid in projects}
    allocations = {}
    conn = SimpleNamespace(compute=SimpleNamespace(servers=lambda **kw: list(servers[kw["project_id"]])))
    client = SimpleNamespace(
        conn=conn, placement="placement", request=lambda _method, url, **_: allocations.get(url.rsplit("/", 1)[-1])
    )
    aliases = [{"name": "RTX3090", "resource_class": GPU_A}, {"name": "H100", "resource_class": GPU_B}]
    flavor = FlavorInfo(
        id="gpu-flavor",
        name="GPU test",
        ram=1024,
        vcpus=1,
        disk=0,
        extra_specs={f"resources:{GPU_A}": "1", f"resources:{GPU_B}": "2"},
    )

    async def snapshot(_conn, pid, *, before_usage):
        await before_usage(client, "test-domain", projects)
        usage = {rc: sum(row.get(rc, 0) for row in by_project.values()) for rc in caps}
        return dict(
            enabled=True,
            policy_ready=True,
            state="active",
            project_id=pid,
            domain_id="test-domain",
            limits=caps.copy(),
            project_limits=project_cap.copy(),
            usage=usage,
            project_usage=by_project[pid].copy(),
            available={rc: max(0, cap - usage[rc]) for rc, cap in caps.items()},
            project_available={rc: max(0, cap - by_project[pid].get(rc, 0)) for rc, cap in project_cap.items()},
            _project_usages={p: row.copy() for p, row in by_project.items()},
            _aliases=aliases,
            _resource_kinds={rc: "gpu" for rc in caps},
        )

    async def books(s, *_args, **_kwargs):
        return s

    monkeypatch.setattr(compute_pools, "project_pool_snapshot", snapshot)
    monkeypatch.setattr(gpu_reservations, "reserve_unlaunched_gpu_capacity", books)
    return SimpleNamespace(
        conn=conn,
        flavor=flavor,
        caps=caps,
        project_cap=project_cap,
        usage=by_project,
        servers=servers,
        allocations=allocations,
    )


async def reserve(native, key, *, project="admission-a", source=admission.DROVER, fit=None):
    return await admission.reserve(
        native.conn,
        project,
        native.flavor.id,
        source=source,
        provisioning_key=key,
        load_flavor=AsyncMock(return_value=native.flavor),
        check_fit=fit,
    )


async def rows(database):
    async with database() as sess:
        return list(await sess.scalars(select(Reservation)))


async def test_domain_race_across_projects_and_direct_create(database, native):
    inside, release = asyncio.Event(), asyncio.Event()

    async def hold_lock(_flavor):
        inside.set()
        await release.wait()

    first = asyncio.create_task(reserve(native, "first", fit=hold_lock))
    await asyncio.wait_for(inside.wait(), 5)
    contenders = [
        asyncio.create_task(reserve(native, "second", project="admission-b")),
        asyncio.create_task(admission.reserve_direct(native.conn, "admission-a", native.flavor)),
    ]
    try:
        done, _ = await asyncio.wait(contenders, timeout=0.15)
        assert not done, "an independent connection passed the quota lock before commit"
    finally:
        release.set()
        results = await asyncio.gather(first, *contenders, return_exceptions=True)
    assert results[0] is None
    assert all(isinstance(error, gpu_quota.GpuQuotaDenied) for error in results[1:])
    [winner] = await rows(database)
    assert winner.demand == {GPU_A: 1, GPU_B: 2}


async def test_duplicate_key_global_even_after_capacity_returns(database, native):
    results = await asyncio.gather(
        reserve(native, "same-Key"), reserve(native, "same-Key", project="admission-b"), return_exceptions=True
    )
    assert sum(result is None for result in results) == 1
    assert sum(isinstance(result, admission.ReservationExists) for result in results) == 1
    async with database.begin() as session:
        row = await session.get(Reservation, (admission.DROVER, "same-Key"))
        row.state = "released"
    with pytest.raises(admission.ReservationExists):
        await reserve(native, "same-Key")
    await reserve(native, "same-key")  # case-sensitive, echoed exactly


async def test_only_counted_allocations_convert_and_conversion_commits_on_denial(database, native):
    await reserve(native, "provision")
    marker = {admission.SERVER_MARKERS[admission.DROVER]: "provision"}
    marked_server = SimpleNamespace(id="server-a", status="ACTIVE", project_id="admission-a")
    setattr(marked_server, "meta" + "data", marker)
    native.servers["admission-a"] = [marked_server]
    for allocation, usage in [({}, {}), ({GPU_A: 1, GPU_B: 2}, {}), ({GPU_A: 1}, {GPU_A: 1, GPU_B: 2})]:
        native.allocations["server-a"] = {
            "project_id": "admission-a",
            "allocations": {"host": {"resources": allocation}},
        }
        native.usage["admission-a"] = usage
        with pytest.raises(gpu_quota.GpuQuotaDenied):
            await reserve(native, "rejected")
        [held] = await rows(database)
        assert held.state == "pending"
    native.allocations["server-a"]["allocations"]["host"]["resources"] = {GPU_A: 1, GPU_B: 2}
    with pytest.raises(gpu_quota.GpuQuotaDenied):
        await reserve(native, "rejected")
    [converted] = await rows(database)
    assert (converted.state, converted.server_id) == ("converted", "server-a")
    native.usage["admission-a"] = {}
    native.servers["admission-a"].clear()
    native.allocations.clear()
    with pytest.raises(admission.ReservationExists):
        await reserve(native, "provision")
    await reserve(native, "new-after-delete")


@pytest.mark.parametrize("limit", [0, 1, None])
async def test_all_gpu_types_and_independent_project_quota(database, native, limit):
    async with database.begin() as sess:
        row = await sess.scalar(
            select(GpuQuota).where(GpuQuota.project_id == "admission-a", GpuQuota.gpu_type == "H100")
        )
        if limit is None:
            await sess.delete(row)
        else:
            row.limit = limit
    error = gpu_quota.GpuQuotaUnavailable if limit is None else gpu_quota.GpuQuotaDenied
    with pytest.raises(error):
        await reserve(native, "quota-denied")
    assert await rows(database) == []


async def test_known_unsubmitted_direct_can_release_but_drover_cannot(database, native):
    key = await admission.reserve_direct(native.conn, "admission-a", native.flavor)
    await admission.release_unsubmitted_direct(key)
    await reserve(native, "drover")
    await admission.release_unsubmitted_direct("drover")
    assert {row.source: row.state for row in await rows(database)} == {"direct": "released", "drover": "pending"}


async def test_orm_first_bootstrap_matches_sql():
    url = os.environ.get("AFTERGLOW_TEST_DATABASE_URL")
    if not url:
        pytest.skip("isolated MariaDB functional URL required")
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            for model in (Reservation, GpuAdmissionLock):
                await conn.run_sync(model.__table__.drop, checkfirst=True)
                await conn.run_sync(model.__table__.create)
            await ensure_sql143(conn)
            await conn.run_sync(_verify_sql143)
            for model in (Reservation, GpuAdmissionLock):
                await conn.run_sync(model.__table__.drop)
    finally:
        await engine.dispose()
