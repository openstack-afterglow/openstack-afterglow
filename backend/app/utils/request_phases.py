"""Per-request numeric phase timings for the request log line.

A route (or a service it calls) wraps a stage in ``phase("name")``; the request log line then carries
``ms_<name>`` next to ``duration_ms``, so one slow request is split into authentication, connection,
handler stages and an unexplained remainder (queueing and event-loop contention) without a profiler.

Names are code constants and values are milliseconds: nothing about the caller, URL or payload is
recorded. The dict lives in a ``ContextVar``, so asyncio tasks and ``to_thread`` workers started
inside the request add to the same request's timings.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token

# A request never needs more than a handful of stages; the cap keeps a bug from growing the log line.
_MAX_PHASES = 32
_phases: ContextVar[dict[str, float] | None] = ContextVar("request_phases", default=None)


def begin() -> Token:
    """Start collecting for the current request; the middleware calls this once."""
    return _phases.set({})


def snapshot() -> dict[str, float]:
    return dict(_phases.get() or {})


def reset(token: Token) -> None:
    _phases.reset(token)


def record(name: str, milliseconds: float) -> None:
    """Add to ``name``; repeated stages (one per project, say) accumulate."""
    phases = _phases.get()
    if phases is None:
        return
    if name in phases:
        phases[name] += milliseconds
    elif len(phases) < _MAX_PHASES:
        phases[name] = milliseconds


@contextmanager
def phase(name: str) -> Iterator[None]:
    started = time.perf_counter()
    try:
        yield
    finally:
        record(name, (time.perf_counter() - started) * 1000)
