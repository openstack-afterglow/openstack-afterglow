"""SQL129 is additive and startup verifies the reservation VPN tables."""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine

from app.models.db import GpuResidentInstance
from app.models.gpu_vpn import GpuResidentVpn, GpuVpnGateway, GpuVpnProfile
from scripts import bootstrap_schema as schema
from scripts.baseline_migrations import MigrationLedgerError


def test_verify_sql129():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        with pytest.raises(MigrationLedgerError, match="missing"):
            schema._verify_sql129(conn)
        GpuResidentInstance.__table__.create(conn)
        GpuResidentVpn.__table__.create(conn)
        GpuVpnGateway.__table__.create(conn)
        conn.exec_driver_sql("CREATE TABLE gpu_vpn_profiles (id CHAR(36) PRIMARY KEY)")
        with pytest.raises(MigrationLedgerError, match="gpu_vpn_profiles differs"):
            schema._verify_sql129(conn)
        conn.exec_driver_sql("DROP TABLE gpu_vpn_profiles")
        GpuVpnProfile.__table__.create(conn)
        schema._verify_sql129(conn)
    engine.dispose()


async def test_ensure_loads_immutable_idempotent_ddl_that_matches_the_models():
    conn = AsyncMock()
    statements = schema.load_sql129()
    metadata = schema.model_metadata()
    for name, statement in zip(schema._SQL129_TABLES, statements, strict=True):
        assert statement.startswith(f"CREATE TABLE IF NOT EXISTS {name} (") and "DROP" not in statement
        lines = {line.split()[0]: line for line in statement.splitlines()[1:]}
        for column in metadata.tables[name].columns:
            assert ("NOT NULL" in lines[column.name]) is not column.nullable
    assert not any(word in "".join(statements).lower() for word in ("private_key", "secret", "conf "))
    for _ in range(2):
        await schema.ensure_sql129(conn)
    assert conn.exec_driver_sql.await_count == 6 and conn.run_sync.await_count == 2
