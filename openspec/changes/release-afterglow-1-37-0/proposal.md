# Release Afterglow 1.37.0

## Why
Publish and roll out the administrator user statistics and domain statistics screens to the DMS Lab production cloud. They read Lumen 0.6.24's `user-usage` and `domain-usage` routes, so both ship together and Lumen is deployed first.

## What changes
- Version 1.37.0 (package, lock, Helm), CHANGELOG and ARCHITECTURE; immutable tag after green push CI.
- Includes everything on `dev` since 1.36.2: the user and domain statistics screens, and the workspace-picker display-name prewarm (`aadce85c`, latency only, no storage change). No SQL migration.
- Rollout: pin `zzzz-afterglow-1.37.0.yml` by digest, rolling per-host `reconfigure --limit <host> --tags afterglow --skip-tags haproxy` after Lumen 0.6.24.

## Non-goals
- The Kolla resilience snippets from `aadce85c` (ProxySQL, uWSGI, memcached, Prometheus) are operator configuration and are not part of this rollout.
