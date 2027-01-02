"""SQL140 is additive, idempotent and follows the character set of the database."""

import os
from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db import GpuResidentInstance
from app.models.gpu_external_server import GpuExternalServer
from scripts import bootstrap_schema as schema
from scripts.baseline_migrations import MigrationLedgerError

TABLES = [GpuResidentInstance.__table__, GpuExternalServer.__table__]


def test_verify_sql140():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        with pytest.raises(MigrationLedgerError, match="missing"):
            schema._verify_sql140(conn)
        conn.exec_driver_sql("CREATE TABLE gpu_external_servers (resident_id CHAR(36) PRIMARY KEY)")
        with pytest.raises(MigrationLedgerError, match="gpu_external_servers differs"):
            schema._verify_sql140(conn)
        conn.exec_driver_sql("DROP TABLE gpu_external_servers")
        for table in TABLES:
            table.create(conn)
        schema._verify_sql140(conn)
    engine.dispose()


async def test_ensure_loads_immutable_idempotent_ddl():
    conn = AsyncMock()
    statement = schema.load_sql140().upper()
    assert not any(word in statement for word in ("DROP", "ALTER", "INSERT", "UPDATE ", "CHARSET", "COLLATE"))
    for _ in range(2):
        await schema.ensure_sql140(conn)
    assert conn.exec_driver_sql.await_count == 2 and conn.run_sync.await_count == 2


def _resident(resident_id: str) -> GpuResidentInstance:
    return GpuResidentInstance(
        resident_id=resident_id,
        domain_id="domain",
        project_id="project",
        created_by="manager",
        name=resident_id,
        gpu_profile="",
        resource_class="",
        gpu_count=0,
        profile_fingerprint="",
        instance_request={},
    )


def _server(resident_id: str, address: str, key: str) -> GpuExternalServer:
    return GpuExternalServer(
        resident_id=resident_id,
        domain_id="domain",
        address=address,
        ssh_port=22,
        host_key_fingerprint=key * 64,
        created_at=datetime(2026, 1, 1),
    )


async def _drop(engine) -> None:
    async with engine.begin() as conn:
        for table in reversed(TABLES):
            await conn.run_sync(table.drop, checkfirst=True)


@pytest.mark.db
@pytest.mark.parametrize("variable", ["AFTERGLOW_TEST_DATABASE_URL", "AFTERGLOW_TEST_UTF8MB3_DATABASE_URL"])
@pytest.mark.parametrize("models_first", [True, False])
async def test_real_database(variable, models_first):
    """The foreign key needs the character set of the parent, which is that of the database and not of the server."""
    url = os.environ.get(variable)
    if not url:
        pytest.skip(f"{variable} is not set")
    engine = create_async_engine(url)
    try:
        await _drop(engine)
        async with engine.begin() as conn:
            for table in TABLES if models_first else TABLES[:1]:
                await conn.run_sync(table.create)
            for _ in range(2):
                await schema.ensure_sql140(conn)
            query = (
                "SELECT TABLE_COLLATION FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME IN ('gpu_external_servers', 'gpu_resident_instances')"
            )
            found = set((await conn.execute(text(query))).scalars())
            assert found == {(await conn.execute(text("SELECT @@collation_database"))).scalar_one()}
        factory = async_sessionmaker(engine)
        async with factory() as session:
            session.add_all([_resident("a"), _resident("b")])
            await session.flush()
            session.add(_server("a", "10.0.0.1", "1"))
            await session.commit()
        for clash in (_server("b", "10.0.0.1", "2"), _server("b", "10.0.0.2", "1")):
            async with factory() as session:
                session.add(clash)
                with pytest.raises(IntegrityError):
                    await session.commit()
        async with factory() as session:
            await session.delete(await session.get(GpuResidentInstance, "a"))
            await session.commit()  # Also what an earlier release does: it knows the resident only.
            assert await session.get(GpuExternalServer, "a") is None
    finally:
        await _drop(engine)
        await engine.dispose()
