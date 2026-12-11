# Release Afterglow 1.38.2

## Why

With 1.37.6 the resident GPU_CLUSTER_1080Ti_x2 VM was created (trust delegation works) but stayed starting: it sits on the flat external network private_provider, where no floating IP can be attached.

## What Changes

- Use the fixed IP of a port on a router:external network as the SSH address (tests).
- Patch release 1.38.2, no migration; DMSLab rollout.

## Note

Tag `1.38.1` was created by mistake at `f66fd2cc` (1.37.6 code) after a failed merge step; it is left immutable and must not be deployed. Its images also moved `latest` back until 1.38.2 republished it.
