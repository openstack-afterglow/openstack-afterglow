## Implementation Tasks

- [x] Measure serialization of the composer response (8-14 ms): not the gap.
- [x] `request_phases` module, middleware collection, `log_request` fields.
- [x] Instrument auth, connection, composer-options and the eligibility/capacity stages.
- [x] Tests: accumulation, cap, propagation through tasks and threads, no leakage between requests, failed handler, real filter and JSON formatter keep the fields.
- [x] Architecture note and changelog.
- [x] Release 1.44.3 (tag `1.44.3` -> `2ed77b40c`; api `sha256:3f9f7c76...`, frontend `sha256:fe5d2e5a...`, worker `sha256:1e821a8f...`) and roll out c1, c2, c3 one at a time, each verified (healthy, restarts 0, zero ERROR lines, HAProxy UP, public health 5/5). Recovery point `/etc/kolla/afterglow-release-backups/1.44.3-20261213T154720Z`.
- [x] On the first real composer-options request, read `ms_*` from the log line and name where the gap goes (see below); the next change is `overlap-flavor-capacity-facts`.

## First production data (15 minutes after the rollout, 3 controllers, 106 authenticated requests)

| field | p50 | p90 | max |
|---|---|---|---|
| `ms_auth` | 1,394 ms | 3,463 ms | 12,566 ms |
| `ms_conn` | 1 ms | 1 ms | 8 ms |
| `duration_ms` | 1,978 ms | 4,069 ms | 16,611 ms |
| `duration_ms - ms_auth - ms_conn` | 530 ms | 1,203 ms | 15,526 ms |

Authentication is the dominant cost of nearly every authenticated route: for example `/networks/floating-ips` spends 2,861 ms of 3,366 ms in `get_token_info`, and the trivial `/announcements/unread-count` spends 1,100 ms of 1,115 ms. Connection construction is negligible. This explains the stable gap of about 2 s between the container reproduction of composer-options and production, and it means composer-options cannot get under 3 s from the evaluation code alone (1.0-1.7 s) plus a 1.4 s median authentication.

No `composer-options` request had reached production yet, so its own `ms_resize`, `ms_options` and residual are still to be read.

## First two production composer-options requests (UTC 2026-12-14 02:55 and 02:58, 1.44.4)

| | total | `ms_auth` | `ms_options` | `ms_evaluate` | `ms_capacity_read` | `ms_capacity_wait` | `ms_pool` | `ms_directory` |
|---|---|---|---|---|---|---|---|---|
| c1 | 2,739 | 746 | 1,972 | 1,618 | 1,488 | 1,192 | 296 | 322 |
| c2 | 4,718 | 2,348 | 2,339 | 1,923 | 1,669 | 676 | 985 | 385 |

Total is `ms_auth` plus `ms_options`; every other stage (`resize`, `policy`, `state`, `probes`) is under 15 ms together. Host capacity (1.5-1.7 s) is the largest block and sits on the critical path (`ms_capacity_wait` 0.7-1.2 s after the pool and quota reads finished). The second request ran under contention (`ms_auth` 2.3 s, `ms_pool` 985 ms).
