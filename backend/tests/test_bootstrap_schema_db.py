"""Canonical deployment bootstrap against an explicitly isolated, empty MariaDB schema.

Only tables created by these tests are removed. Existing schemas are refused rather
than cleared; no database, cloud resource, or application service is provisioned.
"""

from __future__ import annotations

import os
from datetime import datetime

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from scripts.baseline_migrations import MigrationLedgerError
from scripts.bootstrap_schema import (
    bootstrap_database,
    load_sql108,
    load_sql131,
    load_sql132,
    load_sql134,
    model_metadata,
    verify_database,
)
from tests.db_target_safety import assert_isolated_test_database

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

_GOVERNANCE_TABLES = ("instance_usage_policies", "instance_usage_extension_requests")


@pytest.fixture
async def canonical_schema():
    url = os.environ.get("AFTERGLOW_TEST_BOOTSTRAP_DATABASE_URL")
    if not url:
        pytest.skip("AFTERGLOW_TEST_BOOTSTRAP_DATABASE_URL requires a separate empty schema")

    from app.config import get_settings

    # Unlike row-scoped tests, canonical bootstrap owns every table it creates.
    # Never honor the shared-schema override for this test's cleanup boundary.
    assert_isolated_test_database(
        test_database_url=url,
        application_database_url=get_settings().database_url,
        allow_shared=False,
    )
    assert_isolated_test_database(
        test_database_url=url,
        application_database_url=os.environ.get("AFTERGLOW_TEST_DATABASE_URL", ""),
        allow_shared=False,
    )
    metadata = model_metadata()
    engine = create_async_engine(url, hide_parameters=True)
    owns_schema_tables = False
    try:
        async with engine.connect() as conn:
            version = (await conn.execute(text("SELECT VERSION()"))).scalar_one()
            assert "mariadb" in version.lower(), "Canonical bootstrap requires real MariaDB"
            existing = await conn.run_sync(
                lambda sync: inspect(sync).get_table_names() + inspect(sync).get_view_names()
            )
            assert not existing, "Canonical bootstrap tests require an empty, dedicated test schema"
        owns_schema_tables = True
        yield url, engine, metadata
    finally:
        try:
            if owns_schema_tables:
                async with engine.begin() as conn:
                    # Explicit table ownership: never DROP DATABASE or discover
                    # and delete resources outside the registered model set.
                    await conn.run_sync(lambda sync: metadata.drop_all(sync, tables=list(metadata.sorted_tables)))
        finally:
            await engine.dispose()


async def _seed_governance_rows(engine, metadata):
    now = datetime(2026, 11, 4, 12, 34, 56)
    async with engine.begin() as conn:
        await conn.execute(
            metadata.tables["instance_usage_policies"].insert(),
            {
                "cloud_id": "cloud-before-bootstrap",
                "domain_id": "domain-before-bootstrap",
                "review_required": True,
                "revision": "a" * 32,
                "updated_by": "policy-owner",
                "updated_at": now,
            },
        )
        await conn.execute(
            metadata.tables["instance_usage_extension_requests"].insert(),
            {
                "id": "b" * 32,
                "cloud_id": "cloud-before-bootstrap",
                "domain_id": "domain-before-bootstrap",
                "project_id": "project-before-bootstrap",
                "instance_id": "instance-before-bootstrap",
                "instance_name": "Keep this instance",
                "requested_by": "request-owner",
                "requested_at": now,
                "expires_at": datetime(2026, 12, 4, 12, 34, 56),
                "reason": "Preserve the existing reviewed extension",
                "schedule_revision": "c" * 32,
                "policy_revision": "a" * 32,
                "revision": "d" * 32,
                "status": "approved",
                "reviewed_by": "domain-manager",
                "reviewed_at": now,
                "applied_schedule": {"expires_at": "2026-12-04T12:34:56Z", "revision": "e" * 32},
            },
        )


async def _governance_snapshot(engine):
    async with engine.connect() as conn:
        rows = {}
        ddl = {}
        for name in _GOVERNANCE_TABLES:
            rows[name] = [dict(row) for row in (await conn.execute(text(f"SELECT * FROM `{name}`"))).mappings()]
            ddl[name] = (await conn.exec_driver_sql(f"SHOW CREATE TABLE `{name}`")).one()[1]
        return rows, ddl


