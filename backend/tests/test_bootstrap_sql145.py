"""SQL145 is additive and startup verifies the tables of package views, repository analyses and package requests."""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine

from app.models.db import GpuResidentInstance
from app.models.gpu_package_request import (
    GpuPackageRepositoryAnalysis,
    GpuPackageRequest,
    GpuResidentPackageInventory,
)
from scripts import bootstrap_schema as schema
from scripts.baseline_migrations import MigrationLedgerError

MODELS = (GpuResidentPackageInventory, GpuPackageRepositoryAnalysis, GpuPackageRequest)


def test_verify_sql145():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        with pytest.raises(MigrationLedgerError, match="missing"):
            schema._verify_sql145(conn)
        GpuResidentInstance.__table__.create(conn)
        for model in MODELS:
            conn.exec_driver_sql(f"CREATE TABLE {model.__tablename__} (id CHAR(36) PRIMARY KEY)")
            with pytest.raises(MigrationLedgerError, match="differs"):
                schema._verify_sql145(conn)
            conn.exec_driver_sql(f"DROP TABLE {model.__tablename__}")
            model.__table__.create(conn)
        schema._verify_sql145(conn)
    engine.dispose()


async def test_ensure_loads_immutable_idempotent_ddl():
    conn = AsyncMock()
    statements = schema.load_sql145()
    ddl = "\n".join(statements).upper()
    assert len(statements) == 3 and "DROP" not in ddl and "CHARSET" not in ddl and "INSERT" not in ddl
    for _ in range(2):
        await schema.ensure_sql145(conn)
    assert conn.exec_driver_sql.await_count == 6 and conn.run_sync.await_count == 2


def test_the_sql_has_every_column_of_the_models():
    for model, statement in zip(MODELS, schema.load_sql145(), strict=True):
        lines = {line.split()[0] for line in statement.splitlines()[1:] if line.startswith("    ")}
        assert set(model.__table__.columns.keys()) == lines - {"CONSTRAINT", "INDEX"}
