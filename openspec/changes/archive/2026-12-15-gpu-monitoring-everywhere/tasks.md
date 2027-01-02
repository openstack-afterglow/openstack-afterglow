# Tasks

- [x] Merge order and `Merge-Type` header for managed cloud-config, verified against cloud-init's merger code
- [x] Admin create exporter security groups; MCP create installer and group IDs
- [x] `gpu-monitoring-security-groups` reconciliation role; SD GPU detection by flavor specs
- [x] Installer command set (`afterglow-gpu`) with update/reinstall/register/self-update and tests
- [x] Docs: in-app Nova guide (ko + 8 translations), user guide, instances API, ARCHITECTURE
- [x] Release 1.51.0, rollout, verify the role and SD on production

## Rollout evidence (2026-12-15 UTC)

- Tag `1.51.0` -> `59df521f`; exact-SHA CI and tag Docker/Helm green; api `sha256:3282f2d6…`, frontend `sha256:94dbb100…`, worker `sha256:7a631d8f…`.
- Recovery point `1.51.0-20261215T155035Z`; pin `zzzz-afterglow-1.51.0.yml`; pull and control reconfigure rc 0; all three controllers run backend `3282f2d6…`.
- Role `gpu-monitoring-security-groups` (controller 2 lease) attached `node_exporter,dcgm_exporter` to 4 GPU servers in its first pass; no attach failures logged.
- `https://cloud.dmslab.re.kr/install-gpu-monitoring.sh` is byte-identical to the 1.51.0 installer (self-update source).
- Prometheus `dcgm-exporter-afterglow-sd` up: 4090, ksisem0811, 3060x2, GPU_CLUSTER_1080Ti_x2, 123. Down (no exporter in guest, owner action): PCY, MInGyu test, violet-mirror-023b0a, jisu_model, which; tenant-only 789, jun_hyun; public-only DMSLab-paper; shelved choin, transcription.
- Not observed: `afterglow-gpu update` on a real GPU guest; a new reservation VM booting end to end on 1.51.0.
