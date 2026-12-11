# Release Afterglow 1.36.0

## Why

Publish and roll out the admin chat model recommendation UI and ranked picker, the user quota usage meter and wallet/domain-pool payer split, and the unblocked model reorder to the DMS Lab production cloud. They depend on Lumen 0.6.22 (additive migration 041).

## What Changes

- Tag `1.36.0` at `b82d5560` after green push CI (Docker Build & Push, Claude Code Review). Image digests: api `sha256:29fa0f21…`, frontend `sha256:8536cf2b…`, worker `sha256:abf362c0…` (`latest` aliases equal); Helm chart 1.36.0; GitHub Release published in Korean and English.
- Lumen 0.6.22 was rolled out first (2026-12-09 UTC): tag `0.6.22` at `262fae08`, images api `sha256:214d17a8…`, worker `sha256:c1dfc0ae…`, controller `sha256:160532a5…`; operator backup `lumen-0.6.22-20261209T151727Z`, encrypted dumps `/var/backups/lumen/pre-v0.6.22-*`; writers drained (only the stale 2026-11-18 queued realtime run non-terminal); `kolla-ansible reconfigure --tags lumen --skip-tags haproxy` rc 0; migration 041 applied; direct readiness 200 on all three controllers; only `lumen_api` and `lumen_worker` recreated; disposable-key smoke 401 → 200 → 401 after revoke.
- Afterglow rollout (2026-12-09 UTC): recovery point `1.36.0-20261209T…` (DB dump with 121 tables, kolla inputs, previous pin, census), pin `zzzz-afterglow-1.36.0.yml`, `kolla-ansible pull --tags afterglow`, compute reconfigure (rc 2 with only `dms-compute1` failing at the known `hacluster` stonith task; the other compute hosts `changed=0 failed=0`), control reconfigure `--limit control --tags afterglow --skip-tags haproxy` (rc 0).
- Result: only the 9 Afterglow containers were recreated (container counts 252/254/234 before and after), all on the new digests with revision label `b82d5560`, healthy, `RestartCount` 0, schema `--verify-only` rc 0, `/api/v1/health` 200, `/` 200, unauthenticated `/api/v1/chat/admin/model-recommendations` 401, 0 error lines since the cutover.
- HAProxy was skipped by `--skip-tags haproxy` (pending HAProxy drift is unrelated, see the Kolla hazards note); the operator packages `afterglow-kolla` (1.35.2) and the other services were unchanged.

## Verification limits

The authenticated admin screens (model recommendation settings, ranked picker with fallback, quota page split, reorder during an active run) were not exercised in a browser with an administrator session; the user should confirm them. No paid chat call was run. The Drover managed-sandbox branch (Lumen, migration 032) is intentionally not part of Lumen 0.6.22.
