# Tasks

- [x] Regression test: transient Nova failure keeps the resident state
- [x] Synchronize versions to 1.41.0, CHANGELOG, ARCHITECTURE
- [x] Exact-SHA CI, tag, GitHub Release, images and Helm
- [x] Kolla rollout: recovery point, migrations 117 and 118, pin, compute and control reconfigure
- [x] Recreate `GPU_CLUSTER_1080Ti_x2` (managed) and verify a real booking SSH login

## Rollout evidence (2026-12-12 UTC)

- Tag `1.41.0` -> `8a1ee7ca`; exact-SHA CI (Docker Build & Push x2, Claude Code Review) and tag Docker/Helm workflows succeeded. Images: api `sha256:185b61b7…`, frontend `sha256:043b426e…`, worker `sha256:15b3f37b…` (`latest` equal); Helm chart 1.41.0/appVersion 1.41.0.
- Recovery point `/etc/kolla/afterglow-release-backups/1.41.0-20261212T121936Z` (DB dump 122 tables, kolla inputs, previous pin `zzzz-afterglow-1.40.1.yml`, census).
- Migrations 117 and 118 applied with manifest checksums verified (backfilled `ssh_user` for the one existing resident); pin `zzzz-afterglow-1.41.0.yml`; pull rc 0; compute reconfigure rc 2 (only the known `dms-compute1` hacluster task); control `--tags afterglow --skip-tags haproxy` rc 0. Backend/frontend/worker on dms-controller1-3 run the new digests, healthy, schema verify rc 0.
- Root cause of the reported Error: 2026-12-11 18:00-18:05 UTC Keystone outage; the 1.40.1 worker marked the ACTIVE VM `gpu_resident_instance_missing` at 18:01:05.
- Removed the stale resident through the UI (VM `23eb3396` deleted), re-added `GPU_CLUSTER_1080Ti_x2` (managed, private_provider, `gpu.gtx-1080tix2_16c_96g`, ubuntu 24.04 nvidia v3 postboot, 1000 GB). It reached `ready` at 172.30.104.85 in about two minutes with the management SSH probe and stored host key.
- Booking `6fd2451b` (23:00 KST, throwaway key): at start it became `active`; `ssh pieroot@172.30.104.85` succeeded (uid 1002, both GTX 1080 Ti visible, no sudo). After "end now" the reservation completed, resources released 30 s later and the same key got `Permission denied (publickey)`. Throwaway key deleted.
