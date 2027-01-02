# GPU-only PCI passthrough aliases

## Problem

Managed GPU flavors can request an HDMI/DisplayPort audio function as a separate PCI alias. Nova allocates each alias independently, so the GPU and audio function can come from different identical cards on one compute host. That creates incorrect device pairings and can fail assignment.

## Decision

Managed GPU profiles request the primary GPU function only. The PCI audio function remains visible in hardware inventory and may still require host-side VFIO binding when it shares an IOMMU group, but it is not requested as a guest PCI device. Reject new policy writes that include an audio companion. Existing stored profiles remain readable and can be edited to remove audio companions.

## Evidence and limits

Canonical OpenStack's GPU passthrough guide shows a single GPU alias and guest `lspci` output containing only the GPU function: https://canonical.com/openstack/docs/latest/how-to/misc/configuring-gpu-passthrough/ . OpenInfra's guide documents a GPU-only Nova `passthrough_whitelist` and PCI alias, while binding all card functions (including audio) to `vfio-pci`: https://superuser.openinfra.org/articles/a-comprehensive-guide-to-configuring-gpu-passthrough-in-openstack-for-high-performance-computing/ . These examples show audio need not be a separate Nova alias. They do not prove this project's deployed hardware/IOMMU configuration; production VM qualification remains separate.

## Scope

Change managed GPU profile creation/save validation, Kolla compute-host bootstrap integration, tests, and user/deployment/architecture documentation. Preserve audio inventory classification and generic non-audio companion support. Host setup is opt-in, resolves compute CPU vendor and Nova PCI allow-lists, binds only the allow-listed GPU slots and same-slot functions, updates boot configuration/initramfs, and never reboots nodes or changes Nova settings. Conflicting PCI IDs outside selected slots fail closed.

## Kolla compute-host bootstrap

The package installer also adds an exact marker-delimited import to Kolla's `kolla-host.yml`, used by `kolla-ansible bootstrap-servers`. Its Afterglow play targets only inventory group `compute` and is disabled by default. When enabled, it detects Intel/AMD from host CPU facts, reads Kolla's `nova_pci_passthrough_whitelist` and Nova override sources in Kolla merge order, matches PCI display/processing-accelerator devices, and expands each selected card to its functions sharing `domain:bus:slot`.

The bootstrap writes the selected function IDs to `vfio-pci.ids`, updates GRUB and initramfs, and does not reboot. ID-based binding is applied only if every device with each selected vendor/product ID belongs to a Nova-selected GPU slot; otherwise it refuses to change host files. It does not bind unrelated devices in a different slot that happens to share the IOMMU group, so the group must still be checked after reboot. PCI IDs in Nova aliases alone are not considered an allocation allow-list.
