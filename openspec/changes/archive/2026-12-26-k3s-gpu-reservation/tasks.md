- [x] Add immutable SQL and bootstrap/verify support.
- [x] Implement single-use admission, reconciliation, and shared direct-create accounting.
- [x] Verify HTTP contract, fail-closed behavior, SQL upgrade and parallel callers on MariaDB.
- [x] Document rollout/recovery and stamp architecture.

## Evidence

- MariaDB 11.4 (test profile, disposable DB), 8 passed: SQL 143 upgrade and ORM-first bootstrap, exclusive contention across projects and the direct-create writer, globally single-use key, multi-GPU quota, and conversion only when Nova/Placement evidence agrees. Nova and Placement were stubbed by the tests.
- Focused REST, quota, compute, MCP and Palimpsest regressions: 490 passed.
- Backend lint and both working/staged architecture checks passed. No live OpenStack or production deployment was exercised.
