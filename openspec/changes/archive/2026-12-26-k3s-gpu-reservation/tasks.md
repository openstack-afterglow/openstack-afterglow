- [x] Add immutable SQL and bootstrap/verify support.
- [x] Implement single-use admission, reconciliation, and shared direct-create accounting.
- [x] Verify HTTP contract, fail-closed behavior, SQL upgrade and parallel callers on MariaDB.
- [x] Document rollout/recovery and stamp architecture.

## Evidence

- MariaDB 11.4 (test profile, disposable DB), 8 passed: SQL 143 upgrade and ORM-first bootstrap, exclusive contention across projects and the direct-create writer, globally single-use key, multi-GPU quota, and conversion only when Nova/Placement evidence agrees. Nova and Placement were stubbed by the tests.
- Focused REST, quota, compute, MCP and Palimpsest regressions: 490 passed.
- Backend lint and both working/staged architecture checks passed. No live OpenStack or production deployment was exercised.
- Full backend initial run: 18,419 passed, 179 skipped, 9 failed. The two route inventories were updated to classify the internal reservation API and Nova wrapper. The seven guest-script failures were caused by a space in the host's default pytest directory. A no-space worktree-local `--basetemp` rerun including all nine cases, both inventories, and the HTTP tests passed 149; the frontend operation-card rerun passed 12. The full backend suite was not repeated afterward.
- Full frontend Vitest: 9,855 passed (720 files); consumer contract tests: 462 passed, 5 skipped. JS orchestration passed with Python 3.12 on `PATH`.
