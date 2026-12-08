# Fix the Kolla IOMMU play: GRUB variables, stale ids, same-ID cards

## Why

A read-only review of the 1.35.0 play against the real DMS Lab compute hosts found three defects before it was enabled anywhere:

- It only edited `GRUB_CMDLINE_LINUX`, but the operator's existing IOMMU/VFIO arguments live in `GRUB_CMDLINE_LINUX_DEFAULT`. A host with stale ids (dms-compute3, dms-compute9) would end up with two `vfio-pci.ids=` tokens, and the later (stale) one wins on the kernel command line.
- `/etc/modprobe.d/gpu-vfio.conf` on dms-compute9 set a competing `ids=`; kmod passes modprobe.d options first and the command line last.
- dms-compute10 has two RTX 3060 LHR cards with the same vendor/device ID, so ID-only binding was refused even though only one slot is approved.

## What Changes

- `vfio-pci.ids` entries include the subsystem pair; the subsystem tuple resolves the compute10 case. Identical-subsystem collisions still fail closed.
- Debian kernel arguments are computed by a tested helper over both GRUB variables and replace, not append, `vfio-pci.ids`; an existing `...=off` IOMMU argument and unsupported GRUB files are refused.
- Stale `vfio-pci` `ids=` options in other `/etc/modprobe.d` files are disabled with a backup; RedHat `grubby` removes superseded ids.
- Read-only probes run under `--check` so the play can be previewed with `--check --diff`.

Address-based binding (`driver_override` through initramfs or udev) was considered and not used: it adds boot-time code that cannot be verified without rebooting production GPU hosts.
