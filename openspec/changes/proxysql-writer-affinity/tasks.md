## Implementation Tasks

- [x] Design hostgroups 20/30 from observed per-user query counts; keep Nova schemas together.
- [x] Write the fail-safe post-processor and validate it offline in a throwaway ProxySQL container, including a forced-failure run.
- [x] Apply additively on all three live ProxySQL instances, one service batch at a time, with automatic rollback on DB errors (0 observed).
- [x] Persist `proxysql_run.sh` on the deploy host and the three controllers without restarting ProxySQL.
- [x] Add `backend/tests/test_proxysql_writer_affinity.py` (`uv run pytest tests/test_proxysql_writer_affinity.py -q`).
- [x] Update `deploy/kolla/README.md` and `ARCHITECTURE.md`.
- [ ] First ProxySQL restart exercises the persisted override; verify `afterglow_affinity ... applied` in `proxysql.log`.
