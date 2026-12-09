# Release Afterglow 1.36.2

## Why

Publish and roll out the GPU reservation changes (manager-only resident management, per-project resident specs, booking dialog, SSH key registry, notes, booker names) and the VM create latency/fault-detail changes to the DMS Lab production cloud.

## What Changes

- Patch release 1.36.2 (versions synchronized, CHANGELOG and ARCHITECTURE updated).
- Additive migrations `114_gpu_user_ssh_keys` and `115_gpu_reservation_note` are applied to the production database before the new API starts.
- Roll out with the DMSLab execution unit from the development guide.
