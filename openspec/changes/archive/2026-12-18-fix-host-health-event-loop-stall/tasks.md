## Implementation Tasks

- [x] Trace c2 traffic-event 503s to a 10 s event-loop stall in one worker (health probe: 0.8–1.2 s every 10 s on 4 of 8 connections) and to the host-health parse threads (parallel=32: loop lag 1,083–2,355 ms).
- [x] Filter exposition to the series `parse_metrics` reads while enforcing the whole-body sample cap.
- [x] Parse one exporter body at a time.
- [x] Tests: result unchanged with unrelated series, cap still enforced on unrelated series, peak parse concurrency is 1.
- [x] Compare old and new code on four real node-exporter bodies in the c2 backend container: identical results, 56 → 10 ms per body, loop lag 2,355 → 10 ms for 32 hosts.
- [x] Update architecture note and changelog.
- [x] Release 1.42.4 and roll out the backend image to c1, c2, c3 one controller at a time.
- [x] After rollout, repeat the 4-minute `/api/v1/health` probe on all three controllers.
- [x] Confirm `traffic/events` 503s stay at zero for 1 h, and decide whether the residual 10 s stall of 160–430 ms on the lease-owning worker (see below) needs a follow-up change. Archive this change after that.
  Evidence (UTC 2026-12-17 16:19 to 2026-12-18 04:40, 1.55.3 on all three controllers, 4,397 `traffic/events` requests, none slower than 2 s): 3 responses were 503 (0.07%; about 20 per hour on c2 before the fix, roughly 7% of the requests). They were two requests 7 ms apart on c1 (pid 9, 23:29:29Z) and one on c2 (01:58:50Z), each after a single `Traffic aggregation observation failed` warning with `failure_reason=timeout`, `failure_stage=aggregate`, `elapsed_ms` about 400, that is the Redis aggregation write timing out. Between them every stretch of more than 1 h had zero failures. `record_event` fails open for callers and counts the dropped event in coverage, so a failure costs one observation. Decision: no follow-up change now; the residual stall stays unmeasured and is the first suspect if the failure rate rises again.

## Rollout evidence (2026-12-13 UTC)

- Tag `1.42.4` -> `37cb9b70`; push CI, tag Docker Build & Push and Helm Chart Release succeeded; api `sha256:bda85bc1…`, frontend `sha256:a76a8d4c…`, worker `sha256:ae30972e…`; `latest` equals `1.42.4`, revision label `37cb9b70`, Helm version/appVersion `1.42.4`. Version 1.42.4 also carries the 1.42.3 frontend Link-header fix (1.42.3 was already deployed by another session at 10:03Z).
- Recovery point `/etc/kolla/afterglow-release-backups/1.42.4-20261213T103442Z` (previous pin, Kolla inputs archive, census before/after, per-controller logs). No DB dump: no migration in this release.
- Images pulled with `docker pull <digest>` on each controller. A plain `kolla-ansible pull --tags afterglow` pulled nothing: the Afterglow plays live only in `/etc/kolla/.venv` (`afterglow-site.yml`); `/home/pieroot/kolla-2026.1-venv` has no Afterglow import.
- `/etc/kolla/.venv/bin/kolla-ansible reconfigure -i multinode --limit <host> --tags afterglow --skip-tags haproxy -e afterglow_start_restart=true`, one controller at a time: c1 10:40–10:42Z, c2 10:43–10:45Z, c3 10:45–10:48Z, each rc 0, failed 0, changed 6. Each controller healthy with restarts 0 and zero ERROR/CRITICAL lines before the next started; HAProxy Afterglow backends UP; public `/api/v1/health` 200 throughout.
- Census over the three controllers: only the nine Afterglow containers changed from this rollout. `lumen_api`, `lumen_worker` and (c1) `lumen_controller` also changed to Lumen 0.6.31 digests from another operator's concurrent rollout (`zzz-lumen-0.6.31.yml`, created 10:35Z; container creation times do not match this rollout's host windows).

## Probe after rollout

`GET /api/v1/health` every 200 ms on 8 keep-alive connections for 240 s, run inside each backend container.

| | requests | p99 | max | requests >150 ms | pattern |
|---|---|---|---|---|---|
| c2 before (old code) | 8,126 | 753 ms | 1,323 ms | 221 | one worker stalls 0.8–1.2 s every 10 s |
| c1 after | 8,668 | 86 ms | 433 ms | 20 | irregular |
| c2 after | 8,567 | 143 ms | 509 ms | 79 | one worker still stalls 160–430 ms every 10 s |
| c3 after | 8,831 | 57 ms | 613 ms | 16 | irregular |

