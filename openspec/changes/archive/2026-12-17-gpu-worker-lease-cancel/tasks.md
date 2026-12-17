# Tasks

- [x] Unfenced close and lease-loss propagation with regression tests
- [x] Release 1.55.2, roll out, confirm no `GPU resident worker failed` loop

## Evidence (2026-12-17 UTC)

- Before: controller 3 logged `GPU resident worker failed` every 30 s until the 08:57 restart (166 today), controller 2 from 03:07; each `DispatcherUnavailable` from `checkpoint` in `run_native(conn.close)` of `_resident_connection`. After the 08:57 restart the resident returned to `ready` (updated 08:58:22).
- Regression tests: 5 fail on the previous code, 5 pass with the fix; `npm run test:gate` passed.
- 1.55.2 rollout: recovery point `1.55.2-20261217T093850Z`; pull and control reconfigure rc 0; backend `9472e903…` on all three controllers; 0 `GPU resident worker failed` / `Background role stopped` lines in the 20 minutes after rollout.
- Fresh-VM installer test on a freed GTX 1080 Ti (compute8, `ubuntu:24.04-server`, created directly in Nova without Afterglow cloud-init): `curl -sfL https://cloud.dmslab.re.kr/install-gpu-monitoring.sh | sudo sh -s - install` installed nvidia-driver-470 (loaded without reboot), DCGM 4, kept `afterglow-gpu`, registered; the reconciliation role had attached `node_exporter`/`dcgm_exporter`; Prometheus target `up`. Then `| sudo sh -s - update --yes --reboot` installed nvidia-driver-555, rebooted, `afterglow-gpu-resume` finished (state dir removed), DCGM upgraded, re-registered.
- Not done in this session: post-rollout resident status read and test VM cleanup (lab network route from the operator workstation dropped).
