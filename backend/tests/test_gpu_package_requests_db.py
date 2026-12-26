"""Package requests on a real MariaDB: two decisions at once, limits under load, and the columns of SQL 145."""

import asyncio
import os

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import create_async_engine

import tests.test_gpu_package_requests as cases
import tests.test_gpu_resident_packages as scenarios
from app.models.activity import ActivityLog
from app.models.db import GpuReservation, GpuReservationCapacityLock, GpuResidentInstance
from app.services import gpu_package_repositories as repositories
from app.services import gpu_package_requests as requests
from app.services import gpu_resident_package_worker as worker

pytestmark = [pytest.mark.db, pytest.mark.asyncio]
Request, Analysis, CODE = cases.Request, cases.Analysis, cases.CODE


@pytest_asyncio.fixture
async def env(monkeypatch):
    url = os.environ.get("AFTERGLOW_TEST_DATABASE_URL")
    if not url:
        pytest.skip("AFTERGLOW_TEST_DATABASE_URL is required for package requests")
    engine = create_async_engine(url)
    if engine.dialect.name not in {"mysql", "mariadb"}:
        await engine.dispose()
        pytest.skip("MariaDB is required for row locks")
    owned = (Request, Analysis, cases.Inventory, scenarios.Operation, scenarios.Volume, GpuReservation)

    async def purge():
        async with engine.begin() as conn:
            for model in (*owned, GpuResidentInstance, GpuReservationCapacityLock):
                await conn.execute(delete(model).where(model.domain_id == scenarios.DOMAIN))
            await conn.execute(delete(ActivityLog).where(ActivityLog.project_id == "resident-project"))

    async with engine.begin() as conn:
        for model in (*scenarios.MODELS, GpuReservationCapacityLock):
            await conn.run_sync(lambda sync, table=model.__table__: table.create(sync, checkfirst=True))
    await purge()
    try:
        async with cases.prepared(monkeypatch, engine) as state:
            yield state
    finally:
        await purge()
        await engine.dispose()


@pytest.mark.parametrize(
    "scenario",
    [
        cases.test_from_the_question_to_the_installation,
        cases.test_a_rejection_has_a_reason,
        cases.test_an_approval_is_for_exactly_what_was_shown,
        cases.test_removals_and_bookings_are_part_of_the_approval,
        cases.test_a_manager_checks_only_what_was_asked_for,
        cases.test_limits_of_one_person,
        cases.test_what_managers_and_people_with_a_booking_see,
        cases.test_only_a_fresh_usable_analysis_of_this_instance_is_added,
        cases.test_nothing_is_left_when_an_instance_is_removed,
    ],
    ids=lambda scenario: scenario.__name__.removeprefix("test_"),
)
async def test_on_mariadb(env, scenario):
    await scenario(env)


def refusals(answers) -> set[str]:
    assert all(isinstance(item, dict | HTTPException) for item in answers), answers
    return {item.detail for item in answers if isinstance(item, HTTPException)}


async def test_only_one_of_several_approvals_counts(env):
    await cases.later(env)
    request = await cases.ask(env)
    checked = await cases.look(env, request)
    people = (cases.MANAGER, cases.SECOND) * 3
    answers = await asyncio.gather(
        *(cases.approve(request, checked, who=who) for who in people), return_exceptions=True
    )
    (good,) = [item for item in answers if isinstance(item, dict)]
    assert refusals(answers) <= {CODE + "in_progress", CODE + "request_decided"}
    row = await scenarios.read(env, Request, request["id"])
    assert (row.state, row.operation_id) == ("approved", good["id"])
    await asyncio.gather(*(worker.tick(now=env.now) for _ in range(3)))
    assert [kind for _, kind, _ in env.guests.started].count("run") == 1
    async with env.factory() as session:
        logged = await session.scalars(select(ActivityLog).where(ActivityLog.action == "instance.package_request"))
        assert [item.extra["event"] for item in logged].count("approved") == 1


@pytest.mark.parametrize("attempt", range(5))
async def test_an_approval_and_a_cancellation_or_rejection_at_once_agree(env, attempt):
    await cases.later(env)
    request = await cases.ask(env)
    checked = await cases.look(env, request)
    answers = await asyncio.gather(
        cases.approve(request, checked),
        requests.cancel(cases.ALICE, request["id"]),
        cases.reject(request),
        return_exceptions=True,
    )
    assert refusals(answers) == {CODE + "request_decided"}
    assert [isinstance(item, dict) for item in answers].count(True) == 1, answers
    row = await scenarios.read(env, Request, request["id"])
    expected = ("approved", "cancelled", "rejected")[[isinstance(item, dict) for item in answers].index(True)]
    assert row.state == expected and (row.operation_id is not None) == (expected == "approved")


async def test_many_questions_at_once_stay_within_the_limit(env):
    await scenarios.book(env)
    calls = (cases.ask(env, [f"pkg-{number}"]) for number in range(requests.MAX_OPEN + 4))
    answers = await asyncio.gather(*calls, return_exceptions=True)
    assert refusals(answers) == {CODE + "request_limit"}
    async with env.factory() as session:
        assert await session.scalar(select(func.count()).select_from(Request)) == requests.MAX_OPEN


async def test_many_analyses_at_once_stay_within_the_limit(env, monkeypatch):
    await cases.inspect(env)
    monkeypatch.setattr(repositories, "PER_HOUR", 3)
    calls = (cases.analysis(env, names=[f"pkg-{number}"]) for number in range(8))
    answers = await asyncio.gather(*calls, return_exceptions=True)
    assert refusals(answers) == {CODE + "analysis_limit"} and len(env.fetches) == 3
