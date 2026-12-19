# Admin Valkey monitoring page

## Why
Administrators monitor Memcached, MySQL, RabbitMQ and others from the console, but Valkey (the Redis-compatible cache and Sentinel used by Afterglow and Lumen) is only visible in the operator's Grafana dashboard `kolla-valkey` ("Valkey / Overview · 성능 · 복제").

## What changes
- New administrator page `/admin/monitoring/valkey` (navigation label `Valkey`, after Memcached) embedding that existing dashboard through the shared `GrafanaEmbed`.
- Starts at the last hour, browser timezone and auto refresh, with `hostname` and `db` set to All (both variables are multi-select with All on the dashboard, `allValue` `.*`). The datasource uses the dashboard's saved selection.
- Backend `GET /api/v1/grafana/dashboards` returns a `valkey` key. UID precedence: `GRAFANA_DASHBOARD_VALKEY_UID`, then `[monitoring.dashboards].valkey_uid`, then `kolla-valkey`. `afterglow.conf.example`, the Kubernetes generator, `config2helm.py`, Helm values/template and `deploy/values-dev-example.yaml` carry the same key.
- The route segment `valkey` joins the interaction-audit vocabulary (backend and frontend).
- Page strings in all nine locales.

## Non-goals
Afterglow does not create the dashboard or the Valkey/Sentinel exporters; the configured Grafana must already provide the UID. No native Valkey metrics API, no DB migration, no change to authentication or the embed's CSP handling.

## Verified
The dashboard definition is publicly readable on the operator's Grafana; its variables are `datasource`, `hostname` (multi, All) and `db` (multi, All). The exact embed URL (`kiosk`, `var-hostname=$__all`, `var-db=$__all`) rendered all three controllers with no panel errors in a managed Chromium. The Grafana response carries no `X-Frame-Options` or `frame-ancestors`.

## Known limit
`GrafanaEmbed` renders an empty frame when the catalog has no UID for its key (for example a new frontend against an older backend that lacks `valkey`). This also applies to every other dashboard key and is unchanged.
