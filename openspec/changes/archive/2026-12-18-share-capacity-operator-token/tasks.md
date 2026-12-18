## Implementation Tasks

- [x] Count `capacity_session` per controller and worker: 8 of 15 composer requests, at most one per worker; no discard warnings in the available logs (the 1.51.0 containers; older container logs were replaced by the rollout).
- [x] Operator session on the shared service token.
- [x] Test: the operator connection is requested with `shared_token=True`; a mutation that drops it is caught. Fakes of `get_admin_project_connection` accept the option.
- [x] Container measurement (c2, 8 alternating runs, session cleared before each, service token warm): first evaluation median 817 -> 414 ms, `capacity_session` 389 -> 19 ms, identical verdicts for 295 flavors.
- [x] Architecture note and changelog.
- [x] Release, roll out c1, c2, c3 one at a time, and check that `ms_capacity_session` is near 0 on the first composer request of each worker.
  Evidence: Released and rolled out (1.53.1 onward, now 1.55.3). c2/c3 containers on 1.55.3 (admin connection, one request at a time, real project and server; not a user request): create path median 505-606 ms handler time (first run 1,128-1,168 ms, of which cold `ms_directory` 531-618 ms), resize path median 615-653 ms. `ms_capacity_session` of the first evaluation in a fresh process 17-21 ms (was 379-447 ms in the 12-15 requests), 0 afterwards. Rolled out together with the other operator's rollout, not one controller at a time.
