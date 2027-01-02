## Implementation Tasks

- [x] Profile the three endpoints in the c2 backend container: raw vs SDK flavor listing, Keystone logins, Placement calls, proxy lookup.
- [x] Raw-JSON fast path for flavor list and visibility with SDK fallback; ACL-checked connections unchanged.
- [x] Shared service token for compute-pool operator reads; drop a rejected token on 401.
- [x] Tests: fast path equals SDK path, irregular response, paginated (rel=next) listing and incomplete row fall back, ACL-checked connection never uses the unfiltered listing, operator uses the shared token, 401 invalidates and 500 does not.
- [x] Real-data comparison on c2: list_flavors 1205/508 -> 503/14 ms (wall/CPU), visibility 833/429 -> 460/10 ms, composer-options 3.55 -> 2.97 s with logins 5 -> 0; results identical to the SDK path for 295 flavors.
- [x] Architecture note and changelog.
- [x] Release 1.44.1 and roll out to c1, c2, c3 one at a time.
- [x] Decided: the follow-up below is done (see `parallelize-flavor-capacity-reads`, `overlap-flavor-capacity-facts`); archived with them.
- [x] Follow-up, shipped in other changes: shape `allocation_candidates` and inventory reads run concurrently (up to 16 workers, 1.44.2/1.46.x) and the Nova facts overlap them.

## Rollout evidence (2026-12-13 UTC)

- Tag `1.44.1` -> `9fc9cd089`; push CI, tag Docker Build & Push and Helm Chart Release succeeded; api `sha256:45885a31...`, frontend `sha256:4477c7da...`, worker `sha256:eea75ea9...`; `latest` equals `1.44.1`, revision label `9fc9cd089`, Helm version/appVersion `1.44.1`. No migration.
- Production was already on 1.44.0 (rolled out by another operator with Lumen 0.6.33); this rollout changed only the three Afterglow containers per controller (census before/after).
- Recovery point `/etc/kolla/afterglow-release-backups/1.44.1-20261213T133206Z` (previous pin `zzzz-afterglow-1.44.0.yml.prev`, census, per-controller logs). Its `kolla-inputs.tar.gz` is 26 KB because it archives only `globals.yml`, `globals.d` and `multinode`.
- `kolla-ansible reconfigure --limit <host> --tags afterglow --skip-tags haproxy -e afterglow_start_restart=true`, one controller at a time: rc 0, failed 0, changed 5 each. Each controller healthy with restarts 0 and zero ERROR/CRITICAL/Traceback lines before the next; HAProxy backends UP; public `/api/v1/health` 200.

## Production latency after rollout (access-log `duration_ms`, first minutes)

| endpoint | p50 before (c2) | p50 after (c1 / c2 / c3) |
|---|---|---|
| `/api/v1/flavors` | 3.9 s | 2.5 s / 2.7 s / 2.5 s |
| `/api/v1/flavors/composer-options` | 5.5 s | 4.7 s / 5.2 s / - |
| `/api/v1/flavors/compositions` | 6.8 s | 4.1 s / 4.5 s / - |

The container reproduction predicted a larger gain for composer-options (3.55 s -> 2.97 s): production requests also pay a per-request user-token login and the sequential Placement `allocation_candidates` calls, which this change does not touch. The fast path is active in production (295 flavors, no `flavors_links`, CPU 13 ms / 8 ms).
