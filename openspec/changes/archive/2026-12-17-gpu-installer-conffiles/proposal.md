# GPU installer: image counters and dpkg conffile prompts (1.55.1)

## Why
A real test of `curl -sfL https://cloud.dmslab.re.kr/install-gpu-monitoring.sh | sudo sh -s - install` on the resident GPU VM (`ubuntu:24.04-nvidia-v3` image) failed with dpkg `end of file on stdin at conffile prompt`: the image ships its own `/etc/dcgm-exporter/default-counters.csv` without `FB_RESERVED`, readiness required it, so the installer reinstalled DCGM, and dpkg asked about the changed conffile with no terminal. The exporter package was left `iU`.

## What changes
- Readiness: utilization plus `FB_USED`/`FB_FREE` (MiB) or the byte pair; `FB_RESERVED` optional (Afterglow already treats it as zero).
- Every non-`--check` run sets `APT_CONFIG` with `DPkg::Options { "--force-confdef"; "--force-confold"; }`; unattended runs keep the lock wait and retries.
