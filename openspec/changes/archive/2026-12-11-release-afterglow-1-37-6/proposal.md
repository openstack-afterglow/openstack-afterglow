# Release Afterglow 1.37.6

## Why

After 1.37.5 the resident create still rolled back: require_creation_schedule_current only allowed source=created, but the GPU worker paths relabel the schedule source to gpu-reservation before the check (422 "Instance creation requires its original active creation schedule").

## What Changes

- Allow created and gpu-reservation sources in the pre-create check; adopted stays rejected (test).
- Patch release 1.37.6, no migration; DMSLab rollout.
