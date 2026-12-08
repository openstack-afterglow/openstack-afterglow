# Checklist

- [x] Add the override file, validate it with `promtool check config` from the production Prometheus image, and add render tests.
- [x] Document prerequisites, apply order, verification and rollback; update `ARCHITECTURE.md` and `CHANGELOG.md`.
- [x] Approved change window (2026-12-06): token set, `afterglow` and `prometheus` reconfigured, registered GPU guest series verified (see evidence).

## Production rollout evidence (2026-12-06)

- Backup `/etc/kolla/afterglow-release-backups/dcgm-http-sd-20261206T111043Z` (`afterglow.conf`, `secrets.yml`, `prometheus.yml.d`). A 64-character random token was generated on the deployment host and written to `[monitoring] sd_token` and `afterglow_monitoring_sd_token`; it was never printed or committed.
- `kolla-ansible reconfigure --limit control --tags afterglow --skip-tags haproxy` rc 0 (all three controllers, stock inventory; `dms-compute5` was reachable again). The SD endpoint through `172.30.0.253:8020` returned 200 with the token (74 groups: 60 node_exporter, 14 dcgm_exporter) and 401 for a wrong token.
- `reconfigure --tags prometheus --check --diff` showed a single hunk adding `dcgm-exporter-afterglow-sd` to `prometheus.yml` on each controller; the real run rc 0, `prometheus_server` restarted on all three.
- Prometheus lists pool `dcgm-exporter-afterglow-sd` with 14 active targets, all `down` except the test guest: other tenants' GPU guests have no exporter or sit on unreachable tenant networks (`10.0.x.x`, floating IPs). No alert rule files are configured, so nothing fires on them.
- A `gpu.gtx-1080tix1_1c_2g` guest installed from the production URL with `--unattended --afterglow-url`, registered, and appeared as `up{job="dcgm_exporter",service="dcgm-exporter"} = 1` with `DCGM_FI_DEV_GPU_UTIL_RATIO` samples; the backend's own `gpu_util` expression evaluated against production Prometheus returned a value for the instance. Guest, keypair, security group and Redis registration were removed.
- The existing `dcgm-exporter-internal/external` jobs were left untouched.
