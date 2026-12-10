# Release Afterglow 1.37.1

## Why
The production user statistics showed people only as the first eight characters of their id: Lumen listed users with the caller's token, which Keystone forbids (`identity:list_users`). Operators need to know who a row is.

## What changes
- Lumen 0.6.25 resolves each user with its service Keystone identity and returns email, home domain, enabled state and `identity_status`.
- Afterglow 1.37.1 shows name (else email), email and home domain, and distinguishes a user missing from Keystone, a failed lookup and a disabled account, in user and domain statistics.
- No SQL migration. Rollout: Lumen 0.6.25 first, then pin `zzzz-afterglow-1.37.1.yml`, per-controller reconfigure with `--skip-tags haproxy`.
