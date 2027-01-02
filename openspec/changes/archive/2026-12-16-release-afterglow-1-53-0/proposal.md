# Release Afterglow 1.53.0: chat reads its own service policy first

## Why
After 1.52.x the chat composer still opened only when the project permission read finished (about 3 s): it waits for all four native policy endpoints, and Waygate and Palimpsest take 1.2–1.9 s, though chat needs only Lumen.

## What Changes
- `GET /api/v1/projects/current/permissions?first=<services>` reads only those policies (2.5 s bound) and reports every other configured service as `policy_deferred`.
- The permission store uses `first=lumen` on `/dashboard/chat` and chat projects, then reads deferred and timed-out services with `services=` and merges them.
- Only chat-domain-keyed routes use it, so the later merge cannot remount page content keyed by the permission snapshot.

## Impact
Backend permissions endpoint (pytest), permission store (vitest), docs. No change to authorization decisions.