@pytest.mark.parametrize("existing_governance", [False, True], ids=["fresh", "existing-sql108"])
async def test_canonical_bootstrap_upgrades_legacy_approval_and_repeats_without_changing_rows(
    canonical_schema, existing_governance
):
    url, engine, metadata = canonical_schema
    if existing_governance:
        async with engine.begin() as conn:
            for statement in load_sql108():
                await conn.exec_driver_sql(statement)
        await _seed_governance_rows(engine, metadata)
        before, _ = await _governance_snapshot(engine)

    # No metadata override: exercise the exact canonical SQL106/107/108 path
    # used by deployment, including registered-model creation and schema lock.
    assert await bootstrap_database(url) is False
    async with engine.connect() as conn:
        actual_tables = set(await conn.run_sync(lambda sync: inspect(sync).get_table_names()))
        assert actual_tables == set(metadata.tables)
        for name in _GOVERNANCE_TABLES:
            actual_columns = await conn.run_sync(lambda sync, name=name: inspect(sync).get_columns(name))
            assert {column["name"] for column in actual_columns} == set(metadata.tables[name].c.keys())
        indexes = await conn.run_sync(lambda sync: inspect(sync).get_indexes("instance_usage_extension_requests"))
        assert {index["name"]: (tuple(index["column_names"]), bool(index["unique"])) for index in indexes} == {
            "idx_instance_usage_request_scope": (("cloud_id", "domain_id", "project_id", "requested_at"), False),
            "idx_instance_usage_request_target": (("cloud_id", "project_id", "instance_id", "status"), False),
        }

    if existing_governance:
        before["instance_usage_extension_requests"][0]["approval"] = "domain"
        assert (await _governance_snapshot(engine))[0] == before
    else:
        await _seed_governance_rows(engine, metadata)
    before = await _governance_snapshot(engine)
    assert len(before[0]["instance_usage_policies"]) == 1
    assert len(before[0]["instance_usage_extension_requests"]) == 1
    assert await bootstrap_database(url) is False
    assert await _governance_snapshot(engine) == before


def _column_types(ddl):
    rows = (line.strip().split() for line in ddl.splitlines() if line.strip().startswith("`"))
    return {row[0]: row[1].rstrip(",") for row in rows}


async def test_package_operations_take_the_database_character_set(canonical_schema):
    """Production has a utf8mb3 default: a foreign key to a table of another character set would be refused."""
    url, engine, _ = canonical_schema
    async with engine.begin() as conn:
        before = (await conn.execute(text("SELECT @@character_set_database, @@collation_database"))).one()
        # MariaDB 11.8 would otherwise choose uca1400, which other tables of the schema do not support.
        await conn.exec_driver_sql("ALTER DATABASE CHARACTER SET utf8mb3 COLLATE utf8mb3_general_ci")
    try:
        assert await bootstrap_database(url) is False
        await verify_database(url)
        assert await bootstrap_database(url) is False
        async with engine.connect() as conn:
            for table in ("gpu_resident_instances", "gpu_resident_package_operations"):
                ddl = (await conn.exec_driver_sql(f"SHOW CREATE TABLE `{table}`")).one()[1]
                assert "CHARSET=utf8mb3" in ddl
            assert "fk_gpu_resident_package_resident" in ddl and "uq_gpu_resident_package_active" in ddl
        async with engine.begin() as conn:
            await conn.exec_driver_sql("DROP TABLE gpu_resident_package_operations")
            await conn.exec_driver_sql(load_sql131())
            applied = (await conn.exec_driver_sql("SHOW CREATE TABLE gpu_resident_package_operations")).one()[1]
        # Applying the SQL file by itself gives the same table; only the order of indexes and defaults may differ.
        assert "CHARSET=utf8mb3" in applied
        assert _column_types(applied) == _column_types(ddl)
        await verify_database(url)
    finally:
        async with engine.begin() as conn:
            await conn.exec_driver_sql(f"ALTER DATABASE CHARACTER SET {before[0]} COLLATE {before[1]}")


