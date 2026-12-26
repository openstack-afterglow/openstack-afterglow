"""The worker-start directory warm-up only warms: it never raises into startup and never outlives its bound."""

import asyncio
import logging

import pytest

from app import main
from app.services import managed_flavors


@pytest.mark.asyncio
async def test_the_warm_up_reads_the_directory_once_and_discards_it(monkeypatch):
    calls = []

    async def directory():
        calls.append(1)
        return {"project": {"domain_id": "tenant", "limits": {}, "pool": True, "active": True}}

    monkeypatch.setattr(managed_flavors, "_pool_projects", directory)
    assert await main._warm_native_directory() is None  # nothing is returned, so nothing can be kept
    assert calls == [1]


@pytest.mark.asyncio
async def test_a_failed_read_is_logged_without_its_message_and_never_raised(monkeypatch, caplog):
    async def broken():
        raise RuntimeError("https://keystone.internal/v3 password=hunter2")

    monkeypatch.setattr(managed_flavors, "_pool_projects", broken)
    with caplog.at_level(logging.WARNING, logger=main._logger.name):
        await main._warm_native_directory()
    assert any(record.getMessage() == "Native directory warm-up skipped" for record in caplog.records)
    assert "hunter2" not in caplog.text and "keystone.internal" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records if "warm-up" in record.getMessage())


@pytest.mark.asyncio
async def test_a_hung_read_stops_at_the_bound(monkeypatch):
    async def hung():
        await asyncio.sleep(60)

    monkeypatch.setattr(managed_flavors, "_pool_projects", hung)
    monkeypatch.setattr(main, "_DIRECTORY_WARMUP_TIMEOUT", 0.05)
    await asyncio.wait_for(main._warm_native_directory(), 2)
