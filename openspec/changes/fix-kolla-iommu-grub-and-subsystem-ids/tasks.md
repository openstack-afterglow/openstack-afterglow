# Tasks

- [x] Reproduce the defects read-only on the compute hosts (GRUB variable placement, modprobe/cmdline merge order, subsystem IDs).
- [x] Subsystem-qualified ids and collision check in `discover_gpu_pci_functions.py`.
- [x] `update_grub_cmdline.py` and the play using it; legacy modprobe.d cleanup; RedHat stale-id removal.
- [x] Tests for the helpers and the modprobe patterns, plus contract assertions; mutation-checked.
- [x] `--check --diff` preview of the fixed play on all twelve compute hosts (no changes made): every host `failed=0`; dms-compute3, 8 and 9 drop the stale `vfio-pci.ids` from `GRUB_CMDLINE_LINUX_DEFAULT`, dms-compute9 also has `/etc/modprobe.d/gpu-vfio.conf` commented, and dms-compute10 now resolves to `10de:228e:7377:2000,10de:2504:7377:2000` (slot 03 only).
- [x] Real apply twice in a throwaway privileged Ubuntu 24.04 container with a fake PCI sysfs shaped like dms-compute10, a compute9-style GRUB and two modprobe.d files: run 1 changed GRUB, both modprobe files (with backups), `modules-load.d`, initramfs modules and called `update-grub` and `update-initramfs`; run 2 reported `changed=0` and called neither. The RedHat `grubby`/`dracut` branch was not exercised.
- [ ] Release 1.35.1 and roll the operator package out.
- [ ] Enable `afterglow_iommu_enabled` per host and reboot (separate owner decision; not part of this release).
