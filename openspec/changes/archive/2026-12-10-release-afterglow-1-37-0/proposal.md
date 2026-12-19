# Release Afterglow 1.37.0

## Why
Publish and roll out the administrator user statistics and domain statistics screens to the DMS Lab production cloud. They read Lumen 0.6.24's `user-usage` and `domain-usage` routes, so both shipped together and Lumen was deployed first.

## What changes
- Tag `1.37.0` at `934b9d18` after green push CI (Docker Build & Push, Claude Code Review) and green tag workflows (Docker Build & Push, Helm Chart Release). Image digests: api `sha256:ce8acee5…`, frontend `sha256:946ef2c7…`, worker `sha256:9e6b4911…` (`latest` aliases equal); GitHub Release published in Korean and English.
- Includes everything on `dev` since 1.36.2: the statistics screens and the workspace-picker display-name prewarm (`aadce85c`, latency only). No SQL migration. The Kolla resilience snippets from that commit are operator configuration and were not part of this rollout.
- Lumen 0.6.24 first (2026-12-10 15:03-15:09 UTC): tag `0.6.24` at `21b5a6d2`, images api `sha256:afd175ee…`, worker `sha256:7763506e…`, controller `sha256:20d9bdaf…`; per-controller rolling `reconfigure --limit <host> --tags lumen --skip-tags haproxy`, rc 0 on all three, each host gated on container IDs, digests, version, restart count, migrate and readiness.
- Afterglow (15:09-15:17 UTC): recovery point `/etc/kolla/afterglow-release-backups/1.37.0-20261210T150359Z` (afterglow_kolla dump, kolla inputs, previous pin, census), images pre-pulled by digest on each controller, pin `zzzz-afterglow-1.37.0.yml`, per-controller `reconfigure --limit <host> --tags afterglow --skip-tags haproxy -e afterglow_start_restart=true` rc 0 on all three. Compute nodes were not reconfigured: nothing compute-side changed.
- Result: only `lumen_api`, `lumen_worker`, `afterglow_backend`, `afterglow_frontend` and `afterglow_notion_worker` changed on each controller, totals 260/172/262 as before, no unhealthy container, 0 error lines since the cutover, revision label `934b9d18`, `/api/v1/health` 200, and the new routes answer 401 without credentials.

## Verification limits
The administrator screens (`/admin/chat/users`, `/admin/chat/domains`) were not rendered with real production data by the agent: the omp browser relay was unavailable and no administrator session exists for it. The user confirms them.
