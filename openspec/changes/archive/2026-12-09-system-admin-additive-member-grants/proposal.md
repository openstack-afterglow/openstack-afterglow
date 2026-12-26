# System-admin additive member grants

## Why

Domain managers were rejected with "Privileged accounts are read-only in domain IAM" when adding project roles to a user whose only privilege is `system:all`. The guard exists to protect privileged accounts from modification, but a grants-only edit changes none of their existing grants and gives them nothing they lack.

## What Changes

- Project member role edits that remove no existing grant ignore `system` authority (raw resolver and system-scope rows in the effective listing) when deciding whether the target is protected.
- Native `admin`/`service` roles, operational and backup accounts, removals/replacements, and credential edits keep the full guard.
- No schema, API shape, or migration change.
