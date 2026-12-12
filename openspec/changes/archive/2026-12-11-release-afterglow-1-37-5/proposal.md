# Release Afterglow 1.37.5

## Why

Production resident GPU_CLUSTER_1080Ti_x2 (first trust-delegated create) rolled back: the resident warn-only usage schedule had reason=None, so parse_schedule raised 409 and instance creation rolled back.

## What Changes

- Fixed resident usage-schedule reason; regression test round-trips it through prepare_user_creation and parse_schedule.
- Patch release 1.37.5, no migration; DMSLab rollout.
