## Implementation

- [x] Add the sync tool, systemd service and timer, and certbot deploy hook.
- [x] Cover lineage validation, check-before-reload, no reload on an invalid configuration, missing new worker, atomic replacement, and inventory parsing with tests.
- [x] Document installation and behavior in the Kolla README, architecture, and changelog.

## Verification

- [x] Run the new tests (13 passed), ruff, docs check, and `npm run test:gate` (rc 0).
- [x] Installed on the DMS Lab deployment host (2026-12-14): the dry-run reported all three controllers current; a forced run reloaded c1, c3, then the VIP holder c2 (new worker PIDs, containers not restarted) while 740 HTTPS probes through the VIP all returned 200; timer enabled and one systemd run succeeded.
