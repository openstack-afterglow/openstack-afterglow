# Relocation and GPU recovery hardening (operational P0)

## Why

Follow-up review of 1.55.5 before production use found three gaps: the ERROR-recovery GPU check passed when any GPU allocation existed, even if only one of two GPUs, another GPU kind or a GPU on another host remained; host relocation dropped the catalog flavor's `ephemeral` disk, so a volume-backed VM's local ephemeral disk was not counted; and relocation results showed only Nova acceptance, not whether instances actually moved.

## What changes

- GPU recovery gate maps flavor aliases to Placement resource classes (`CUSTOM_PCI_<vendor>_<product>`, `PGPU`/`VGPU`) and requires every kind and count on the current compute node's provider tree with no stray GPU kind. Partial, foreign-kind and other-host allocations are confirmed `gpu_unavailable`; unreadable or unmappable data blocks without that claim.
- Relocation demand includes catalog flavor `ephemeral`.
- `GET /api/v1/admin/relocation-progress` classifies each requested instance; the hypervisor page polls it and shows moving / moved / resize confirmation needed / failed.

## Scope

No change to Nova or Placement. Production verification of a disposable GPU VM cold migration is a separate operational check.
