# Discovery lists only ACTIVE servers; GPU install docs follow the one-line install

## Why
- Prometheus kept scraping shelved GPU VMs (`choin`, `transcription`, both `SHELVED_OFFLOADED`) from Afterglow discovery; they were always down and hid real failures.
- `docs/api/instances.md` still showed the saved-file cloud-init example without `--migrate-dcgm`, and the `gpu-installer-access` spec did not describe the one-line piped install or the `install` command added in 1.55.0.

## What changes
- `_collect_targets` marks each group with the server's Nova `ACTIVE` state; `GET /api/v1/sd/prometheus/targets` returns only active groups (targets and labels only). Stale-registration pruning still uses Nova presence, so a shelved VM keeps its registration.
- `docs/api/instances.md` cloud-init example uses `curl -sfL … | sh -s - install`; `docs/api/system-services.md` documents the ACTIVE filter and scrape address.
- Spec `gpu-installer-access`: one-line piped install requirement and an inactive-instance scenario.
