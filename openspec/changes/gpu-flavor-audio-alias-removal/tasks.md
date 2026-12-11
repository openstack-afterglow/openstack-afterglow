# Tasks

- [x] Reproduce read-only on production: audio alias flavors cannot hold a second single-GPU VM on one host; GPU-only flavor can; guests see exactly one GPU.
- [x] Survey all twelve compute hosts: driver of every IOMMU group-mate of every NVIDIA function, kernel command line, runtime `driver_override` (survey result in the proposal).
- [x] `gpu_group_preflight.py` in the Kolla role: Nova-approved GPUs, IOMMU group members, host-driver check, boot `vfio-pci.ids` persistence check, per-host and per-model JSON, exit code 3 when not ready.
- [x] Opt-in role task `gpu_group_preflight` wired into `host-bootstrap.yml` (read-only, runs under `--check`), installer file list and README runbook.
- [x] `gpu_flavor_audio_alias.py` (Kolla role files): plan, apply with backup and read-back, restore; all-hosts gate with stale-report refusal; managed flavors reported, never edited.
- [x] Unit tests for both helpers (fixture sysfs trees, fake `openstack` runner) and contract assertions; mutation-checked (14 mutations of the gate conditions, all caught; bytecode caching disabled for the run).
- [x] Run the preflight task on all twelve production hosts (`failed=0 changed=0`) and the planner as a dry run.
- [x] Docs: `deploy/kolla/README.md`, `ARCHITECTURE.md` (restamp), `CHANGELOG.md`.
- [x] `npm run test:gate`, commit and push to `dev` (`b67ef7fc`; `--models` allow-list follow-up in the next commit).
- [x] Root causes of the two creation failures found (below) and the 15-creation test repeated: 15/15.
- [x] Production flavor change limited to the models whose creation was verified (`10de:1b06`, `10de:2487`): preflight refreshed (12 hosts, `failed=0 changed=0`), `apply --models 10de:1b06 10de:2487` updated 11 manual flavors (1080 Ti x1/x2: 7, RTX 3060 x1/x2: 4) after writing the backup, read-back matched, re-plan shows no `would_update`. Real VMs from the edited flavors `gpu.1080ti_4c_8g`, `gpu.1080tix2_8c_16g`, `gpu.3060_8c_16g` and `gpu.3060x2_8c_32g` (scheduler-chosen hosts) all passed: one or two function-0 hostdevs, matching VGA count, no audio function, `nvidia-smi` lists every GPU.
- [ ] Administrator saves the flavor-automation profile without audio entries so reconciliation publishes GPU-only managed flavors (62 managed flavors of the two verified models).
- [ ] TITAN X (`10de:1b00`, compute9) creation test: 0/15, nothing applied. compute9 has one free TITAN X (`0000:03:00.0`); every attempt (15 sequential, flavor with only `TITAN-X:1`, each waited for the GPU to be `available` in the Nova database) failed with `PCI device 0000:03:00.1 is in use by driver QEMU, domain instance-00001400`. That domain is the running user VM `789` (flavor `gpu.titan_8c_32g`, created 2026-10-28), which holds GPU `04:00.0` and the audio function `03:00.1` of the other card, so the free GPU is stranded. The failures come from this live conflict, not from the GPU-only flavor. A fleet-wide read-only query of the Nova database found 11 instances holding NVIDIA devices and exactly one cross-card pairing (`789`). Removing the audio alias from a flavor does not change a running VM's devices; the VM has to be recreated (stop/start keeps the same devices). Repeat the 15-creation test and then edit the TITAN X flavors after `789` has been recreated.
- [ ] RTX 2000 Ada (`10de:28b0`, compute1 and compute2) creation test not possible: all four GPUs are held by running user VMs (each GPU paired with its own audio function), so no GPU is free. Repeat the test when one is free; the flavors stay unchanged until then.
- [ ] Not ready, left unchanged: RTX 3090 Ti (`10de:2203`, compute5), RTX 3090 (`10de:2204`, compute11 and 13), RTX 3060 LHR (`10de:2504`, compute10), RTX 4090 (`10de:2684`, compute6) need the IOMMU play and a reboot first.

Rollback of the manual flavors: `gpu_flavor_audio_alias.py restore --backup /etc/kolla/afterglow-release-backups/gpu-alias-20261209/flavors.json` on the deploy host.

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

Creation tests with temporary no-audio flavors on dms-compute3, 8 and 12 (strict, no retry): run 1 13/15 (`No valid host` on compute8 and `Claim pci failed` on compute3); staggered rerun 12/15 (compute12 card `04:00.0` twice, compute8 `Claim pci failed` once); after the causes below were handled, 15/15 with waves at least two minutes apart (every card of compute3, 8 and 12 was used; every guest saw one GPU and no audio function and `nvidia-smi` worked).

Cause 1, compute12 card `0000:04:00.0`: it worked for two VMs at 16:28 and 16:31 UTC, then every guest that loaded the NVIDIA driver was paused by QEMU (`vfio_err_notifier_handler ... Unrecoverable error`) with an AER completion timeout on root port `00:03.0`, nine times in a row. The QEMU command lines of a passing and a failing VM were identical. Function-level reset, keeping the device out of runtime suspend and the lack of any AER status on the endpoint did not change it; the host kernel refuses a single-function bus reset because `04:00.1` shares the bus. A reboot of the (empty) host recovered the card: two VMs passed on `04:00.0`, no AER event, and later waves used both cards. The GPU was therefore wedged, not misconfigured; the trigger that wedged it is not known.

Cause 2, compute8 `Claim pci failed`: with debug logging, the failing claim showed `Dropped 2 device(s) due to mismatched PCI attribute(s)` and the periodic `Final resource view` showed `used_vcpus=0` but the GPU pool at `count=0` for about two minutes after the VMs were deleted. The Nova database released a GPU 6-12 s after a normal deletion (6 of 6 rounds). When the deletion started shortly before the periodic `update_available_resource` audit, so that it finished while the audit ran, the pool was left allocated in 2 of 5 rounds; deletions that started at the audit or well away from it never failed (0 of 6). The scheduler and Placement already considered the GPU free, so a request in that window is placed on the host and fails there, and with a forced host it ends in `ERROR`. It heals on its own, and is unrelated to the audio alias.
