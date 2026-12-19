# Short-lived read authentication reuse and MCP OpenStack coverage

## Why
- Every authenticated request rebuilds native authority from Keystone (~0.5-0.7 s alone, more under a first-paint burst). The chat page still waits on `auth/me` plus the Lumen permission read.
- The consumer MCP registry has no Keystone, Heat, Octavia or Designate tools and only quota/account reads for Manila and Swift; Neutron routers/floating IPs/security-group rules, Nova resize/console log, Glance image lifecycle and Cinder snapshot/backup creation are missing.

## What changes
- `app/services/auth_reuse.py`: 3 s per-worker reuse of one GET/HEAD authentication for ordinary project routes, keyed by JWT + project header + origin; session, JWT and domain login policy rechecked on each reuse; mutations, auth/admin routes and system administrators stay fresh.
- `mcp_control_plane/registry_types.py` holds the registry base types; `tools_*.py` modules add Neutron routing, Nova/Glance/Cinder extras, Keystone, Swift, Manila, Heat, Octavia and Designate tools, each owner-checked with previews for mutations.

## Impact
- Keystone role/membership revocation reaches reads up to 3 s later; mutations are unaffected.
- New MCP tools follow existing consent (read/create/update) and scope (mcp:read/mcp:write) rules.
