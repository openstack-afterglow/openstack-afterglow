## Implementation Tasks

- [x] Design hostgroups 20/30 from observed per-user query counts; keep Nova schemas together.
- [x] Write the fail-safe post-processor and validate it offline in a throwaway ProxySQL container, including a forced-failure run.
- [x] Apply additively on all three live ProxySQL instances, one service batch at a time, with automatic rollback on DB errors (0 observed).
- [x] Persist `proxysql_run.sh` on the deploy host and the three controllers without restarting ProxySQL.
- [x] Add `backend/tests/test_proxysql_writer_affinity.py` (`uv run pytest tests/test_proxysql_writer_affinity.py -q`).
- [x] Update `deploy/kolla/README.md` and `ARCHITECTURE.md`.
- [x] Restart the standby ProxySQL instances (c1, c3): `afterglow_affinity ... applied` logged and runtime identical to the VIP holder; the VIP holder is verified by an offline start simulation instead of a restart (keepalived would move the VIPs). A stale `.palimpsest.before-035` fragment that made c1 route `palimpsest_kolla` to hostgroup 0 was moved out of `users/`.
