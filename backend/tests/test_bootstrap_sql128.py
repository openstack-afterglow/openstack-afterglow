"""SQL128 is additive and startup verifies the resident-resize journal."""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine

from app.models.db import GpuResidentInstance
from app.models.gpu_resident_resize import GpuResidentResize
from scripts import bootstrap_schema as schema
from scripts.baseline_migrations import MigrationLedgerError


def test_verify_sql128():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        with pytest.raises(MigrationLedgerError, match="missing"):
            schema._verify_sql128(conn)
        conn.exec_driver_sql("CREATE TABLE gpu_resident_resizes (resident_id CHAR(36) PRIMARY KEY)")
        with pytest.raises(MigrationLedgerError, match="verification failed"):
            schema._verify_sql128(conn)
        conn.exec_driver_sql("DROP TABLE gpu_resident_resizes")
        GpuResidentInstance.__table__.create(conn)
        GpuResidentResize.__table__.create(conn)
        schema._verify_sql128(conn)
    engine.dispose()


@pytest.mark.asyncio
async def test_ensure_loads_immutable_idempotent_ddl():
    conn = AsyncMock()
    ddl = schema.load_sql128()
    assert ddl.startswith("CREATE TABLE IF NOT EXISTS gpu_resident_resizes")
    assert "resident_id CHAR(36) NOT NULL PRIMARY KEY" in ddl
    assert "DROP" not in ddl
    for _ in range(2):
        await schema.ensure_sql128(conn)
    assert conn.exec_driver_sql.await_count == conn.run_sync.await_count == 2
