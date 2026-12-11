# Release Afterglow 1.35.3

## Why

Production showed admin quota saves failing with `409 Another role change is in progress` (the managed-flavor reconciler holds the role-graph lease) and a burst of unrelated 503s (per-request OIDC discovery stalling in the DNS-pinned transport). The fixes were merged with the 1.35.2 release commit and published as a patch release.

## What Changes

- Patch release 1.35.3 of Afterglow: quota PUT waits for the lease, OIDC discovery cache for session checks, localized quota 409 messages. No SQL migration, no configuration change.
- Production rollout of the three Afterglow images on the DMS Lab controllers (evidence in tasks.md).
