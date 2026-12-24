"""SQL125 is additive and startup verifies the resident-volume constraints."""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine

from app.models.db import GpuResidentInstance
from app.models.gpu_resident_volume import GpuResidentVolume
from scripts import bootstrap_schema as schema
from scripts.baseline_migrations import MigrationLedgerError


def test_verify_sql125():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        with pytest.raises(MigrationLedgerError, match="missing"):
            schema._verify_sql125(conn)
        conn.exec_driver_sql("CREATE TABLE gpu_resident_volumes (id CHAR(36) PRIMARY KEY)")
        with pytest.raises(MigrationLedgerError, match="verification failed"):
            schema._verify_sql125(conn)
        conn.exec_driver_sql("DROP TABLE gpu_resident_volumes")
        GpuResidentInstance.__table__.create(conn)
        GpuResidentVolume.__table__.create(conn)
        schema._verify_sql125(conn)
    engine.dispose()


@pytest.mark.asyncio
async def test_ensure_loads_immutable_idempotent_ddl():
    conn = AsyncMock()
    ddl = schema.load_sql125()
    assert ddl.startswith("CREATE TABLE IF NOT EXISTS gpu_resident_volumes")
    assert "UNIQUE (resident_id, user_id, name)" in ddl
    assert "DROP" not in ddl
    for _ in range(2):
        await schema.ensure_sql125(conn)
    assert conn.exec_driver_sql.await_count == conn.run_sync.await_count == 2
