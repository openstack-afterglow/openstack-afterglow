# Checklist

- [x] Add the override file, validate it with `promtool check config` from the production Prometheus image, and add render tests.
- [x] Document prerequisites, apply order, verification and rollback; update `ARCHITECTURE.md` and `CHANGELOG.md`.
- [ ] Approved change window: set `sd_token` and `afterglow_monitoring_sd_token`, reconfigure `afterglow` and `prometheus`, verify a registered GPU guest's `DCGM_FI_DEV_GPU_UTIL{instance_id}` series.
