# GPU instance auto monitoring and booking internal IP (1.42.0)

## Why
- Resident and on-demand GPU VMs showed no GPU/VRAM metrics. The inline cloud-init installed DCGM 3 packages, which conflict with the DCGM 4 that current GPU images ship, so the script failed; the deployment also had `[monitoring] scrape_cidr` empty, so no `dcgm_exporter` security group was attached and Prometheus timed out on port 9400.
- The booking access panel always showed "내부 IP (NIC): 정보 없음" because the value was never provided.

## What changes
- GPU cloud-init embeds the canonical `frontend/static/install-gpu-monitoring.sh` (images copy it to `app/data`) and runs it `--unattended --reboot --migrate-dcgm --afterglow-url <origin>`: NVIDIA driver when missing, DCGM 4 exporter, service discovery registration.
- Reservations and residents store the NIC fixed IPv4 (migration 119) and the access DTO exposes `internal_ip`; the panel renders it.
- Operations: set `[monitoring] scrape_cidr` to the controllers' management network so new GPU VMs get the exporter security group.
