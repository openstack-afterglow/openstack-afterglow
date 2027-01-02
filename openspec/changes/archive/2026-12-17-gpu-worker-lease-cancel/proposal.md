# GPU reservation/resident worker stops on lease loss (1.55.2)

## Why
Resident `GPU_CLUSTER_1080Ti_x2` stayed `starting` from before 08:04 until a backend restart at 08:57 UTC on 2026-12-17. Controller logs show `GPU resident worker failed` every 30 s (166 times on controller 3 today; also on controller 2 since 03:07), each with `DispatcherUnavailable` raised from `checkpoint` in `run_native(conn.close)` inside `_resident_connection`. When the role's lease is revoked, `_run_role` cancels the loop; the fenced close in the connection context manager's `finally` raised `DispatcherUnavailable` over the `CancelledError`, `resident_tick` caught it as an ordinary failure, and the loop never ended, so `_run_role` waited forever and the role was never reassigned. With no probe running, a status once set to `starting` (probe/revoke SSH failure) could not return to `ready`.

## What changes
- `_resident_connection` and `_reservation_connection` use `open_connection` and the unfenced `close_connection`.
- `scheduler_loop`, `scheduler_tick`, `resident_tick` and `_revoke` re-raise `DispatcherUnavailable`, ending the role so the dispatcher reassigns it.
- Regression tests fail on the previous code (5 failed) and pass with the fix.
