"""SQL128 is additive and startup verifies the resident-resize journal."""

import re
import subprocess
import sys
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


def test_tables_with_foreign_keys_are_created_from_registered_models():
    """The raw DDL pins utf8mb4; a parent created under another database default needs the inherited charset."""
    # A fresh process: importing a model anywhere in this one registers it and hides an omission.
    listing = "from scripts.bootstrap_schema import model_metadata; print(*model_metadata().tables)"
    root = schema.MIGRATIONS.parent
    result = subprocess.run([sys.executable, "-c", listing], cwd=root, capture_output=True, text=True, check=True)
    registered = set(result.stdout.split())
    checked = set()
    for path in sorted(schema.MIGRATIONS.glob("12[6-9]_*.sql")):
        for statement in path.read_text().split(";"):
            table = re.search(r"CREATE TABLE IF NOT EXISTS (\w+)", statement)
            if table and "FOREIGN KEY" in statement:
                checked.add(table[1])
    assert "gpu_resident_resizes" in checked
    assert checked <= registered
