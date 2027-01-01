"""Real MariaDB: SQL153 as shipped, run twice, and two administrators changing one host at once."""

import asyncio
import os

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine

from app import database
from app.models.host_provider import HostProvider, HostProviderChange
from app.services import host_providers as service
from scripts import bootstrap_schema

pytestmark = [pytest.mark.db, pytest.mark.asyncio]


@pytest_asyncio.fixture
async def live_db():
    url = os.environ.get("AFTERGLOW_TEST_DATABASE_URL")
    if not url:
        pytest.skip("AFTERGLOW_TEST_DATABASE_URL is not set")
    engine = create_async_engine(url)

    async def drop():
        async with engine.begin() as conn:
            await conn.execute(text("DROP TABLE IF EXISTS host_providers, host_provider_changes"))

    await drop()
    async with engine.connect() as conn:
        await bootstrap_schema.ensure_sql153(conn)
        await bootstrap_schema.ensure_sql153(conn)
        await conn.commit()
    database.init_db(url)
    try:
        yield
    finally:
        await database.close_db()
        await drop()
        await engine.dispose()


async def test_concurrent_changes_keep_one_row_and_an_unbroken_history(live_db):
    async def change(index):
        for _ in range(20):
            try:
                return await service.assign("hv-1", "compute-1", f"dom-{index}", actor_id="admin", reason=None)
            except HTTPException as exc:
                assert exc.status_code in (409, 503)
        raise AssertionError("the change was never stored")

    await asyncio.gather(*(change(index) for index in range(5)))
    async with database.get_session_factory()() as db:
        row = (await db.scalars(select(HostProvider))).one()
        history = (await db.scalars(select(HostProviderChange).order_by(HostProviderChange.id))).all()
    assert len(history) == 5
    previous = None
    for entry in history:
        assert entry.previous_domain_id == previous
        previous = entry.provider_domain_id
    assert row.provider_domain_id == previous
