## Implementation Tasks

- [x] Profile the authentication chain by Keystone call (c2 container).
- [x] Measure the cold directory read and test whether partial warm-ups or idleness matter.
- [x] Explain the c3 versus c1 `ms_auth` difference (request mix and concurrency, not Keystone speed).
- [x] Implement `main._warm_native_directory` (background task, 30 s bound, result and errors discarded, warning without the exception text) with tests: one read and nothing returned, a failed read is logged without its message and never raised, a hung read stops at the bound, startup registers it as a task and finishes while it hangs. Five mutations caught.
- [x] Architecture note and changelog.
- [x] Released in 1.55.5 by the release owner and rolled out (all three backends on `sha256:eb584b54...`, restarts 0, healthy, 0 ERROR/CRITICAL/Traceback lines since start, UTC 2026-12-18 15:32-15:36). `Native directory warmed` appeared on all six workers about 24 s after container start, `warmup_ms` 1,172 / 1,221 (c1), 1,307 / 1,474 (c2), 1,611 / 1,586 (c3), finished in the background within a second of each other.
- [ ] Check the first composer-options request after this rollout: `ms_directory` near 100-160 ms instead of 530-620 ms (no composer request has arrived since; the request watcher is armed).
