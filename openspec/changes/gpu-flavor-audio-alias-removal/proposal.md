# Remove audio PCI aliases from production GPU flavors behind a per-host VFIO gate

## Why

Production GPU flavors request the GPU and its HDMI audio function as two independent PCI aliases (for example `GTX-1080ti:1,GP102-audio:1`). Nova claims each alias separately, so the audio function may come from a different physical card than the GPU. Observed on the rolled-out hosts dms-compute12, dms-compute8 and dms-compute3 (2026-12-08):

- Every observed single-GPU VM (three of three) received the GPU of one card and the audio function of the other, so one VM held both IOMMU groups.
- A second single-GPU VM on the same host then failed: `PCI device 0000:02:00.1 is in use by driver QEMU, domain instance-...` (`RescheduledException`, host forced, ERROR).
- With a flavor that requests only the GPU alias, two VMs coexisted on one host, each holding one GPU in its own IOMMU group (`/dev/vfio/54` and `/dev/vfio/55`), and each guest saw exactly one GPU and no audio device.

The backend already follows this conclusion: managed GPU flavors are generated from administrator-approved profiles, policy saves reject audio companions (`flavor_automation_audio_companion_rejected`) and the panel drops audio entries from legacy profiles on save. What production still carries are saved profiles and manual GPU flavors that include audio aliases.

Dropping the audio alias is only safe when VFIO can still open the GPU's IOMMU group without the audio function being passed through, which requires every endpoint in that group to be bound to `vfio-pci` (or unbound) **and to stay that way after a reboot**. A read-only survey of all twelve compute hosts on 2026-12-08 showed this is not true everywhere:

- dms-compute5, 6, 10, 11 and 13 have no `vfio-pci.ids` on the kernel command line. Their GPU and audio functions are bound by a runtime `driver_override` that a reboot removes.
- dms-compute10's second card (`04:00`) has the GPU on `nouveau` and its audio function on `snd_hda_intel`.
- dms-compute3, 8 and 12 booted with `vfio-pci.ids` from the IOMMU play and are ready; that is the only reason the no-audio tests passed there.

A GPU-only flavor on a host where a group-mate still belongs to `snd_hda_intel` fails with `group is not viable`. The change therefore needs an explicit ordering gate instead of a blanket flavor edit.

## What Changes

- **Read-only host preflight.** `gpu_group_preflight.py` (Kolla role, opt-in task `gpu_group_preflight`) reuses the Nova allow-list discovery, finds each approved GPU's IOMMU group and fails a GPU when any endpoint group-mate is bound to a host driver, or is not covered by the `vfio-pci.ids` the host actually booted with. PCI bridges are ignored. It emits a JSON verdict per host and per GPU model (`vendor:product`).
- **Gated flavor tool.** `gpu_flavor_audio_alias.py` (Kolla role files) reads the preflight reports of **all** expected compute hosts and plans the removal of audio aliases per flavor. A model is ready only when every host that carries it is ready; a missing or stale report blocks everything. Manual GPU flavors of ready models can be updated in place with a backup file and read-back, and restored from that backup. Afterglow-managed flavors are never edited in Nova: the plan lists them as requiring an administrator profile save, after which reconciliation publishes GPU-only flavors and retires the old ones without deleting anything.
- Operator documentation states the ordering constraint and the rollback.

Not changed: backend policy, the managed-flavor reconciler and the frontend (already correct); no automatic rebinding of group-mates beyond the existing IOMMU play; no automatic reboot.

## Risks and boundaries

- A host rolled out after the report was taken invalidates it; the tool refuses reports older than a limit (default 6 hours).
- Existing VMs keep their instance copy of the old flavor; only new instances use the edited flavor. Restoring the backup reverts new launches.
- Same-host concurrent creation of two GPU VMs can still hit Nova scheduling and claim races unrelated to audio aliases (observed once each as `No valid host` and `Claim pci failed`; passed when the second request was started 25 seconds later).
