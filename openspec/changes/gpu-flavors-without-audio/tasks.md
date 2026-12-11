# Tasks

- [x] Confirm GPU-only Nova alias examples and document the host VFIO/IOMMU caveat.
- [x] Reject audio companion aliases on new managed GPU policy writes while retaining stored-policy readability.
- [x] Hide unselected audio aliases from new GUI profiles and keep selected legacy audio aliases removable.
- [x] Update tests for GPU-only profile generation and audio-companion rejection.
- [x] Update user, deployment, and architecture documentation.
- [ ] Run focused backend/frontend tests, typecheck, and architecture freshness checks.
- [x] Extend the Kolla installer with a marker-owned import in `kolla-host.yml` so `bootstrap-servers` executes a compute-only IOMMU playbook.
- [x] Auto-detect Intel/AMD, resolve Nova-approved GPU slots, bind same-slot PCI function IDs at next boot, and rebuild initramfs without rebooting.
- [x] Add package/installer/Ansible contract tests and update Kolla, deployment, and architecture documentation.
