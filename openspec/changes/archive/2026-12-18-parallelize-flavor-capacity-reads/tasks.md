## Implementation Tasks

- [x] Timeline every HTTP call of a composer evaluation in the c2 container; measure Placement parallel speedup (1,060 -> 162 ms for 14 queries).
- [x] Concurrent shape and inventory reads in `flavor_capacity._project` with serial-equivalent failure reporting.
- [x] Overlap host capacity with the pool snapshot and quota in `evaluate_project_flavors`, cancelling it on early exit.
- [x] Tests: concurrency and equality with serial reads, once-per-provider inventories, failed shape reported once, inventory outage, single shape stays serial, overlap with the pool read, cancellation, capacity failure still blocks. Six mutations caught.
- [x] Container comparison: evaluation 3.0 s -> 1.0 s (5 runs each).
- [x] Architecture note and changelog.
- [x] Release 1.44.2 and roll out to c1, c2, c3 one at a time.
- [x] Re-measure the production p50 of the three flavors endpoints when real traffic arrives (none in the 50 minutes after the rollout); archive this change and `fix-flavors-endpoint-cost` once composer-options is under 3 s.
  Evidence: Real composer-options requests after the 1.53.1 rollout (UTC 12-17 02:21-02:22, 6 requests): total p50 2,148 ms, 5 of 6 under 3 s (the 7,124 ms outlier was an authentication spike, not the flavor work). Handler time without authentication is 0.5-0.65 s in the containers on 1.55.3. The sample is small; authentication, not the flavor evaluation, now sets the tail.

## Rollout evidence (2026-12-13 UTC)

- Tag `1.44.2` -> `0a4b1746d`; push CI, tag Docker Build & Push and Helm Chart Release succeeded; api `sha256:90aa5a75...`, frontend `sha256:973fa4f8...`, worker `sha256:5b3bdcc8...`; `latest` equals `1.44.2`, revision label `0a4b1746d`, Helm version/appVersion `1.44.2`. No migration.
- Recovery point `/etc/kolla/afterglow-release-backups/1.44.2-20261213T141818Z` (previous pin `zzzz-afterglow-1.44.1.yml.prev`, census before/after, per-controller logs).
- `kolla-ansible reconfigure --limit <host> --tags afterglow --skip-tags haproxy -e afterglow_start_restart=true`, one controller at a time, each verified before the next: rc 0, failed 0, changed 5; healthy, restarts 0, zero ERROR/CRITICAL/Traceback lines, HAProxy backends UP, public `/api/v1/health` 200 (5/5). Only the three Afterglow containers changed per controller.

## Measurements

- Container reproduction of one composer evaluation (c2, same harness, 5 runs): 1.0-1.2 s with the change versus 2.8-3.4 s before. The deployed code (no module override) measured 1.1-1.7 s, with one 2.5 s run during a slow Keystone read.
- Production access logs: no `/api/v1/flavors*` request reached any controller in the 50 minutes after the rollout, so the production p50 is not confirmed. Trivial authenticated requests (`/announcements/unread-count`) keep a p50 of about 1.0-1.3 s; adding that floor to the 1.0-1.7 s evaluation gives about 2.0-3.0 s expected for composer-options (inference, not a measurement).
