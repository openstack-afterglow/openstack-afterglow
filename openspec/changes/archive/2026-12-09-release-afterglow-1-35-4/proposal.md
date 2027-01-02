# Release Afterglow 1.35.4

## Why

Publish and roll out the admin read guard reuse and shared admin service token (see `admin-read-guard-reuse`) to the DMS Lab production cloud.

## What Changes

- Tag `1.35.4` at `97abb95d` after green push CI; image digests api `sha256:2cca3c84…`, frontend `sha256:6abad19a…`, worker `sha256:4223443a…` (`latest` aliases equal, revision label equals the tag SHA); Helm chart 1.35.4.
- Production rollout (2026-12-09 UTC) with a recovery point (DB dump with 121 tables, kolla inputs, previous pin, census), pin `zzzz-afterglow-1.35.4.yml`, `kolla-ansible pull`, compute reconfigure (rc 2 with only `dms-compute1` failing at `hacluster : Ensure stonith is disabled`, the known pre-existing task; 11 hosts `failed=0 changed=0`), control reconfigure (rc 0).
- Result: only the 9 Afterglow containers changed (976 containers before and after), all on the new digests, healthy, `RestartCount` 0, schema `verify-only` rc 0 on all controllers, `/api/v1/health` 200, `/api/v1/gpu-reservations` 401, `/` 200, no `get_token_info` errors.
- In-container probe: admin-project connection 397-561 ms with a password login versus 335 ms once and about 0 ms afterwards with the shared token.
- The operator package `afterglow-kolla` is unchanged (`deploy/` has no diff since 1.35.3). Palimpsest is excluded.

## Verification limits

Real admin page latency was not measured with an administrator browser session; the user should confirm. Pre-existing `managed_flavors` / `flavor_discovery` warnings remain.
