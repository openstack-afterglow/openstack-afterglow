"""How long the parts of background work take, as a metric and for the log line of a pass.

``phase`` labels are source literals. ``collect`` sums the phases of everything that runs inside it, also in tasks
started there, because they inherit the context.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from prometheus_client import Histogram

SECONDS = Histogram(
    "afterglow_gpu_worker_phase_seconds",
    "Duration of one part of the GPU worker",
    ["phase"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 300, 900),
)
_totals: ContextVar[dict[str, list[float]] | None] = ContextVar("worker_phases", default=None)


def observe(name: str, spent: float) -> None:
    SECONDS.labels(phase=name).observe(spent)
    totals = _totals.get()
    if totals is not None:
        entry = totals.setdefault(name, [0, 0.0])
        entry[0] += 1
        entry[1] += spent


@contextmanager
def phase(name: str) -> Iterator[None]:
    started = time.monotonic()
    try:
        yield
    finally:
        observe(name, time.monotonic() - started)


@contextmanager
def collect() -> Iterator[dict[str, list[float]]]:
    token = _totals.set({})
    try:
        yield _totals.get()
    finally:
        _totals.reset(token)


def summary(totals: dict[str, list[float]]) -> str:
    """``ssh_connect=12x3.4s`` for each phase, the longest first."""
    ordered = sorted(totals.items(), key=lambda item: -item[1][1])
    return " ".join(f"{name}={int(count)}x{seconds:.1f}s" for name, (count, seconds) in ordered)
