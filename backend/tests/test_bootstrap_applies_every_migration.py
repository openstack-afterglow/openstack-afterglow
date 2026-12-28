"""A numbered migration that the deployment gate does not apply breaks the running API (SQL148, 1.58.28)."""

from pathlib import Path

from scripts import bootstrap_schema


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
