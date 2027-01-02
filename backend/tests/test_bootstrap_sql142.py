"""SQL142 is additive and startup verifies the records of S3 access keys that were issued on the web."""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.own_access_key import OwnAccessKey
from app.services import own_access_keys
from scripts import bootstrap_schema as schema
from scripts.baseline_migrations import MigrationLedgerError

COLUMNS = (
    "id CHAR(32) PRIMARY KEY, access_key VARCHAR(64), user_id VARCHAR(64) NOT NULL, project_id VARCHAR(64) NOT NULL"
)


def test_verify_sql142():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        with pytest.raises(MigrationLedgerError, match="missing"):
            schema._verify_sql142(conn)
        for columns in (
            "id CHAR(32) PRIMARY KEY",
            # Everything but the unique access string.
            f"{COLUMNS}, name VARCHAR(100) NOT NULL, created_at DATETIME NOT NULL",
        ):
            conn.exec_driver_sql(f"CREATE TABLE own_access_keys ({columns})")
            with pytest.raises(MigrationLedgerError, match="verification failed"):
                schema._verify_sql142(conn)
            conn.exec_driver_sql("DROP TABLE own_access_keys")
        OwnAccessKey.__table__.create(conn)
        schema._verify_sql142(conn)
    engine.dispose()


async def test_ensure_loads_immutable_idempotent_ddl():
    conn = AsyncMock()
    ddl = schema.load_sql142().upper()
    assert not any(word in ddl for word in ("DROP", "ALTER", "INSERT", "CHARSET", "FOREIGN", "SECRET"))
    for _ in range(2):
        await schema.ensure_sql142(conn)
    assert conn.exec_driver_sql.await_count == conn.run_sync.await_count == 2


def test_the_model_is_registered_and_has_no_column_for_a_secret():
    table = schema.model_metadata().tables["own_access_keys"]
    assert set(table.columns.keys()) == {"id", "access_key", "user_id", "project_id", "name", "created_at"}


@pytest.mark.db
@pytest.mark.parametrize("models_first", [True, False])
@pytest.mark.parametrize("charset", ["utf8mb3", "utf8mb4"])
async def test_records_on_mariadb(models_first, charset, monkeypatch):
    """Real MariaDB: the character set of the database, the unique key and overlapping writers."""
    url = os.environ.get("AFTERGLOW_TEST_DATABASE_URL")
    if not url:
        pytest.skip("AFTERGLOW_TEST_DATABASE_URL is required for the records of S3 access keys")
    engine = create_async_engine(url)
    if engine.dialect.name not in {"mysql", "mariadb"}:
        await engine.dispose()
        pytest.skip("MariaDB is required")
    async with engine.begin() as conn:
        before = (await conn.execute(text("SELECT @@character_set_database"))).scalar_one()
        await conn.execute(text(f"ALTER DATABASE CHARACTER SET {charset}"))
        await conn.execute(text("DROP TABLE IF EXISTS own_access_keys"))
    await engine.dispose()  # A connection keeps the character set that it saw first.
    try:
        async with engine.begin() as conn:
            if models_first:  # What a fresh bootstrap does before the pinned statement.
                await conn.run_sync(OwnAccessKey.__table__.create)
            for _ in range(2):
                await schema.ensure_sql142(conn)
            query = (
                "SELECT TABLE_COLLATION FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'own_access_keys'"
            )
            assert (await conn.execute(text(query))).scalar_one().startswith(charset)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(own_access_keys, "get_session_factory", lambda: factory)
        monkeypatch.setattr(own_access_keys, "is_db_available", lambda: True)
        monkeypatch.setattr(own_access_keys, "is_db_configured", lambda: True)

        row = await own_access_keys.begin("kim", "lab", "백업 키")
        assert await asyncio.to_thread(own_access_keys.reader("kim", "lab")) == (set(), True)
        # Two writers for one issuing: exactly one stores its key.
        results = await asyncio.gather(
            *(own_access_keys.finish(row, access) for access in ("a" * 32, "b" * 32)), return_exceptions=True
        )
        assert sorted(isinstance(result, HTTPException) for result in results) == [False, True]
        [stored] = await own_access_keys.load("kim")
        assert stored.name == "백업 키" and own_access_keys.created_text(stored) == own_access_keys.created_text(row)
        assert await asyncio.to_thread(own_access_keys.reader("kim", "lab")) == ({stored.access_key}, False)
        assert await own_access_keys.names() == {(own_access_keys.key_id(stored.access_key), "kim", "lab"): "백업 키"}

        again = await own_access_keys.begin("kim", "lab", "second")
        with pytest.raises(HTTPException) as refused:
            await own_access_keys.finish(again, stored.access_key)
        assert refused.value.status_code == 503
        late = OwnAccessKey(
            id=again.id, created_at=datetime.now(UTC) - timedelta(seconds=own_access_keys.FINISH_SECONDS + 1)
        )
        with pytest.raises(HTTPException):
            await own_access_keys.finish(late, "c" * 32)
        await own_access_keys.drop([again])
        assert [item.id for item in await own_access_keys.load("kim")] == [row.id] and await own_access_keys.load(
            "lee"
        ) == []

        # Four-byte characters: stored, or refused before Keystone is asked for a key.
        if charset == "utf8mb4":
            assert (await own_access_keys.begin("lee", "lab", "🔑")).name == "🔑"
        else:
            with pytest.raises(HTTPException) as refused:
                await own_access_keys.begin("lee", "lab", "🔑")
            assert (refused.value.status_code, refused.value.detail) == (422, "credential_invalid_input")
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DROP TABLE IF EXISTS own_access_keys"))
            await conn.execute(text(f"ALTER DATABASE CHARACTER SET {before}"))
        await engine.dispose()
