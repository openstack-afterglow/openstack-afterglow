## Implementation Tasks

- [x] Count `capacity_session` per controller and worker: 8 of 15 composer requests, at most one per worker; no discard warnings in the available logs (the 1.51.0 containers; older container logs were replaced by the rollout).
- [x] Operator session on the shared service token.
- [x] Test: the operator connection is requested with `shared_token=True`; a mutation that drops it is caught. Fakes of `get_admin_project_connection` accept the option.
- [x] Container measurement (c2, 8 alternating runs, session cleared before each, service token warm): first evaluation median 817 -> 414 ms, `capacity_session` 389 -> 19 ms, identical verdicts for 295 flavors.
- [x] Architecture note and changelog.
- [ ] Release, roll out c1, c2, c3 one at a time, and check that `ms_capacity_session` is near 0 on the first composer request of each worker.
