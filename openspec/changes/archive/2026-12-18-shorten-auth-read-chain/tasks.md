## Implementation Tasks

- [x] Measure unloaded and loaded authentication reads, executor wait versus execution, CPU per call and Keystone throughput scaling (1-8 client processes).
- [x] `authority_warm` with a per-worker in-flight guard, a process-wide cap, subset-of-ordered-reads invariant and no caller-chosen project.
- [x] `ms_auth_warm`, `ms_native_wait`, `ms_native_exec` in the request log line.
- [x] Tests: same reads and results as the ordered pass alone, overlap, failures re-read and reported unchanged, no sharing across operations, blank identifiers and saturation, guard unwinding, wait/exec recording. Seven mutations caught.
- [x] Architecture note and changelog.
- [x] Release 1.44.4 (tag `1.44.4` -> `1af9e7110`; api `sha256:5439ec74...`, frontend `sha256:8455c4fa...`, worker `sha256:9f41412a...`) together with the Palimpsest image-job delete change already on `dev`, and roll out c1, c2, c3 one at a time, each verified. Recovery point `/etc/kolla/afterglow-release-backups/1.44.4-20261213T172027Z`.
- [x] Compare production `ms_auth` before and after, and read `ms_native_wait` against `ms_native_exec` (see below).
- [x] Design options for computing `is_domain_manager` only where needed written up in the proposal (A lazy principal field, B short per-domain cache, C leave).
- [x] Decision by the owner: A.
- [x] Implement A with denial tests for every consumer, an AST guard against reading the flag from a principal, and mutation checks (10 caught).
- [x] Architecture note and changelog.
- [x] Release 1.55.4 (tag `1.55.4` -> `146ec1cb7`; api `sha256:b83cef89...`, frontend `sha256:d5fbc1be...`, worker `sha256:3c30e8d7...`; `latest` equal, revision label `146ec1cb7`, Helm 1.55.4) and roll out c1, c2, c3 one at a time (2026-12-18 07:56-08:04Z, recovery point `/etc/kolla/afterglow-release-backups/1.55.4-20261218T074904Z`): each controller healthy, digest equal, restarts 0, 0 ERROR/CRITICAL/Traceback since start, no HAProxy afterglow server down, public health 5/5 200; only the nine Afterglow containers changed. The first reconfigure stopped in Kolla fact gathering with `changed=0` because `dms-compute5`, `dms-compute6`, `dms-compute7` and `palimpsest-hub-build-worker-034` had no route; the retry passed `kolla_ansible_delegate_facts_hosts` without those four (recovery point `extra-vars.json`).
- [x] Compare production `ms_auth` with the baseline (UTC 12-18 07:58-08:08, 1.55.4, 25 member-route requests): `ms_auth` p50 745 / p90 2,450 ms, `ms_auth_warm` p50 454, `ms_native_exec` p50 694, `ms_native_wait` p50 2. 1.44.4 baseline: `ms_auth` p50 780, warm 416, exec 709; 1.48.0: p50 742. The production sample shows no clear gain (small n, other users and Keystone load).
- [x] Check that the skip is in effect and size it in the 1.55.4 c2 container (real per-request chain: `warm_authority` + `domain_context` + `_is_system_admin`, 8 alternating runs, three domains): `has_manager` was called 0 times and `is_domain_manager` was absent in all three. With the warm step on, old (warm with manager reads + prove) -> new (warm without them + skip) median: `default` domain 303 -> 138 ms, 4661cc1f 373 -> 330 ms, 3de8d34d 502 -> 412 ms, i.e. 43-165 ms per chain. Without the warm step: 471 -> 195, 598 -> 444, 793 -> 547 ms. So the warm-up already hid part of the proof (it is not the whole 357 ms), but the skip does remove a measurable 43-165 ms; the production p50 difference (745 vs 780) is inside what one small sample can show. Production confirmation needs the same users on daytime traffic.
- [x] Re-read member-route `ms_auth` on daytime traffic (UTC 12-18 08:10-11:20, 1.55.4, 363 member requests): `ms_auth` p50 742 / p90 1,649 ms (c1 p50 696, c3 p50 989), `ms_auth_warm` p50 470, `ms_native_exec` p50 625; routes sit at 650-780 ms p50 except `announcements`, `dashboard/*` and `projects/capabilities` (1.0-1.6 s, their own handlers' reads). Same as the 1.48.0 baseline (p50 742): no change visible in production, and no same-user A/B is possible without redeploying the old code.
- [x] Size the skip under a dashboard-like burst in the c2 container (no warm step, which the worker skips above 2 in flight; 4 alternating rounds, live traffic running): `default` domain 767 -> 255 ms (1 chain), 1,584 -> 653 ms (4), 2,369 -> 812 ms (8), 59-67% saved; two other domains -80 to +211 ms (1 chain, noise), 59-222 ms (4) and 319-813 ms (8), 4-23%. The proof is expensive only where a domain has many managers and groups, so production users in ordinary domains see little, which matches the flat production median. Verdict: the change is correct and in effect (0 `has_manager` calls per request), a large win for `default`-domain users under bursts, and not a measurable production gain for the current user mix.
- [x] Follow-up not pursued here: per-`authentication_step` profiling of the remaining about 0.7 s (Keystone token exchanges and the rest of the chain) would be a separate change.


## Production result (1.44.3 baseline vs the first 20 minutes of 1.44.4)

| | 1.44.3 (2 h, n=839) | 1.44.4 (n=43, low overnight traffic) |
|---|---|---|
| `ms_auth` p50 / p90 / max | 1,357 / 3,044 / 12,566 ms | 780 / 1,528 / 2,531 ms |
| `/announcements/unread-count` p50 | 1,040 ms | 737 ms |
| `/instances/usage-schedules` p50 | 1,004 ms | 854 ms |
| `ms_native_wait` p50 / max | not recorded | 1.4 / 5 ms |
| `ms_native_exec` p50 | not recorded | 709 ms |

The warm step ran on every sampled request (one or two in flight per worker at this traffic level) and took p50 416 ms of that. Executor queueing is confirmed negligible in production: waiting for a worker thread is about 1 ms against about 700 ms executing Keystone reads. The sample is small and was taken overnight; the bursty daytime case (several authenticated requests at once) is where the guard makes the step a no-op and is not yet measured.

Two ERROR lines (`Managed flavor reconciliation unavailable`, `DispatcherUnavailable`) appeared on c1 at 17:27 and 17:30Z and on no other controller or other time in the previous six hours; another operator's Lumen containers on c1 restarted in the same window. They are in a path this change does not touch and were not seen again.

## Still open

- Re-read `ms_auth` under daytime burst traffic.
- `is_domain_manager` computed only where a route needs it (about 80% of the chain; security policy, see proposal).
