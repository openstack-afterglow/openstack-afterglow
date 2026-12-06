# Checklist

- [x] Add the registration endpoint with Nova lookup, exporter probe, rate limit and Redis store.
- [x] Merge registered instances into the SD targets response with age-gated pruning.
- [x] Add `--afterglow-url` / `AFTERGLOW_URL` registration to the installer, non-fatal and rerun-safe.
- [x] Add backend tests (merge, prune, registration, rejection paths) and installer tests.
- [x] Update `ARCHITECTURE.md`, `docs/api`, and `CHANGELOG.md`.
- [ ] Deploy backend and frontend, then verify end to end against a real GPU guest and a Prometheus job that reads the SD endpoint.
- [x] Add `--check`, `--reinstall-driver`, `--yes`, `--skip-monitoring`, `--tui`, `--unattended`, `--reboot` with installer tests (bash 3.2 and 5.2, real pty).
- [x] Real GPU guest (2026-12-06): cloud-init --unattended, --check, whiptail TUI reinstall and --reboot resume (module load blocked until reboot) verified.
- [ ] Still unverified: streamed `bash -s` TUI, deployed SD registration end to end.
