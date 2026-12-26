"""SQL125 is additive and has no seed row."""

import inspect

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.models.second_factor_policy import SecondFactorPolicy
from scripts import bootstrap_schema
from scripts.baseline_migrations import MigrationLedgerError


def test_sql125_is_pinned_and_registered():
    assert bootstrap_schema.load_sql125().startswith("CREATE TABLE IF NOT EXISTS second_factor_policy (")
    table = bootstrap_schema.model_metadata().tables["second_factor_policy"]
    assert table is SecondFactorPolicy.__table__
    assert {c.name: c.nullable for c in table.c} == bootstrap_schema._SQL125_TABLE_COLUMNS
    assert "ensure_sql125(conn)" in inspect.getsource(bootstrap_schema.bootstrap_database)
    assert "_verify_sql125" in inspect.getsource(bootstrap_schema.verify_database)


async def test_sql125_bootstrap_verifies_and_preserves_policy(monkeypatch):
    statement = bootstrap_schema.load_sql125().split(") ENGINE=")[0] + ")"
    monkeypatch.setattr(bootstrap_schema, "load_sql125", lambda: statement)
    engine = create_async_engine("sqlite+aiosqlite://")
    try:
        async with engine.begin() as conn:
            with pytest.raises(MigrationLedgerError, match="second_factor_policy is missing"):
                await conn.run_sync(bootstrap_schema._verify_sql125)
            await bootstrap_schema.ensure_sql125(conn)
            assert (await conn.exec_driver_sql("SELECT * FROM second_factor_policy")).all() == []
            await conn.exec_driver_sql(
                "INSERT INTO second_factor_policy VALUES (1, 'admins', 1, 'admin', '2026-12-24')"
            )
            await bootstrap_schema.ensure_sql125(conn)
            assert (await conn.exec_driver_sql("SELECT scope, revision FROM second_factor_policy")).one() == (
                "admins",
                1,
            )
    finally:
        await engine.dispose()
