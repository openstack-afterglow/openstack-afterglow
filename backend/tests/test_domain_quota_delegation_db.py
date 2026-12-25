"""Real MariaDB and Redis: the shared lease and row locks protect a domain limit."""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.domain_quotas import DomainQuotaOperation, DomainQuotaPolicy
from app.services import domain_quotas as service

pytestmark = [pytest.mark.db, pytest.mark.asyncio]


@pytest_asyncio.fixture
async def native(monkeypatch):
    url = os.environ.get("AFTERGLOW_TEST_DATABASE_URL")
    if not url or os.environ.get("AFTERGLOW_TEST_REAL_REDIS") != "1":
        pytest.skip("a disposable MariaDB and Redis are required for lease and row-lock races")
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        for model in (DomainQuotaPolicy, DomainQuotaOperation):
            await conn.run_sync(lambda sync, model=model: model.__table__.create(sync, checkfirst=True))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(service, "get_session_factory", lambda: factory)
    monkeypatch.setattr(service, "invalidate", AsyncMock())
    domain = f"quota-{uuid4().hex}"
    limits = {pid: {"instances": 0, "backups": 0} for pid in ("a", "b", "c", "d")}
    projects = {pid: SimpleNamespace(id=pid, name=pid, domain_id=domain, is_enabled=True) for pid in limits}
    conn = SimpleNamespace(
        endpoint_for=lambda _: f"http://{domain}.invalid/v3",
        identity=SimpleNamespace(
            get_domain=lambda did: SimpleNamespace(id=did),
            projects=lambda **_: iter(projects.values()),
            get_project=projects.get,
        ),
    )
    monkeypatch.setattr(
        service.quota_native,
        "get_section",
        lambda _, pid, section: {key: {"limit": value, "in_use": 0} for key, value in limits[pid].items()},
    )
    monkeypatch.setattr(
        service.quota_native, "update_section", lambda _, pid, section, values: limits[pid].update(values)
    )
    yield SimpleNamespace(conn=conn, domain=domain, limits=limits, factory=factory)
    async with factory() as session:
        for model in (DomainQuotaOperation, DomainQuotaPolicy):
            await session.execute(delete(model).where(model.domain_id == domain))
        await session.commit()
    await engine.dispose()


async def test_parallel_managers_fill_but_never_exceed_the_limit(native):
    await service.update_policy(native.conn, native.domain, 0, {"instances": 10, "backups": 20})
    results = await asyncio.gather(
        *(service.update_project(native.conn, pid, {"instances": 4, "backups": 8}) for pid in native.limits),
        return_exceptions=True,
    )
    accepted = [row for row in results if isinstance(row, dict)]
    refused = [row for row in results if isinstance(row, HTTPException)]
    assert (len(accepted), len(refused)) == (2, 2)
    assert {row.status_code for row in refused} == {409}
    assert sum(row["instances"] for row in native.limits.values()) == 8
    async with native.factory() as session:
        rows = (
            await session.execute(select(DomainQuotaOperation).where(DomainQuotaOperation.domain_id == native.domain))
        ).scalars()
        assert [row.status for row in rows] == ["updated", "updated"]


async def test_concurrent_limit_edits_keep_one_revision_winner(native):
    await service.update_policy(native.conn, native.domain, 0, {"instances": 1})
    results = await asyncio.gather(
        *(service.update_policy(native.conn, native.domain, 1, {"instances": value}) for value in (5, 6, 7)),
        return_exceptions=True,
    )
    assert sum(isinstance(row, dict) for row in results) == 1
    assert {row.detail for row in results if isinstance(row, HTTPException)} == {"quota_policy_revision_conflict"}


async def test_snapshot_does_not_wait_for_a_locked_policy_row(native):
    await service.update_policy(native.conn, native.domain, 0, {"instances": 3})
    async with native.factory() as session:
        await session.execute(
            select(DomainQuotaPolicy).where(DomainQuotaPolicy.domain_id == native.domain).with_for_update()
        )
        snapshot = await asyncio.wait_for(service.snapshot(native.conn, native.domain), 5)
    assert snapshot["ceilings"] == {"instances": 3}


async def test_refused_operation_is_superseded_by_its_repetition(native, monkeypatch):
    write = service.quota_native.update_section

    def refuse(*_):
        error = RuntimeError("refused")
        error.http_status = 400
        raise error

    monkeypatch.setattr(service.quota_native, "update_section", refuse)
    first = await service.update_project(native.conn, "a", {"instances": 2})
    assert first["status"] == "partial"
    monkeypatch.setattr(service.quota_native, "update_section", write)
    done = await service.retry_operation(native.conn, native.domain, first["operation_id"])
    assert done["status"] == "updated"
    async with native.factory() as session:
        assert (await session.get(DomainQuotaOperation, first["operation_id"])).status == "superseded"
