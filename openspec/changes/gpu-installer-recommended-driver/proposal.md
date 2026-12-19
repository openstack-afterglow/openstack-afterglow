## Why
The GPU installer picked the driver with `ubuntu-drivers` before enabling the NVIDIA CUDA repository, so a first install got Ubuntu's older branch (470) while `update` recommended 555 right after.

## What changes
`ensure_nvidia_repo` installs `cuda-keyring` (and curl if missing) before the driver recommendation in the install, upgrade, reinstall and TUI paths. `--check` stays read-only.

## Impact
`backend/app/data/install-gpu-monitoring.sh`, `scripts/install-gpu-monitoring.test.js`. No API, schema or setting changes.
