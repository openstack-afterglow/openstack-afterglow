"""cached_call_stale_while_revalidate: a stale snapshot is answered at once and renewed behind the caller."""

from __future__ import annotations

import asyncio

import fakeredis.aioredis as fakeredis
import pytest

from app.services import cache as cache_mod
from app.services.cache import (
    cached_call,
    cached_call_stale_while_revalidate,
    invalidate,
    metrics,
    set_backend,
)
from app.services.cache.redis_backend import RedisBackend

KEY = "afterglow:admin:snapshot"
TTL, STALE = 30, 30


@pytest.fixture
async def backend():
    client = fakeredis.FakeRedis(decode_responses=True)
    b = RedisBackend(client=client)
    set_backend(b)
    metrics.reset()
    try:
        yield b
    finally:
        set_backend(None)
        await client.close()


class Origin:
    """A slow origin whose renewal can be held open and made to fail."""

    def __init__(self):
        self.request_calls = 0
        self.background_calls = 0
        self.release = asyncio.Event()
        self.release.set()
        self.fail_background = False
        self.value = "v1"

    def request(self):
        self.request_calls += 1
        return {"value": self.value}

    async def background(self):
        self.background_calls += 1
        await self.release.wait()
        if self.fail_background:
            raise RuntimeError("origin unavailable")
        return {"value": self.value}


async def read(origin, **kwargs):
    return await cached_call_stale_while_revalidate(
        KEY, TTL, origin.request, background=origin.background, stale_ttl=STALE, **kwargs
    )


async def expire_freshness(backend):
    await backend.delete(f"{KEY}:fresh")


async def settled():
    """Let every flight finish: the renewal task runs on the same loop as the caller."""
    for _ in range(50):
        if not cache_mod._inflight:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("a cache flight did not finish")


async def test_value_is_stored_beyond_its_freshness_with_a_shorter_marker(backend):
    origin = Origin()
    assert await read(origin) == {"value": "v1"}
    client = backend.raw_client()
    assert 0 < await client.ttl(f"{KEY}:fresh") <= TTL
    assert TTL < await client.ttl(KEY) <= TTL + STALE


async def test_a_fresh_value_is_a_plain_hit(backend):
    origin = Origin()
    await read(origin)
    assert await read(origin) == {"value": "v1"}
    assert (origin.request_calls, origin.background_calls) == (1, 0)
    assert metrics.get("cache.hit") == 1


async def test_a_stale_value_is_returned_while_the_renewal_is_still_running(backend):
    origin = Origin()
    await read(origin)
    await expire_freshness(backend)
    origin.value, origin.release = "v2", asyncio.Event()

    started = asyncio.get_running_loop().time()
    assert await asyncio.wait_for(read(origin), timeout=1) == {"value": "v1"}
    assert asyncio.get_running_loop().time() - started < 0.5
    await asyncio.sleep(0.01)  # the renewal is a separate task: let it take its first step
    # The caller's own origin function belongs to a request that is about to end: never used for renewal.
    assert (origin.request_calls, origin.background_calls) == (1, 1)

    origin.release.set()
    await settled()
    assert await read(origin) == {"value": "v2"}
    assert (origin.request_calls, origin.background_calls) == (1, 1)
    assert metrics.get("cache.stale") == 1


async def test_concurrent_stale_reads_start_one_renewal(backend):
    origin = Origin()
    await read(origin)
    await expire_freshness(backend)
    origin.release = asyncio.Event()

    results = await asyncio.gather(*(read(origin) for _ in range(8)))
    assert results == [{"value": "v1"}] * 8
    assert origin.background_calls == 1
    origin.release.set()
    await settled()


async def test_a_failed_renewal_keeps_serving_the_stored_value_and_is_retried(backend):
    origin = Origin()
    await read(origin)
    await expire_freshness(backend)
    origin.fail_background = True

    assert await read(origin) == {"value": "v1"}
    await settled()
    assert metrics.get("cache.background_error") == 1
    # Nothing was stored for the failure, so the next read renews again and can succeed.
    origin.fail_background, origin.value = False, "v2"
    assert await read(origin) == {"value": "v1"}
    await settled()
    assert await read(origin) == {"value": "v2"}
    assert origin.background_calls == 2


async def test_an_invalidation_during_the_renewal_is_not_overwritten_by_it(backend):
    origin = Origin()
    await read(origin)
    await expire_freshness(backend)
    origin.release, origin.value = asyncio.Event(), "before-the-change"

    assert await read(origin) == {"value": "v1"}
    await invalidate(KEY)
    origin.release.set()
    await settled()

    # The renewal that started before the invalidation must not put its snapshot back.
    assert await backend.get(KEY) is None
    origin.value = "after-the-change"
    assert await read(origin) == {"value": "after-the-change"}
    assert origin.request_calls == 2


async def test_nothing_stale_is_served_after_an_invalidation(backend):
    origin = Origin()
    await read(origin)
    await expire_freshness(backend)
    await invalidate(f"{KEY}*")
    origin.value = "v2"
    assert await read(origin) == {"value": "v2"}
    assert origin.background_calls == 0


async def test_refresh_reads_the_origin_and_leaves_a_fresh_value(backend):
    origin = Origin()
    await read(origin)
    origin.value = "v2"
    assert await read(origin, refresh=True) == {"value": "v2"}
    assert await read(origin) == {"value": "v2"}
    assert origin.background_calls == 0
    assert 0 < await backend.raw_client().ttl(f"{KEY}:fresh") <= TTL


async def test_a_disabled_cache_bypasses_storage_and_renewal(backend):
    origin = Origin()
    assert await read(origin, enabled=False) == {"value": "v1"}
    assert await backend.get(KEY) is None
    assert (origin.request_calls, origin.background_calls) == (1, 0)


async def test_an_unreadable_freshness_marker_does_not_start_a_renewal(backend, monkeypatch):
    origin = Origin()
    await read(origin)
    real_get = backend.get

    async def get(key):
        if key.endswith(":fresh"):
            raise ConnectionError("redis unavailable")
        return await real_get(key)

    monkeypatch.setattr(backend, "get", get)
    assert await read(origin) == {"value": "v1"}
    assert origin.background_calls == 0


async def test_plain_cached_call_is_unchanged_and_writes_no_marker(backend):
    calls = []

    def fn():
        calls.append(1)
        return {"n": len(calls)}

    assert await cached_call(KEY, TTL, fn) == {"n": 1}
    assert await cached_call(KEY, TTL, fn) == {"n": 1}
    assert await backend.get(f"{KEY}:fresh") is None
    assert await backend.raw_client().ttl(KEY) <= TTL
