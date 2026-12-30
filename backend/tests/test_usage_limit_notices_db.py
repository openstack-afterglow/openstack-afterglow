"""Real MariaDB: SQL152 on an existing table, and one notice when several workers deliver the same event."""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from app import database
from app.models.announcement import Announcement, AnnouncementRead, UserLocale
from app.models.email_delivery import EmailDelivery, EmailOperation
from app.services import usage_limit_notices as svc
from app.services import user_locale
from scripts import bootstrap_schema

pytestmark = [pytest.mark.db, pytest.mark.asyncio]
_TABLES = [model.__table__ for model in (AnnouncementRead, Announcement, UserLocale, EmailDelivery, EmailOperation)]


def _drop(sync):
    for table in _TABLES:
        table.drop(sync, checkfirst=True)


def _create(sync):
    for table in reversed(_TABLES):
        if table is not AnnouncementRead.__table__:
            table.create(sync)
    AnnouncementRead.__table__.create(sync)


@pytest_asyncio.fixture
async def live_db():
    url = os.environ.get("AFTERGLOW_TEST_DATABASE_URL")
    if not url:
        pytest.skip("AFTERGLOW_TEST_DATABASE_URL is not set")
    engine = create_async_engine(url)
    async with engine.begin() as connection:
        await connection.run_sync(_drop)
        await connection.run_sync(_create)
    database.init_db(url)
    try:
        yield engine
    finally:
        await database.close_db()
        async with engine.begin() as connection:
            await connection.run_sync(_drop)
        await engine.dispose()


async def test_sql152_upgrades_a_table_with_rows_and_can_run_again(live_db):
    async with live_db.begin() as connection:
        await connection.execute(text("DROP TABLE user_locales"))
        await connection.execute(
            text(
                "ALTER TABLE announcements DROP INDEX uq_announcement_dedupe, "
                "DROP COLUMN message_data, DROP COLUMN dedupe_key"
            )
        )
        for number in range(2):
            await connection.execute(
                text(
                    "INSERT INTO announcements (created_at, updated_at, created_by_user_id, created_by_username, "
                    "title, body, severity, target_type, is_active) "
                    "VALUES (NOW(), NOW(), 'a', 'a', :title, 'b', 'info', 'all', 1)"
                ),
                {"title": f"old {number}"},
            )
    async with live_db.connect() as connection:
        with pytest.raises(bootstrap_schema.MigrationLedgerError, match="SQL152"):
            await connection.run_sync(bootstrap_schema._verify_sql152)
        for _ in range(2):
            await bootstrap_schema.ensure_sql152(connection)
        assert (await connection.execute(text("SELECT COUNT(*) FROM announcements"))).scalar_one() == 2


async def test_concurrent_deliveries_store_one_notice_and_one_mail(live_db):
    event = svc.Event.model_validate(
        {
            "id": 1,
            "kind": "api_key_weekly",
            "threshold": 100,
            "dedupe_key": "api_key_weekly:7:2026-12-28:100",
            "audience": "user",
            "user_id": "tarsus-user",
            "label": "CLI",
            "used": "9.5",
            "limit": "10",
            "resets_at": (datetime.now(UTC) + timedelta(days=3)).isoformat(),
        }
    )
    results = await asyncio.gather(*(svc._notify("tarsus-user", event) for _ in range(8)), return_exceptions=True)
    # A loser may also see a lock conflict; its event stays unconfirmed and the next pass finds the notice.
    assert results.count(True) == 1, results
    assert await svc._notify("tarsus-user", event) is False
    async with database.get_session_factory()() as session:
        row = await session.scalar(select(Announcement))
        assert row.message_data["name"] == "CLI"
        for model in (Announcement, EmailOperation):
            assert await session.scalar(select(func.count()).select_from(model)) == 1


async def test_first_language_choices_race_to_one_row(live_db):
    await asyncio.gather(*(user_locale.remember("tarsus-user", "ja") for _ in range(4)))
    async with database.get_session_factory()() as session:
        assert [row.locale for row in await session.scalars(select(UserLocale))] == ["ja"]
