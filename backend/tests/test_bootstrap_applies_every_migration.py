"""A numbered migration that the deployment gate does not apply breaks the running API (SQL148, 1.58.28)."""

from pathlib import Path

import pytest
from sqlalchemy import create_engine

from app.models.gpu_resident_volume import GpuResidentVolumeLoan
from app.models.host_provider import HostProvider, HostProviderChange
from scripts import bootstrap_schema
from scripts.baseline_migrations import MigrationLedgerError


def test_every_recent_manifest_migration_is_loaded_by_the_bootstrap():
    source = Path(bootstrap_schema.__file__).read_text(encoding="utf-8")
    recent = [item for item in bootstrap_schema.load_manifest() if int(item.logical_id.split("-", 1)[0]) >= 143]
    assert recent
    missing = [item.logical_id for item in recent if item.logical_id not in source]
    assert missing == []


def test_sql148_payload_is_the_pinned_column():
    assert bootstrap_schema.load_sql148().endswith("ADD COLUMN session_end_report JSON NULL")


def test_sql149_is_applied_and_verified():
    source = Path(bootstrap_schema.__file__).read_text(encoding="utf-8")
    assert "await ensure_sql149(conn)" in source
    assert "await conn.run_sync(_verify_sql149)" in source
    ddl = bootstrap_schema.load_sql149()
    assert "CREATE TABLE IF NOT EXISTS gpu_booking_access_window" in ddl
    assert "pre_minutes BETWEEN 0 AND 120" in ddl
    assert "post_minutes BETWEEN 0 AND 120" in ddl


def test_sql147_does_not_ask_for_the_column_that_sql148_adds():
    source = Path(bootstrap_schema.__file__).read_text(encoding="utf-8")
    body = source[source.index("async def ensure_sql147") : source.index("_SQL148_ID")]
    assert "_verify_sql148" not in body


def test_sql150_matches_the_model_and_its_absence_is_noticed():
    assert bootstrap_schema.load_sql150().endswith("ADD COLUMN initialize BOOLEAN NOT NULL DEFAULT FALSE")
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE gpu_resident_volume_loans (id CHAR(36))")
        with pytest.raises(MigrationLedgerError, match="SQL150"):
            bootstrap_schema._verify_sql150(conn)
        conn.exec_driver_sql(bootstrap_schema.load_sql150())
        bootstrap_schema._verify_sql150(conn)
    assert "initialize" in GpuResidentVolumeLoan.__table__.columns
    engine.dispose()


def test_sql151_matches_the_models_and_is_applied_at_every_place():
    source = Path(bootstrap_schema.__file__).read_text(encoding="utf-8")
    for call in ("load_sql{}()", "await ensure_sql{}(conn)", "await conn.run_sync(_verify_sql{})"):
        assert source.count(call.format(151)) == source.count(call.format(150))
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        with pytest.raises(MigrationLedgerError, match="SQL151"):
            bootstrap_schema._verify_sql151(conn)
        for statement in bootstrap_schema.load_sql151():
            # SQLite has neither the engine clause nor an index inside a table.
            statement = statement.replace(") ENGINE=InnoDB", ")")
            statement = statement.replace(",\n    INDEX idx_gpu_shared_client_volume (shared_id)", "")
            conn.exec_driver_sql(statement)
        bootstrap_schema._verify_sql151(conn)
    engine.dispose()


def test_sql152_is_applied_and_checked_at_every_place():
    source = Path(bootstrap_schema.__file__).read_text(encoding="utf-8")
    assert "await ensure_sql152(conn)" in source
    assert "await conn.run_sync(_verify_sql152)" in source
    assert source.count("    load_sql152()\n") == 2
    alter, create = bootstrap_schema.load_sql152()
    assert "ADD UNIQUE INDEX uq_announcement_dedupe (dedupe_key)" in alter
    assert create.startswith("CREATE TABLE IF NOT EXISTS user_locales")


def test_sql153_matches_the_models_and_is_applied_at_every_place():
    source = Path(bootstrap_schema.__file__).read_text(encoding="utf-8")
    assert "await ensure_sql153(conn)" in source
    assert "await conn.run_sync(_verify_sql153)" in source
    assert source.count("    load_sql153()\n") == 2
    with pytest.raises(MigrationLedgerError, match="SQL153"):
        engine = create_engine("sqlite://")
        with engine.begin() as conn:
            bootstrap_schema._verify_sql153(conn)
    for statement, model in zip(bootstrap_schema.load_sql153(), (HostProvider, HostProviderChange), strict=True):
        columns = [line.split()[0] for line in statement.splitlines()[1:-1] if not line.strip().startswith("INDEX")]
        assert columns == list(model.__table__.columns.keys())
