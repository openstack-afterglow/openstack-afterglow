"""Canonical bootstrap: missing tables and explicitly pinned SQL106/107/108/111.

This is not a historical migration runner or a migration-ledger baseline.
MariaDB executes pinned SQL106; MySQL uses its reviewed state-driven equivalent.
DDL commits implicitly; schema-before-writer backup and rollback prerequisites
remain mandatory. SQL107 is diagnostic-only; SQL108 adds usage governance tables.
SQL111 adds the approval scope to existing usage request tables.
SQL122 adds the OIDC signup-approval columns and rule table; both bootstrap and
--verify-only refuse a schema without them, so no backend starts before it.
SQL123 adds the TOTP second-factor table under the same rule.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import re
from contextlib import asynccontextmanager

from sqlalchemy import JSON, MetaData, String, UniqueConstraint, inspect, text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from scripts.baseline_migrations import MIGRATIONS, MigrationLedgerError, load_manifest

_SQL106_ID = "106-mcp-oauth-ongoing"
_SQL106_PATH = "backend/migrations/106_mcp_oauth_ongoing.sql"
_SQL106_SHA256 = "b7ca283cceb76d3ce4c741804e828c0073b6694f5ceb592182041151ca0d6ea6"
_SQL107_ID = "107-experience-events"
_SQL107_PATH = "backend/migrations/107_experience_events.sql"
_SQL107_SHA256 = "1ce65e8130e89107a765dfec5ae3d31d431343f864e93bbf0e2e93b8fdfb8881"
_SQL108_ID = "108-instance-usage-governance"
_SQL108_PATH = "backend/migrations/108_instance_usage_governance.sql"
_SQL108_SHA256 = "fc7f6c0d7e6dcf7162a16af0f7e330eaca24bc60ff2196faf617ecd1b4cfa467"
_SQL111_ID = "111-instance-usage-approval"
_SQL111_PATH = "backend/migrations/111_instance_usage_approval.sql"
_SQL111_SHA256 = "6025fc86642c165e1e7d8c4b7d14b3324c17a444359604cb130749b32347213a"
_SQL122_ID = "122-oidc-signup-approval"
_SQL122_PATH = "backend/migrations/122_oidc_signup_approval.sql"
_SQL122_SHA256 = "4e45e09a20f9a998da4fc2dabd684569bbc9c02c4f3f9c96ea0162540db61efa"
_SQL124_ID = "124-gpu-resident-gpu-indices"
_SQL124_PATH = "backend/migrations/124_gpu_resident_gpu_indices.sql"
_SQL124_SHA256 = "003fe0865d7f8c43808fee3c3dd12c42e11211a3f0352ed080ac045f230f7204"
_SQL122_TABLE = "native_mapping_rules"
_SQL122_TABLE_COLUMNS = frozenset(
    {"id", "provider_id", "mapping_id", "email", "username", "user_id", "request_id", "rule", "created_at"}
)
_SQL123_ID = "123-user-totp-factors"
_SQL123_PATH = "backend/migrations/123_user_totp_factors.sql"
_SQL123_SHA256 = "e7b1fc4035e32ad9a1c4a66b0ec00b264754bd70d2fe4dda37981b83c6063075"
_SQL123_TABLE = "user_totp_factors"
# Column name -> nullable.
_SQL123_TABLE_COLUMNS = {
    "user_id": False,
    "factor_id": False,
    "state": False,
    "credential_id": True,
    "sealed_secret": True,
    "last_step": True,
    "recovery_code_hashes": True,
    "revision": False,
    "created_at": False,
    "activated_at": True,
    "updated_at": False,
}
_SQL126_ID = "126-gpu-resident-volumes"
_SQL126_PATH = "backend/migrations/126_gpu_resident_volumes.sql"
_SQL126_SHA256 = "98e050f6336f31b8b34c04c7b1daf9f6912c8136617b9276b709e37aba09ce6d"
_SQL126_TABLE = "gpu_resident_volumes"
_SQL128_ID = "128-gpu-resident-resizes"
_SQL128_PATH = "backend/migrations/128_gpu_resident_resizes.sql"
_SQL128_SHA256 = "16c309d2a499ae7c340f64033e718b42b7be7a7764b8b0fb1546587825359da6"
_SQL128_TABLE = "gpu_resident_resizes"
_SQL127_ID = "127-gpu-resident-volume-loans"
_SQL127_PATH = "backend/migrations/127_gpu_resident_volume_loans.sql"
_SQL127_SHA256 = "6c77eaf5f4e74473e33f5c9dc281396d2bf87fbe29fee18cccb34a453e696ccd"
_SQL127_TABLE = "gpu_resident_volume_loans"
_SQL131_ID = "131-gpu-resident-package-operations"
_SQL131_PATH = "backend/migrations/131_gpu_resident_package_operations.sql"
_SQL131_SHA256 = "1ebc00d676cebaf37238558cc6137b5220f2fe01d6ccc75e265635789968a2b3"
_SQL131_TABLE = "gpu_resident_package_operations"
_SQL129_ID = "129-gpu-resident-vpn"
_SQL129_PATH = "backend/migrations/129_gpu_resident_vpn.sql"
_SQL129_SHA256 = "4be09ab3ea0e4779613b72a50494abdb60c12301deb7162809ba88b8bc3bd5a9"
_SQL129_TABLES = ("gpu_resident_vpn", "gpu_vpn_gateways", "gpu_vpn_profiles")
_SQL132_ID = "132-gpu-volume-loan-access"
_SQL132_PATH = "backend/migrations/132_gpu_volume_loan_access.sql"
_SQL132_SHA256 = "1676eae3374ad756391a57e5447ad5d56b48f6dd44a92f2d91c9ebce8f75dfea"
_SQL132_TABLE = "gpu_volume_loan_access"
_SQL134_ID = "134-gpu-shared-volumes"
_SQL134_PATH = "backend/migrations/134_gpu_shared_volumes.sql"
_SQL134_SHA256 = "1ab69881aac7acd0b6b7ec190f4d20242f7f92b5ec90f0bde846274f3e961684"
_SQL134_TABLES = ("gpu_shared_volume_nodes", "gpu_shared_volumes", "gpu_shared_volume_members")
_SQL140_ID = "140-gpu-external-servers"
_SQL140_PATH = "backend/migrations/140_gpu_external_servers.sql"
_SQL140_SHA256 = "106eeca622adebd5fc0f06791dbee83514e29e2ce434ddbb029c9b280eed6345"
_SQL140_TABLE = "gpu_external_servers"
_SQL135_ID = "135-identity-user-observations"
_SQL135_PATH = "backend/migrations/135_identity_user_observations.sql"
_SQL135_SHA256 = "e71f2174091b66d8c357fc33ff2ebc4133a4eb18e7fa8527c972324f15ce4901"
_SQL135_TABLES = ("identity_user_observations", "identity_observation_state")
_SQL143_ID = "143-k3s-gpu-admission"
_SQL143_PATH = "backend/migrations/143_k3s_gpu_admission.sql"
_SQL143_SHA256 = "c4a311fc16fd062485a256f4fde557ccf38570f3c26105b9f12371ad9511e309"
_SQL143_TABLES = ("gpu_admission_lock", "gpu_admission_reservations")

_SQL142_ID = "142-own-access-keys"
_SQL142_PATH = "backend/migrations/142_own_access_keys.sql"
_SQL142_SHA256 = "a9ee63c44bbe7d95bf9ac6f661931460dda3837fdc522a4d7a44d05fda51bd40"
_SQL142_TABLE = "own_access_keys"
_SQL145_ID = "145-gpu-package-requests"
_SQL145_PATH = "backend/migrations/145_gpu_package_requests.sql"
_SQL145_SHA256 = "6719fb39d393d328b300529b2e1ce4dc81b1bf5a141fbfa7d1cf580de93c4ccf"
_SQL145_TABLES = (
    "gpu_resident_package_inventories",
    "gpu_package_repository_analyses",
    "gpu_package_requests",
)
_SQL146_ID = "146-gpu-apt-templates"
_SQL146_PATH = "backend/migrations/146_gpu_apt_templates.sql"
_SQL146_SHA256 = "4101cfc8f3db6b08d0b30f01313b0c6fe6b55b4ed41edfc1e78068b147e8bd13"
_SQL146_TABLES = ("gpu_apt_template_versions",)
_USAGE_REQUESTS = "instance_usage_extension_requests"
_USAGE_GOVERNANCE_TABLES = frozenset({"instance_usage_policies", "instance_usage_extension_requests"})
_EXPERIENCE_TABLES = frozenset(
    {
        "experience_events",
        "experience_catalogs",
        "experience_operation_links",
        "experience_holds",
        "experience_aggregates",
        "experience_maintenance",
    }
)
_GRANTS = "mcp_delegated_grants"
_TOKENS = "mcp_oauth_tokens"
_ROLE_CEILING_GUARD = "COALESCE(LOWER(JSON_TYPE(issued_role_ceiling)) = 'object', 0)"
_CHECKS = {
    "chk_mcp_grant_expiry": (
        "expires_at IS NOT NULL OR source = 'personal_token' OR (source = 'oauth' AND oauth_ongoing = 1)"
    ),
    "chk_mcp_grant_ongoing": (
        f"oauth_ongoing = 0 OR (source = 'oauth' AND expires_at IS NULL AND {_ROLE_CEILING_GUARD})"
    ),
    "chk_mcp_oauth_token_expiry": "expires_at IS NOT NULL OR token_type = 'refresh'",
}
_SQL125_ID = "125-second-factor-policy"
_SQL125_PATH = "backend/migrations/125_second_factor_policy.sql"
_SQL125_SHA256 = "81741234ed0c75985fd7c6e6707db68f04d57148d02fda674753a72496aa8699"
_SQL125_TABLE = "second_factor_policy"
_SQL125_TABLE_COLUMNS = dict.fromkeys(("id", "scope", "revision", "updated_by_user_id", "updated_at"), False)


def load_sql106() -> list[str]:
    """Validate the complete packaged manifest, then pin the one allowed DDL file."""
    migration = next((item for item in load_manifest() if item.logical_id == _SQL106_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL106_PATH, _SQL106_SHA256):
        raise MigrationLedgerError("SQL106 immutable manifest identity does not match")
    payload = (MIGRATIONS / "106_mcp_oauth_ongoing.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL106_SHA256:
        raise MigrationLedgerError("SQL106 immutable payload checksum does not match")
    # This pinned file contains only simple ALTER statements, no SQL procedures
    # or semicolons inside literals. Do not generalize this to arbitrary files.
    sql = "\n".join(line for line in payload.decode("utf-8").splitlines() if not line.lstrip().startswith("--"))
    return [statement.strip() for statement in sql.split(";") if statement.strip()]


def load_sql107() -> list[str]:
    """Admit only the reviewed additive diagnostic tables, never arbitrary DDL."""
    migration = next((item for item in load_manifest() if item.logical_id == _SQL107_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL107_PATH, _SQL107_SHA256):
        raise MigrationLedgerError("SQL107 immutable manifest identity does not match")
    payload = (MIGRATIONS / "107_experience_events.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL107_SHA256:
        raise MigrationLedgerError("SQL107 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode("utf-8").splitlines() if not line.lstrip().startswith("--"))
    statements = [statement.strip() for statement in sql.split(";") if statement.strip()]
    names = []
    for statement in statements:
        match = re.match(r"\ACREATE TABLE IF NOT EXISTS ([a-z_]+)\s*\(", statement)
        if match is None:
            raise MigrationLedgerError("SQL107 contains unsupported DDL")
        names.append(match[1])
    if len(names) != len(_EXPERIENCE_TABLES) or set(names) != _EXPERIENCE_TABLES:
        raise MigrationLedgerError("SQL107 table set does not match")
    return statements


def load_sql108() -> list[str]:
    """Admit the immutable, additive governance tables only."""
    migration = next((item for item in load_manifest() if item.logical_id == _SQL108_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL108_PATH, _SQL108_SHA256):
        raise MigrationLedgerError("SQL108 immutable manifest identity does not match")
    payload = (MIGRATIONS / "108_instance_usage_governance.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL108_SHA256:
        raise MigrationLedgerError("SQL108 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode("utf-8").splitlines() if not line.lstrip().startswith("--"))
    statements = [statement.strip() for statement in sql.split(";") if statement.strip()]
    names = []
    for statement in statements:
        match = re.match(r"\ACREATE TABLE IF NOT EXISTS ([a-z_]+)\s*\(", statement)
        if match is None:
            raise MigrationLedgerError("SQL108 contains unsupported DDL")
        names.append(match[1])
    if len(names) != len(_USAGE_GOVERNANCE_TABLES) or set(names) != _USAGE_GOVERNANCE_TABLES:
        raise MigrationLedgerError("SQL108 table set does not match")
    return statements


def load_sql111() -> str:
    """Admit only the immutable approval column upgrade."""
    migration = next((item for item in load_manifest() if item.logical_id == _SQL111_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL111_PATH, _SQL111_SHA256):
        raise MigrationLedgerError("SQL111 immutable manifest identity does not match")
    payload = (MIGRATIONS / "111_instance_usage_approval.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL111_SHA256:
        raise MigrationLedgerError("SQL111 immutable payload checksum does not match")
    return payload.decode("utf-8").strip().removesuffix(";")


def load_sql122() -> list[tuple[str, str | None, str]]:
    """Admit only the immutable additive signup-approval DDL: (table, added column or None, statement)."""
    migration = next((item for item in load_manifest() if item.logical_id == _SQL122_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL122_PATH, _SQL122_SHA256):
        raise MigrationLedgerError("SQL122 immutable manifest identity does not match")
    payload = (MIGRATIONS / "122_oidc_signup_approval.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL122_SHA256:
        raise MigrationLedgerError("SQL122 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode("utf-8").splitlines() if not line.lstrip().startswith("--"))
    steps = []
    for statement in (part.strip() for part in sql.split(";")):
        if not statement:
            continue
        column = re.match(
            r"\AALTER TABLE ([a-z_]+) ADD COLUMN IF NOT EXISTS ([a-z_]+) ([A-Z0-9() ]+ NULL)\Z", statement
        )
        table = re.match(r"\ACREATE TABLE IF NOT EXISTS ([a-z_]+)\s*\(", statement)
        if column is not None:
            # Portable form: MySQL has no ADD COLUMN IF NOT EXISTS; absence is checked by the caller.
            steps.append((column[1], column[2], f"ALTER TABLE {column[1]} ADD COLUMN {column[2]} {column[3]}"))
        elif table is not None and table[1] == _SQL122_TABLE:
            steps.append((table[1], None, statement))
        else:
            raise MigrationLedgerError("SQL122 contains unsupported DDL")
    if [table for table, column, _ in steps if column is None] != [_SQL122_TABLE]:
        raise MigrationLedgerError("SQL122 table set does not match")
    return steps


def _verify_sql122(sync) -> None:
    """Every SQL122 column (nullable) and the rule table must exist before a backend may start."""
    inspector = inspect(sync)
    tables = set(inspector.get_table_names())
    errors = []
    for table, column, _ in load_sql122():
        if table not in tables:
            errors.append(f"{table} is missing")
            continue
        columns = {item["name"]: item for item in inspector.get_columns(table)}
        if column is None:
            if not set(columns) >= _SQL122_TABLE_COLUMNS:
                errors.append(f"{table} columns are incomplete")
            unique = [tuple(item["column_names"]) for item in inspector.get_unique_constraints(table)]
            unique += [tuple(item["column_names"]) for item in inspector.get_indexes(table) if item["unique"]]
            if ("mapping_id", "email") not in unique:
                errors.append(f"{table} email uniqueness is missing")
        elif column not in columns:
            errors.append(f"{table}.{column} is missing")
        elif columns[column]["nullable"] is not True:
            errors.append(f"{table}.{column} must be nullable")
    if errors:
        raise MigrationLedgerError("SQL122 schema verification failed: " + "; ".join(sorted(set(errors))))


async def ensure_sql122(conn: AsyncConnection) -> None:
    """Apply the missing parts of SQL122, then verify all of it; idempotent."""
    for table, column, statement in load_sql122():
        present = await conn.run_sync(
            lambda sync, table=table, column=column: (
                table in inspect(sync).get_table_names()
                and (column is None or any(item["name"] == column for item in inspect(sync).get_columns(table)))
            )
        )
        if not present:
            await conn.exec_driver_sql(statement)
    await conn.run_sync(_verify_sql122)


def load_sql123() -> str:
    """Admit only the immutable additive TOTP factor table."""
    migration = next((item for item in load_manifest() if item.logical_id == _SQL123_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL123_PATH, _SQL123_SHA256):
        raise MigrationLedgerError("SQL123 immutable manifest identity does not match")
    payload = (MIGRATIONS / "123_user_totp_factors.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL123_SHA256:
        raise MigrationLedgerError("SQL123 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode("utf-8").splitlines() if not line.lstrip().startswith("--"))
    statements = [statement.strip() for statement in sql.split(";") if statement.strip()]
    if len(statements) != 1 or not re.match(rf"\ACREATE TABLE IF NOT EXISTS {_SQL123_TABLE}\s*\(", statements[0]):
        raise MigrationLedgerError("SQL123 contains unsupported DDL")
    return statements[0]


def _verify_sql123(sync) -> None:
    """The TOTP factor table must exist, one row per user, before a backend may start."""
    inspector = inspect(sync)
    if _SQL123_TABLE not in inspector.get_table_names():
        raise MigrationLedgerError(f"SQL123 schema verification failed: {_SQL123_TABLE} is missing")
    columns = {item["name"]: item["nullable"] for item in inspector.get_columns(_SQL123_TABLE)}
    errors = []
    for name, nullable in _SQL123_TABLE_COLUMNS.items():
        if name not in columns:
            errors.append(f"{_SQL123_TABLE}.{name} is missing")
        elif columns[name] is not nullable:
            errors.append(f"{_SQL123_TABLE}.{name} must be {'nullable' if nullable else 'NOT NULL'}")
    if inspector.get_pk_constraint(_SQL123_TABLE)["constrained_columns"] != ["user_id"]:
        errors.append(f"{_SQL123_TABLE} must have one row per user")
    if errors:
        raise MigrationLedgerError("SQL123 schema verification failed: " + "; ".join(errors))


async def ensure_sql123(conn: AsyncConnection) -> None:
    """Create the SQL123 table when it is absent, then verify it; idempotent."""
    statement = load_sql123()
    if not await conn.run_sync(lambda sync: _SQL123_TABLE in inspect(sync).get_table_names()):
        await conn.exec_driver_sql(statement)
    await conn.run_sync(_verify_sql123)


def load_sql124() -> str:
    """Pin the nullable JSON column; no rewrite of existing bookings."""
    migration = next((item for item in load_manifest() if item.logical_id == _SQL124_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL124_PATH, _SQL124_SHA256):
        raise MigrationLedgerError("SQL124 immutable manifest identity does not match")
    payload = (MIGRATIONS / "124_gpu_resident_gpu_indices.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL124_SHA256:
        raise MigrationLedgerError("SQL124 immutable payload checksum does not match")
    statement = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--")).strip()
    if statement != "ALTER TABLE gpu_reservations ADD COLUMN gpu_indices JSON NULL;":
        raise MigrationLedgerError("SQL124 contains unsupported DDL")
    return statement


def _verify_sql124(sync) -> None:
    columns = inspect(sync).get_columns("gpu_reservations") if inspect(sync).has_table("gpu_reservations") else []
    column = next((column for column in columns if column["name"] == "gpu_indices"), None)
    if column is None:
        raise MigrationLedgerError("SQL124 gpu_reservations.gpu_indices is missing")
    if not column["nullable"]:
        raise MigrationLedgerError("SQL124 gpu_reservations.gpu_indices must be nullable")
    # MariaDB exposes JSON as LONGTEXT, its native representation for the JSON alias.
    if str(column["type"]).upper() not in {"JSON", "LONGTEXT"}:
        raise MigrationLedgerError("SQL124 gpu_reservations.gpu_indices has the wrong type")


async def ensure_sql124(conn: AsyncConnection) -> None:
    statement = load_sql124()
    if not await conn.run_sync(
        lambda sync: any(c["name"] == "gpu_indices" for c in inspect(sync).get_columns("gpu_reservations"))
    ):
        await conn.exec_driver_sql(statement)
    await conn.run_sync(_verify_sql124)


def load_sql125() -> str:
    """Admit only the immutable additive second-factor policy table."""
    migration = next((item for item in load_manifest() if item.logical_id == _SQL125_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL125_PATH, _SQL125_SHA256):
        raise MigrationLedgerError("SQL125 immutable manifest identity does not match")
    payload = (MIGRATIONS / "125_second_factor_policy.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL125_SHA256:
        raise MigrationLedgerError("SQL125 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode("utf-8").splitlines() if not line.lstrip().startswith("--"))
    statements = [statement.strip() for statement in sql.split(";") if statement.strip()]
    if len(statements) != 1 or not re.match(rf"\ACREATE TABLE IF NOT EXISTS {_SQL125_TABLE}\s*\(", statements[0]):
        raise MigrationLedgerError("SQL125 contains unsupported DDL")
    return statements[0]


def _verify_sql125(sync) -> None:
    """The second-factor policy table must support one row per singleton key."""
    inspector = inspect(sync)
    if _SQL125_TABLE not in inspector.get_table_names():
        raise MigrationLedgerError(f"SQL125 schema verification failed: {_SQL125_TABLE} is missing")
    columns = {item["name"]: item["nullable"] for item in inspector.get_columns(_SQL125_TABLE)}
    errors = []
    for name, nullable in _SQL125_TABLE_COLUMNS.items():
        if name not in columns:
            errors.append(f"{_SQL125_TABLE}.{name} is missing")
        elif columns[name] is not nullable:
            errors.append(f"{_SQL125_TABLE}.{name} must be {'nullable' if nullable else 'NOT NULL'}")
    if inspector.get_pk_constraint(_SQL125_TABLE)["constrained_columns"] != ["id"]:
        errors.append(f"{_SQL125_TABLE} must have id as its primary key")
    if errors:
        raise MigrationLedgerError("SQL125 schema verification failed: " + "; ".join(errors))


async def ensure_sql125(conn: AsyncConnection) -> None:
    """Create the SQL125 table when it is absent, then verify it; idempotent."""
    statement = load_sql125()
    if not await conn.run_sync(lambda sync: _SQL125_TABLE in inspect(sync).get_table_names()):
        await conn.exec_driver_sql(statement)
    await conn.run_sync(_verify_sql125)


def load_sql126() -> str:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL126_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL126_PATH, _SQL126_SHA256):
        raise MigrationLedgerError("SQL126 immutable manifest identity does not match")
    payload = (MIGRATIONS / "126_gpu_resident_volumes.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL126_SHA256:
        raise MigrationLedgerError("SQL126 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--")).strip()
    if not sql.startswith(f"CREATE TABLE IF NOT EXISTS {_SQL126_TABLE} (") or sql.count(";") != 1:
        raise MigrationLedgerError("SQL126 contains unsupported DDL")
    return sql.removesuffix(";")


def _verify_sql126(sync) -> None:
    from app.models.gpu_resident_volume import GpuResidentVolume

    schema = inspect(sync)
    table = GpuResidentVolume.__table__
    if not schema.has_table(table.name):
        raise MigrationLedgerError("SQL126 table is missing")
    actual = {column["name"]: column for column in schema.get_columns(table.name)}
    columns_ok = all(name in actual and actual[name]["nullable"] == col.nullable for name, col in table.columns.items())
    keys = {tuple(key["column_names"]) for key in schema.get_unique_constraints(table.name)}
    foreign = schema.get_foreign_keys(table.name)
    if (
        not columns_ok
        or schema.get_pk_constraint(table.name)["constrained_columns"] != ["id"]
        or not {("resident_id", "user_id", "name"), ("volume_id",)} <= keys
        or not any(
            key["referred_table"] == "gpu_resident_instances"
            and key["constrained_columns"] == key["referred_columns"] == ["resident_id"]
            for key in foreign
        )
    ):
        raise MigrationLedgerError("SQL126 schema verification failed: columns or constraints differ")


async def ensure_sql126(conn: AsyncConnection) -> None:
    await conn.exec_driver_sql(load_sql126())
    await conn.run_sync(_verify_sql126)


def load_sql127() -> str:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL127_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL127_PATH, _SQL127_SHA256):
        raise MigrationLedgerError("SQL127 immutable manifest identity does not match")
    payload = (MIGRATIONS / "127_gpu_resident_volume_loans.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL127_SHA256:
        raise MigrationLedgerError("SQL127 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--")).strip()
    if not sql.startswith(f"CREATE TABLE IF NOT EXISTS {_SQL127_TABLE} (") or sql.count(";") != 1:
        raise MigrationLedgerError("SQL127 contains unsupported DDL")
    return sql.removesuffix(";")


def _verify_sql127(sync) -> None:
    from app.models.gpu_resident_volume import GpuResidentVolumeLoan

    schema = inspect(sync)
    table = GpuResidentVolumeLoan.__table__
    if not schema.has_table(table.name):
        raise MigrationLedgerError("SQL127 table is missing")
    actual = {column["name"]: column for column in schema.get_columns(table.name)}
    columns_ok = all(
        name in actual and actual[name]["nullable"] == col.nullable
        for name, col in table.columns.items()
        if name != "initialize"  # SQL150 adds and verifies it.
    )
    keys = {tuple(key["column_names"]) for key in schema.get_unique_constraints(table.name)}
    foreign = schema.get_foreign_keys(table.name)
    if (
        not columns_ok
        or schema.get_pk_constraint(table.name)["constrained_columns"] != ["id"]
        or not {("active_volume_id",)} <= keys
        or not any(
            key["referred_table"] == "gpu_resident_instances"
            and key.get("options", {}).get("ondelete", "").upper() == "CASCADE"
            and key["constrained_columns"] == key["referred_columns"] == ["resident_id"]
            for key in foreign
        )
    ):
        raise MigrationLedgerError("SQL127 schema verification failed: columns or constraints differ")


async def ensure_sql127(conn: AsyncConnection) -> None:
    await conn.exec_driver_sql(load_sql127())
    await conn.run_sync(_verify_sql127)


def load_sql128() -> str:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL128_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL128_PATH, _SQL128_SHA256):
        raise MigrationLedgerError("SQL128 immutable manifest identity does not match")
    payload = (MIGRATIONS / "128_gpu_resident_resizes.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL128_SHA256:
        raise MigrationLedgerError("SQL128 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--")).strip()
    if not sql.startswith(f"CREATE TABLE IF NOT EXISTS {_SQL128_TABLE} (") or sql.count(";") != 1:
        raise MigrationLedgerError("SQL128 contains unsupported DDL")
    return sql.removesuffix(";")


def _verify_sql128(sync) -> None:
    from app.models.gpu_resident_resize import GpuResidentResize

    schema = inspect(sync)
    table = GpuResidentResize.__table__
    if not schema.has_table(table.name):
        raise MigrationLedgerError("SQL128 table is missing")
    actual = {column["name"]: column for column in schema.get_columns(table.name)}
    columns_ok = all(name in actual and actual[name]["nullable"] == col.nullable for name, col in table.columns.items())
    foreign = schema.get_foreign_keys(table.name)
    if (
        not columns_ok
        or schema.get_pk_constraint(table.name)["constrained_columns"] != ["resident_id"]
        or not any(
            key["referred_table"] == "gpu_resident_instances"
            and key["constrained_columns"] == key["referred_columns"] == ["resident_id"]
            for key in foreign
        )
    ):
        raise MigrationLedgerError("SQL128 schema verification failed: columns or constraints differ")


async def ensure_sql128(conn: AsyncConnection) -> None:
    await conn.exec_driver_sql(load_sql128())
    await conn.run_sync(_verify_sql128)


def load_sql129() -> list[str]:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL129_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL129_PATH, _SQL129_SHA256):
        raise MigrationLedgerError("SQL129 immutable manifest identity does not match")
    payload = (MIGRATIONS / "129_gpu_resident_vpn.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL129_SHA256:
        raise MigrationLedgerError("SQL129 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--"))
    statements = [statement.strip() for statement in sql.split(";") if statement.strip()]
    if len(statements) != len(_SQL129_TABLES) or any(
        not statement.startswith(f"CREATE TABLE IF NOT EXISTS {table} (")
        for statement, table in zip(statements, _SQL129_TABLES, strict=False)
    ):
        raise MigrationLedgerError("SQL129 contains unsupported DDL")
    return statements


def _verify_sql129(sync) -> None:
    from app.models.gpu_vpn import GpuResidentVpn, GpuVpnGateway, GpuVpnProfile

    schema = inspect(sync)
    expected = (
        (GpuResidentVpn, set(), "gpu_resident_instances"),
        (GpuVpnGateway, {("project_id", "network_id"), ("server_id",)}, None),
        (GpuVpnProfile, {("gateway_id", "user_id")}, "gpu_vpn_gateways"),
    )
    for model, uniques, parent in expected:
        table = model.__table__
        if not schema.has_table(table.name):
            raise MigrationLedgerError(f"SQL129 table is missing: {table.name}")
        actual = {column["name"]: column for column in schema.get_columns(table.name)}
        keys = {tuple(key["column_names"]) for key in schema.get_unique_constraints(table.name)}
        parents = {key["referred_table"] for key in schema.get_foreign_keys(table.name)}
        if (
            any(name not in actual or actual[name]["nullable"] != col.nullable for name, col in table.columns.items())
            or schema.get_pk_constraint(table.name)["constrained_columns"] != [c.name for c in table.primary_key]
            or not uniques <= keys
            or (parent is not None and parent not in parents)
        ):
            raise MigrationLedgerError(f"SQL129 schema verification failed: {table.name} differs")


async def ensure_sql129(conn: AsyncConnection) -> None:
    for statement in load_sql129():
        await conn.exec_driver_sql(statement)
    await conn.run_sync(_verify_sql129)


def load_sql131() -> str:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL131_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL131_PATH, _SQL131_SHA256):
        raise MigrationLedgerError("SQL131 immutable manifest identity does not match")
    payload = (MIGRATIONS / "131_gpu_resident_package_operations.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL131_SHA256:
        raise MigrationLedgerError("SQL131 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--")).strip()
    if not sql.startswith(f"CREATE TABLE IF NOT EXISTS {_SQL131_TABLE} (") or sql.count(";") != 1:
        raise MigrationLedgerError("SQL131 contains unsupported DDL")
    return sql.removesuffix(";")


def _verify_sql131(sync) -> None:
    from app.models.gpu_resident_package import GpuResidentPackageOperation

    schema = inspect(sync)
    table = GpuResidentPackageOperation.__table__
    if not schema.has_table(table.name):
        raise MigrationLedgerError("SQL131 table is missing")
    actual = {column["name"]: column for column in schema.get_columns(table.name)}
    columns_ok = all(name in actual and actual[name]["nullable"] == col.nullable for name, col in table.columns.items())
    foreign = schema.get_foreign_keys(table.name)
    if (
        not columns_ok
        or schema.get_pk_constraint(table.name)["constrained_columns"] != ["id"]
        or not any(
            key["referred_table"] == "gpu_resident_instances"
            and key["constrained_columns"] == key["referred_columns"] == ["resident_id"]
            for key in foreign
        )
        or not any(
            index["unique"] and index["column_names"] == ["active_resident_id"]
            for index in schema.get_indexes(table.name)
        )
        and not any(
            unique["column_names"] == ["active_resident_id"] for unique in schema.get_unique_constraints(table.name)
        )
    ):
        raise MigrationLedgerError("SQL131 schema verification failed: columns or constraints differ")


async def ensure_sql131(conn: AsyncConnection) -> None:
    await conn.exec_driver_sql(load_sql131())
    await conn.run_sync(_verify_sql131)


def load_sql132() -> str:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL132_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL132_PATH, _SQL132_SHA256):
        raise MigrationLedgerError("SQL132 immutable manifest identity does not match")
    payload = (MIGRATIONS / "132_gpu_volume_loan_access.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL132_SHA256:
        raise MigrationLedgerError("SQL132 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--")).strip()
    if not sql.startswith(f"CREATE TABLE IF NOT EXISTS {_SQL132_TABLE} (") or sql.count(";") != 1:
        raise MigrationLedgerError("SQL132 contains unsupported DDL")
    return sql.removesuffix(";")


def _verify_sql132(sync) -> None:
    from app.models.gpu_resident_volume import GpuVolumeLoanAccess

    schema = inspect(sync)
    table = GpuVolumeLoanAccess.__table__
    if not schema.has_table(table.name):
        raise MigrationLedgerError("SQL132 table is missing")
    actual = {column["name"]: column for column in schema.get_columns(table.name)}
    if any(name not in actual or actual[name]["nullable"] != col.nullable for name, col in table.columns.items()) or (
        schema.get_pk_constraint(table.name)["constrained_columns"] != ["loan_id"]
    ):
        raise MigrationLedgerError("SQL132 schema verification failed: columns or primary key differ")


async def ensure_sql132(conn: AsyncConnection) -> None:
    await conn.exec_driver_sql(load_sql132())
    await conn.run_sync(_verify_sql132)


def load_sql134() -> list[str]:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL134_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL134_PATH, _SQL134_SHA256):
        raise MigrationLedgerError("SQL134 immutable manifest identity does not match")
    payload = (MIGRATIONS / "134_gpu_shared_volumes.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL134_SHA256:
        raise MigrationLedgerError("SQL134 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--"))
    statements = [statement.strip() for statement in sql.split(";") if statement.strip()]
    if len(statements) != len(_SQL134_TABLES) or any(
        not statement.startswith(f"CREATE TABLE IF NOT EXISTS {table} (")
        for statement, table in zip(statements, _SQL134_TABLES, strict=False)
    ):
        raise MigrationLedgerError("SQL134 contains unsupported DDL")
    return statements


def _verify_sql134(sync) -> None:
    from app.models.gpu_shared_volume import GpuSharedVolume, GpuSharedVolumeMember, GpuSharedVolumeNode

    schema = inspect(sync)
    expected = (
        (GpuSharedVolumeNode, {("resident_id",), ("project_id", "number")}, set()),
        (GpuSharedVolume, {("domain_id", "user_id", "name"), ("volume_id",)}, set()),
        (
            GpuSharedVolumeMember,
            {("shared_id", "resident_id")},
            {"gpu_shared_volumes", "gpu_resident_instances"},
        ),
    )
    for model, uniques, parents in expected:
        table = model.__table__
        if not schema.has_table(table.name):
            raise MigrationLedgerError(f"SQL134 table is missing: {table.name}")
        actual = {column["name"]: column for column in schema.get_columns(table.name)}
        keys = {tuple(key["column_names"]) for key in schema.get_unique_constraints(table.name)}
        if (
            any(name not in actual or actual[name]["nullable"] != col.nullable for name, col in table.columns.items())
            or schema.get_pk_constraint(table.name)["constrained_columns"] != ["id"]
            or not uniques <= keys
            or not parents <= {key["referred_table"] for key in schema.get_foreign_keys(table.name)}
        ):
            raise MigrationLedgerError(f"SQL134 schema verification failed: {table.name} differs")


async def ensure_sql134(conn: AsyncConnection) -> None:
    for statement in load_sql134():
        await conn.exec_driver_sql(statement)
    await conn.run_sync(_verify_sql134)


def load_sql135() -> list[str]:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL135_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL135_PATH, _SQL135_SHA256):
        raise MigrationLedgerError("SQL135 immutable manifest identity does not match")
    payload = (MIGRATIONS / "135_identity_user_observations.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL135_SHA256:
        raise MigrationLedgerError("SQL135 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--"))
    statements = [statement.strip() for statement in sql.split(";") if statement.strip()]
    if len(statements) != len(_SQL135_TABLES) or any(
        not statement.startswith(f"CREATE TABLE IF NOT EXISTS {table} (")
        for statement, table in zip(statements, _SQL135_TABLES, strict=False)
    ):
        raise MigrationLedgerError("SQL135 contains unsupported DDL")
    return statements


def _verify_sql135(sync) -> None:
    from app.models.identity_observation import IdentityObservationState, IdentityUserObservation

    schema = inspect(sync)
    for model in (IdentityUserObservation, IdentityObservationState):
        table = model.__table__
        if not schema.has_table(table.name):
            raise MigrationLedgerError(f"SQL135 table is missing: {table.name}")
        actual = {column["name"]: column for column in schema.get_columns(table.name)}
        if any(
            name not in actual or actual[name]["nullable"] != col.nullable for name, col in table.columns.items()
        ) or schema.get_pk_constraint(table.name)["constrained_columns"] != [c.name for c in table.primary_key]:
            raise MigrationLedgerError(f"SQL135 schema verification failed: {table.name} differs")


async def ensure_sql135(conn: AsyncConnection) -> None:
    for statement in load_sql135():
        await conn.exec_driver_sql(statement)
    await conn.run_sync(_verify_sql135)


def load_sql140() -> str:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL140_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL140_PATH, _SQL140_SHA256):
        raise MigrationLedgerError("SQL140 immutable manifest identity does not match")
    payload = (MIGRATIONS / "140_gpu_external_servers.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL140_SHA256:
        raise MigrationLedgerError("SQL140 immutable payload checksum does not match")
    statement = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--")).strip()
    if not statement.startswith(f"CREATE TABLE IF NOT EXISTS {_SQL140_TABLE} (") or statement.count(";") != 1:
        raise MigrationLedgerError("SQL140 contains unsupported DDL")
    return statement


def _verify_sql140(sync) -> None:
    from app.models.gpu_external_server import GpuExternalServer

    schema = inspect(sync)
    if not schema.has_table(_SQL140_TABLE):
        raise MigrationLedgerError("SQL140 table is missing")
    actual = {column["name"]: column for column in schema.get_columns(_SQL140_TABLE)}
    uniques = {tuple(key["column_names"]) for key in schema.get_unique_constraints(_SQL140_TABLE)}
    parents = {key["referred_table"] for key in schema.get_foreign_keys(_SQL140_TABLE)}
    if (
        any(
            name not in actual or actual[name]["nullable"] != column.nullable
            for name, column in GpuExternalServer.__table__.columns.items()
        )
        or schema.get_pk_constraint(_SQL140_TABLE)["constrained_columns"] != ["resident_id"]
        or not {("address", "ssh_port"), ("host_key_fingerprint",)} <= uniques
        or parents != {"gpu_resident_instances"}
    ):
        raise MigrationLedgerError("SQL140 schema verification failed: gpu_external_servers differs")


async def ensure_sql140(conn: AsyncConnection) -> None:
    await conn.exec_driver_sql(load_sql140())
    await conn.run_sync(_verify_sql140)


def load_sql142() -> str:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL142_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL142_PATH, _SQL142_SHA256):
        raise MigrationLedgerError("SQL142 immutable manifest identity does not match")
    payload = (MIGRATIONS / "142_own_access_keys.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL142_SHA256:
        raise MigrationLedgerError("SQL142 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--")).strip()
    if not sql.startswith(f"CREATE TABLE IF NOT EXISTS {_SQL142_TABLE} (") or sql.count(";") != 1:
        raise MigrationLedgerError("SQL142 contains unsupported DDL")
    return sql.removesuffix(";")


def _verify_sql142(sync) -> None:
    from app.models.own_access_key import OwnAccessKey

    schema = inspect(sync)
    table = OwnAccessKey.__table__
    if not schema.has_table(table.name):
        raise MigrationLedgerError("SQL142 table is missing")
    actual = {column["name"]: column for column in schema.get_columns(table.name)}
    unique = [item["column_names"] for item in schema.get_unique_constraints(table.name)]
    if (
        any(name not in actual or actual[name]["nullable"] != col.nullable for name, col in table.columns.items())
        or schema.get_pk_constraint(table.name)["constrained_columns"] != ["id"]
        or ["access_key"] not in unique
    ):
        raise MigrationLedgerError("SQL142 schema verification failed: columns or constraints differ")


async def ensure_sql142(conn: AsyncConnection) -> None:
    await conn.exec_driver_sql(load_sql142())
    await conn.run_sync(_verify_sql142)


_SQL144_ID = "144-mcp-catalogue-version"
_SQL144_PATH = "backend/migrations/144_mcp_catalogue_version.sql"
_SQL144_SHA256 = "a0074b48afb478b1d5c34c9dacaa42cc37614b10e3b74ee661ec2c25e798365b"


def load_sql144() -> str:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL144_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL144_PATH, _SQL144_SHA256):
        raise MigrationLedgerError("SQL144 immutable manifest identity does not match")
    return (MIGRATIONS / "144_mcp_catalogue_version.sql").read_text().strip().removesuffix(";")


def _verify_sql144(sync, *, allow_missing: bool = False) -> bool:
    column = next((col for col in inspect(sync).get_columns(_GRANTS) if col["name"] == "catalogue_version"), None)
    if column is None and allow_missing:
        return False
    if (
        column is None
        or column["nullable"]
        or str(column["type"]).split("(")[0] != "INTEGER"
        or str(column["default"]).strip("'()") != "1"
    ):
        raise MigrationLedgerError("SQL144 MCP catalogue version column is missing or invalid")
    return True


async def ensure_sql144(conn: AsyncConnection) -> None:
    if not await conn.run_sync(_verify_sql144, allow_missing=True):
        await conn.exec_driver_sql(load_sql144())
    await conn.run_sync(_verify_sql144)


def load_sql143() -> list[str]:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL143_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL143_PATH, _SQL143_SHA256):
        raise MigrationLedgerError("SQL143 immutable manifest identity does not match")
    payload = (MIGRATIONS / "143_k3s_gpu_admission.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL143_SHA256:
        raise MigrationLedgerError("SQL143 immutable payload checksum does not match")
    statements = [statement.strip() for statement in payload.decode().split(";") if statement.strip()]
    if len(statements) != len(_SQL143_TABLES) or any(
        not ddl.startswith(f"CREATE TABLE IF NOT EXISTS {table} (")
        for ddl, table in zip(statements, _SQL143_TABLES, strict=True)
    ):
        raise MigrationLedgerError("SQL143 contains unsupported DDL")
    return statements


def _verify_sql143(sync) -> None:
    inspector = inspect(sync)
    for table, primary_key, columns in (
        (_SQL143_TABLES[0], ["id"], {"id", "generation"}),
        (
            _SQL143_TABLES[1],
            ["source", "provisioning_key"],
            {
                "source",
                "provisioning_key",
                "domain_id",
                "project_id",
                "flavor_id",
                "demand",
                "state",
                "server_id",
                "created_at",
            },
        ),
    ):
        if not inspector.has_table(table):
            raise MigrationLedgerError(f"SQL143 table is missing: {table}")
        if (
            {col["name"] for col in inspector.get_columns(table)} != columns
            or inspector.get_pk_constraint(table)["constrained_columns"] != primary_key
            or not any(
                key.endswith("_engine") and value.lower() == "innodb"
                for key, value in inspector.get_table_options(table).items()
            )
        ):
            raise MigrationLedgerError(f"SQL143 schema verification failed: {table}")
    key_columns = sync.execute(
        text(
            "SELECT COLUMN_NAME, COLLATION_NAME, CHARACTER_MAXIMUM_LENGTH FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'gpu_admission_reservations' "
            "AND COLUMN_NAME IN ('source', 'provisioning_key')"
        )
    )
    if set(key_columns) != {("source", "ascii_bin", 16), ("provisioning_key", "ascii_bin", 255)}:
        raise MigrationLedgerError("SQL143 reservation key schema verification failed")


async def ensure_sql143(conn: AsyncConnection) -> None:
    for statement in load_sql143():
        await conn.exec_driver_sql(statement)
    await conn.run_sync(_verify_sql143)


_SQL147_ID = "147-gpu-booking-quota"
_SQL147_PATH = "backend/migrations/147_gpu_booking_quota.sql"
_SQL147_SHA256 = "77f5affb4dc2cb93738ae32ecbbcefaa4aa53b4df9e72f398c1f8641ad3abf18"
_SQL147_INDEX = "idx_gpu_reservations_booking_quota"
_SQL147_COLUMNS = ["domain_id", "user_id", "ends_at"]


def load_sql147() -> tuple[str, str]:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL147_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL147_PATH, _SQL147_SHA256):
        raise MigrationLedgerError("SQL147 immutable manifest identity does not match")
    payload = (MIGRATIONS / "147_gpu_booking_quota.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL147_SHA256:
        raise MigrationLedgerError("SQL147 immutable payload checksum does not match")
    statements = [statement.strip() for statement in payload.decode().split(";") if statement.strip()]
    if len(statements) != 2 or not statements[0].startswith("CREATE TABLE IF NOT EXISTS gpu_booking_quota ("):
        raise MigrationLedgerError("SQL147 contains unsupported DDL")
    if statements[1] != f"CREATE INDEX {_SQL147_INDEX} ON gpu_reservations ({', '.join(_SQL147_COLUMNS)})":
        raise MigrationLedgerError("SQL147 index DDL does not match")
    return statements[0], statements[1]


def _sql147_index(sync):
    return next(
        (index for index in inspect(sync).get_indexes("gpu_reservations") if index["name"] == _SQL147_INDEX), None
    )


def _verify_sql147(sync) -> None:
    inspector = inspect(sync)
    table = "gpu_booking_quota"
    if not inspector.has_table(table):
        raise MigrationLedgerError("SQL147 quota table is missing")
    columns = {column["name"]: column for column in inspector.get_columns(table)}
    if (
        set(columns) != {"domain_id", "user_id", "booking_limit"}
        or any(column["nullable"] for column in columns.values())
        or any(getattr(columns[name]["type"], "length", None) != 64 for name in ("domain_id", "user_id"))
        or inspector.get_pk_constraint(table)["constrained_columns"] != ["domain_id", "user_id"]
        or not any(
            key.endswith("_engine") and value.lower() == "innodb"
            for key, value in inspector.get_table_options(table).items()
        )
        or not any(
            check["name"] == "ck_gpu_booking_quota_nonnegative"
            and re.fullmatch(r"[\s(`]*booking_limit[`\s]*>=\s*0[\s)]*", check["sqltext"], re.I)
            for check in inspector.get_check_constraints(table)
        )
    ):
        raise MigrationLedgerError("SQL147 quota table schema verification failed")
    index = _sql147_index(sync)
    if index is None or index["column_names"] != _SQL147_COLUMNS or index["unique"]:
        raise MigrationLedgerError("SQL147 booking index schema verification failed")


async def ensure_sql147(conn: AsyncConnection) -> None:
    table_ddl, index_ddl = load_sql147()
    await conn.exec_driver_sql(table_ddl)
    if await conn.run_sync(_sql147_index) is None:
        await conn.exec_driver_sql(index_ddl)
    await conn.run_sync(_verify_sql147)


_SQL148_ID = "148-gpu-resident-end-report"
_SQL148_PATH = "backend/migrations/148_gpu_resident_end_report.sql"
_SQL148_SHA256 = "c9ba0c50a00518a2facf84b1865e2ebec206dbcf25d74a06fec15948917c81c4"
_SQL148_DDL = "ALTER TABLE gpu_reservations ADD COLUMN session_end_report JSON NULL"


def load_sql148() -> str:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL148_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL148_PATH, _SQL148_SHA256):
        raise MigrationLedgerError("SQL148 immutable manifest identity does not match")
    payload = (MIGRATIONS / "148_gpu_resident_end_report.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL148_SHA256:
        raise MigrationLedgerError("SQL148 immutable payload checksum does not match")
    lines = [line for line in payload.decode().splitlines() if not line.lstrip().startswith("--")]
    if "\n".join(lines).strip().rstrip(";") != _SQL148_DDL:
        raise MigrationLedgerError("SQL148 contains unsupported DDL")
    return _SQL148_DDL


def _sql148_column(sync):
    return next(
        (item for item in inspect(sync).get_columns("gpu_reservations") if item["name"] == "session_end_report"), None
    )


def _verify_sql148(sync) -> None:
    column = _sql148_column(sync)
    if column is None or not column["nullable"]:
        raise MigrationLedgerError("SQL148 session end report column is missing")


async def ensure_sql148(conn: AsyncConnection) -> None:
    ddl = load_sql148()
    if await conn.run_sync(_sql148_column) is None:
        await conn.exec_driver_sql(ddl)
    await conn.run_sync(_verify_sql148)


_SQL149_ID = "149-gpu-booking-access-window"
_SQL149_PATH = "backend/migrations/149_gpu_booking_access_window.sql"
_SQL149_SHA256 = "abc0054410044d69d93433d06760bcd057a10553ec3f4f53b1f13c83ed829a7c"
_SQL149_TABLE = "gpu_booking_access_window"


def load_sql149() -> str:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL149_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL149_PATH, _SQL149_SHA256):
        raise MigrationLedgerError("SQL149 immutable manifest identity does not match")
    payload = (MIGRATIONS / "149_gpu_booking_access_window.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL149_SHA256:
        raise MigrationLedgerError("SQL149 immutable payload checksum does not match")
    return payload.decode().strip().removesuffix(";")


def _verify_sql149(sync) -> None:
    inspector = inspect(sync)
    expected = {"domain_id", "pre_enabled", "pre_minutes", "post_enabled", "post_minutes"}
    columns = {column["name"] for column in inspector.get_columns(_SQL149_TABLE) if not column["nullable"]}
    key = inspector.get_pk_constraint(_SQL149_TABLE)["constrained_columns"]
    checks = {item["name"]: item["sqltext"] for item in inspector.get_check_constraints(_SQL149_TABLE)}
    if (
        columns != expected
        or key != ["domain_id"]
        or any(
            not re.fullmatch(rf"[\s(`]*{phase}_minutes[ `]*between\s+0\s+and\s+120[\s)]*", checks.get(name, ""), re.I)
            for phase in ("pre", "post")
            for name in (f"ck_gpu_booking_{phase}_minutes",)
        )
    ):
        raise MigrationLedgerError("SQL149 access window schema verification failed")


async def ensure_sql149(conn: AsyncConnection) -> None:
    await conn.exec_driver_sql(load_sql149())
    await conn.run_sync(_verify_sql149)


_SQL150_ID = "150-gpu-volume-loan-initialize"
_SQL150_PATH = "backend/migrations/150_gpu_volume_loan_initialize.sql"
_SQL150_SHA256 = "26a0f9cf042f5d875818e58806ec89c3e0469e9fee8cb957cdef6c31d3211fa3"
_SQL150_DDL = "ALTER TABLE gpu_resident_volume_loans ADD COLUMN initialize BOOLEAN NOT NULL DEFAULT FALSE"


def load_sql150() -> str:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL150_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL150_PATH, _SQL150_SHA256):
        raise MigrationLedgerError("SQL150 immutable manifest identity does not match")
    payload = (MIGRATIONS / "150_gpu_volume_loan_initialize.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL150_SHA256:
        raise MigrationLedgerError("SQL150 immutable payload checksum does not match")
    lines = [line for line in payload.decode().splitlines() if not line.lstrip().startswith("--")]
    if "\n".join(lines).strip().rstrip(";") != _SQL150_DDL:
        raise MigrationLedgerError("SQL150 contains unsupported DDL")
    return _SQL150_DDL


def _sql150_column(sync):
    columns = inspect(sync).get_columns("gpu_resident_volume_loans")
    return next((item for item in columns if item["name"] == "initialize"), None)


def _verify_sql150(sync) -> None:
    column = _sql150_column(sync)
    if column is None or column["nullable"]:
        raise MigrationLedgerError("SQL150 volume loan initialize column is missing")


async def ensure_sql150(conn: AsyncConnection) -> None:
    ddl = load_sql150()
    if await conn.run_sync(_sql150_column) is None:
        await conn.exec_driver_sql(ddl)
    await conn.run_sync(_verify_sql150)


_SQL151_ID = "151-gpu-shared-volume-fencing"
_SQL151_PATH = "backend/migrations/151_gpu_shared_volume_fencing.sql"
_SQL151_SHA256 = "d140059c024388320b53fda6c17a561591feaa89375e2041b5a9d5d3c2614b71"
_SQL151_TABLES = ("gpu_shared_volume_clients", "gpu_shared_volume_fences")


def load_sql151() -> list[str]:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL151_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL151_PATH, _SQL151_SHA256):
        raise MigrationLedgerError("SQL151 immutable manifest identity does not match")
    payload = (MIGRATIONS / "151_gpu_shared_volume_fencing.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL151_SHA256:
        raise MigrationLedgerError("SQL151 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--"))
    statements = [item.strip() for item in sql.split(";") if item.strip()]
    if len(statements) != len(_SQL151_TABLES) or any(
        not statement.startswith(f"CREATE TABLE IF NOT EXISTS {table} (")
        for statement, table in zip(statements, _SQL151_TABLES, strict=False)
    ):
        raise MigrationLedgerError("SQL151 contains unsupported DDL")
    return statements


def _verify_sql151(sync) -> None:
    from app.models.gpu_shared_volume import GpuSharedVolumeClient, GpuSharedVolumeFence

    schema = inspect(sync)
    for model in (GpuSharedVolumeClient, GpuSharedVolumeFence):
        table = model.__table__
        if not schema.has_table(table.name):
            raise MigrationLedgerError(f"SQL151 table is missing: {table.name}")
        actual = {column["name"]: column for column in schema.get_columns(table.name)}
        if any(
            name not in actual or actual[name]["nullable"] != col.nullable for name, col in table.columns.items()
        ) or schema.get_pk_constraint(table.name)["constrained_columns"] != [c.name for c in table.primary_key]:
            raise MigrationLedgerError(f"SQL151 schema verification failed: {table.name} differs")


async def ensure_sql151(conn: AsyncConnection) -> None:
    for statement in load_sql151():
        await conn.exec_driver_sql(statement)
    await conn.run_sync(_verify_sql151)


_SQL152_ID = "152-usage-limit-notices"
_SQL152_PATH = "backend/migrations/152_usage_limit_notices.sql"
_SQL152_SHA256 = "f011aa0fc30083b0127dd1cb5dcfbd0898d480b89d29a70365c0d10987adc741"
_SQL152_STARTS = ("ALTER TABLE announcements ADD COLUMN message_data", "CREATE TABLE IF NOT EXISTS user_locales (")


def load_sql152() -> list[str]:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL152_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL152_PATH, _SQL152_SHA256):
        raise MigrationLedgerError("SQL152 immutable manifest identity does not match")
    payload = (MIGRATIONS / "152_usage_limit_notices.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL152_SHA256:
        raise MigrationLedgerError("SQL152 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--"))
    statements = [item.strip() for item in sql.split(";") if item.strip()]
    if len(statements) != len(_SQL152_STARTS) or any(
        not statement.startswith(start) for statement, start in zip(statements, _SQL152_STARTS, strict=False)
    ):
        raise MigrationLedgerError("SQL152 contains unsupported DDL")
    return statements


def _sql152_columns(sync) -> set[str]:
    return {column["name"] for column in inspect(sync).get_columns("announcements")} & {"message_data", "dedupe_key"}


def _verify_sql152(sync) -> None:
    schema = inspect(sync)
    unique = [item["column_names"] for item in schema.get_indexes("announcements") if item["unique"]]
    if len(_sql152_columns(sync)) != 2 or ["dedupe_key"] not in unique or not schema.has_table("user_locales"):
        raise MigrationLedgerError("SQL152 usage limit notice schema verification failed")


async def ensure_sql152(conn: AsyncConnection) -> None:
    alter, create = load_sql152()
    if not await conn.run_sync(_sql152_columns):
        await conn.exec_driver_sql(alter)
    await conn.exec_driver_sql(create)
    await conn.run_sync(_verify_sql152)


_SQL153_ID = "153-host-providers"
_SQL153_PATH = "backend/migrations/153_host_providers.sql"
_SQL153_SHA256 = "f9228915ca1c6bce18834b4d82073941f16808bcedc737c63ed99cdf1d2db222"
_SQL153_TABLES = ("host_providers", "host_provider_changes")


def load_sql153() -> list[str]:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL153_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL153_PATH, _SQL153_SHA256):
        raise MigrationLedgerError("SQL153 immutable manifest identity does not match")
    payload = (MIGRATIONS / "153_host_providers.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL153_SHA256:
        raise MigrationLedgerError("SQL153 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--"))
    statements = [item.strip() for item in sql.split(";") if item.strip()]
    if len(statements) != len(_SQL153_TABLES) or any(
        not statement.startswith(f"CREATE TABLE IF NOT EXISTS {table} (")
        for statement, table in zip(statements, _SQL153_TABLES, strict=False)
    ):
        raise MigrationLedgerError("SQL153 contains unsupported DDL")
    return statements


def _verify_sql153(sync) -> None:
    from app.models.host_provider import HostProvider, HostProviderChange

    schema = inspect(sync)
    for model in (HostProvider, HostProviderChange):
        table = model.__table__
        if not schema.has_table(table.name):
            raise MigrationLedgerError(f"SQL153 table is missing: {table.name}")
        actual = {column["name"]: column for column in schema.get_columns(table.name)}
        if any(
            name not in actual or actual[name]["nullable"] != col.nullable for name, col in table.columns.items()
        ) or schema.get_pk_constraint(table.name)["constrained_columns"] != [c.name for c in table.primary_key]:
            raise MigrationLedgerError(f"SQL153 schema verification failed: {table.name} differs")


async def ensure_sql153(conn: AsyncConnection) -> None:
    for statement in load_sql153():
        await conn.exec_driver_sql(statement)
    await conn.run_sync(_verify_sql153)


def load_sql145() -> list[str]:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL145_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL145_PATH, _SQL145_SHA256):
        raise MigrationLedgerError("SQL145 immutable manifest identity does not match")
    payload = (MIGRATIONS / "145_gpu_package_requests.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL145_SHA256:
        raise MigrationLedgerError("SQL145 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--"))
    statements = [item.strip() for item in sql.split(";") if item.strip()]
    if len(statements) != len(_SQL145_TABLES) or any(
        not statement.startswith(f"CREATE TABLE IF NOT EXISTS {table} (")
        for statement, table in zip(statements, _SQL145_TABLES, strict=False)
    ):
        raise MigrationLedgerError("SQL145 contains unsupported DDL")
    return statements


def _verify_sql145(sync) -> None:
    from app.database import Base
    from app.models import gpu_package_request  # noqa: F401 — registration only

    schema = inspect(sync)
    for name in _SQL145_TABLES:
        table = Base.metadata.tables[name]
        if not schema.has_table(name):
            raise MigrationLedgerError(f"SQL145 table is missing: {name}")
        actual = {column["name"]: column for column in schema.get_columns(name)}
        if (
            any(
                column.name not in actual or bool(actual[column.name]["nullable"]) != column.nullable
                for column in table.columns
            )
            or schema.get_pk_constraint(name)["constrained_columns"] != [column.name for column in table.primary_key]
            or not any(
                key["referred_table"] == "gpu_resident_instances"
                and key["constrained_columns"] == key["referred_columns"] == ["resident_id"]
                for key in schema.get_foreign_keys(name)
            )
        ):
            raise MigrationLedgerError(f"SQL145 schema verification failed: {name} differs")


async def ensure_sql145(conn: AsyncConnection) -> None:
    for statement in load_sql145():
        await conn.exec_driver_sql(statement)
    await conn.run_sync(_verify_sql145)


def load_sql146() -> list[str]:
    migration = next((item for item in load_manifest() if item.logical_id == _SQL146_ID), None)
    if migration is None or (migration.relative_path, migration.sha256) != (_SQL146_PATH, _SQL146_SHA256):
        raise MigrationLedgerError("SQL146 immutable manifest identity does not match")
    payload = (MIGRATIONS / "146_gpu_apt_templates.sql").read_bytes()
    if hashlib.sha256(payload).hexdigest() != _SQL146_SHA256:
        raise MigrationLedgerError("SQL146 immutable payload checksum does not match")
    sql = "\n".join(line for line in payload.decode().splitlines() if not line.startswith("--"))
    statements = [item.strip() for item in sql.split(";") if item.strip()]
    if len(statements) != len(_SQL146_TABLES) or any(
        not statement.startswith(f"CREATE TABLE IF NOT EXISTS {table} (")
        for statement, table in zip(statements, _SQL146_TABLES, strict=True)
    ):
        raise MigrationLedgerError("SQL146 contains unsupported DDL")
    return statements


def _verify_sql146(sync) -> None:
    from app.database import Base
    from app.models import gpu_apt_template  # noqa: F401 — registration only

    schema = inspect(sync)
    for name in _SQL146_TABLES:
        table = Base.metadata.tables[name]
        if not schema.has_table(name):
            raise MigrationLedgerError(f"SQL146 table is missing: {name}")
        actual = {column["name"]: column for column in schema.get_columns(name)}
        if any(
            column.name not in actual or bool(actual[column.name]["nullable"]) != column.nullable
            for column in table.columns
        ) or schema.get_pk_constraint(name)["constrained_columns"] != [column.name for column in table.primary_key]:
            raise MigrationLedgerError(f"SQL146 schema verification failed: {name} differs")


async def ensure_sql146(conn: AsyncConnection) -> None:
    for statement in load_sql146():
        await conn.exec_driver_sql(statement)
    await conn.run_sync(_verify_sql146)


def _check_signature(expression: str) -> tuple:
    """Preserve grouping, accepting only known server spelling differences."""
    # Tokenize SQL, not a lowercased/unescaped string: literal content is part
    # of the guard and must never lose case, whitespace, backticks or escapes.
    lexer = re.compile(
        r"\s+|'(?:''|[^'\\])*'|`[a-z_][a-z_0-9]*`|[a-z_][a-z_0-9]*|[0-9]+|<>|[(),=]",
        re.IGNORECASE,
    )
    tokens = []
    offset = 0
    while offset < len(expression):
        match = lexer.match(expression, offset)
        if match is None:
            raise MigrationLedgerError("unsupported SQL106 check expression")
        token = match[0]
        offset = match.end()
        if not token.isspace():
            tokens.append(token if token.startswith("'") else token.strip("`").lower())
    # MySQL stores character-set introducers on reflected string literals.
    # Strip only those known introducers, never text inside a quoted literal.
    tokens = [
        token
        for index, token in enumerate(tokens)
        if not (
            token in {"_utf8", "_utf8mb3", "_utf8mb4"} and index + 1 < len(tokens) and tokens[index + 1].startswith("'")
        )
    ]
    aliases = {"true": "1", "false": "0", "lower": "lcase"}
    tokens = [aliases.get(token, token) for token in tokens]

    if not tokens:
        return ("missing",)
    position = 0

    def consume(expected: str | None = None) -> str:
        nonlocal position
        if position >= len(tokens) or (expected is not None and tokens[position] != expected):
            raise MigrationLedgerError("unsupported SQL106 check expression")
        value = tokens[position]
        position += 1
        return value

    def peek() -> str | None:
        return tokens[position] if position < len(tokens) else None

    def expression_signature(minimum: int = 0) -> tuple:
        value = consume()
        if value == "(":
            left = expression_signature()
            consume(")")
        elif value in {"and", "or", "is", "not", "=", "<>", ")", ","}:
            raise MigrationLedgerError("unsupported SQL106 check expression")
        elif peek() == "(":
            consume("(")
            arguments = []
            if peek() != ")":
                while True:
                    arguments.append(expression_signature())
                    if peek() != ",":
                        break
                    consume(",")
            consume(")")
            left = ("call", value, tuple(arguments))
        else:
            left = ("value", value)
        precedence = {"or": 1, "and": 2, "=": 3, "<>": 3, "is": 3}
        while (operator := peek()) in precedence and precedence[operator] >= minimum:
            consume()
            if operator == "is":
                negate = peek() == "not"
                if negate:
                    consume("not")
                consume("null")
                left = ("is_null", left, negate)
                continue
            right = expression_signature(precedence[operator] + 1)
            if operator in {"and", "or"}:
                # Associativity may change in server output, but AND/OR
                # precedence and every function/comparison remain significant.
                lhs = left[1] if left[0] == operator else (left,)
                rhs = right[1] if right[0] == operator else (right,)
                left = (operator, lhs + rhs)
            elif operator == "<>" and left == ("value", "0") and right == _check_signature(_ROLE_CEILING_GUARD):
                # MySQL SHOW CREATE prints this boolean guard as 0 <> expr.
                # This exact COALESCE(comparison, 0) can only be 0 or 1,
                # so the coercion is scalar-equivalent even under SQL NULLs.
                # Never remove nonzero tests around arbitrary expressions.
                left = right
            else:
                left = (operator, left, right)
        return left

    result = expression_signature()
    if position != len(tokens):
        raise MigrationLedgerError("unsupported SQL106 check expression")
    return result


def _server_family(version: str) -> str:
    """Keep MariaDB compatibility; admit enforced-CHECK MySQL versions explicitly."""
    if "mariadb" in version.lower():
        return "mariadb"
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:[-+].*)?", version)
    if match is None or tuple(map(int, match.groups())) < (8, 0, 19):
        raise MigrationLedgerError("schema bootstrap requires MariaDB or MySQL 8.0.19+")
    return "mysql"


async def _schema_state(conn: AsyncConnection, grants: str, tokens: str) -> tuple[dict, dict]:
    columns = (
        await conn.execute(
            text(
                "SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE, COLUMN_TYPE, IS_NULLABLE, "
                "COLUMN_DEFAULT, DATETIME_PRECISION FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN (:grants, :tokens)"
            ),
            {"grants": grants, "tokens": tokens},
        )
    ).mappings()
    if conn.dialect.is_mariadb:
        check_sql = (
            "SELECT TABLE_NAME, CONSTRAINT_NAME, CHECK_CLAUSE, 'YES' AS ENFORCED "
            "FROM information_schema.CHECK_CONSTRAINTS "
            "WHERE CONSTRAINT_SCHEMA = DATABASE() AND TABLE_NAME IN (:grants, :tokens)"
        )
    else:
        # MySQL CHECK_CLAUSE contains a SQL-string-escaped representation,
        # not executable expression SQL. Use SQLAlchemy's native SHOW CREATE
        # reflection for expressions rather than globally unescaping literals.
        # Enforcement is independently authoritative in TABLE_CONSTRAINTS.
        check_sql = (
            "SELECT TABLE_NAME, CONSTRAINT_NAME, ENFORCED "
            "FROM information_schema.TABLE_CONSTRAINTS "
            "WHERE CONSTRAINT_SCHEMA = DATABASE() AND CONSTRAINT_TYPE = 'CHECK' "
            "AND TABLE_NAME IN (:grants, :tokens)"
        )
    checks = (await conn.execute(text(check_sql), {"grants": grants, "tokens": tokens})).mappings().all()
    if not conn.dialect.is_mariadb:

        def reflected_checks(sync):
            inspector = inspect(sync)
            return {
                (table, check["name"]): check["sqltext"]
                for table in (grants, tokens)
                if inspector.has_table(table)
                for check in inspector.get_check_constraints(table)
            }

        expressions = await conn.run_sync(reflected_checks)
    else:
        expressions = {(row["TABLE_NAME"], row["CONSTRAINT_NAME"]): row["CHECK_CLAUSE"] for row in checks}
    return (
        {(row["TABLE_NAME"], row["COLUMN_NAME"]): row for row in columns},
        {
            (row["TABLE_NAME"], row["CONSTRAINT_NAME"]): (
                expressions.get((row["TABLE_NAME"], row["CONSTRAINT_NAME"]), "") if row["ENFORCED"] == "YES" else ""
            )
            for row in checks
        },
    )


def _column_errors(
    columns: dict,
    checks: dict,
    grants: str,
    tokens: str,
    *,
    allow_missing: bool,
    mysql: bool = False,
    existing_tables: set[str] | None = None,
) -> list[str]:
    errors = []
    for table, column in ((grants, "expires_at"), (tokens, "expires_at")):
        if existing_tables is not None and table not in existing_tables:
            continue
        saved = columns.get((table, column))
        precisions = range(7) if allow_missing and table == tokens else (6,)
        if saved is None or saved["DATA_TYPE"] != "datetime" or saved["DATETIME_PRECISION"] not in precisions:
            errors.append(f"{table}.{column} has an incompatible DATETIME precision")
        elif (table == grants or not allow_missing) and saved["IS_NULLABLE"] != "YES":
            errors.append(f"{table}.{column} must be nullable")
    if existing_tables is not None and grants not in existing_tables:
        return errors
    ongoing = columns.get((grants, "oauth_ongoing"))
    if ongoing is None:
        if not allow_missing:
            errors.append(f"{grants}.oauth_ongoing is missing")
    elif (
        ongoing["COLUMN_TYPE"].lower() not in ({"tinyint", "tinyint(1)"} if mysql else {"tinyint(1)"})
        or ongoing["IS_NULLABLE"] != "NO"
        or str(ongoing["COLUMN_DEFAULT"]).strip("'").lower() not in {"0", "false"}
    ):
        errors.append(f"{grants}.oauth_ongoing must be BOOLEAN NOT NULL DEFAULT FALSE")
    ceiling = columns.get((grants, "issued_role_ceiling"))
    if ceiling is None:
        if not allow_missing:
            errors.append(f"{grants}.issued_role_ceiling is missing")
    elif (
        ceiling["DATA_TYPE"] != ("json" if mysql else "longtext")
        or ceiling["IS_NULLABLE"] != "YES"
        or str(ceiling["COLUMN_DEFAULT"]).lower() not in {"none", "null"}
        or (
            not mysql
            and _check_signature(checks.get((grants, "issued_role_ceiling"), ""))
            != _check_signature("json_valid(issued_role_ceiling)")
        )
    ):
        errors.append(f"{grants}.issued_role_ceiling must be nullable {'MySQL' if mysql else 'MariaDB'} JSON")
    return errors


def _check_errors(checks: dict, grants: str, tokens: str) -> list[str]:
    return [
        f"{table}.{name} does not match SQL106"
        for name, expression in _CHECKS.items()
        for table in [tokens if name == "chk_mcp_oauth_token_expiry" else grants]
        if _check_signature(checks.get((table, name), "")) != _check_signature(expression)
    ]


async def _require_sql106_engines(
    conn: AsyncConnection, grants: str, tokens: str, *, allow_missing: bool = False
) -> None:
    """MySQL's resumable atomic ALTER guarantee requires InnoDB, never conversion."""
    if conn.dialect.is_mariadb:
        return
    engines = dict(
        (
            await conn.execute(
                text(
                    "SELECT TABLE_NAME, ENGINE FROM information_schema.TABLES "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN (:grants, :tokens)"
                ),
                {"grants": grants, "tokens": tokens},
            )
        ).all()
    )
    incompatible = [
        table
        for table in (grants, tokens)
        if (table in engines or not allow_missing) and (engines.get(table) or "").lower() != "innodb"
    ]
    if incompatible:
        raise MigrationLedgerError("SQL106 MySQL tables require InnoDB: " + ", ".join(incompatible))


