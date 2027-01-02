# Release Afterglow 1.37.2

## Why

Ship the GPU resident trust delegation fix (production resident create stuck on Keystone 401), key pair name fix, OpenStack key pair linking, resident detail page, composer reset and scroll fix.

## What Changes

- Patch release 1.37.2; additive migration `116_gpu_resident_trust` applied before the new API.
- Roll out with the DMSLab execution unit.

## Rollout result (2026-12-10 UTC)

- Tag `1.37.2` at `9050da7e`; images api `sha256:6c9fbb066353…`, frontend `sha256:a67da4b14887…`, worker `sha256:dd2bc623653f…` (`latest` equal, revision `9050da7e`); Helm success; GitHub Release published.
- Recovery point `/etc/kolla/afterglow-release-backups/1.37.2-20261210T170450Z` (DB dump 122 tables, passwords/globals copies, previous pin, census 260/172/262).
- Migration 116 applied (checksum matched; `trust_id varchar(64)` verified). Pin `zzzz-afterglow-1.37.2.yml`; digests pre-pulled.
- Compute reconfigure rc 2 (only the known `dms-compute1` hacluster stonith task); control `--tags afterglow --skip-tags haproxy` via `/etc/kolla/.venv` rc 0.
- Nine Afterglow containers on new digests, healthy, `RestartCount` 0, counts unchanged; `/api/v1/health` 200, `/` 200, unauthenticated keys 401. One startup `Managed flavor reconciliation unavailable` on controller1 (code unchanged in this release, not repeated).
- `GPU_CLUSTER_3060_x2` moved from stuck `provisioning` to `error`/`gpu_resident_delegation_missing` as designed.
