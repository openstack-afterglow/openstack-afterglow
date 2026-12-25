"""SQL134 is additive and startup verifies the shared-volume journals."""

import re
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine

from app.models.db import GpuResidentInstance
from app.models.gpu_shared_volume import GpuSharedVolume, GpuSharedVolumeMember, GpuSharedVolumeNode
from scripts import bootstrap_schema as schema
from scripts.baseline_migrations import MigrationLedgerError

MODELS = (GpuSharedVolumeNode, GpuSharedVolume, GpuSharedVolumeMember)


def test_verify_sql134():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        with pytest.raises(MigrationLedgerError, match="missing"):
            schema._verify_sql134(conn)
        conn.exec_driver_sql("CREATE TABLE gpu_shared_volume_nodes (id CHAR(36) PRIMARY KEY)")
        with pytest.raises(MigrationLedgerError, match="differs"):
            schema._verify_sql134(conn)
        conn.exec_driver_sql("DROP TABLE gpu_shared_volume_nodes")
        for model in (GpuResidentInstance, *MODELS):
            model.__table__.create(conn)
        schema._verify_sql134(conn)
    engine.dispose()


@pytest.mark.asyncio
async def test_ensure_loads_immutable_idempotent_ddl_that_matches_the_models():
    conn = AsyncMock()
    statements = schema.load_sql134()
    assert len(statements) == len(MODELS)
    for model, ddl in zip(MODELS, statements, strict=True):
        table = model.__table__
        assert ddl.startswith(f"CREATE TABLE IF NOT EXISTS {table.name} (")
        lines = {line.split()[0]: line for line in ddl.splitlines()[1:]}
        for column in table.columns:
            assert ("NOT NULL" in lines[column.name]) is not column.nullable
        named = set(re.findall(r"(?:INDEX|CONSTRAINT) (\w+)", ddl))
        assert named == {item.name for item in (*table.indexes, *table.constraints) if item.name}
        assert "CHARSET" not in ddl.upper() and "DROP" not in ddl
    for _ in range(2):
        await schema.ensure_sql134(conn)
    assert conn.exec_driver_sql.await_count == 2 * len(MODELS) and conn.run_sync.await_count == 2
