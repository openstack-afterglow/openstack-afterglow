## Implementation Tasks

- [x] Start the quota read as a task before the pool snapshot; await it where the serial read was; cancel it on failure.
- [x] Tests (`tests/test_flavor_evaluation_overlap.py`): the quota is read while the pool snapshot is pending, a quota failure still blocks every flavor with `compute_quota_unavailable`, a failed evaluation cancels the quota read. The serial code fails two of them.
- [x] Container measurement (c2, 10 alternating runs after warm-up, unmanaged project): pool + quota median 143 -> 97 ms. No managed-domain project snapshot succeeded from the harness, so the managed-domain saving rests on the logged `ms_quota` (95-232 ms).
- [x] Architecture note and changelog.
- [ ] Release by the release owner, roll out c1, c2, c3, and check that `ms_evaluate` on composer-options requests is about `max(ms_pool, ms_quota_read)` instead of their sum.
