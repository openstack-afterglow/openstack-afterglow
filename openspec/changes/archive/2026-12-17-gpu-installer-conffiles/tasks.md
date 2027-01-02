# Tasks

- [x] Readiness and conffile handling with tests
- [x] Guest repaired (`dpkg --force-confdef --force-confold --configure -a`) and the fixed script verified on the resident GPU VM (`install`, `reinstall-monitoring`)
- [x] Release 1.55.1 and rerun the piped one-line commands on the resident GPU VM

## Evidence (2026-12-17 UTC)

- First real test (1.55.0, resident GPU_CLUSTER_1080Ti_x2): `| sh -s - status` rc 0; `| sudo sh -s - install` failed at the dpkg conffile prompt (`datacenter-gpu-manager-exporter` left `iU`); repaired with `dpkg --force-confdef --force-confold --configure -a`.
- A fresh test VM could not be created: no free GPU (the only free TITAN X shares an IOMMU group with an audio function in use; libvirt `PCI device 0000:03:00.1 is in use`). Temporary flavor, server, security group and keypair were deleted.
- 1.55.1 rollout: recovery point `1.55.1-20261217T084955Z`; first pull hit an SSH timeout to inventory host palimpsest-hub-build-worker-034 (172.30.103.130); retry rc 0; frontend `6121e19a…`, backend `0dc799fd…` on all controllers; served installer byte-identical to the fixed source.
- Production one-liners on the resident VM: `status`, `install` (already works, registered), `reinstall-monitoring` (2 packages reinstalled, no prompt, ready, registered), `register`; `afterglow-gpu status`, `self-update` (already newest): all rc 0; no `iU`/`iF` packages; no leftover temp copies; Prometheus `DCGM_FI_DEV_GPU_UTIL` for gpu 0 and 1.
- Not run on a real VM: driverless install with reboot-and-resume; `update`.
