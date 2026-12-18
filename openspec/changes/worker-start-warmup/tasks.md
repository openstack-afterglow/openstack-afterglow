## Implementation Tasks

- [x] Profile the authentication chain by Keystone call (c2 container).
- [x] Measure the cold directory read and test whether partial warm-ups or idleness matter.
- [x] Explain the c3 versus c1 `ms_auth` difference (request mix and concurrency, not Keystone speed).
- [ ] Decide whether the once-per-deploy saving justifies the worker-start warm-up; if yes, implement it in the lifespan with a bounded, ignored, read-only directory read and a test that an error or timeout never delays readiness.
