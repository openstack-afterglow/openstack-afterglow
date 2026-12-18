"""Latency-only prefetch of the native reads one authentication is about to make.

An authenticated request spends most of its time in a chain of dependent Keystone reads (a
member's login is about 16 of them: user, domain, Default project, role catalog, effective and
raw assignments, groups, system grants). Each is cheap, but they run one after another, so the
request pays their sum, and that sum grows with every millisecond Keystone adds per call.

``warm_authority`` reads the independent ones concurrently into this operation's read memo
(``NativeOperation.reads``) before the ordered authentication runs. The ordered pass is unchanged:
it performs every check in its own order and finds those reads already memoized, or re-reads
anything that failed here (``quiet`` stores nothing on failure), so results, error order and
fail-closed behaviour are the same and nothing is shared across operations. Like the existing
``domain_projects._warm_exact`` it only moves reads earlier within the same request.

Only reads the ordered pass makes for every request are warmed, and only from identifiers it takes
from the verified JWT subject and the server-side session domain. A caller-chosen project (the
``X-Project-Id`` header, or the session's target) is never read here: routes such as the account
MCP management ones deliberately ignore it, and a prefetch must not widen what a request reads.

The fan-out uses its own short-lived threads, never the default executor the request path
queues on. It is a latency tool for a quiet worker, not a throughput tool: Keystone serves roughly
150 reads per second in total (measured in production: 1 to 8 client processes all plateau there,
per-call latency growing with the number in flight), so when this worker already has several
authentications in flight the extra reads would only queue behind each other. In that case the step
is skipped and the request takes the plain ordered path, which issues no additional reads.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress

from app.services import domain_projects, domain_scope
from app.services.parallel import run_parallel
from app.utils import request_phases

# Concurrent warm-ups per process; each one runs up to _FANOUT reads at a time. The per-request fan-out is
# the repository's measured cap (domain_projects._WARM_FANOUT): authenticated requests share the per-host
# socket pool, so one request's own concurrency stays small.
_MAX_WARMING = 4
_FANOUT = domain_projects._WARM_FANOUT
# Warm only while at most this many authentications (this one included) are in flight on the worker.
# Measured on a production controller: a chain of reads takes 35-40 percent less with one or two in
# flight, about the same with three, and 40 percent longer with four (the prefetch adds a few reads).
_MAX_IN_FLIGHT = 2
_slots = threading.BoundedSemaphore(_MAX_WARMING)
_in_flight = 0  # touched only on the event loop


@contextmanager
def in_flight() -> Iterator[None]:
    """Count one authentication on this worker for the length of its resolution."""
    global _in_flight
    _in_flight += 1
    try:
        yield
    finally:
        _in_flight -= 1


def enabled() -> bool:
    return _in_flight <= _MAX_IN_FLIGHT


def _quiet(fn, *args, **kwargs):
    def run():
        with suppress(Exception):  # the ordered pass re-reads and reports it
            fn(*args, **kwargs)

    return run


def warm_authority(operation, user_id, domain_id, *, manager: bool = False) -> None:
    if not all(isinstance(value, str) and value for value in (user_id, domain_id)):
        return
    if not _slots.acquire(blocking=False):
        return
    try:
        with request_phases.phase("auth_warm"):
            _warm(operation, user_id, domain_id, manager)
    finally:
        _slots.release()


def _warm(operation, user_id, domain_id, manager) -> None:
    # Bind the lazy admin client before fan-out so every thread shares one client and session.
    ks = operation.ks
    reads = operation.reads
    stage_one = [
        _quiet(operation.catalog),
        _quiet(domain_projects._active_user, ks, user_id, reads=reads),
        # The domain row and its project list, which finds the unique Default project.
        _quiet(domain_projects.default_project, domain_id, ks=ks, reads=reads),
        _quiet(domain_scope._system_user_grants, ks, user_id, operation=operation),
        _quiet(domain_scope._user_groups, ks, user_id, operation=operation),
    ]
    # The catalog is one task but two concurrent reads, so three tasks keep the request at _FANOUT reads.
    run_parallel(*stage_one, max_workers=_FANOUT - 1)
    try:
        catalog = operation.catalog()
        default = domain_projects.default_project(domain_id, ks=ks, reads=reads)
    except Exception:
        return  # Not warmed; the ordered pass reads and reports what is wrong.
    if default is None:
        return
    default_id = default["id"]
    # The user's effective assignments, which the ordered domain membership check reads.
    membership = _quiet(domain_projects.assert_membership, user_id, domain_id, operation=operation)
    if not manager:
        membership()
        return
    # The manager proof (only for a caller that asks for it, see domain_scope.principal_is_domain_manager):
    # the Default project's assignments, the raw graph and the domain's managed group.
    run_parallel(
        _quiet(domain_projects._effective, ks, default_id, catalog, reads=reads),
        _quiet(domain_projects._exact, ks.projects, default_id, reads=reads),
        _quiet(domain_projects._raw, ks, catalog, reads=reads),
        membership,
        _quiet(domain_projects._projection, domain_id, ks, reads=reads),
        max_workers=_FANOUT,
    )
    # What the manager proof reads next depends on those answers: the groups behind the Default project's
    # assignments (and their members) and the manager users themselves. They do not depend on each other.
    try:
        sources, active_users, groups = domain_projects.manager_proof_warmers(ks, default, catalog, reads=reads)
    except Exception:
        return
    # The group reads fan out by themselves; keep one request within _FANOUT reads at a time.
    run_parallel(_quiet(sources), _quiet(active_users), max_workers=2 if groups < _FANOUT else 1)
