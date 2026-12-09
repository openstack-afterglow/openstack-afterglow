# Admin read guard reuse

## Why

Production measurements (2026-12-09) showed admin pages loading in 8-12 s. Every authenticated request re-reads the account's authority from Keystone (about 38 calls and 0.7-1.0 s for `domain_context`, plus 7 for the system grant), and an admin request does it twice (authentication and the fresh `require_admin` guard) and then issues a password login for the admin-project connection. An admin page fires 10-20 such requests at once, and the cost scales almost linearly beyond four concurrent requests.

## What Changes

- Read-only (GET/HEAD) admin requests reuse the directory provenance the same request's authentication just read. The native token exchange and the exact system:all grant stay live in a separate operation; mutations, direct guard calls and principals already proven by a live guard keep the fully fresh guard.
- `get_admin_os_conn` builds its admin-project connection from the process-wide service token instead of a new password login per request.
- Not changed (deferred, needs explicit approval): any TTL cache of user authority and the per-object group/project reads inside `_accessible_domains`/`_sources`.

## Verification

New `test_admin_read_guard.py` (directory calls 82 to 45 in the synthetic harness; revoked system role, group membership and native token still refused; mutations and foreign principals never share the operation), shared-token connection tests against a loopback Keystone, the full backend unit suite and gates.
