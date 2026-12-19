# GPU monitoring on every GPU VM, with an in-guest update command set (1.51.0)

## Why
GPU metrics must exist for every GPU VM, and the GPU scheduler (reservation and resident VMs) in particular. Gaps found:
- Admin cross-project create attached no exporter security groups; MCP create rendered no installer and no groups.
- Reservation/resident VMs merge an access cloud-config with the managed one. cloud-init's default merge replaces lists, so any custom `runcmd`/`write_files` silently dropped the installer.
- VMs resized onto GPU flavors, created before the feature, or whose group attach failed never got the groups.
- Prometheus SD recognized GPU servers only by flavor name prefix.
- Users had no simple way to update or reinstall the driver/DCGM stack after the first install.

## What changes
- `compose_userdata`: custom part first, managed part last with `Merge-Type: list(append)+dict(no_replace,recurse_list)+str()`.
- Admin SSE create uses `compute_effective_security_groups`; MCP create adds the installer user-data (non-Windows) and exporter group IDs.
- New API role `gpu-monitoring-security-groups` re-attaches missing exporter groups (by ID) to all-project GPU servers every 10 minutes.
- SD and the role detect GPU servers with `is_gpu_flavor` on the embedded flavor or the name prefix.
- Installer keeps itself in `/opt/afterglow`, links `afterglow-gpu`, remembers the Afterglow URL, and adds `status`, `update`, `reinstall`, `reinstall-monitoring`, `register`, `self-update` plus `--update`, `--upgrade-monitoring`, `--reinstall-monitoring`, `--register-only`.
- In-app Nova guide section (9 locales), user guide, instances API doc.

## Non-goals
Pushing the installer into running guests (no guest credentials); Windows GPU guests; routing for tenant-only networks.
