## Implementation Tasks

- [x] Trace c2 traffic-event 503s to a 10 s event-loop stall in one worker (health probe: 0.8–1.2 s every 10 s on 4 of 8 connections) and to the host-health parse threads (parallel=32: loop lag 1,083–2,355 ms).
- [x] Filter exposition to the series `parse_metrics` reads while enforcing the whole-body sample cap.
- [x] Parse one exporter body at a time.
- [x] Tests: result unchanged with unrelated series, cap still enforced on unrelated series, peak parse concurrency is 1.
- [x] Compare old and new code on four real node-exporter bodies in the c2 backend container: identical results, 56 → 10 ms per body, loop lag 2,355 → 10 ms for 32 hosts.
- [x] Update architecture note and changelog.
- [x] Release 1.42.4 and roll out the backend image to c1, c2, c3 one controller at a time.
- [x] After rollout, repeat the 4-minute `/api/v1/health` probe on all three controllers.
- [ ] Confirm `traffic/events` 503s stay at zero for 1 h, and decide whether the residual 10 s stall of 160–430 ms on the lease-owning worker (see below) needs a follow-up change. Archive this change after that.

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
