"""The policy and the record of the audio function change on a real MariaDB (row lock, JSON column).

Run: AFTERGLOW_TEST_DATABASE_URL=mysql+aiomysql://... pytest tests/test_gpu_audio_migration_db.py -m db
"""

import asyncio
import os

import pytest
from fastapi import HTTPException
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db import RuntimeSetting
from app.services import flavor_automation_policy as policies
from app.services import gpu_audio
from app.services import gpu_audio_migration as svc
from tests.test_managed_flavors import OTHER, profile

pytestmark = [pytest.mark.db, pytest.mark.asyncio]


@pytest.fixture
async def database(monkeypatch):
    url = os.environ.get("AFTERGLOW_TEST_DATABASE_URL")
    if not url:
        pytest.skip("AFTERGLOW_TEST_DATABASE_URL is not set")
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    rows = delete(RuntimeSetting).where(RuntimeSetting.setting_key.in_((policies.KEY, svc.KEY)))
    async with engine.begin() as connection:
        await connection.run_sync(lambda sync: RuntimeSetting.__table__.create(sync, checkfirst=True))
        await connection.execute(rows)
    monkeypatch.setattr(policies, "get_session_factory", lambda: factory)
    monkeypatch.setattr(policies, "is_db_available", lambda: True)
    yield
    async with engine.begin() as connection:
        await connection.execute(rows)
    await engine.dispose()


async def test_a_mixed_policy_and_the_earlier_requests_survive(database):
    mixed = [gpu_audio.detach(profile()), profile("4090", OTHER)]
    await policies._save({"revision": 1, "hosts": [], "gpu_profiles": mixed}, expected_revision=0)
    assert (await policies.load_policy())["gpu_profiles"] == mixed
    with pytest.raises(HTTPException, match="revision_conflict"):
        await policies._save({"revision": 2, "hosts": [], "gpu_profiles": []}, expected_revision=0)

    def item(number):
        request = f"3060lhr:{number}"
        return {
            f"flavor-{number}": {
                "profile": "3060lhr",
                "name": f"손으로 만든 {number}",
                "with_audio": f"{request},3060lhr-audio:{number}",
                "without_audio": request,
            }
        }

    await svc._add_record("admin", item(1))
    # Two writers must not lose each other's entry.
    await asyncio.gather(*(svc._add_record("admin", item(number)) for number in range(2, 6)))
    assert await svc._load_record() == {key: value for number in range(1, 6) for key, value in item(number).items()}
