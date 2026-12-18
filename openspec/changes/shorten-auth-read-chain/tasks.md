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
- [ ] Compare production `ms_auth` with the baseline (p50 about 0.75 s on 1.44.4-1.48.0). Not yet possible: in the first minutes after the rollout there were 57 authenticated requests, mostly admin routes (p50 738-890 ms, which carry the admin chain) and five member requests (`activity/interactions` p50 666 ms, `usage-schedules` 1,084 ms, `unread-count` 3,635 ms on two requests), too few and too noisy to compare, and the 1.55.3 container logs are gone with the old containers. Container measurement before the rollout: `domain_context` for a `default` domain user 357 -> 64 ms without the manager proof. Re-read `ms_auth` for member routes on daytime traffic, then archive this change.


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
