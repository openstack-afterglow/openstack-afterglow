## Implementation Tasks

- [x] Profile the authentication chain by Keystone call (c2 container).
- [x] Measure the cold directory read and test whether partial warm-ups or idleness matter.
- [x] Explain the c3 versus c1 `ms_auth` difference (request mix and concurrency, not Keystone speed).
- [x] Implement `main._warm_native_directory` (background task, 30 s bound, result and errors discarded, warning without the exception text) with tests: one read and nothing returned, a failed read is logged without its message and never raised, a hung read stops at the bound, startup registers it as a task and finishes while it hangs. Five mutations caught.
- [x] Architecture note and changelog.
- [ ] Release (by the release owner), roll out, and check `Native directory warmed` / `warmup_ms` in each worker's log and a first composer request with `ms_directory` near 100-160 ms instead of 530-620 ms.
