# Release Afterglow 1.36.2

## Why

Publish and roll out the GPU reservation changes (manager-only resident management, per-project resident specs, booking dialog, SSH key registry, notes, booker names) and the VM create latency/fault-detail changes to the DMS Lab production cloud.

## What Changes

- Patch release 1.36.2 (versions synchronized, CHANGELOG and ARCHITECTURE updated).
- Additive migrations `114_gpu_user_ssh_keys` and `115_gpu_reservation_note` are applied to the production database before the new API starts.
- Roll out with the DMSLab execution unit from the development guide.

## Rollout result (2026-12-09 UTC)

- Tag `1.36.2` at `7037c898` after green CI (Docker Build & Push, Claude Code Review); images api `sha256:4d89967e1a82…`, frontend `sha256:58ef5a59cac9…`, worker `sha256:6bf8812a309c…` (`latest` equal, revision label `7037c898`); Helm chart workflow success; GitHub Release published in Korean and English.
- Recovery point `/etc/kolla/afterglow-release-backups/1.36.2-20261209T191059Z` on the deployment host (DB dump with 121 tables, passwords/globals copies, previous pin, container census 252/254/234).
- Migrations `114_gpu_user_ssh_keys` and `115_gpu_reservation_note` applied to `afterglow_kolla` before the new API (manifest checksums matched; `gpu_user_ssh_keys` table and `gpu_reservations.note VARCHAR(120)` verified).
- Pin `zzzz-afterglow-1.36.2.yml` replaced `zzzz-afterglow-1.36.1.yml`; digests pre-pulled on each controller; compute reconfigure (rc 2, only `dms-compute1` at the known `hacluster` stonith task, same changed tasks as 1.36.1); control `--limit control --tags afterglow --skip-tags haproxy` with `/etc/kolla/.venv` (rc 0; an earlier attempt with the stock `~/kolla-2026.1-venv` matched no afterglow plays and changed nothing).
- Result: nine Afterglow containers recreated on the new digests, revision `7037c898`, healthy, `RestartCount` 0, container counts unchanged, `/api/v1/health` 200, `/` 200, unauthenticated `/api/v1/gpu-reservations/keys` 401, no error lines in backend logs, ORM read of `gpu_reservations` including `note` succeeds.

## Verification limits

Authenticated GPU reservation screens (mode settings, resident list, booking dialog, SSH key list, notes, booker names) were not exercised in production. The user should confirm them.
