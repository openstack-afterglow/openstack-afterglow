"""SQL123 (TOTP factors) is a bootstrap prerequisite: applied when absent, verified always."""

from __future__ import annotations

import inspect as pyinspect

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.models.totp import UserTotpFactor
from scripts import bootstrap_schema
from scripts.baseline_migrations import MigrationLedgerError


@pytest.fixture
async def empty_schema(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'empty.db'}")
    async with engine.connect() as conn:
        yield conn
    await engine.dispose()


def _portable(statement: str) -> str:
    """The reviewed DDL without the MariaDB-only spellings SQLite cannot parse."""
    return statement.split(") ENGINE=")[0].replace("(6)", "") + ")"


def test_sql123_is_pinned_additive_and_matches_the_model():
    statement = bootstrap_schema.load_sql123()
    assert statement.startswith("CREATE TABLE IF NOT EXISTS user_totp_factors (")
    table = bootstrap_schema.model_metadata().tables["user_totp_factors"]
    assert table is UserTotpFactor.__table__
    assert {column.name: column.nullable for column in table.c} == bootstrap_schema._SQL123_TABLE_COLUMNS


async def test_verification_refuses_a_schema_without_sql123(empty_schema):
    with pytest.raises(MigrationLedgerError, match="user_totp_factors is missing"):
        await empty_schema.run_sync(bootstrap_schema._verify_sql123)


async def test_bootstrap_applies_the_reviewed_ddl_once(empty_schema, monkeypatch):
    statement = _portable(bootstrap_schema.load_sql123())
    monkeypatch.setattr(bootstrap_schema, "load_sql123", lambda: statement)
    await bootstrap_schema.ensure_sql123(empty_schema)
    await empty_schema.exec_driver_sql(
        "INSERT INTO user_totp_factors (user_id, factor_id, state) VALUES ('u', 'f', 'pending')"
    )
    await bootstrap_schema.ensure_sql123(empty_schema)
    rows = (await empty_schema.exec_driver_sql("SELECT user_id, revision FROM user_totp_factors")).all()
    assert rows == [("u", 0)]


async def test_model_created_table_passes_verification(empty_schema):
    # The canonical bootstrap creates model tables before the pinned migrations.
    await empty_schema.run_sync(UserTotpFactor.__table__.create)
    await bootstrap_schema.ensure_sql123(empty_schema)


async def test_an_incompatible_existing_table_is_refused(empty_schema):
    await empty_schema.exec_driver_sql("CREATE TABLE user_totp_factors (user_id VARCHAR(64), state VARCHAR(16))")
    with pytest.raises(MigrationLedgerError) as refused:
        await bootstrap_schema.ensure_sql123(empty_schema)
    message = str(refused.value)
    assert "user_totp_factors.last_step is missing" in message
    assert "user_totp_factors.state must be NOT NULL" in message
    assert "must have one row per user" in message


def test_a_changed_payload_is_refused(monkeypatch):
    monkeypatch.setattr(bootstrap_schema, "_SQL123_SHA256", "0" * 64)
    with pytest.raises(MigrationLedgerError, match="manifest identity"):
        bootstrap_schema.load_sql123()


def test_both_bootstrap_and_verify_only_gate_on_sql123():
    assert "ensure_sql123(conn)" in pyinspect.getsource(bootstrap_schema.bootstrap_database)
    assert "_verify_sql123" in pyinspect.getsource(bootstrap_schema.verify_database)


async def test_sql123_can_be_applied_after_already_applied_sql124(empty_schema, monkeypatch):
    # The ledger validates the manifest by identity and checksum, not a high-water mark.
    from scripts.baseline_migrations import load_manifest

    ids = [item.logical_id.split("-")[0] for item in load_manifest()]
    assert ids[ids.index("122") : ids.index("124") + 1] == ["122", "123", "124"]
    await empty_schema.exec_driver_sql("CREATE TABLE gpu_reservations (id INTEGER PRIMARY KEY)")
    await bootstrap_schema.ensure_sql124(empty_schema)
    await empty_schema.exec_driver_sql("INSERT INTO gpu_reservations VALUES (1, '[0]')")
    await empty_schema.commit()
    statement = _portable(bootstrap_schema.load_sql123())
    monkeypatch.setattr(bootstrap_schema, "load_sql123", lambda: statement)
    await bootstrap_schema.ensure_sql123(empty_schema)
    await bootstrap_schema.ensure_sql124(empty_schema)
    assert (await empty_schema.exec_driver_sql("SELECT gpu_indices FROM gpu_reservations")).scalar_one() == "[0]"
