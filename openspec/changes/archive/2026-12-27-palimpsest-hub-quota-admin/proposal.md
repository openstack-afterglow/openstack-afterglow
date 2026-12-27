## Why

System administrators need live Hub publication quota defaults and effective subject limits in Afterglow without deployment or shell access.

## What Changes

- Add a Hub Quotas page linked from admin Libraries and fixed system-admin endpoints for upstream policy and override operations.
- Manage public publication by exact Keystone user ID and internal publication by exact project ID. Palimpsest dev `627dee08` charges private publication to users; project-private quotas are unavailable rather than silently redirected.
- Keep build-worker maximum blob size and registry allowlist deployment-only, without guessing live values from examples or source defaults.

## Impact

No database or deployment changes are needed. Requires a compatible Hub and an original project-scoped human system-admin session accepted by Hub.