async def test_read_only_verifier_rejects_missing_and_incompatible_schema_without_repair(canonical_schema):
    url, engine, metadata = canonical_schema
    with pytest.raises(MigrationLedgerError):
        await verify_database(url)
    async with engine.connect() as conn:
        assert await conn.run_sync(lambda sync: inspect(sync).get_table_names()) == []
    await bootstrap_database(url)
    await _seed_governance_rows(engine, metadata)
    before = await _governance_snapshot(engine)
    await verify_database(url)
    assert await _governance_snapshot(engine) == before
    async with engine.begin() as conn:
        await conn.exec_driver_sql(
            "ALTER TABLE instance_usage_extension_requests DROP INDEX idx_instance_usage_request_target"
        )
    incompatible = await _governance_snapshot(engine)
    with pytest.raises(MigrationLedgerError):
        await verify_database(url)
    assert await _governance_snapshot(engine) == incompatible


@pytest.mark.parametrize(
    ("incompatible_ddl", "error"),
    [
        (
            "ALTER TABLE instance_usage_extension_requests MODIFY reason VARCHAR(254) NOT NULL",
            r"type is incompatible: instance_usage_extension_requests\.reason",
        ),
        (
            "ALTER TABLE instance_usage_extension_requests MODIFY reviewed_by VARCHAR(64) NOT NULL",
            r"nullability is incompatible: instance_usage_extension_requests\.reviewed_by",
        ),
        (
            "ALTER TABLE instance_usage_extension_requests DROP INDEX idx_instance_usage_request_target",
            "indexes are incompatible: instance_usage_extension_requests",
        ),
        (
            "ALTER TABLE instance_usage_policies COLLATE=utf8mb4_general_ci",
            r"(type is incompatible: instance_usage_policies\.cloud_id|engine or exact-identity collation is incompatible: instance_usage_policies)",
        ),
    ],
    ids=["column-type", "nullability", "missing-index", "identity-collation"],
)
async def test_canonical_bootstrap_refuses_incompatible_sql108_without_repairing_or_losing_rows(
    canonical_schema, incompatible_ddl, error
):
    url, engine, metadata = canonical_schema
    async with engine.begin() as conn:
        for statement in load_sql108():
            await conn.exec_driver_sql(statement)
    await _seed_governance_rows(engine, metadata)
    async with engine.begin() as conn:
        await conn.exec_driver_sql(incompatible_ddl)
    before = await _governance_snapshot(engine)

    with pytest.raises(MigrationLedgerError, match=error):
        await bootstrap_database(url)

    # CREATE IF NOT EXISTS must not disguise an incompatible existing schema;
    # rejection must leave the original rows and incompatible DDL intact.
    assert await _governance_snapshot(engine) == before


async def test_sql132_uses_the_database_character_set_on_both_creation_paths(canonical_schema):
    url, engine, _ = canonical_schema
    table = "gpu_volume_loan_access"

    async def ddl():
        async with engine.connect() as conn:
            default = (await conn.execute(text("SELECT @@character_set_database"))).scalar_one()
            created = (await conn.exec_driver_sql(f"SHOW CREATE TABLE `{table}`")).one()[1]
        assert f"DEFAULT CHARSET={default} " in created + " "
        return created

    await bootstrap_database(url)
    from_model = await ddl()
    async with engine.begin() as conn:
        await conn.exec_driver_sql(f"DROP TABLE `{table}`")
        await conn.exec_driver_sql(load_sql132())
    # Secondary index order is the only difference between the two sources.
    assert sorted(from_model.replace(",", "").splitlines()) == sorted((await ddl()).replace(",", "").splitlines())
    await bootstrap_database(url)
    await verify_database(url)
    async with engine.begin() as conn:
        await conn.exec_driver_sql(f"DROP TABLE `{table}`")
    with pytest.raises(MigrationLedgerError, match="missing"):
        await verify_database(url)
    await bootstrap_database(url)  # The upgrade of a release that already has loans.
    await verify_database(url)


