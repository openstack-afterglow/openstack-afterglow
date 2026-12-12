"""Redis 기반 캐시 레이어 — Phase A' 패키지 진입점.

레거시 cache.py 와 동일한 import 경로를 유지하기 위한 backwards-compat wrapper.

키 형식: afterglow:{service}:{project_id}:{resource}
예시: afterglow:nova:abc123:servers

레거시 API (계속 동작 — ~85 call sites):
- cached_call(key, ttl, fn, *, refresh=False, enabled=True)
- invalidate(pattern)
- invalidate_project(project_id, service="*")
- ttl_fast / ttl_normal / ttl_slow / ttl_static
- _get_redis() / _get_client() (object_storage, instance_health, admin_identity 등)

신규 API:
- backend (전역 RedisBackend 싱글톤)
- get_backend() (테스트 주입용 접근자)
- base.Cache (ABC)
- redis_backend.RedisBackend
- keys.* / metrics / invalidation
- write_through(key, ttl, value) — terminal mutation 직후 known-value 직접 set
- patch_list(key, ttl, *, match, update/remove/add) — list 엔트리 surgical 패치

캐시 write 정책:
- read-through (cached_call): 캐시 미스 시 fn 실행 후 저장 — 허용.
- write-through (write_through / patch_list): terminal mutation 직후 핸들러가 이미
  쥔 최종 값을 직접 set — 허용, 단 전이 상태(BUILD/creating/deleting 등) 리소스에는
  사용 금지. 전이 상태 mutation 에는 invalidate() 만 사용한다.
- 임의 set(): mutation 핸들러에서 직접 backend.set() / backend.get() 후 set() 패턴
  금지 — 위 두 헬퍼를 통해서만 캐시에 쓴다.

Invalidation ordering (same process/event loop, successful backend I/O):
- invalidate detaches old flights without cancelling their origin callers.
- Old flight chains may return their snapshots, but lose cache write/delete rights.
- Invalidation drains already-dispatched cache I/O, not outstanding origin work.
- Refresh remains ordered within a flight chain; cache-disabled calls bypass it.
- Flight fences exist only for active work, not in a persistent generation map.
- Redis SCAN still determines glob deletions. Redis-specific classes/escapes
  conservatively fence extra local flights to include keys not yet stored.
- Other workers and direct backend/write-through writers are not fenced.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any

import redis.asyncio as aioredis

from app.services.cache import metrics
from app.services.cache.base import Cache
from app.services.cache.redis_backend import RedisBackend
from app.services.cache.ttl import ttl_fast, ttl_normal, ttl_slow, ttl_static

_UNSET = object()  # patch_list 내부 sentinel

logger = logging.getLogger(__name__)


_backend: Cache | None = None


@dataclass(eq=False)
class _Flight:
    backend: Cache
    key: str
    # Refreshes share a fence with their predecessors. Only cache I/O, never
    # origin work, must finish before invalidation can delete the stored value.
    task: asyncio.Task[Any] | None = None
    io: asyncio.Task[Any] | None = None
    valid: bool = True
    refreshing: bool = False
    # Set when the value outlives its freshness: the "<key>:fresh" marker is stored for this long.
    fresh_ttl: int | None = None


_inflight: dict[tuple[int, str], _Flight] = {}
# Detached chains stay reachable only until their existing callers complete, so
# overlapping invalidations also drain writes fenced by an earlier invalidation.
_active_flights: set[_Flight] = set()


def _get_backend() -> Cache:
    """프로세스 전역 캐시 백엔드를 반환 (필요 시 lazy 생성)."""
    global _backend
    if _backend is None:
        _backend = RedisBackend()
    return _backend


def get_backend() -> Cache:
    """외부 노출 백엔드 접근자 — 테스트에서 set_backend() 와 페어로 사용."""
    return _get_backend()


def set_backend(backend: Cache | None) -> None:
    """테스트 전용 — 백엔드 주입 / 리셋; outstanding origin callers are not cancelled.

    Fences future writes, but cannot retract I/O already sent to the old backend.
    Tests must drain such I/O before reusing that backend.
    """
    global _backend
    _backend = backend
    for flight in _active_flights:
        flight.valid = False
    _inflight.clear()


def _make_serializable(obj: Any) -> Any:
    """Pydantic 모델 등을 JSON 직렬화 가능한 형태로 변환."""
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if isinstance(obj, list):
        return [_make_serializable(item) for item in obj]
    if isinstance(obj, dict):
        return {k: _make_serializable(v) for k, v in obj.items()}
    return obj


def _get_client() -> aioredis.Redis:
    """레거시 호환 — 동기 진입점에서도 raw redis 클라이언트를 반환.

    cache.py 시절 일부 호출부 (compute/instance_health.py) 가 사용.
    """
    backend = _get_backend()
    if isinstance(backend, RedisBackend):
        return backend.raw_client()
    raise RuntimeError("legacy _get_client() requires RedisBackend; current backend is incompatible")


async def _get_redis() -> aioredis.Redis:
    """레거시 호환 — raw redis 클라이언트를 반환 (캐시 레이어 외부 직접 접근용)."""
    return _get_client()


async def _load_and_store(
    backend: Cache,
    key: str,
    ttl: int,
    fn: Callable[[], Any],
    flight: _Flight,
) -> Any:
    metrics.increment("cache.miss")
    if asyncio.iscoroutinefunction(fn):
        result = await fn()
    else:
        result = await asyncio.to_thread(fn)

    if flight.valid:
        try:
            payload = json.dumps(_make_serializable(result), ensure_ascii=False, separators=(",", ":"))
            flight.io = asyncio.create_task(backend.set(key, payload, ttl))
            await flight.io
            if flight.fresh_ttl is not None and flight.valid:
                # The marker is written last: a value without it is stale, never the reverse.
                flight.io = asyncio.create_task(backend.set(_fresh_key(key), "1", flight.fresh_ttl))
                await flight.io
        except Exception as e:
            metrics.increment("cache.error")
            logger.warning("캐시 쓰기 실패 (%s): %s", key, e)

    return result


async def _refresh_after(
    backend: Cache,
    key: str,
    ttl: int,
    fn: Callable[[], Any],
    previous: asyncio.Task[Any] | None,
    flight: _Flight,
) -> Any:
    if previous is not None:
        try:
            await asyncio.shield(previous)
        except (Exception, asyncio.CancelledError):
            pass

    if flight.valid:
        try:
            flight.io = asyncio.create_task(backend.delete(key))
            await flight.io
        except Exception:
            pass
    return await _load_and_store(backend, key, ttl, fn, flight)


def _track_flight(flight_key: tuple[int, str], flight: _Flight, task: asyncio.Task[Any]) -> None:
    flight.task = task
    _inflight[flight_key] = flight
    _active_flights.add(flight)

    def _clear_flight(done: asyncio.Task[Any]) -> None:
        if _inflight.get(flight_key) is flight and flight.task is done:
            _inflight.pop(flight_key, None)
        if flight.task is done:
            _active_flights.discard(flight)
        try:
            done.exception()
        except asyncio.CancelledError:
            pass

    task.add_done_callback(_clear_flight)


@dataclass(frozen=True)
class _StaleWhileRevalidate:
    """A value outlives its freshness by ``stale_ttl``; ``background`` renews it without a caller."""

    stale_ttl: int
    background: Callable[[], Any]


def _fresh_key(key: str) -> str:
    return f"{key}:fresh"


async def _is_fresh(backend: Cache, key: str) -> bool:
    # A marker that cannot be read must not start a refresh storm against the origin.
    try:
        return await backend.get(_fresh_key(key)) is not None
    except Exception as e:
        metrics.increment("cache.error")
        logger.warning("캐시 신선도 읽기 실패 (%s): %s", key, e)
        return True


def _start_background_refresh(
    backend: Cache,
    loop: asyncio.AbstractEventLoop,
    flight_key: tuple[int, str],
    key: str,
    ttl: int,
    swr: _StaleWhileRevalidate,
) -> None:
    """Renew a stale value once per process and key; an existing flight already is that renewal."""
    if flight_key in _inflight:
        metrics.increment("cache.coalesced")
        return
    flight = _Flight(backend, key, fresh_ttl=ttl)
    task = loop.create_task(_load_and_store(backend, key, ttl + swr.stale_ttl, swr.background, flight))
    _track_flight(flight_key, flight, task)
    metrics.increment("cache.background_refresh")

    def _report(done: asyncio.Task[Any]) -> None:
        if done.cancelled():
            return
        error = done.exception()
        if error is not None:
            metrics.increment("cache.background_error")
            logger.warning("캐시 백그라운드 갱신 실패 (%s)", key, exc_info=error)

    task.add_done_callback(_report)


async def _cached_call(
    key: str,
    ttl: int,
    fn: Callable[[], Any],
    *,
    refresh: bool,
    enabled: bool,
    swr: _StaleWhileRevalidate | None,
) -> Any:
    if not enabled:
        metrics.increment("cache.disabled")
        if asyncio.iscoroutinefunction(fn):
            return await fn()
        return await asyncio.to_thread(fn)

    backend = _get_backend()
    loop = asyncio.get_running_loop()
    flight_key = (id(loop), key)
    stored_ttl = ttl + swr.stale_ttl if swr is not None else ttl
    fresh_ttl = ttl if swr is not None else None

    if refresh:
        flight = _inflight.get(flight_key)
        if flight is not None and flight.refreshing and flight.task is not None and not flight.task.done():
            metrics.increment("cache.coalesced")
            return await asyncio.shield(flight.task)
        flight = flight or _Flight(backend, key)
        flight.refreshing = True
        flight.fresh_ttl = fresh_ttl
        task = loop.create_task(_refresh_after(backend, key, stored_ttl, fn, flight.task, flight))
        _track_flight(flight_key, flight, task)
        return await asyncio.shield(task)

    # 1) 캐시 hit 시도
    try:
        cached = await backend.get(key)
        if cached is not None:
            try:
                value = json.loads(cached)
            except (TypeError, ValueError) as e:
                # 손상된 캐시: 메트릭만 올리고 fn 으로 폴백
                metrics.increment("cache.error")
                logger.warning("캐시 JSON 디코드 실패 (%s): %s", key, e)
            else:
                if swr is None or await _is_fresh(backend, key):
                    metrics.increment("cache.hit")
                else:
                    # Past its freshness but inside the grace period: answer now, renew behind the caller.
                    metrics.increment("cache.stale")
                    _start_background_refresh(backend, loop, flight_key, key, ttl, swr)
                return value
    except Exception as e:
        metrics.increment("cache.error")
        logger.warning("캐시 읽기 실패 (%s): %s", key, e)

    # 2) 캐시 미스 — 같은 프로세스/이벤트 루프의 동일 키 조회를 single-flight로 합친다.
    # Redis cache가 동시에 만료될 때 Keystone/OpenStack origin 호출이 요청 수만큼
    # 증폭되지 않도록 하되, 한 호출자의 취소가 공유 origin 작업을 취소하지 않게 한다.
    flight = _inflight.get(flight_key)
    if flight is None:
        flight = _Flight(backend, key, fresh_ttl=fresh_ttl)
        task = loop.create_task(_load_and_store(backend, key, stored_ttl, fn, flight))
        _track_flight(flight_key, flight, task)
    else:
        metrics.increment("cache.coalesced")
        task = flight.task

    return await asyncio.shield(task)


async def cached_call(
    key: str,
    ttl: int,
    fn: Callable[[], Any],
    *,
    refresh: bool = False,
    enabled: bool = True,
) -> Any:
    """캐시에서 값을 가져오거나, 없으면 fn을 실행하여 저장 후 반환.

    fn 이 동기 함수인 경우 asyncio.to_thread 로 실행한다.
    Redis 연결 실패 시 캐시 없이 fn 을 직접 실행한다 (silent fail).
    refresh=True 는 이전 일반 miss 뒤 한 번 강제 재조회하며 동시 refresh는 그 작업을 공유한다.
    enabled=False 이면 캐시 read/write 를 모두 건너뛰고 fn 만 실행한다
    (인프라 캐시 — 토큰 검증, prewarm 등은 enabled 를 생략해 기본 True 유지).
    """
    return await _cached_call(key, ttl, fn, refresh=refresh, enabled=enabled, swr=None)


async def cached_call_stale_while_revalidate(
    key: str,
    ttl: int,
    fn: Callable[[], Any],
    *,
    background: Callable[[], Any],
    stale_ttl: int,
    refresh: bool = False,
    enabled: bool = True,
) -> Any:
    """``cached_call`` whose value is served for ``stale_ttl`` more seconds while it is renewed.

    Only for snapshots that every caller shares, whose origin is slow and that tolerate
    ``ttl + stale_ttl`` seconds of age. After ``ttl`` the stored value is returned at once and one
    process-local ``background`` call renews it; ``background`` must obtain its own provider
    connection because the caller's is closed when its request ends. A miss, ``refresh=True`` and
    ``invalidate()`` behave as in ``cached_call``: nothing stale is served afterwards.
    """
    return await _cached_call(
        key,
        ttl,
        fn,
        refresh=refresh,
        enabled=enabled,
        swr=_StaleWhileRevalidate(stale_ttl=stale_ttl, background=background),
    )


async def invalidate(pattern: str) -> None:
    """패턴에 매칭되는 캐시 키를 모두 삭제.

    KEYS 대신 SCAN 을 사용해 Redis 블로킹을 방지. 와일드카드(`*`) 가 없는 경우
    delete() 단일 호출로 최적화한다. backend 가 RedisBackend 가 아닌 경우
    (Memcached v2) 와일드카드 패턴은 무시되고 정확 키만 삭제된다.

    Local flights are detached and fenced before any await. Old callers may
    finish, but cannot cache their snapshots or delete a newer cache value.
    Already-dispatched cache I/O is drained before deletion. This is a local
    event-loop ordering guarantee, not a distributed-worker mutation fence.
    """
    backend = _get_backend()
    loop = asyncio.get_running_loop()
    glob = any(char in pattern for char in "*?[")
    pending_io = []
    for flight in list(_active_flights):
        task = flight.task
        if flight.backend is not backend or task is None or task.get_loop() is not loop:
            continue
        key = flight.key
        # Redis character classes/escapes differ from fnmatch. Conservatively
        # fence all local flights for those patterns; SCAN below remains exact.
        matches = key == pattern if not glob else ("[" in pattern or "\\" in pattern or fnmatchcase(key, pattern))
        if matches:
            flight.valid = False
            if flight.io is not None and not flight.io.done():
                pending_io.append(flight.io)
    for flight_key, flight in list(_inflight.items()):
        if not flight.valid:
            _inflight.pop(flight_key)
    try:
        if pending_io:
            await asyncio.gather(*(asyncio.shield(io) for io in pending_io), return_exceptions=True)
        # 와일드카드가 없으면 단일 키 삭제로 처리
        if not glob:
            await backend.delete(pattern)
            return

        # 와일드카드 — SCAN 사용 (RedisBackend 전용 _scan)
        if isinstance(backend, RedisBackend):
            keys_to_delete = await backend._scan(pattern)
            if keys_to_delete:
                await backend.delete(*keys_to_delete)
        else:
            # SCAN 없는 백엔드 — Memcached v2 호환 경로
            logger.debug("backend does not support pattern invalidation (%s)", pattern)
    except Exception as e:
        metrics.increment("cache.error")
        logger.warning("캐시 삭제 실패 (%s): %s", pattern, e)


async def invalidate_project(project_id: str, service: str = "*") -> None:
    """특정 프로젝트의 특정 서비스(또는 전체) 캐시를 삭제."""
    await invalidate(f"afterglow:{service}:{project_id}:*")


async def write_through(key: str, ttl: int, value: Any) -> None:
    """terminal mutation 직후, 핸들러가 이미 쥔 최종 값을 캐시에 직접 set.

    origin 재조회·invalidate 선행 없음. 전이 상태(BUILD 등)에는 사용 금지.
    요청 핸들러 동기 경로(get_os_conn finally 이전)에서 호출해야 한다.
    """
    backend = _get_backend()
    try:
        payload = json.dumps(_make_serializable(value), ensure_ascii=False, separators=(",", ":"))
        await backend.set(key, payload, ttl)
        metrics.increment("cache.write_through")
    except Exception as e:
        metrics.increment("cache.error")
        logger.warning("write_through 실패 (%s): %s", key, e)


async def patch_list(
    key: str,
    ttl: int,
    *,
    match: Callable[[Any], bool] | str | None = None,
    update: Any = None,
    remove: bool = False,
    add: Any = None,
) -> None:
    """캐시된 list 를 읽어 match 로 찾은 엔트리만 surgical 수정/제거/추가 후 set.

    캐시 miss(키 없음)면 no-op — 다음 cache 조회가 read-through 로 채운다.
    origin 재조회 없음. terminal mutation 전용.

    Args:
        key:    캐시 키.
        ttl:    갱신 시 적용할 TTL (GET 핸들러와 동일한 값 사용 권장).
        match:  callable(item) → bool, 또는 id 문자열(dict 의 "id" 필드 비교).
                add 만 사용할 때는 None 가능.
        update: match 된 엔트리를 이 값으로 교체(Pydantic 모델 또는 dict).
        remove: True 면 match 된 엔트리를 목록에서 제거.
        add:    목록 끝에 추가할 객체(match 불필요). update/remove 보다 우선.
    """
    backend = _get_backend()
    try:
        cached = await backend.get(key)
        if cached is None:
            return  # 캐시 miss — no-op

        try:
            items: list = json.loads(cached)
        except (TypeError, ValueError):
            return  # 손상된 캐시 — no-op

        if not isinstance(items, list):
            return

        if add is not None:
            items = [*items, _make_serializable(add)]
        elif match is not None:
            if callable(match):
                matcher = match
            else:
                _mid = match

                def matcher(item: Any, _id: str = _mid) -> bool:  # noqa: E731
                    return isinstance(item, dict) and item.get("id") == _id

            if remove:
                items = [item for item in items if not matcher(item)]
            elif update is not None:
                serialized = _make_serializable(update)
                items = [serialized if matcher(item) else item for item in items]

        payload = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
        await backend.set(key, payload, ttl)
        metrics.increment("cache.patch_list")
    except Exception as e:
        metrics.increment("cache.error")
        logger.warning("patch_list 실패 (%s): %s", key, e)


__all__ = [
    # 레거시 호환
    "cached_call",
    "invalidate",
    "invalidate_project",
    "ttl_fast",
    "ttl_normal",
    "ttl_slow",
    "ttl_static",
    "_get_redis",
    "_get_client",
    "_make_serializable",
    # 신규
    "Cache",
    "RedisBackend",
    "get_backend",
    "set_backend",
    "metrics",
    # write-through (terminal mutation 전용)
    "write_through",
    "patch_list",
]
