# Release Afterglow 1.50.0: page-boot read deferral and bounded DB sockets

## Why
- Production chat boot (org project, 2026-12-15): about 10 authenticated requests start together right after `/auth/me`; each pays a 0.5–0.7 s native authority check alone but 2–4 s under that contention, so the permission read gating the composer finished at 5.3 s. 1.48.0 deferred chrome reads only while the permission read was in flight, so reads issued before it started (profile image, project capability, project list, telemetry) still raced it.
- A new user's first login returned 409 after 16 s: a backend worker on dms-controller3 held the Redis identity role-graph lease for hours while blocked on two MariaDB sockets stuck in zero-window persist probing toward the VIP after it moved (HAProxy reconfigure). aiomysql has no read timeout.

## What Changes
- `bootDeferral`: `beginBootGate()` at page boot; the first settled permission read (or no project scope, or 4 s) closes it. `criticalBootPending()` waits for the gate or an in-flight authority read; `criticalBootActive()` for periodic work.
- Deferred additionally: project-list network revalidation (cached rows still show), project-capability scope load, interaction-audit interval flush.
- `database.py`: pool `connect` hook sets SO_KEEPALIVE, TCP_USER_TIMEOUT 30 s, keepalive 30/10/3 on aiomysql sockets.

## Impact
Frontend boot ordering only; no API change. Backend DB transport timeouts. ARCHITECTURE, CHANGELOG, tests updated.
