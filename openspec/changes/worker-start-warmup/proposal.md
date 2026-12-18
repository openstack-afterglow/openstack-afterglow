## Why

After 1.55.4 the member-route `ms_auth` is flat (p50 742 ms, 363 requests) and the composer-options first request on a fresh worker pays a cold directory read. Three measurements, all in the 1.55.4 containers on 2026-12-18, decide what is worth doing next.

## Findings

### 1. Where the remaining authentication time goes (c2 container, idle, service user chain)

One member-shaped chain (`validate_session` unscoped, `validate_session` scoped, domain context, system-admin check, no manager proof, no warm step) is 13 Keystone calls: 2 x `POST /v3/auth/tokens` (about 19 ms each), 2 x `GET /role_assignments` (36 ms each), and one each of `users/<id>`, `domains/default`, `system/users/<id>/roles`, `users/<id>/groups`, `projects/<id>`, `role_inferences`, `roles`, `groups/<id>`, 22-38 ms each: summed 344-553 ms of HTTP, 356-456 ms of wall clock (the rest is about 4.5 ms of CPU per call). No single step dominates: the cost is the number of serial round trips at about 25-35 ms. The token exchange is not the problem. A real member chain is 20 or more of these (groups, membership), which is the observed 0.65-0.75 s. Lever left: fewer or more concurrent calls; the warm step already overlaps what is safe, and more fan-out is slower under load (measured in 1.44.4).

### 2. Cold first directory read (fresh process in the c2 container)

`managed_flavors._pool_projects_sync()` (the composer `ms_directory`): first call in a new process 871-1032 ms, then 80-170 ms. A warm-up that is itself a full directory read leaves the next read at 95-169 ms (three fresh processes each: 95/149/169 against 1,003/871/1,032 cold); warming only one trivial read or four parallel trivial reads leaves 285-600 ms, so the cost is the first use of the whole path (lazy admin client, token, TLS connections for the fan-out), not one thing. It does not come back with idleness: after 20, 60 and 150 s idle the read was 167, 151 and 115 ms. So it is a once-per-worker-start cost.

### 3. c3 member `ms_auth` p50 989 ms against c1 696 ms (791-request sample, UTC 08:10-12:46)

Not a slower Keystone path: the idle chain on each controller is c1 432 ms, c2 356 ms, c3 366 ms. The sample differs by request mix and concurrency: c3 served 13 dashboard-home page loads (6-8 simultaneous requests each, `ms_auth` 2-3 s with 40-50% of it outside native calls, which is followers waiting for their worker's leader authentication and routes under `/api/v1/auth/*` that never share one) against 4 on c1, and the warm step ran on only 53-57% of c3's requests (94-96% on c2) because it is skipped above two authentications in flight. Fresh chains only: c1 722 ms (native exec 688), c2 663 (621), c3 846 (792). On the same routes c3 is 100-200 ms slower, consistent with more concurrent chains per worker. `auth_reuse` already coalesces concurrent identical requests per worker; it is per worker, so a page burst spread over 6 workers still authenticates 6 times.

## What changes (proposed, not implemented)

A background warm-up at worker start (`main.py` lifespan, after the database initialisation): run one `managed_flavors._pool_projects_sync()` in the worker's executor, ignore its result and any error, with a bounded wait, and never block readiness. It is a read-only directory read with the service credential that the composer makes anyway; nothing is cached or kept (the memo dies with its `NativeOperation`), so there is no staleness or authority trade-off. It also warms the shared connection pool and the service token for the first user authentication on that worker (the first `validate_session` in a fresh process was 1.28 s against 0.38-0.48 s warm in the earlier measurement).

Expected effect: the first composer-options request after a deploy on each of 6 workers saves about 0.8 s of `ms_directory`; the first authentication on a worker saves part of its cold start. No effect after that. Value is modest because workers restart only at deployments.

## Not proposed

- Raising the warm step's in-flight limit (measured neutral at 3 and slower at 4).
- Sharing authentication results across workers (they carry native tokens; per-worker memory is a deliberate rule of `auth_reuse`).
- Caching `has_manager` or any authority across requests.