- `traffic/events`: 0 failure warnings and 0 non-200 responses on all three controllers from each backend start (c2: 8.7 min) to 10:53Z. The previous rate on c2 was about 20 per hour.
- Residual: the lease-owning worker (c2 at the time) still stalls 160–430 ms every 10 s. The parse is no longer the dominant cost (loop lag 10 ms in isolation); remaining candidates are the Nova discovery thread, in-loop snapshot serialization and pydantic validation of ~30 hosts. Not measured.

## Follow-up: residual 10 s stall (2026-12-13 UTC)

Measured in the c2 backend container with real Nova discovery and real exporter bodies, Redis read-only.

- Stages on the loop each cycle (before): `_decode` of the previous 405 KB snapshot ~32 ms, final snapshot validation + `json.dumps` ~65 ms, per-host parse 10 ms in a thread. A 12-await request-like coroutine saw p90 ~130 ms, max ~210 ms during a cycle; 17-22 loop gaps over 40 ms per run.
- Findings: a CPU-bound parse thread costs the loop up to the 5 ms GIL switch interval per syscall (debug mode showed per-host steps of 36-75 ms); `cProfile` put ~70% of main-thread cycle CPU in the `prometheus_client` parser (`parse_labels`, `_next_unquoted_char`).
- Changes: reuse the owner's last published state; chunked JSON encoding; no revalidation of hosts in the snapshot envelope; plain-line parser for the 12 series with fallback to the full parser; bodies up to 256 KB parse on the loop one at a time, larger ones in one thread.
- Result (same harness, 2 runs): request-like latency p90 130-150 ms -> 50-66 ms, max 200-217 ms -> 113-130 ms, loop gaps over 40 ms 21-22 -> 1-2. Identical `parse_metrics` output (first scrape and rates) on six production bodies; all took the fast path.
- Not changed: the in-process work per cycle is still ~10 ms blocks per host (production CPU is contended); a process pool would remove it but adds a child process per owner worker.
- [x] Release 1.43.2 and roll out c1 -> c2 -> c3.
- [x] Repeat the 4-minute probe on all three controllers.
- [ ] Confirm `traffic/events` stays at zero failures for 1 h (so far 0 failures, 16-22 sampled events per controller, 5-10 min), then archive this change.

## Rollout evidence, 1.43.2 (2026-12-13 UTC)

- Tag `1.43.2` -> `f4be146e`; push CI, tag Docker Build & Push and Helm Chart Release succeeded; api `sha256:b034e155…`, frontend `sha256:64800227…`, worker `sha256:a5f6d6e5…`; `latest` equals `1.43.2`, revision label `f4be146e`, Helm `1.43.2`.
- Recovery point `/etc/kolla/afterglow-release-backups/1.43.2-20261213T120002Z`; no DB dump (no migration). Digests pulled with `docker pull`; `/etc/kolla/.venv/bin/kolla-ansible reconfigure -i multinode --limit <host> --tags afterglow --skip-tags haproxy -e afterglow_start_restart=true` one controller at a time: c1 12:02-12:04Z, c2 12:05-12:07Z, c3 12:07-12:10Z, each rc 0, failed 0, changed 5, healthy, restarts 0, 0 ERROR lines, HAProxy UP, public health 200. Census before/after (769 containers): only the nine Afterglow containers changed.
- Probe after rollout, same 240 s `/api/v1/health` probe on all three controllers at once:

| | requests | p99 | max | >150 ms | pattern |
|---|---|---|---|---|---|
| c2 before any fix | 8,126 | 753 ms | 1,323 ms | 221 | one worker stalls 0.8-1.2 s every 10 s |
| c2 after 1.42.4 | 8,567 | 143 ms | 509 ms | 79 | one worker stalls 160-430 ms every 10 s |
| c1 after 1.43.2 | 8,591 | 110 ms | 448 ms | 51 | irregular |
| c2 after 1.43.2 | 8,655 | 93 ms | 1,351 ms | 40 | irregular; the 1.35 s outlier coincides with a 7 s `/api/v1/flavors` request on the same worker |
| c3 after 1.43.2 | 8,831 | 62 ms | 410 ms | 21 | irregular |

- The 10 s periodicity is gone on all three controllers (group spacing 1.5-98 s, no fixed cadence). `traffic/events`: 0 failure warnings and only 200 responses on all three controllers since each restart.
- Remaining stalls are not from host health: heavy synchronous endpoints (`/api/v1/flavors`, `/flavors/compositions`, `/flavors/composer-options` take 3-8 s, about 1,300 requests over 2 s per 6 h) coincide with the outliers. Candidate for a separate change.
