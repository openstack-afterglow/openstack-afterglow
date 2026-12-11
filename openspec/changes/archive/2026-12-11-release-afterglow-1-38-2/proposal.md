# Release Afterglow 1.38.2

## Why

With 1.37.6 the resident GPU_CLUSTER_1080Ti_x2 VM was created (trust delegation works) but stayed starting: it sits on the flat external network private_provider, where no floating IP can be attached.

## What Changes

- Use the fixed IP of a port on a router:external network as the SSH address (tests).
- Patch release 1.38.2, no migration; DMSLab rollout.

## Note

Tag `1.38.1` was created by mistake at `f66fd2cc` (1.37.6 code) after a failed merge step; it is left immutable and must not be deployed. Its images also moved `latest` back until 1.38.2 republished it.

## Rollout result (2026-12-11 UTC)

- Tag `1.38.2` at `beb5e0cc`; recovery point `/etc/kolla/afterglow-release-backups/1.38.2-20261211T104921Z`; pin `zzzz-afterglow-1.38.2.yml` (replaced 1.38.0); compute rc 2 (known dms-compute1 hacluster task), control rc 0.
- 1.37.5 (`1c1c21d2`) and 1.37.6 (`f66fd2cc`) were deployed earlier the same day to fix the None schedule reason and the pre-create source check.
- Resident `GPU_CLUSTER_1080Ti_x2`: trust-delegated create succeeded (VM owner pieroot), status `ready`, address `172.30.101.4` (fixed IP on private_provider).
