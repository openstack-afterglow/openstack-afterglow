# GPU resident SSH push and management modes (1.41.0)

## Why

Production residents on networks without a reachable metadata service never got the in-VM agent, so booked users could not log in. The user also asked to link existing instances so only the scheduler runs, and required per-domain isolation of the management account and key.

## What Changes

- SSH push grant/revoke with a fixed guest script; TOFU host key; readiness via sudo probe.
- Per-domain Ed25519 management key (encrypted) and agm_ account; managed VMs get them via config drive.
- Management modes managed/linked; linked never mutates the VM.
- Migration 117; asyncssh in worker dependency group.
