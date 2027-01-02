# Release Afterglow 1.36.1

## Why

Publish and roll out the model tiers UI (admin tier chains and role defaults, composer tier menu) to the DMS Lab production cloud. It depends on Lumen 0.6.23 (additive migrations 042 and 043) and replaces the 1.36.0 recommendation settings, so both shipped together.

## What Changes

- Tag `1.36.1` at `249ab7cf` after green push CI (Docker Build & Push, Claude Code Review). Image digests: api `sha256:24f5e4d7…`, frontend `sha256:6726ffc6…`, worker `sha256:ca52b25f…` (`latest` aliases equal); Helm chart 1.36.1; GitHub Release published in Korean and English.
- Lumen 0.6.23 was rolled out first (2026-12-09 UTC): tag `0.6.23` at `176242be`, images api `sha256:4f49d76c…`, worker `sha256:99e9b870…`, controller `sha256:8e31c5cc…`; operator backup `lumen-0.6.23-20261209T181835Z`, encrypted dumps `/var/backups/lumen/pre-v0.6.23-20261209T182059Z`; drain gate passed; `kolla-ansible reconfigure --tags lumen --skip-tags haproxy` rc 0; migrations 042 and 043 applied at 18:22:14 UTC; direct readiness 200 on all three controllers; only `lumen_api` and `lumen_worker` recreated.
- Afterglow rollout (2026-12-09 UTC): recovery point `1.36.1-20261209T182350Z` (DB dump with 121 tables, kolla inputs, previous pin, census), pin `zzzz-afterglow-1.36.1.yml`, digests pre-pulled on each controller, compute reconfigure (rc 2 with only `dms-compute1` failing at the known `hacluster` stonith task), control reconfigure `--limit control --tags afterglow --skip-tags haproxy` (rc 0, 18:36 UTC).
- Result: only the 9 Afterglow containers were recreated (container counts 252/254/234 before and after), all on the new digests with revision label `249ab7cf`, healthy, `RestartCount` 0, `/api/v1/health` 200, `/` 200, unauthenticated `/api/v1/chat/admin/model-tiers` 401. The only warning line is the existing flavor-discovery observation.
- HAProxy was skipped by `--skip-tags haproxy`; the operator packages `afterglow-kolla` and the other services were unchanged.

## Verification limits

The authenticated administrator screens (tier settings, role defaults, composer tier menu, real fallback during a run) were not exercised in production by the agent: the omp browser relay was unavailable and the BFF rejects a raw Keystone token, so no administrator session was available. A tutorial-mock browser check and automated tests covered the UI before release. No paid chat call was run. The user should confirm the screens.
