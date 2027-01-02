## Why

Production composer-options requests (UTC 12-17 02:21-02:22, 1.53.1) ran with `ms_capacity_wait` 0, so `ms_evaluate` was
`ms_pool` + `ms_quota` in every row (for example 659 = 544 + 95 and 1218 = 936 + 232). The compute quota is a Nova read keyed
only by the project; it needs nothing from the pool snapshot, but `evaluate_project_flavors` read it after the snapshot
(and after the optional GPU reservation overlay), so the quota read sat on the critical path.

## What changes

`evaluate_project_flavors` starts the quota read as a task next to the capacity task, before the pool snapshot is read, and
awaits it where the serial read was. The task never raises: a failed lookup returns `compute_error=True` and blocks every flavor
exactly as before (`compute_quota_unavailable`). A failed or cancelled evaluation cancels the task. The request log keeps
`ms_quota` (now the wait) and adds `ms_quota_read` (the read itself).

## Impact

No API, database or setting change. Verdicts are identical: the same quota, the same failure handling, the same blockers.
Saving is the quota read time (about 95-230 ms in the logged requests; 143 -> 97 ms median for pool + quota in a c2 container on
an unmanaged project).
