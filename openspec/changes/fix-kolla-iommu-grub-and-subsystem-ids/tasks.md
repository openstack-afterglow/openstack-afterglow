# Tasks

- [x] Reproduce the defects read-only on the compute hosts (GRUB variable placement, modprobe/cmdline merge order, subsystem IDs).
- [x] Subsystem-qualified ids and collision check in `discover_gpu_pci_functions.py`.
- [x] `update_grub_cmdline.py` and the play using it; legacy modprobe.d cleanup; RedHat stale-id removal.
- [x] Tests for the helpers and the modprobe patterns, plus contract assertions; mutation-checked.
- [x] `--check --diff` preview of the fixed play on all twelve compute hosts (no changes made).
- [ ] Release 1.35.1 and roll the operator package out.
- [ ] Enable `afterglow_iommu_enabled` per host and reboot (separate owner decision; not part of this release).
