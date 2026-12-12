# Tasks

- [x] `_scrape_address` and label rename with tests and docs
- [x] Security groups attached to existing active GPU VMs (2026-12-12 UTC)
- [x] Release 1.42.2, rollout, verify Prometheus targets

## Rollout evidence (2026-12-12 UTC)

- Tag `1.42.2` -> `32d9da83`; CI and tag Docker/Helm green; api `sha256:7323942c…`, frontend `sha256:76a6728a…`, worker `sha256:aa87266a…`.
- Recovery point `1.42.2-20261212T174809Z`; pin `zzzz-afterglow-1.42.2.yml`; pull and control reconfigure rc 0; no `GPU resident worker failed` after restart.
- `node_exporter`/`dcgm_exporter` SGs (tcp 9100/9400 from 172.30.0.0/24) attached to 9 active GPU VMs lacking them (ALL_PERMIT VMs skipped).
- Prometheus DCGM targets up: GPU_CLUSTER_1080Ti_x2, 4090, ksisem0811, 123 (now scraped on 172.30.101.13). Connection refused (no exporter in guest, owner must run the installer): PCY, jisu_model, which, MInGyu test, violet-mirror-023b0a. Unreachable tenant-only addresses: 789, jun_hyun (10.0.x). Public-only: DMSLab-paper (117.16.137.233, timeout). Shelved: choin, transcription.
