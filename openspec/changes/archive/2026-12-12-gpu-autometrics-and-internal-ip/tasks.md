# Tasks

- [x] Canonical installer in GPU cloud-init; Dockerfile copies; tests
- [x] Migration 119 fixed_ip, access `internal_ip`, panel, tests
- [x] Docs, ARCHITECTURE, CHANGELOG, version 1.42.0
- [x] 1.42.1: optional FB_RESERVED in VRAM PromQL (API + dashboards)
- [x] Release, rollout (migration 119, scrape_cidr), verify GPU metrics and internal IP on prod

## Rollout evidence (2026-12-12 UTC)

- 1.42.0 tag `9b945c08`, 1.42.1 tag `73eb7e69`; exact-SHA CI and tag Docker/Helm workflows green. 1.42.1 images: api `sha256:a49e1c42…`, frontend `sha256:934f3709…`, worker `sha256:c4718b91…`.
- Recovery points `1.42.0-20261212T153851Z` and `1.42.1-20261212T161217Z`; migration 119 applied (checksum verified); production `[monitoring] scrape_cidr = "172.30.0.0/24"` (previous config saved in the 1.42.0 recovery point); pins `zzzz-afterglow-1.42.0.yml` then `zzzz-afterglow-1.42.1.yml`; pull and control reconfigure rc 0 both times; compute reconfigure skipped (controller containers only).
- Existing resident VM `a2c7f4f1` got `node_exporter`/`dcgm_exporter` SGs (tcp 9100/9400 from 172.30.0.0/24); Prometheus `dcgm-exporter-afterglow-sd` target `172.30.104.85:9400` became `up`; the new gpu_mem PromQL returns a value on prod Prometheus; the UI lane shows GPU 0% and VRAM 0%.
- After the 1.42.0 reconfigure the gpu-reservations role on dms-controller1 ran under a revoked lease (DispatcherUnavailable every tick); `docker restart afterglow_backend` on c1 restored it; after the 1.42.1 reconfigure no failures.
- Resident `fixed_ip` populated (172.30.104.85); a scheduled booking showed "내부 IP (NIC) 172.30.104.85" in the access panel and was cancelled.
- Not observed: a brand-new GPU VM running the embedded installer end to end (driver install + reboot).
