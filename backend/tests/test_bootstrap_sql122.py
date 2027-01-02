"""SQL122 (OIDC signup approval) is a bootstrap prerequisite: applied when absent, verified always."""

from __future__ import annotations

import pytest
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import create_async_engine

from app.models.enrollment_policy import NativeMappingRule
from scripts import bootstrap_schema
from scripts.baseline_migrations import MigrationLedgerError

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def old_schema(tmp_path):
    """The two pre-122 tables without any SQL122 column, and no rule table."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'old.db'}")
    async with engine.begin() as conn:
        await conn.exec_driver_sql("CREATE TABLE enrollment_policy (id INTEGER PRIMARY KEY)")
        await conn.exec_driver_sql("CREATE TABLE signup_requests (id VARCHAR(36) PRIMARY KEY)")
    yield engine
    await engine.dispose()


def test_sql122_is_pinned_additive_and_matches_the_models():
    steps = bootstrap_schema.load_sql122()
    columns = {(table, column) for table, column, _ in steps if column}
    assert ("signup_requests", "account_state") in columns and ("enrollment_policy", "allowed_signup_emails") in columns
    assert all(statement.endswith(" NULL") for _, column, statement in steps if column)
    assert [table for table, column, _ in steps if column is None] == ["native_mapping_rules"]
    assert bootstrap_schema._SQL122_TABLE_COLUMNS == set(NativeMappingRule.__table__.c.keys())
    registered = bootstrap_schema.model_metadata()
    for table, column in columns:
        assert column in registered.tables[table].c and registered.tables[table].c[column].nullable


async def test_verification_refuses_a_schema_without_sql122(old_schema):
    async with old_schema.connect() as conn:
        with pytest.raises(MigrationLedgerError) as refused:
            await conn.run_sync(bootstrap_schema._verify_sql122)
    message = str(refused.value)
    assert "signup_requests.account_state is missing" in message
    assert "enrollment_policy.allowed_signup_emails is missing" in message
    assert "native_mapping_rules is missing" in message


async def test_bootstrap_applies_only_the_missing_parts_and_is_repeatable(old_schema):
    async with old_schema.connect() as conn:
        # The canonical bootstrap creates model tables first; a half-applied column must be kept.
        await conn.run_sync(NativeMappingRule.__table__.create)
        await conn.exec_driver_sql("ALTER TABLE signup_requests ADD COLUMN username VARCHAR(255) NULL")
        await bootstrap_schema.ensure_sql122(conn)
        await bootstrap_schema.ensure_sql122(conn)
        names = await conn.run_sync(lambda sync: {c["name"] for c in inspect(sync).get_columns("signup_requests")})
        await conn.run_sync(bootstrap_schema._verify_sql122)
    expected = {column for table, column, _ in bootstrap_schema.load_sql122() if table == "signup_requests"}
    assert names == {"id", *expected}


async def test_verification_refuses_a_non_nullable_sql122_column(old_schema):
    async with old_schema.connect() as conn:
        await conn.run_sync(NativeMappingRule.__table__.create)
        await conn.exec_driver_sql("ALTER TABLE signup_requests ADD COLUMN username VARCHAR(255) NOT NULL DEFAULT ''")
        with pytest.raises(MigrationLedgerError, match="signup_requests.username must be nullable"):
            await bootstrap_schema.ensure_sql122(conn)


def test_both_bootstrap_and_verify_only_gate_on_sql122():
    import inspect as pyinspect

    assert "ensure_sql122(conn)" in pyinspect.getsource(bootstrap_schema.bootstrap_database)
    assert "_verify_sql122" in pyinspect.getsource(bootstrap_schema.verify_database)


@pytest.mark.parametrize("play", ["upgrade", "deploy", "reconfigure"])
def test_kolla_runs_the_schema_bootstrap_before_any_start(play):
    from pathlib import Path

    tasks = Path(__file__).resolve().parents[2] / "deploy/kolla/ansible/roles/afterglow/tasks"
    order = [
        line.split(":", 1)[1].strip()
        for line in (tasks / f"{play}.yml").read_text().splitlines()
        if "include_tasks" in line
    ]
    assert order.index("bootstrap_service.yml") < order.index("start.yml")
    bootstrap = (tasks / "bootstrap_service.yml").read_text()
    assert "scripts.bootstrap_schema" in bootstrap and "detach: false" in bootstrap and "--verify-only" not in bootstrap
