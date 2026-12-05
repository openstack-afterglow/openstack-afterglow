# Tasks

- [x] Copy the deployed override into the repository and confirm it is byte-identical (sha256 prefix `d54a5417`).
- [x] Document the stock-then-override order, the check-mode artifact, and the restart rule.
- [x] Add the rendered-template contract test and confirm it fails when `map_str` is replaced by `map_dom`.
- [ ] Apply the pending Lumen HAProxy timeouts (3600s to 21600s) with `--limit control --tags lumen`; Kolla restarts HAProxy itself. Scheduled for the early-morning window of 2026-12-07 with owner approval.
