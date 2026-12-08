# Tasks

- [x] Reproduce read-only on production: audio alias flavors cannot hold a second single-GPU VM on one host; GPU-only flavor can; guests see exactly one GPU.
- [x] Survey all twelve compute hosts: driver of every IOMMU group-mate of every NVIDIA function, kernel command line, runtime `driver_override` (survey result in the proposal).
- [x] `gpu_group_preflight.py` in the Kolla role: Nova-approved GPUs, IOMMU group members, host-driver check, boot `vfio-pci.ids` persistence check, per-host and per-model JSON, exit code 3 when not ready.
- [x] Opt-in role task `gpu_group_preflight` wired into `host-bootstrap.yml` (read-only, runs under `--check`), installer file list and README runbook.
- [x] `gpu_flavor_audio_alias.py` (Kolla role files): plan, apply with backup and read-back, restore; all-hosts gate with stale-report refusal; managed flavors reported, never edited.
- [x] Unit tests for both helpers (fixture sysfs trees, fake `openstack` runner) and contract assertions; mutation-checked (14 mutations of the gate conditions, all caught; bytecode caching disabled for the run).
- [x] Run the preflight task on all twelve production hosts (`failed=0 changed=0`) and the planner as a dry run.
- [x] Docs: `deploy/kolla/README.md`, `ARCHITECTURE.md` (restamp), `CHANGELOG.md`.
- [ ] `npm run test:gate`, commit and push to `dev`.
- [ ] Production flavor change for ready models only, after the owner confirms the creation evidence and the compute12 `04:00.0` finding below.

## Evidence

Preflight on production, 2026-12-08 (read-only; the dry run listed 244 flavors with an audio alias):

| Model | Hosts | Verdict |
|---|---|---|
| `10de:1b00` TITAN X | compute9 | ready |
| `10de:1b06` GTX 1080 Ti | compute3, compute8 | ready |
| `10de:2487` RTX 3060 | compute12 | ready (see the compute12 note) |
| `10de:28b0` RTX 2000 Ada | compute1, compute2 | ready |
| `10de:2203` RTX 3090 Ti | compute5, compute7 | not ready (compute5 has no boot `vfio-pci.ids`) |
| `10de:2204` RTX 3090 | compute11, compute13 | not ready |
| `10de:2504` RTX 3060 LHR | compute10 | not ready |
| `10de:2684` RTX 4090 | compute6 | not ready |
| `10de:17c2` GTX TITAN X | none | blocked: no host carries it |

Dry-run plan: 120 managed flavors of ready models need an administrator profile save, 27 manual flavors of ready models would be updated, 68 managed and 29 manual flavors are blocked.

Creation tests with temporary no-audio flavors on dms-compute3, 8 and 12 (strict, no retry): first run 13/15 (`No valid host` on compute8 and `Claim pci failed` on compute3, both same-host concurrent requests). Staggered rerun: see the vault entry in the completion report.

compute12 note: a guest that loaded the NVIDIA driver on the RTX 3060 at `0000:04:00.0` was paused by QEMU (`vfio_err_notifier_handler ... Unrecoverable error`) while the host logged an AER completion timeout on root port `00:03.0`. This is a card/slot problem independent of the audio alias and must be understood before relying on compute12's second card.
