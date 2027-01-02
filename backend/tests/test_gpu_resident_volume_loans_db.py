"""Loan delegation with actual MariaDB rows, locks and outer joins."""

import os

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine

from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_package_request import GpuPackageRepositoryAnalysis, GpuPackageRequest, GpuResidentPackageInventory
from app.models.gpu_resident_package import GpuResidentPackageOperation
from app.models.gpu_resident_resize import GpuResidentResize
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan, GpuVolumeLoanAccess
from app.models.gpu_shared_volume import GpuSharedVolume, GpuSharedVolumeMember, GpuSharedVolumeNode
from tests import test_gpu_resident_volume_loans as scenarios
from tests import test_gpu_resident_volumes as owned

pytestmark = [pytest.mark.db, pytest.mark.asyncio]
TABLES = (
    GpuReservation,
    GpuResidentInstance,
    GpuResidentResize,
    GpuResidentPackageOperation,
    GpuResidentPackageInventory,
    GpuPackageRepositoryAnalysis,
    GpuPackageRequest,
    GpuResidentVolume,
    GpuResidentVolumeLoan,
    GpuVolumeLoanAccess,
    GpuSharedVolumeNode,
    GpuSharedVolume,
    GpuSharedVolumeMember,
)


async def _drop(url):
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        for model in reversed(TABLES):
            await conn.run_sync(lambda sync, table=model.__table__: table.drop(sync, checkfirst=True))
    await engine.dispose()


@pytest_asyncio.fixture
async def env(monkeypatch, tmp_path):
    url = os.environ.get("AFTERGLOW_TEST_DATABASE_URL")
    if not url or not url.startswith(("mysql", "mariadb")):
        pytest.skip("AFTERGLOW_TEST_DATABASE_URL must point to a disposable MariaDB schema")
    await _drop(url)
    monkeypatch.setattr(owned, "create_async_engine", lambda _: create_async_engine(url))
    source = getattr(scenarios.env, "__wrapped__", None) or scenarios.env._get_wrapped_function()
    try:
        async for shared in source(monkeypatch, tmp_path):
            yield shared
    finally:
        await _drop(url)


async def test_trust_is_recorded_kept_and_removed(env):
    await scenarios.test_borrower_trust_carries_the_loan_and_is_removed_afterwards(env)


async def test_role_is_recorded_shared_and_removed(env):
    await scenarios.test_loans_from_one_project_share_the_role(env)


@pytest.mark.parametrize("lose", [scenarios.lose_role, scenarios.lose_account])
async def test_volume_returns_after_access_was_lost(env, lose):
    await scenarios.test_volume_returns_after_the_borrower_lost_the_source_project(env, lose)


@pytest.mark.parametrize("granted", [False, True])
async def test_interrupted_role_is_removed(env, monkeypatch, granted):
    await scenarios.test_interrupted_role_is_recorded_first_and_removed_later(env, monkeypatch, granted)


async def test_refused_or_abandoned_request_leaves_no_trust(env):
    await scenarios.test_refused_or_abandoned_request_leaves_no_trust(env)