def _mysql_sql106_statements(columns: dict, checks: dict, grants: str, tokens: str) -> list[str]:
    """Reviewed MySQL equivalent of pinned SQL106, planned from locked native state.

    MySQL has no ADD COLUMN / DROP CHECK IF EXISTS. Each ALTER is atomic, so
    interrupted execution can be resumed by inspection without dropping a valid
    guard or swallowing an unexpected DDL failure.
    """
    statements = []
    for column, definition in (
        ("oauth_ongoing", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("issued_role_ceiling", "JSON NULL"),
    ):
        if (grants, column) not in columns:
            statements.append(f"ALTER TABLE `{grants}` ADD COLUMN `{column}` {definition}")
    for name, expression in _CHECKS.items():
        table = tokens if name == "chk_mcp_oauth_token_expiry" else grants
        saved = checks.get((table, name))
        clauses = []
        if table == tokens:
            expiry = columns[(tokens, "expires_at")]
            if expiry["DATETIME_PRECISION"] != 6 or expiry["IS_NULLABLE"] != "YES":
                # Alter the check together with its dependent column. MySQL
                # otherwise refuses some type changes under an existing check.
                clauses.append("MODIFY COLUMN expires_at DATETIME(6) NULL")
        if clauses or _check_signature(saved or "") != _check_signature(expression):
            if saved is not None:
                clauses.insert(0, f"DROP CHECK `{name}`")
            clauses.append(f"ADD CONSTRAINT `{name}` CHECK ({expression}) ENFORCED")
        if clauses:
            statements.append(f"ALTER TABLE `{table}` " + ", ".join(clauses))
    return statements


async def ensure_sql106(conn: AsyncConnection, *, grants_table: str = _GRANTS, tokens_table: str = _TOKENS) -> bool:
    """Apply SQL106 if needed; return whether DDL ran, and verify every postcondition.

    Alternate table names allow isolated real-database regression tables without
    touching the canonical application's tables. The CLI never accepts them.
    Caller owns the deployment lock and must have created missing tables first.
    """
    for table in (grants_table, tokens_table):
        if not re.fullmatch(r"[a-z_][a-z_0-9]*", table):
            raise MigrationLedgerError("invalid SQL106 table identifier")
    statements = load_sql106()
    mysql = not conn.dialect.is_mariadb
    await _require_sql106_engines(conn, grants_table, tokens_table)
    if not mysql:
        await conn.execute(text("SET SESSION check_constraint_checks = 1"))
    columns, checks = await _schema_state(conn, grants_table, tokens_table)
    errors = _column_errors(columns, checks, grants_table, tokens_table, allow_missing=True, mysql=mysql)
    if errors:
        raise MigrationLedgerError("SQL106 incompatible prerequisite schema: " + "; ".join(errors))
    if not (
        _column_errors(columns, checks, grants_table, tokens_table, allow_missing=False, mysql=mysql)
        or _check_errors(checks, grants_table, tokens_table)
    ):
        return False
    if mysql:
        statements = _mysql_sql106_statements(columns, checks, grants_table, tokens_table)
    for statement in statements:
        if not mysql:
            statement = statement.replace(_GRANTS, grants_table).replace(_TOKENS, tokens_table)
        await conn.exec_driver_sql(statement)
    columns, checks = await _schema_state(conn, grants_table, tokens_table)
    errors = _column_errors(columns, checks, grants_table, tokens_table, allow_missing=False, mysql=mysql)
    errors += _check_errors(checks, grants_table, tokens_table)
    if errors:
        raise MigrationLedgerError("SQL106 postcondition failed: " + "; ".join(errors))
    return True


@asynccontextmanager
async def schema_lock(conn: AsyncConnection, *, timeout: int = 60):
    """Serialize bootstrap on the configured server, surviving DDL commits."""
    version = (await conn.execute(text("SELECT VERSION()"))).scalar_one()
    _server_family(version)
    database = (await conn.execute(text("SELECT DATABASE()"))).scalar_one()
    if not database:
        raise MigrationLedgerError("schema bootstrap requires a selected database")
    name = "afterglow:bootstrap:" + hashlib.sha256(database.encode()).hexdigest()[:40]
    acquired = (
        await conn.execute(text("SELECT GET_LOCK(:name, :timeout)"), {"name": name, "timeout": timeout})
    ).scalar_one()
    if acquired != 1:
        raise MigrationLedgerError("database bootstrap lock was not acquired")
    try:
        yield
    finally:
        released = (await conn.execute(text("SELECT RELEASE_LOCK(:name)"), {"name": name})).scalar_one()
        if released != 1:
            raise MigrationLedgerError("database bootstrap lock was not released")


def model_metadata() -> MetaData:
    """Register persistence models explicitly, without importing the API runtime."""
    from app.database import Base
    from app.models import (  # noqa: F401 — registration only
        account_recovery,
        account_spaces,
        activity,
        announcement,
        db,
        domain_auth,
        domain_iam,
        domain_network_policy,
        domain_quotas,
        email_delivery,
        enrollment_policy,
        experience,
        gpu_admission,
        gpu_apt_template,
        gpu_external_server,
        gpu_package_request,
        gpu_quota_requests,
        gpu_resident_package,
        gpu_resident_resize,
        gpu_resident_volume,
        gpu_shared_volume,
        gpu_vpn,
        host_provider,
        identity_observation,
        instance_usage_governance,
        mcp_authority,
        organization_provisioning,
        own_access_key,
        project_ownership,
        second_factor_policy,
        totp,
    )

    return Base.metadata


def _verify_sql107(sync, metadata: MetaData, *, tables=_EXPERIENCE_TABLES, allow_sql111_upgrade=False) -> None:
    """Refuse incompatible existing tables; CREATE IF NOT EXISTS cannot fix them."""
    inspector = inspect(sync)
    database = sync.execute(text("SELECT DATABASE()")).scalar_one()

    def normalized_type(value) -> str:
        compiled = value.compile(dialect=sync.dialect).upper()
        if compiled in {"BOOL", "BOOLEAN", "TINYINT(1)"}:
            return "BOOLEAN"
        return re.sub(r"\b(BIGINT|INT|INTEGER)\([0-9]+\)", r"\1", compiled)

    for name in sorted(tables):
        expected = metadata.tables[name]
        columns = {column["name"]: column for column in inspector.get_columns(name)}
        expected_names = set(expected.c.keys())
        if name == _USAGE_REQUESTS and allow_sql111_upgrade and "approval" not in columns:
            expected_names.remove("approval")
        if set(columns) != expected_names:
            raise MigrationLedgerError(f"SQL107 column set is incompatible: {name}")
        # MariaDB JSON is LONGTEXT plus an inline JSON-validity check; MySQL
        # native JSON enforces validity itself and has no such inline check.
        checks = set()
        if sync.dialect.is_mariadb:
            clauses = sync.execute(
                text(
                    "SELECT CHECK_CLAUSE FROM information_schema.CHECK_CONSTRAINTS "
                    "WHERE CONSTRAINT_SCHEMA = DATABASE() AND TABLE_NAME = :name"
                ),
                {"name": name},
            ).scalars()
            for clause in clauses:
                try:
                    checks.add(_check_signature(clause))
                except MigrationLedgerError:
                    continue
        native_text_columns = {}
        if not sync.dialect.is_mariadb:
            native_text_columns = {
                row["COLUMN_NAME"]: row
                for row in sync.execute(
                    text(
                        "SELECT COLUMN_NAME, CHARACTER_SET_NAME, COLLATION_NAME FROM information_schema.COLUMNS "
                        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :name"
                    ),
                    {"name": name},
                ).mappings()
            }
        for column in expected.c:
            if column.name not in expected_names:
                continue
            actual = columns[column.name]
            if bool(actual["nullable"]) != column.nullable:
                raise MigrationLedgerError(f"SQL107 nullability is incompatible: {name}.{column.name}")
            actual_type = actual["type"]
            expected_type = column.type.dialect_impl(sync.dialect)
            if not sync.dialect.is_mariadb and isinstance(column.type, String):
                saved = native_text_columns[column.name]
                if saved["CHARACTER_SET_NAME"] != "utf8mb4" or saved["COLLATION_NAME"] != (
                    column.type.collation or "utf8mb4_bin"
                ):
                    raise MigrationLedgerError(f"SQL107 column collation is incompatible: {name}.{column.name}")
                # MySQL reflects inherited table collation onto VARCHAR/TEXT
                # types. Compare shape only after validating effective native
                # charset/collation, never by deleting arbitrary SQL suffixes.
                actual_type = actual_type.copy()
                expected_type = expected_type.copy()
                actual_type.charset = expected_type.charset = None
                actual_type.collation = expected_type.collation = None
            native_type = normalized_type(actual_type)
            if isinstance(column.type, JSON):
                valid_json = (
                    native_type == "LONGTEXT" and _check_signature(f"json_valid({column.name})") in checks
                    if sync.dialect.is_mariadb
                    else native_type == "JSON"
                )
                if not valid_json:
                    raise MigrationLedgerError(f"SQL107 JSON guard is incompatible: {name}.{column.name}")
            elif native_type != normalized_type(expected_type):
                raise MigrationLedgerError(f"SQL107 type is incompatible: {name}.{column.name}")
            if name == _USAGE_REQUESTS and column.name == "approval" and actual["default"] != "'domain'":
                raise MigrationLedgerError("SQL111 approval default is incompatible")
        if inspector.get_pk_constraint(name)["constrained_columns"] != [column.name for column in expected.primary_key]:
            raise MigrationLedgerError(f"SQL107 primary key is incompatible: {name}")
        expected_indexes = {
            index.name: (tuple(column.name for column in index.columns), bool(index.unique))
            for index in expected.indexes
        }
        expected_indexes.update(
            {
                constraint.name: (tuple(column.name for column in constraint.columns), True)
                for constraint in expected.constraints
                if isinstance(constraint, UniqueConstraint)
            }
        )
        actual_indexes = {
            index["name"]: (tuple(index["column_names"]), bool(index["unique"]))
            for index in inspector.get_indexes(name)
        }
        if any(actual_indexes.get(key) != value for key, value in expected_indexes.items()):
            raise MigrationLedgerError(f"SQL107 indexes are incompatible: {name}")
        expected_foreign_keys = {
            constraint.name: (
                tuple(column.name for column in constraint.columns),
                constraint.referred_table.name,
                tuple(element.column.name for element in constraint.elements),
            )
            for constraint in expected.foreign_key_constraints
        }
        actual_foreign_keys = {key["name"]: key for key in inspector.get_foreign_keys(name)}
        for key, (columns, parent, parent_columns) in expected_foreign_keys.items():
            saved = actual_foreign_keys.get(key)
            if (
                saved is None
                or tuple(saved["constrained_columns"]) != columns
                or saved["referred_table"] != parent
                or saved.get("referred_schema") not in {None, database}
                or tuple(saved["referred_columns"]) != parent_columns
                or (saved.get("options", {}).get("ondelete") or "RESTRICT").upper() not in {"RESTRICT", "NO ACTION"}
            ):
                raise MigrationLedgerError(f"SQL107 catalog referential guard is incompatible: {name}")
        options = inspector.get_table_options(name)
        if options.get("mysql_collate") != "utf8mb4_bin" or options.get("mysql_engine", "").lower() != "innodb":
            raise MigrationLedgerError(f"SQL107 engine or exact-identity collation is incompatible: {name}")
    if "experience_events" in tables:
        identity = next(column for column in inspector.get_columns("experience_events") if column["name"] == "id")
        if identity.get("autoincrement") is not True:
            raise MigrationLedgerError("SQL107 event identity is incompatible")


async def ensure_sql107(conn: AsyncConnection, metadata: MetaData) -> None:
    for statement in load_sql107():
        await conn.exec_driver_sql(statement)
    await conn.run_sync(lambda sync: _verify_sql107(sync, metadata))


async def ensure_sql108(conn: AsyncConnection, metadata: MetaData) -> None:
    for statement in load_sql108():
        await conn.exec_driver_sql(statement)
    columns = await conn.run_sync(lambda sync: inspect(sync).get_columns(_USAGE_REQUESTS))
    if not any(column["name"] == "approval" for column in columns):
        await conn.exec_driver_sql(load_sql111())
    await conn.run_sync(lambda sync: _verify_sql107(sync, metadata, tables=_USAGE_GOVERNANCE_TABLES))


async def _preflight_existing(
    conn: AsyncConnection, metadata: MetaData, grants: str, tokens: str, *, canonical: bool
) -> None:
    """Reject inspectable incompatibilities before any implicit-commit DDL.

    Genuinely absent tables/SQL106 additions are allowed. Native DDL may still
    fail on data validation, concurrent external DDL, privileges or IO; this
    preflight is not a transactional migration or a substitute for backups.
    """
    existing = set(await conn.run_sync(lambda sync: inspect(sync).get_table_names()))
    await _require_sql106_engines(conn, grants, tokens, allow_missing=True)
    if existing.intersection({grants, tokens}):
        columns, checks = await _schema_state(conn, grants, tokens)
        errors = _column_errors(
            columns,
            checks,
            grants,
            tokens,
            allow_missing=True,
            mysql=not conn.dialect.is_mariadb,
            existing_tables=existing,
        )
        if errors:
            raise MigrationLedgerError("SQL106 incompatible prerequisite schema: " + "; ".join(errors))
        for (table, name), expression in checks.items():
            if table in {grants, tokens} and name in _CHECKS:
                _check_signature(expression)
    if canonical:
        for tables in (_EXPERIENCE_TABLES, _USAGE_GOVERNANCE_TABLES):
            await conn.run_sync(
                lambda sync, tables=tables: _verify_sql107(
                    sync, metadata, tables=tables & existing, allow_sql111_upgrade=True
                )
            )


async def bootstrap_database(
    database_url: str,
    *,
    metadata: MetaData | None = None,
    grants_table: str = _GRANTS,
    tokens_table: str = _TOKENS,
) -> bool:
    """Strict missing-table initialization followed by pinned schemas under one lock.

    Optional metadata/table names isolate real bootstrap regression schemas;
    the CLI always uses the registered canonical application models.
    """

    if not database_url:
        raise MigrationLedgerError("database.url is required for schema bootstrap")
    # Validate image contents before opening or changing the database.
    load_sql106()
    if metadata is None:
        load_sql107()
        load_sql108()
        load_sql111()
        load_sql122()
        load_sql123()
        load_sql124()
        load_sql125()
        load_sql126()
        load_sql127()
        load_sql128()
        load_sql129()
        load_sql131()
        load_sql132()
        load_sql134()
        load_sql135()
        load_sql140()
        load_sql142()
        load_sql143()
        load_sql144()
        load_sql145()
        load_sql146()
        load_sql147()
        load_sql148()
        load_sql149()
        load_sql150()
        load_sql151()
        load_sql152()
        load_sql153()
    engine = create_async_engine(database_url, connect_args={"connect_timeout": 10}, hide_parameters=True)
    try:
        async with engine.connect() as conn, schema_lock(conn):
            canonical = metadata is None
            registered = model_metadata() if canonical else metadata
            await _preflight_existing(conn, registered, grants_table, tokens_table, canonical=canonical)
            if not conn.dialect.is_mariadb:
                # Scope this to the owned bootstrap connection: fresh canonical
                # tables (including SQL106 parents) must retain native FKs even
                # when the server's default storage engine is nontransactional.
                await conn.exec_driver_sql("SET SESSION default_storage_engine = 'InnoDB'")
            await conn.run_sync(registered.create_all)
            changed = await ensure_sql106(conn, grants_table=grants_table, tokens_table=tokens_table)
            if canonical:
                await ensure_sql107(conn, registered)
                await ensure_sql108(conn, registered)
                # OIDC signup approval: a backend must never start on a schema without it.
                await ensure_sql122(conn)
                await ensure_sql123(conn)
                await ensure_sql124(conn)
                await ensure_sql125(conn)
                await ensure_sql126(conn)
                await ensure_sql127(conn)
                await ensure_sql128(conn)
                await ensure_sql129(conn)
                await ensure_sql131(conn)
                await ensure_sql132(conn)
                await ensure_sql134(conn)
                await ensure_sql135(conn)
                await ensure_sql140(conn)
                await ensure_sql142(conn)
                await ensure_sql143(conn)
                await ensure_sql144(conn)
                await ensure_sql145(conn)
                await ensure_sql146(conn)
                await ensure_sql147(conn)
                await ensure_sql148(conn)
                await ensure_sql149(conn)
                await ensure_sql150(conn)
                await ensure_sql151(conn)
                await ensure_sql152(conn)
                await ensure_sql153(conn)
            return changed
    finally:
        await engine.dispose()


async def verify_database(database_url: str) -> None:
    """Read-only deployment gate; never substitute for the singleton bootstrap."""
    if not database_url:
        raise MigrationLedgerError("database.url is required for schema verification")
    load_sql106()
    load_sql107()
    load_sql108()
    load_sql111()
    load_sql122()
    load_sql123()
    load_sql124()
    load_sql125()
    load_sql126()
    load_sql127()
    load_sql128()
    load_sql129()
    load_sql131()
    load_sql132()
    load_sql134()
    load_sql135()
    load_sql140()
    load_sql142()
    load_sql143()
    load_sql144()
    load_sql145()
    load_sql146()
    load_sql147()
    load_sql148()
    load_sql149()
    load_sql150()
    load_sql151()
    load_sql152()
    load_sql153()
    engine = create_async_engine(database_url, connect_args={"connect_timeout": 10}, hide_parameters=True)
    try:
        async with engine.connect() as conn:
            version = (await conn.execute(text("SELECT VERSION()"))).scalar_one()
            _server_family(version)
            await _require_sql106_engines(conn, _GRANTS, _TOKENS, allow_missing=True)
            metadata = model_metadata()
            tables = set(await conn.run_sync(lambda sync: inspect(sync).get_table_names()))
            missing = set(metadata.tables) - tables
            if missing:
                raise MigrationLedgerError("required application tables are missing")
            columns, checks = await _schema_state(conn, _GRANTS, _TOKENS)
            errors = _column_errors(
                columns, checks, _GRANTS, _TOKENS, allow_missing=False, mysql=not conn.dialect.is_mariadb
            )
            errors += _check_errors(checks, _GRANTS, _TOKENS)
            if errors:
                raise MigrationLedgerError("SQL106 schema verification failed: " + "; ".join(errors))
            await conn.run_sync(lambda sync: _verify_sql107(sync, metadata))
            await conn.run_sync(lambda sync: _verify_sql107(sync, metadata, tables=_USAGE_GOVERNANCE_TABLES))
            await conn.run_sync(_verify_sql122)
            await conn.run_sync(_verify_sql123)
            await conn.run_sync(_verify_sql124)
            await conn.run_sync(_verify_sql125)
            await conn.run_sync(_verify_sql126)
            await conn.run_sync(_verify_sql127)
            await conn.run_sync(_verify_sql128)
            await conn.run_sync(_verify_sql129)
            await conn.run_sync(_verify_sql131)
            await conn.run_sync(_verify_sql132)
            await conn.run_sync(_verify_sql134)
            await conn.run_sync(_verify_sql135)
            await conn.run_sync(_verify_sql140)
            await conn.run_sync(_verify_sql142)
            await conn.run_sync(_verify_sql143)
            await conn.run_sync(_verify_sql144)
            await conn.run_sync(_verify_sql145)
            await conn.run_sync(_verify_sql146)
            await conn.run_sync(_verify_sql147)
            await conn.run_sync(_verify_sql148)
            await conn.run_sync(_verify_sql149)
            await conn.run_sync(_verify_sql150)
            await conn.run_sync(_verify_sql151)
            await conn.run_sync(_verify_sql152)
            await conn.run_sync(_verify_sql153)
    finally:
        await engine.dispose()


def main() -> None:
    from app.config import get_settings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true", help="verify the canonical schema without DDL")
    parser.add_argument(
        "--if-configured", action="store_true", help="skip only when the effective database URL is empty"
    )
    args = parser.parse_args()
    database_url = get_settings().database_url
    if args.if_configured and not database_url:
        print("Database is not configured; schema bootstrap is skipped.")
        return
    operation = verify_database if args.verify_only else bootstrap_database
    asyncio.run(operation(database_url))


if __name__ == "__main__":
    main()
