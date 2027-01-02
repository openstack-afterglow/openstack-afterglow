# Implementation

- [x] Remove Zun and Zun-based Cloud Shell backend modules, routes, models, MCP tools, quotas, inventory, deletion checks and branding capabilities; keep Magnum clusters and Swift/Barbican containers.
- [x] Make configuration loading ignore retired `zun`/`cloud_shell` keys and the `[cloud_shell]` section.
- [x] Remove `services/zun-cloud-shell/`, Kolla/Helm/K8s/config2helm settings, the remote Cloud Shell image precheck and CI references; keep the Kolla role rendering a valid `afterglow.conf`.
- [x] Remove frontend Containers (Zun) pages, Cloud Shell dock/trigger/store, admin cards, navigation, command palette, tutorial entries, API clients, types and i18n keys in all locales.
- [x] Update docs, class diagrams, ARCHITECTURE.md, DESIGN.md and CHANGELOG; bump to 1.58.0.
- [x] Verify with backend/frontend/orchestration tests, i18n, experience catalog, version sync, architecture check and a stale-config load test.
