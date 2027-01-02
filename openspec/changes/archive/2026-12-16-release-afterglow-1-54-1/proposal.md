# Release Afterglow 1.54.1

## Why
1.54.0 read authentication reuse rechecked the domain login policy without `domain_id`; reused reads returned 503 (rolled back to 1.53.1).

## What changes
- `auth_reuse.policy_identity` keeps every non-token field the fresh policy check used; regression test runs the real `_enforce_session_policy`.

## Impact
Restores 1.54.0 features (auth reuse, MCP OpenStack coverage, guard parity) with the fix.
