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

## Design options for `is_domain_manager` (not implemented; needs a decision)

What the proof does today (`domain_projects.has_manager` -> `_manager_users`): every authenticated request proves the whole manager set of the domain's Default project twice and requires the two to agree: the managers derived from the effective role assignments, and the managers derived from the sources behind the private projection group (group members and users of the manager role's descendants). It also reads each candidate manager's active state. A disagreement raises `domain_manager_proof_unavailable` (503) for every request of that domain's users, not only for manager routes. This is why the chain costs 16-20 serial reads, and why it grows with the number of managers and groups.

Consumers of the value (31 references in `backend/app`): `api/deps.py:790` (manager-only dependency), `api/identity/auth.py` (login, refresh, `/auth/me`, `/auth/projects`, session replay), `api/identity/projects.py:128`, `services/project_service.py` (project visibility, create/delete), `services/domain_iam.py:46`, `services/gpu_resident.py:175` (`token_info.get("is_domain_manager") is True`), `services/keystone.py:396` (default False for the system path). Most member routes (dashboard, instances, announcements, flavors) never read it.

- **A. Lazy principal field.** `token_info["is_domain_manager"]` becomes a memoized resolver evaluated on first use inside the request's own `NativeOperation`; routes that never read it skip about 80% of the chain (idle 0.5-0.6 s -> about 0.1 s; with Keystone at its ceiling the saving is larger). Same proof, same strength, no cross-request caching. Risks: (1) every consumer must call the resolver; a plain `.get("is_domain_manager", False)` on a lazy value would silently fail open, so the key must not exist on the dict and the accessor must raise when unresolved (all 7 modules above change, each with a denial test); (2) the manager-proof 503 stops blocking non-manager routes of that domain (an availability gain, and a change of the fail-closed surface that the security owner has to accept); (3) the session replay and refresh checks compare `is_domain_manager` across reads and must keep resolving it eagerly.
- **B. Short single-flight cache of the proven manager set per domain.** One proof serves all requests of a domain within N seconds. Smallest code change, but a revoked manager keeps manager authority for up to N seconds, which breaks the current "no cross-request authority caching" invariant; rejected unless the security owner sets N explicitly.
- **C. Leave as is** and rely on the warm-up (1.44.4): idle chain 0.5-0.6 s, p50 `ms_auth` about 0.75 s, tail from Keystone saturation.

Recommendation: A, with the accessor raising when the value was never resolved, one denial test per consumer, and a mutation test that removes the resolution at each consumer. B only with an explicit revocation window from the security owner.

Also seen in the 1.55.3 containers (create composer-options, first evaluation in a fresh process): `ms_directory` is 531-618 ms cold against 100-160 ms warm, so the first composer request of every worker pays about 0.4 s of directory reads; a worker-start warm-up of the directory snapshot is a separate, security-neutral option not yet designed.

## Decision and implementation (option A)

Option A was chosen by the owner. `domain_context(..., prove_manager=False)` skips the manager proof and leaves `is_domain_manager` out of the result; the per-request authentication (`deps._resolve_jwt_session`, `_cached_validate`, `keystone.validate_session`/`validate_token`/`_access_info`) passes it, every other caller keeps the default. The principal has no `is_domain_manager`; `/auth/me` and `gpu_resident.get_settings` call `domain_scope.principal_is_domain_manager(principal)`, which makes the same proof for the verified user and working domain at that moment. `authority_warm.warm_authority(..., manager=True)` warms the manager reads only for that consumer path. `/auth/me` shares the authentication operation like `/projects/capabilities`.

Measured before implementing (c2 container, idle, `domain_context` with and without the proof, 6 reads of 7): `default` domain 357 -> 64 ms (82% of the call), another domain 365 -> 339 ms (7%) and 510 -> 381 ms (25%). The saving is largest where the domain has many managers and groups.

Security properties held by `tests/test_principal_domain_manager.py`: authentication makes no manager-proof read; the key is absent rather than `False`; a manager revoked after authentication is a member at the consumer; a failed proof is an error, not a plain member; a principal carrying a forged `is_domain_manager` is not believed; an AST scan fails if any code reads the flag from `token_info`/`principal`. Ten mutations of the new code were caught.
