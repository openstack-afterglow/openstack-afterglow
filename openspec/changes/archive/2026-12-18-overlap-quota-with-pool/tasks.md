## Implementation Tasks

- [x] Start the quota read as a task before the pool snapshot; await it where the serial read was; cancel it on failure.
- [x] Tests (`tests/test_flavor_evaluation_overlap.py`): the quota is read while the pool snapshot is pending, a quota failure still blocks every flavor with `compute_quota_unavailable`, a failed evaluation cancels the quota read. The serial code fails two of them.
- [x] Container measurement (c2, 10 alternating runs after warm-up, unmanaged project): pool + quota median 143 -> 97 ms. No managed-domain project snapshot succeeded from the harness, so the managed-domain saving rests on the logged `ms_quota` (95-232 ms).
- [x] Architecture note and changelog.
- [x] Release by the release owner, roll out c1, c2, c3, and check that `ms_evaluate` on composer-options requests is about `max(ms_pool, ms_quota_read)` instead of their sum.
  Evidence: Released in 1.55.3 (rolled out by the release owner, verified: digests, 0 errors, health 5/5). c2/c3 containers on 1.55.3 (admin connection, one request at a time, real project and server; not a user request): create path median 505-606 ms handler time (first run 1,128-1,168 ms, of which cold `ms_directory` 531-618 ms), resize path median 615-653 ms. `ms_quota` (the wait) median 0 ms, `ms_quota_read` 90-121 ms hidden under `ms_pool` 350-398 ms, `ms_evaluate` 373-444 ms = `ms_pool` + about 20 ms instead of `ms_pool + ms_quota`.
