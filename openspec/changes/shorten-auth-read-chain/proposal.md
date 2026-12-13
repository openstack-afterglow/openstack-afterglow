## Why

After 1.44.3 the first production data showed authentication as the dominant cost of nearly every authenticated route: `ms_auth` p50 1,394 ms, p90 3,463 ms, max 12,566 ms over 106 requests, against 1 ms for connection construction. It explains the stable gap of about 2 s between the composer-options container reproduction and production.

Measured before changing anything (c2 backend container, read-only calls):

- Executor queueing is not the cause. With 8 concurrent authentication chains and 2 composer evaluations, a call waited at most about 20 ms for a thread of the 20-worker default executor.
- One member login chain is 16-20 serial Keystone reads. About 80% of it is `domain_context -> has_manager` (Default project, role catalog, effective and raw role assignments, groups, group users). Idle it takes 0.5-0.6 s (about 30 ms a call); the first, cold run took 3.6 s (200-345 ms a call).
- Keystone saturates near 130-180 reads per second no matter how many client processes ask (1 to 8 processes, same ceiling), and per-call latency grows with the number in flight (28 ms with 4, 133 ms with 16, 404 ms with 64). A dashboard page that fires several authenticated requests at once therefore queues behind its own reads.
- Prefetching the independent reads concurrently shortens an idle chain by 32-46% (645 -> 441 ms, 775 -> 418 ms with two at once), is neutral with three chains at once and 40% slower with four (it adds a few reads and Keystone is already the limit).

## What changes

- `services/authority_warm.warm_authority`: before the ordered authentication, read the independent facts concurrently into the operation's own read memo (`NativeOperation.reads`), the pattern of `domain_projects._warm_exact`. Only reads the ordered pass makes for every request, from the verified JWT subject and the server-side session domain; never a caller-chosen project. Failures are not stored, so the ordered pass re-reads and reports them unchanged. Runs only while the worker has at most two authentications in flight, with a process-wide cap, on its own short-lived threads.
- `NativeOperation.run` records `ms_native_wait` (queue wait for a worker thread) and `ms_native_exec`; the warm step records `ms_auth_warm`.
- `domain_scope.has_scope_authority`: the two system-grant reads become helpers (`_system_user_grants`, `_user_groups`) shared with the warm step; behaviour unchanged.

## Not changed (decision needed)

The bulk of the chain is `has_manager`, which proves the whole manager set of the domain's Default project on every request so that `is_domain_manager` is always present in the principal. Computing it only where a route needs it would remove about 80% of the reads, but consumers read it from the principal (`auth.py`, `project_service`, `gpu_resident`, ...) and the fail-closed rules are security policy. This change leaves it alone.

## Impact

No API, database or configuration change. Authorization decisions, error order and the absence of cross-request authority caching are unchanged.
