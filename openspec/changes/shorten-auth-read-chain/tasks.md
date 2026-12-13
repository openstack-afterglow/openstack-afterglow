## Implementation Tasks

- [x] Measure unloaded and loaded authentication reads, executor wait versus execution, CPU per call and Keystone throughput scaling (1-8 client processes).
- [x] `authority_warm` with a per-worker in-flight guard, a process-wide cap, subset-of-ordered-reads invariant and no caller-chosen project.
- [x] `ms_auth_warm`, `ms_native_wait`, `ms_native_exec` in the request log line.
- [x] Tests: same reads and results as the ordered pass alone, overlap, failures re-read and reported unchanged, no sharing across operations, blank identifiers and saturation, guard unwinding, wait/exec recording. Seven mutations caught.
- [x] Architecture note and changelog.
- [ ] Release 1.44.4 and roll out c1, c2, c3.
- [ ] Compare production `ms_auth` for isolated requests (`/announcements/unread-count`) before and after, and read `ms_native_wait` against `ms_native_exec`.
- [ ] Decide on computing `is_domain_manager` only where needed (security policy; see proposal).
