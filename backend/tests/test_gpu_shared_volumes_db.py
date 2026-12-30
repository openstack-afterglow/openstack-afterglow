"""The shared-volume journal with actual MariaDB rows, locks, foreign keys and microseconds."""

import os

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine

from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_package_request import GpuPackageRepositoryAnalysis, GpuPackageRequest, GpuResidentPackageInventory
from app.models.gpu_resident_package import GpuResidentPackageOperation
from app.models.gpu_resident_resize import GpuResidentResize
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan
from app.models.gpu_shared_volume import (
    GpuSharedVolume,
    GpuSharedVolumeClient,
    GpuSharedVolumeFence,
    GpuSharedVolumeMember,
    GpuSharedVolumeNode,
)
from tests import test_gpu_shared_volumes as scenarios

pytestmark = [pytest.mark.db, pytest.mark.asyncio]
TABLES = (
    GpuReservation,
    GpuResidentInstance,
    GpuResidentResize,
    GpuResidentVolume,
    GpuResidentVolumeLoan,
    GpuSharedVolumeNode,
    GpuSharedVolume,
    GpuSharedVolumeMember,
    GpuSharedVolumeClient,
    GpuSharedVolumeFence,
    GpuResidentPackageOperation,
    GpuResidentPackageInventory,
    GpuPackageRepositoryAnalysis,
    GpuPackageRequest,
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
    monkeypatch.setattr(scenarios, "create_async_engine", lambda _: create_async_engine(url))
    source = getattr(scenarios.env, "__wrapped__", None) or scenarios.env._get_wrapped_function()
    try:
        async for shared in source(monkeypatch, tmp_path):
            yield shared
    finally:
        await _drop(url)


async def test_the_whole_life_of_a_volume(env):
    await scenarios.test_one_volume_is_mounted_on_several_instances_and_formatted_once(env)


@pytest.mark.parametrize("moment", ["before", "after"])
@pytest.mark.parametrize("step", ["create", "attach", "format", "mount"])
async def test_a_crash_formats_nothing_twice(env, step, moment):
    await scenarios.test_a_crash_at_any_step_continues_without_a_second_format(env, step, moment)


@pytest.mark.parametrize("moment", ["before", "after"])
async def test_a_crash_while_leaving(env, moment):
    await scenarios.test_a_crash_while_leaving_never_detaches_a_mounted_volume(env, moment)


async def test_numbers_are_never_used_again(env):
    await scenarios.test_numbers_are_never_used_again(env)


async def test_a_left_member_can_join_again(env):
    await scenarios.test_a_volume_detached_outside_afterglow_leaves_and_says_so(env)


async def test_a_new_member_waits_for_the_others(env):
    await scenarios.test_a_new_member_waits_until_every_mounted_member_knows_it(env)


async def test_package_work_takes_turns(env):
    await scenarios.test_package_work_and_shared_volumes_take_turns(env)


async def test_programs_end_before_the_unmount(env):
    await scenarios.test_the_end_of_a_booking_ends_its_programs_before_the_unmount(env, True)


async def test_the_earlier_release_moves_without_a_schema_change(env):
    await scenarios.test_a_member_of_the_earlier_release_keeps_its_list_until_it_leaves(env)


async def test_an_address_is_not_used_twice(env):
    await scenarios.test_the_address_of_a_removed_instance_is_not_used_twice(env)
