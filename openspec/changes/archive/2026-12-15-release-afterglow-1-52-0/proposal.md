# Release Afterglow 1.52.0: one bundled chat first-paint read

## Why
After 1.50.0 the chat composer still waited 4.4–5.3 s in production: five first-paint reads plus the permission read each took about 3 s under contention, against 0.5–0.7 s alone, because every BFF request and every Lumen request validates the Keystone token and resolves project authority.

## What Changes
- Lumen 0.6.46 adds `GET /v1/bootstrap`: models, conversations, active runs, usage, agents and workspaces under one authentication, each section the route's own response or only its refusal status.
- Afterglow forwards `GET /api/v1/chat/bootstrap` through the existing Lumen proxy (caller token and project).
- `api.prefetchBundle` registers each section path as a pending ordinary read; loaders keep their own `api.get` and join it (or its warm snapshot, 30 s, invalidated by scope mutations). Refused sections and a failed bundle fall back to the section route.
- `ChatPanel` prefetches the bundle at boot.

## Impact
Frontend transport and chat boot; backend proxy unchanged (contract test added). Requires Lumen 0.6.46.
