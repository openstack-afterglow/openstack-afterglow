"""Per-request phase timings: recorded where work happens, logged on the request line, never shared across requests."""

import asyncio
import logging

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient

from app.main import request_logging_middleware
from app.utils import request_phases


def test_phases_accumulate_repeated_stages_and_ignore_calls_outside_a_request():
    request_phases.record("orphan", 5.0)  # no request is collecting: nothing to attach to, nothing raised
    token = request_phases.begin()
    try:
        request_phases.record("pool", 10.0)
        request_phases.record("pool", 2.5)
        request_phases.record("quota", 1.0)
        assert request_phases.snapshot() == {"pool": 12.5, "quota": 1.0}
    finally:
        request_phases.reset(token)
    assert request_phases.snapshot() == {}


def test_a_stage_that_raises_is_still_timed():
    token = request_phases.begin()
    try:
        with pytest.raises(RuntimeError):
            with request_phases.phase("explodes"):
                raise RuntimeError("boom")
        assert request_phases.snapshot()["explodes"] >= 0
    finally:
        request_phases.reset(token)


def test_a_runaway_caller_cannot_grow_the_log_line_without_bound():
    token = request_phases.begin()
    try:
        for index in range(100):
            request_phases.record(f"stage{index}", 1.0)
        assert len(request_phases.snapshot()) == request_phases._MAX_PHASES
        request_phases.record("stage0", 1.0)  # an existing stage still accumulates
        assert request_phases.snapshot()["stage0"] == 2.0
    finally:
        request_phases.reset(token)


def _app() -> FastAPI:
    api = FastAPI()
    api.middleware("http")(request_logging_middleware)

    @api.get("/slow")
    async def slow(request: Request):
        request.state.auth_ms = 7.0
        with request_phases.phase("options"):
            await asyncio.sleep(0.03)

        async def in_task():
            with request_phases.phase("task"):
                await asyncio.sleep(0.01)

        await asyncio.create_task(in_task())
        await asyncio.to_thread(lambda: request_phases.record("thread", 4.0))
        return {"ok": True}

    @api.get("/plain")
    async def plain():
        return {"ok": True}

    @api.get("/fails")
    async def fails():
        with request_phases.phase("before_failure"):
            pass
        raise RuntimeError("handler failed")

    return api


async def _request_records(path: str, caplog, *, count: int = 1):
    caplog.clear()
    with caplog.at_level(logging.INFO):
        async with AsyncClient(
            transport=ASGITransport(app=_app(), raise_app_exceptions=False), base_url="http://test"
        ) as client:
            for _ in range(count):
                await client.get(path)
    return [r for r in caplog.records if r.name == "app.main" and r.msg == "request"]


@pytest.mark.asyncio
async def test_the_request_line_carries_authentication_and_handler_phases_from_tasks_and_threads(caplog):
    [record] = await _request_records("/slow", caplog)

    assert record.ms_auth == 7.0
    assert record.ms_options >= 25
    assert record.ms_task >= 8
    assert record.ms_thread == 4.0
    assert record.duration_ms >= record.ms_options + record.ms_task
    extras = {name: value for name, value in vars(record).items() if name.startswith("ms_")}
    assert all(isinstance(value, float) for value in extras.values())


@pytest.mark.asyncio
async def test_phases_never_leak_into_the_next_request_or_a_route_without_any(caplog):
    records = await _request_records("/slow", caplog, count=1) + await _request_records("/plain", caplog)

    assert [name for name in vars(records[1]) if name.startswith("ms_")] == []
    assert hasattr(records[0], "ms_options")


@pytest.mark.asyncio
async def test_a_failed_handler_still_reports_the_phases_it_reached(caplog):
    [record] = await _request_records("/fails", caplog)

    assert record.status == 500
    assert record.ms_before_failure >= 0
