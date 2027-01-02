"""SQL131 is additive and startup verifies the package operation journal."""

import subprocess
import sys
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine

from app.models.db import GpuResidentInstance
from app.models.gpu_resident_package import GpuResidentPackageOperation
from scripts import bootstrap_schema as schema
from scripts.baseline_migrations import MigrationLedgerError

TABLE = "gpu_resident_package_operations"


def test_verify_sql131():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        with pytest.raises(MigrationLedgerError, match="missing"):
            schema._verify_sql131(conn)
        conn.exec_driver_sql(f"CREATE TABLE {TABLE} (id CHAR(36) PRIMARY KEY)")
        with pytest.raises(MigrationLedgerError, match="verification failed"):
            schema._verify_sql131(conn)
        conn.exec_driver_sql(f"DROP TABLE {TABLE}")
        GpuResidentInstance.__table__.create(conn)
        GpuResidentPackageOperation.__table__.create(conn)
        schema._verify_sql131(conn)
    engine.dispose()


async def test_ensure_loads_immutable_idempotent_ddl():
    conn = AsyncMock()
    ddl = schema.load_sql131()
    assert ddl.startswith(f"CREATE TABLE IF NOT EXISTS {TABLE}")
    assert "DROP" not in ddl and "UNIQUE KEY uq_gpu_resident_package_active (active_resident_id)" in ddl
    for _ in range(2):
        await schema.ensure_sql131(conn)
    assert conn.exec_driver_sql.await_count == conn.run_sync.await_count == 2


def test_bootstrap_registers_the_model():
    """Created from the model first, so that the foreign key has the character set of the parent table."""
    listing = "import scripts.bootstrap_schema as b, sys; print(*getattr(b, sys.argv[1])().tables)"
    name = next(name for name in vars(schema) if name.startswith("model_") and callable(getattr(schema, name)))
    result = subprocess.run(
        [sys.executable, "-c", listing, name],
        cwd=schema.MIGRATIONS.parent,
        capture_output=True,
        text=True,
        check=True,
    )
    assert TABLE in result.stdout.split()
