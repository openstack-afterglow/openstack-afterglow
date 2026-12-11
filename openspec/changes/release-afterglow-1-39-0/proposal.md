# Release Afterglow 1.39.0

## Why
Other users' API keys were listed in a domain manager's personal chat settings. Keys of individual users must only be visible to their owner, and to managers in one designated place.

## What changes
- Chat settings show only the signed-in user's personal keys.
- New manager-only page User and access management → API key management (`/dashboard/iam/api-keys`): service keys (issue/revoke) and a read-only list of domain members' personal keys.
- Requires Lumen 0.6.29 (`GET /v1/service-keys/member-keys`). No SQL change in Afterglow.
