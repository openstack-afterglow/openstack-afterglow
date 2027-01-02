"""SQL135 is additive and startup verifies the account observation tables."""

import os
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.identity_observation import IdentityObservationState, IdentityUserObservation
from app.services import identity_observations
from scripts import bootstrap_schema as schema
from scripts.baseline_migrations import MigrationLedgerError

TABLES = [IdentityUserObservation.__table__, IdentityObservationState.__table__]


def test_verify_sql135():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        with pytest.raises(MigrationLedgerError, match="missing"):
            schema._verify_sql135(conn)
        IdentityUserObservation.__table__.create(conn)
        conn.exec_driver_sql("CREATE TABLE identity_observation_state (id INT PRIMARY KEY)")
        with pytest.raises(MigrationLedgerError, match="identity_observation_state differs"):
            schema._verify_sql135(conn)
        conn.exec_driver_sql("DROP TABLE identity_observation_state")
        IdentityObservationState.__table__.create(conn)
        schema._verify_sql135(conn)
    engine.dispose()


async def test_ensure_loads_immutable_idempotent_ddl():
    conn = AsyncMock()
    statements = " ".join(schema.load_sql135()).upper()
    assert not any(word in statements for word in ("DROP", "ALTER", "INSERT", "CHARSET", "FOREIGN"))
    for _ in range(2):
        await schema.ensure_sql135(conn)
    assert conn.exec_driver_sql.await_count == 4 and conn.run_sync.await_count == 2


@pytest.mark.db
@pytest.mark.parametrize("models_first", [True, False])
async def test_utf8mb3_database(models_first, monkeypatch):
    """A real MariaDB whose database defaults to utf8mb3 while the server defaults to utf8mb4."""
    url = os.environ.get("AFTERGLOW_TEST_UTF8MB3_DATABASE_URL")
    if not url:
        pytest.skip("AFTERGLOW_TEST_UTF8MB3_DATABASE_URL requires a dedicated utf8mb3 schema")
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            assert (await conn.execute(text("SELECT @@character_set_database"))).scalar_one() == "utf8mb3"
            if models_first:  # What a fresh bootstrap does before the pinned statements.
                await conn.run_sync(lambda sync: IdentityUserObservation.metadata.create_all(sync, tables=TABLES))
            for _ in range(2):
                await schema.ensure_sql135(conn)
            query = (
                "SELECT TABLE_COLLATION FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME LIKE 'identity_%observation%'"
            )
            collations = list((await conn.execute(text(query))).scalars())
            assert len(collations) == 2 and all(value.startswith("utf8mb3") for value in collations)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(identity_observations, "get_session_factory", lambda: factory)
        monkeypatch.setattr(identity_observations, "is_db_available", lambda: True)
        start = datetime(2026, 12, 25, 1, 2, 3, 456789, tzinfo=UTC)
        old = [f"{index:032x}" for index in range(5000)]
        await identity_observations.observe(old, start)
        await identity_observations.observe([*old, "new"], start + timedelta(minutes=10))
        await identity_observations.observe([*old, "late"], start)  # An older listing proves nothing.
        async with factory() as session:
            rows = {row.user_id: row for row in (await session.execute(select(IdentityUserObservation))).scalars()}
        assert len(rows) == 5001 and all(rows[user_id].baseline for user_id in old)
        assert not rows["new"].baseline and rows["new"].absent_at.replace(tzinfo=UTC) == start
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DROP TABLE IF EXISTS identity_user_observations, identity_observation_state"))
        await engine.dispose()
