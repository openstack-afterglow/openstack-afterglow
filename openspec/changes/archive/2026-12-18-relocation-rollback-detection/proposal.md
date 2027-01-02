# Detect rolled-back relocations

## Why

1.55.6 marked a relocated instance failed only in ERROR. Nova rolls many migration failures (conductor pre-checks, CPU compatibility refusals, failed live-migration rollback) back to ACTIVE on the source host with no task, so the progress view kept showing "moving" until polling stopped. The drain help text also did not mention the CPU-model rule.

## What changes

- The relocate response carries `requested_at`; the page passes it as `since` to `GET /api/v1/admin/relocation-progress`.
- For an instance on the source host with no task, the newest `os-migrations` record created after `since` (5 s skew) with status `error`/`failed`/`cancelled` makes the phase `failed`. Older records are ignored.
- Drain help text in nine locales names the CPU-model rule.

## Scope

No Nova or schema change.
