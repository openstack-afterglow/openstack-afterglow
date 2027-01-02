"""SQL132 is additive and startup verifies how loans reach their source project."""

import re
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine

from app.models.gpu_resident_volume import GpuVolumeLoanAccess
from scripts import bootstrap_schema as schema
from scripts.baseline_migrations import MigrationLedgerError


def test_verify_sql132():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        with pytest.raises(MigrationLedgerError, match="missing"):
            schema._verify_sql132(conn)
        conn.exec_driver_sql("CREATE TABLE gpu_volume_loan_access (loan_id CHAR(36) PRIMARY KEY)")
        with pytest.raises(MigrationLedgerError, match="verification failed"):
            schema._verify_sql132(conn)
        conn.exec_driver_sql("DROP TABLE gpu_volume_loan_access")
        GpuVolumeLoanAccess.__table__.create(conn)
        schema._verify_sql132(conn)
    engine.dispose()


@pytest.mark.asyncio
async def test_ensure_loads_immutable_idempotent_ddl_that_matches_the_model():
    conn = AsyncMock()
    ddl = schema.load_sql132()
    lines = {line.split()[0]: line for line in ddl.splitlines()[1:]}
    for column in GpuVolumeLoanAccess.__table__.columns:
        assert ("NOT NULL" in lines[column.name]) is not column.nullable
    assert {index.name for index in GpuVolumeLoanAccess.__table__.indexes} == set(re.findall(r"INDEX (\w+)", ddl))
    # Raw DDL and the registered model must agree: both inherit the database character set.
    assert "CHARSET" not in ddl.upper() and "DROP" not in ddl
    for _ in range(2):
        await schema.ensure_sql132(conn)
    assert conn.exec_driver_sql.await_count == conn.run_sync.await_count == 2
