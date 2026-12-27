"""Apply SQL 144 to the previous release and keep legacy access unchanged."""

import os

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from scripts.bootstrap_schema import bootstrap_database, ensure_sql144, verify_database


@pytest.mark.db
@pytest.mark.asyncio
async def test_catalogue_bootstrap_upgrades_existing_grants_without_rewriting_them():
    url = os.getenv("AFTERGLOW_MCP_UPGRADE_DATABASE_URL")
    if not url:
        pytest.skip("Requires a dedicated disposable database, AFTERGLOW_MCP_UPGRADE_DATABASE_URL")
    await bootstrap_database(url)
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.exec_driver_sql("ALTER TABLE mcp_delegated_grants DROP COLUMN catalogue_version")
            await conn.exec_driver_sql("""INSERT INTO mcp_delegated_grants
                (id, owner_user_id, owner_project_id, display_name, source, access_level, status,
                 created_at, updated_at, upstream_credential_name, credential_epoch, cleanup_pending)
                VALUES ('legacy', 'owner', 'project', 'Legacy', 'personal_token', 'read', 'active',
                        NOW(), NOW(), 'legacy-mcp', 7, 0)""")
        await bootstrap_database(url)
        await verify_database(url)
        async with engine.begin() as conn:
            await ensure_sql144(conn)
            result = await conn.exec_driver_sql(
                "SELECT catalogue_version, access_level, credential_epoch, status FROM mcp_delegated_grants WHERE id='legacy'"
            )
            assert result.one() == (1, "read", 7, "active")
    finally:
        await engine.dispose()
