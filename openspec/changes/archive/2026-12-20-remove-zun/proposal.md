# Remove OpenStack Zun and the Zun-based Cloud Shell

Owner decision (2026-12-20): Zun is no longer supported and was already removed from production on 2026-11-10. Afterglow removes all Zun support instead of disabling it.

## What is removed

- Containers (Zun) dashboard/admin pages, API (`/api/v1/containers`, `/api/v1/admin/containers`, `/api/v1/admin/all-containers`), models, quota and inventory handling, MCP container tools, experience catalog and tutorial entries, navigation, command palette and i18n keys in all nine locales.
- The Zun-based global Cloud Shell (backend API/services/security, `services/zun-cloud-shell/`, frontend dock/trigger/store, Kolla/Helm/K8s settings and prechecks, live/contract tests). The owner will build a separate kata-container based replacement later; git history keeps the old implementation.
- `services.zun`, `services.cloud_shell`, the `[cloud_shell]` section and `zun_websocket_origin` configuration keys, plus their Kolla variables (`afterglow_service_zun*`, `afterglow_cloud_shell_*`), Helm values and the remote `openstack-client:slim` image precheck.

## What stays

- Magnum clusters (`/api/v1/clusters`, models moved to `app/models/clusters.py`), Drover/k3s shell, Swift object containers and Barbican secret containers (name collisions only).
- Archived OpenSpec history, CHANGELOG history and dated verification records in `docs/testing.md`.

## Compatibility

Existing `afterglow.conf` files that still contain `[services] zun/cloud_shell`, `zun_websocket_origin` or a `[cloud_shell]` section load unchanged: unknown or removed keys are ignored and never fail startup (covered by `test_historical_config_ignores_retired_options`). No database schema is changed. Existing Redis `afterglow:cloud-shell:*` keys are no longer read and expire/are ignored.

## Follow-up for the owner

- No SQL table or column was Zun/Cloud-Shell specific; no migration is written.
- Optional cleanup: remaining `afterglow:cloud-shell:*` Redis keys and the dedicated Cloud Shell OpenStack project/Cinder homes (already decommissioned in production).
