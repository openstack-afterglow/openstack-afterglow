# One-line piped GPU installer, k3s style (1.55.0)

## Why
Users should install and manage the GPU driver and DCGM exporter with one line, like `curl -sfL https://get.k3s.io | sh -`. The installer is Bash and needed a saved file for `--reboot` resume and the kept `afterglow-gpu` copy, so `curl … | sh` failed and `curl … | bash -s` could not reboot and resume.

## What changes
- A POSIX-sh prologue at the top of `backend/app/data/install-gpu-monitoring.sh`: when run by sh, or by Bash from stdin, with a known origin (served placeholder or `AFTERGLOW_URL`), download the installer into a temp file, run it with Bash and the same arguments, remove it, exit with its status.
- `served_afterglow_url` moves into the prologue (still one placeholder).
- New `install` command = `--unattended --reboot --migrate-dcgm`.
- Docs: in-app Nova guide (9 locales), user guide, instances API, ARCHITECTURE.

## Non-goals
Pushing the installer into running guests; non-Ubuntu guests.
