## Why

During the 2026-12-10 MariaDB/ProxySQL incident, nova_api, neutron_server, cinder_api and placement_api started while the database was unreachable. Kolla's uWSGI template has no `need-app`, so their workers answered HTTP 500 forever and nothing restarted them. The same investigation showed memcached entries written with TTL 0 (one node held 735K stale items at 92% of 1 GiB) and Prometheus retention limited to a single 30GB size cap that deletes the whole oldest block at once.

## What changes

- `globals.yml` sets `service_uwsgi_config_env` so every Kolla uWSGI ini gets `need-app = true`; a systemd drop-in (`deploy/kolla/config/systemd/10-afterglow-need-app-retry.conf`) removes the start limit so the restart loop never gives up.
- `[cache] backend_expiration_time = 86400` in the keystone, nova-api, nova-metadata and placement-api override files.
- `prometheus_cmdline_extras` gains `--storage.tsdb.retention.time=90d` and `--storage.tsdb.retention.size=150GB`.
- `deploy/kolla/README.md` and `ARCHITECTURE.md` document design, install paths, rollback and verification.

## Non-goals

- Glance (sets its own uWSGI env) and non-API components keep their current settings.
- No change to HAProxy health checks, MariaDB, or Prometheus data.
