# Palimpsest access through standard project roles

## Why
Palimpsest looked as if it still needed separate service roles: every Palimpsest tab said "no permission" even for project owners. Native Palimpsest (0.3.13+) already evaluates `reader`/`member`/`manager`/`admin` and the old `palimpsest_*` roles are retired. The real cause was a disabled dashboard integration (`[services] palimpsest = false`, the Kolla default) whose permission snapshot returned an empty verdict without an error, and a guide that still described the retired roles.

## What changes
- `/api/v1/projects/current/permissions` reports `service_permission_errors[service] = "service_disabled"` for integrations disabled on this dashboard instead of an empty verdict.
- The Palimpsest workspace shows one "integration is off" notice in place of per-tab permission denials when the integration is disabled.
- Kolla `afterglow_service_palimpsest_enabled` defaults to `enable_palimpsest`, so deploying Palimpsest turns on the dashboard integration; operators can still set `false`.
- `docs/palimpsest.md` describes access through standard project roles; capability names are documented as display labels for native actions, not assignable roles.
- No change to native policy, retired-role handling, MCP grant previews or the browser Hub allowlist.
