## Implementation Tasks

- [x] Measure serialization of the composer response (8-14 ms): not the gap.
- [x] `request_phases` module, middleware collection, `log_request` fields.
- [x] Instrument auth, connection, composer-options and the eligibility/capacity stages.
- [x] Tests: accumulation, cap, propagation through tasks and threads, no leakage between requests, failed handler, real filter and JSON formatter keep the fields.
- [x] Architecture note and changelog.
- [x] Release 1.44.3 (tag `1.44.3` -> `2ed77b40c`; api `sha256:3f9f7c76...`, frontend `sha256:fe5d2e5a...`, worker `sha256:1e821a8f...`) and roll out c1, c2, c3 one at a time, each verified (healthy, restarts 0, zero ERROR lines, HAProxy UP, public health 5/5). Recovery point `/etc/kolla/afterglow-release-backups/1.44.3-20261213T154720Z`.
- [ ] On the first real composer-options request, read `ms_*` from the log line and name where the 2 s gap goes; decide the next change from that (the `_HostFacts` parallelization only if the numbers call for it).

## First production data (15 minutes after the rollout, 3 controllers, 106 authenticated requests)

| field | p50 | p90 | max |
|---|---|---|---|
| `ms_auth` | 1,394 ms | 3,463 ms | 12,566 ms |
| `ms_conn` | 1 ms | 1 ms | 8 ms |
| `duration_ms` | 1,978 ms | 4,069 ms | 16,611 ms |
| `duration_ms - ms_auth - ms_conn` | 530 ms | 1,203 ms | 15,526 ms |

Authentication is the dominant cost of nearly every authenticated route: for example `/networks/floating-ips` spends 2,861 ms of 3,366 ms in `get_token_info`, and the trivial `/announcements/unread-count` spends 1,100 ms of 1,115 ms. Connection construction is negligible. This explains the stable gap of about 2 s between the container reproduction of composer-options and production, and it means composer-options cannot get under 3 s from the evaluation code alone (1.0-1.7 s) plus a 1.4 s median authentication.

No `composer-options` request had reached production yet, so its own `ms_resize`, `ms_options` and residual are still to be read.
