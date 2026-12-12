# Release Afterglow 1.37.1

## Why
The production user statistics showed people only as the first eight characters of their id: Lumen listed users with the caller's token, which Keystone forbids (`identity:list_users` 403). Operators need to know who a row is.

## What changes
- Lumen 0.6.25 (tag `0.6.25` at `1843c787`) resolves each user with its service Keystone identity and returns email, home domain, enabled state and `identity_status`. Images api `sha256:054e7c6a…`, worker `sha256:45ce34be…`, controller `sha256:7990220d…`; rolling per-controller reconfigure 16:03-16:08 UTC (UTC, 2026-12-10), rc 0 and gated on all three.
- Afterglow 1.37.1 (tag at `d5298398`, images api `sha256:946fa3f7…`, frontend `sha256:7e0654f9…`, worker `sha256:5630f907…`) shows name (else email), email and home domain and distinguishes a user missing from Keystone, a failed lookup and a disabled account. Recovery point `1.37.1-20261210T160848Z`; per-controller reconfigure 16:10-16:18 UTC, rc 0 on all three.
- Result: only the five app containers changed per controller, totals 260/172/262, no unhealthy container, 0 error lines, revision `d5298398`, health 200, user-usage and domain-usage 401 unauthenticated. With the service identity inside `lumen_api`, the two top production users resolved with name, email and domain.

## Verification limits
The administrator screens were not rendered in an authenticated session by the agent. The user confirms.
