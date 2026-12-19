## Why

On the DMS Lab cluster every OpenStack and Afterglow service used ProxySQL hostgroup 0, whose single writer is `dms-controller3`. That node carried ~290 of ~340 DB threads while c1/c2 idled. When c3 was blocked or restarted, every service failed over at once, and a poisoned startup left containers broken (see the 2026-12-10 incident).

## What changes

- `deploy/kolla/config/proxysql/proxysql_run.sh`: operator override of Kolla's start script with a fail-safe post-processor over the merged `/etc/proxysql.cnf`. It adds Galera writer groups 20 (c1) and 30 (c2) over the same three nodes and moves the listed services' users and schema rules there. Each service keeps exactly one writer; any unexpected layout leaves the stock config untouched.
- `backend/tests/test_proxysql_writer_affinity.py` covers the routing contract, fail-safe behavior and Jinja neutrality.
- `deploy/kolla/README.md` and `ARCHITECTURE.md` document the design, install path, rollback and verification.

## Non-goals

- No Kolla variable, image, or MariaDB change; no ProxySQL restart is required to adopt the layout (it is applied additively through the admin port and persisted by the override for the next start).
- Keystone, Nova, Placement, Glance, Barbican, Heat, Trove, Horizon, Masakari and Palimpsest stay on their existing hostgroups.
