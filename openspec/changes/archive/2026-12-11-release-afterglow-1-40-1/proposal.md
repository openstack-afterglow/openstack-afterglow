# Release Afterglow 1.40.1

## Why

Ship the admin snapshot stale-while-revalidate and staged overview loading (`admin-snapshot-stale-serving`) to the DMS Lab production cloud without the unreleased 1.39.0 resident-SSH work and cookie session refresh that were on `dev` (production ran 1.40.0, cut from 1.38.2).

## What Changes

- Branch `release/1.40.1` = tag `1.40.0` (`07b51ee6`) plus a cherry-pick of `dev` `b26f01e3` (`157e097f`); only version, ARCHITECTURE and CHANGELOG conflicted. `dev` keeps `b26f01e3` labelled 1.39.1 in its CHANGELOG/ARCHITECTURE and has no 1.40.1 entry; the release branch was not merged into `dev`.
- CI: draft PR #124 against `main` (verification only, not to be merged) ran Version/orchestration, Frontend 1/2 and 2/2, Service contract, Disposable functional and Backend unit + lint, all successful. It tests the PR merge commit, not the bare SHA, and builds no images. A `workflow_dispatch` on the release branch was deliberately not used: it publishes `:dev` and `:dev-amd64`, and the stale re-run guard only skips a retag when the published revision is `behind`, not for a diverged SHA.
- Tag `1.40.1` pushed; Docker Build & Push and Helm Chart Release succeeded. Digests: api `sha256:c03656c1…`, frontend `sha256:a05a2911…`, worker `sha256:07804b0e…`; `latest` equals them and the revision label equals `157e097f`; Helm chart 1.40.1. GitHub Release 1.40.1 (ko/en) is Latest.
- Rollout 2026-12-11 UTC: recovery point `1.40.1-20261211T191009Z` (DB dump, 122 tables, kolla inputs, previous pin, census); pin `zzzz-afterglow-1.40.1.yml`; `kolla-ansible pull`; compute reconfigure rc 2 with only `dms-compute1` failing at `hacluster : Ensure stonith is disabled` (known), 11 hosts `failed=0 changed=0`; control reconfigure rc 0.
- Result: only the 9 Afterglow containers changed (996 containers before and after), new digests, healthy, `RestartCount` 0, schema verify-only rc 0 on all controllers, `/api/v1/health` 200, `/api/v1/gpu-reservations` 401, `/` 200, `get_token_info` errors 0, `cached_call_stale_while_revalidate` present in all three backends. One `POST /monitoring/traffic/events` 503 (the known 250 ms Redis deadline) during the restart window.
- In-container probe of the renewal path (`run_with_admin_connection`) against production: gpu-hosts collection 5.2-5.6 s (18 items), hypervisors 1.3 s (12 items) — the time pollers no longer wait for after TTL expiry.
- The operator package is unchanged (no `deploy/` diff versus 1.40.0). Palimpsest is excluded.

## Verification limits

Real admin page latency after the rollout was not measured with an administrator browser session. `?cache=true` stale answers were exercised by tests and the renewal connection by the probe, not by an observed production poll yet.