async def test_sql134_uses_the_database_character_set_on_both_creation_paths(canonical_schema):
    url, engine, _ = canonical_schema
    tables = ("gpu_shared_volume_members", "gpu_shared_volumes", "gpu_shared_volume_nodes")

    async def drop():
        async with engine.begin() as conn:
            for table in tables:
                await conn.exec_driver_sql(f"DROP TABLE `{table}`")

    async def ddl():
        found = {}
        async with engine.connect() as conn:
            default = (await conn.execute(text("SELECT @@character_set_database"))).scalar_one()
            for table in tables:
                created = (await conn.exec_driver_sql(f"SHOW CREATE TABLE `{table}`")).one()[1]
                assert f"DEFAULT CHARSET={default} " in created + " "
                found[table] = sorted(created.replace(",", "").splitlines())
        return found

    await bootstrap_database(url)
    from_models = await ddl()
    await drop()
    with pytest.raises(MigrationLedgerError, match="missing"):
        await verify_database(url)
    async with engine.begin() as conn:
        for statement in load_sql134():
            await conn.exec_driver_sql(statement)
    assert await ddl() == from_models
    await drop()
    await bootstrap_database(url)  # The upgrade of a release without shared volumes.
    await bootstrap_database(url)
    await verify_database(url)


async def test_booking_access_window_upgrades_database_without_sql148_or_sql149(canonical_schema):
    url, engine, _ = canonical_schema
    await bootstrap_database(url)
    async with engine.begin() as conn:
        await conn.exec_driver_sql("DROP TABLE gpu_booking_access_window")
        await conn.exec_driver_sql("ALTER TABLE gpu_reservations DROP COLUMN session_end_report")
    with pytest.raises(MigrationLedgerError):
        await verify_database(url)
    await bootstrap_database(url)
    await verify_database(url)

    async with engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO gpu_booking_access_window VALUES ('booking-domain', TRUE, 0, FALSE, 120)"
        )
    await bootstrap_database(url)
    async with engine.connect() as conn:
        result = await conn.exec_driver_sql("SELECT pre_minutes, post_minutes FROM gpu_booking_access_window")
        assert result.one() == (0, 120)
        for pre, post in ((-1, 0), (121, 0), (0, -1), (0, 121)):
            with pytest.raises(DBAPIError) as refusal:
                await conn.execute(
                    text("INSERT INTO gpu_booking_access_window VALUES ('invalid', TRUE, :pre, TRUE, :post)"),
                    {"pre": pre, "post": post},
                )
            assert refusal.value.orig.args[0] == 4025  # MariaDB CHECK constraint violation.
            expected = "pre" if pre not in range(121) else "post"
            assert f"ck_gpu_booking_{expected}_minutes" in str(refusal.value.orig)


async def test_upgrade_adds_the_sql148_and_sql150_columns_and_keeps_rows(canonical_schema):
    url, engine, _ = canonical_schema
    await bootstrap_database(url)
    await verify_database(url)
    async with engine.begin() as conn:
        # A database from before both columns, with a loan of that time.
        await conn.execute(text("ALTER TABLE gpu_reservations DROP COLUMN session_end_report"))
        await conn.execute(text("ALTER TABLE gpu_resident_volume_loans DROP COLUMN initialize"))
        await conn.execute(text("SET SESSION foreign_key_checks = 0"))
        await conn.execute(
            text(
                "INSERT INTO gpu_resident_volume_loans (id, resident_id, reservation_id, domain_id, project_id,"
                " source_project_id, user_id, access_user, name, size_gb, volume_id, mount_path, step,"
                " release_requested, attempts, revision, created_at, step_at, next_at) VALUES"
                " ('loan', 'r', 'b', 'd', 'p', 's', 'u', 'a', 'n', 1, 'v', '/mnt', 'mounted', 0, 0, 1, NOW(6), NOW(6), NOW(6))"
            )
        )
        await conn.execute(text("SET SESSION foreign_key_checks = 1"))
    with pytest.raises(MigrationLedgerError):
        await verify_database(url)
    for _ in range(2):
        await bootstrap_database(url)
        await verify_database(url)
    async with engine.connect() as conn:
        # An old loan never becomes one whose disk may be formatted.
        assert (await conn.execute(text("SELECT initialize FROM gpu_resident_volume_loans"))).scalar_one() == 0
