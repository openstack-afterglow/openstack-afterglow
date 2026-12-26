"""The package journal on a real MariaDB: row locks, the unique unfinished operation, JSON and text columns."""

import asyncio
import os

import pytest
import pytest_asyncio
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import create_async_engine

import tests.test_gpu_resident_packages as scenarios
from app.models.activity import ActivityLog
from app.models.db import GpuReservation, GpuReservationCapacityLock, GpuResidentInstance
from app.services import gpu_resident_package_guest as guest
from app.services import gpu_resident_package_worker as worker
from app.services import gpu_resident_packages as packages

pytestmark = [pytest.mark.db, pytest.mark.asyncio]
Operation, RID, CODE = scenarios.Operation, scenarios.RID, scenarios.CODE


@pytest_asyncio.fixture(params=["utf8mb3", "utf8mb4"])
async def env(monkeypatch, request):
    url = os.environ.get("AFTERGLOW_TEST_DATABASE_URL")
    if not url:
        pytest.skip("AFTERGLOW_TEST_DATABASE_URL is required for the package journal")
    engine = create_async_engine(url)
    if engine.dialect.name not in {"mysql", "mariadb"}:
        await engine.dispose()
        pytest.skip("MariaDB is required for row locks")

    async def purge():
        async with engine.begin() as conn:
            for model in (Operation, scenarios.Volume, GpuReservation, GpuResidentInstance, GpuReservationCapacityLock):
                await conn.execute(delete(model).where(model.domain_id == scenarios.DOMAIN))
            await conn.execute(delete(ActivityLog).where(ActivityLog.project_id == "resident-project"))

    async with engine.begin() as conn:
        for model in (*scenarios.MODELS, GpuReservationCapacityLock):
            await conn.run_sync(lambda sync, table=model.__table__: table.create(sync, checkfirst=True))
        ddl = (await conn.exec_driver_sql(f"SHOW CREATE TABLE {Operation.__tablename__}")).one()[1]
        before = "utf8mb4" if "CHARSET=utf8mb4" in ddl else "utf8mb3"
        # Rows and lines must fit the older character set too; the ID columns change with their parent elsewhere.
        await conn.execute(
            text(f"ALTER TABLE {Operation.__tablename__} MODIFY log MEDIUMTEXT CHARACTER SET {request.param}")
        )
    await purge()
    try:
        async with scenarios.prepared(monkeypatch, engine) as state:
            yield state
    finally:
        await purge()
        async with engine.begin() as conn:
            await conn.execute(
                text(f"ALTER TABLE {Operation.__tablename__} MODIFY log MEDIUMTEXT CHARACTER SET {before}")
            )
        await engine.dispose()


@pytest.mark.parametrize(
    "scenario",
    [
        scenarios.test_a_run_repeats_what_its_check_showed,
        scenarios.test_removals_need_the_exact_list,
        scenarios.test_bookings_must_be_named_exactly_and_are_told,
        scenarios.test_a_booking_that_nobody_confirmed_stops_a_waiting_run,
        scenarios.test_a_restart_is_never_automatic_and_needs_confirmation,
        scenarios.test_waits_for_volume_steps_and_a_resize,
        scenarios.test_a_lost_reply_or_a_restart_of_afterglow_starts_nothing_twice,
        scenarios.test_two_workers_cannot_both_record_a_step,
        scenarios.test_a_cancellation_is_passed_on_and_the_guest_decides,
        scenarios.test_instances_work_in_parallel_with_a_limit_and_do_not_stop_each_other,
        scenarios.test_only_the_last_operations_are_kept,
    ],
    ids=lambda scenario: scenario.__name__.removeprefix("test_"),
)
async def test_on_mariadb(env, scenario):
    await scenario(env)


async def test_simultaneous_requests_and_workers_start_one_operation(env):
    request = packages.CheckRequest(resident_ids=[RID], update="all")
    answers = await asyncio.gather(*(packages.check(scenarios.MANAGER, request) for _ in range(6)))
    codes = [answer["items"][0]["error_code"] for answer in answers]
    assert codes.count(None) == 1 and codes.count(CODE + "in_progress") == 5, codes
    await asyncio.gather(*(worker.tick(now=env.now) for _ in range(3)))
    assert len(env.guests.started) == 1
    async with env.factory() as session:
        (row,) = (await session.scalars(select(Operation).where(Operation.resident_id == RID))).all()
    assert (row.outcome, row.active_resident_id) == ("succeeded", None)


async def test_a_cleaned_log_fits_every_character_set(env, monkeypatch):
    raw = "Preparing… 한국어 \U0001f600 <b>x</b>\n".encode() * 2000

    async def sync(resident, row, *, cancel, started, permitted=None):
        return "done", {**scenarios.REPORT, "outcome": "succeeded"}, guest.clean_log(raw)

    monkeypatch.setattr(guest, "sync", sync)
    checked = await scenarios.check(env)
    log = (await packages.read(scenarios.MANAGER, checked))["log"]
    assert len(log) == guest.MAX_LOG and log.endswith("한국어 \ufffd <b>x</b>\n")
