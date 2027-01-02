"""SQL124 is verified, repeatable and leaves old resident bookings whole-VM."""

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.models.db import GpuReservation
from scripts import bootstrap_schema
from scripts.baseline_migrations import MigrationLedgerError


def test_sql124_is_pinned_and_matches_nullable_model():
    assert bootstrap_schema.load_sql124() == "ALTER TABLE gpu_reservations ADD COLUMN gpu_indices JSON NULL;"
    column = GpuReservation.__table__.c.gpu_indices
    assert column.nullable and column.type.none_as_null


@pytest.mark.asyncio
async def test_sql124_verifies_and_preserves_legacy_rows():
    engine = create_async_engine("sqlite+aiosqlite://")
    try:
        async with engine.begin() as conn:
            await conn.exec_driver_sql("CREATE TABLE gpu_reservations (id INTEGER PRIMARY KEY)")
            await conn.exec_driver_sql("INSERT INTO gpu_reservations VALUES (1)")
            with pytest.raises(MigrationLedgerError, match="gpu_indices is missing"):
                await conn.run_sync(bootstrap_schema._verify_sql124)
            await bootstrap_schema.ensure_sql124(conn)
            await bootstrap_schema.ensure_sql124(conn)
            result = await conn.exec_driver_sql("SELECT id, gpu_indices FROM gpu_reservations")
            assert result.one() == (1, None)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_sql124_rejects_non_nullable_column():
    engine = create_async_engine("sqlite+aiosqlite://")
    try:
        async with engine.begin() as conn:
            await conn.exec_driver_sql("CREATE TABLE gpu_reservations (gpu_indices JSON NOT NULL)")
            with pytest.raises(MigrationLedgerError, match="gpu_indices must be nullable"):
                await bootstrap_schema.ensure_sql124(conn)
    finally:
        await engine.dispose()
