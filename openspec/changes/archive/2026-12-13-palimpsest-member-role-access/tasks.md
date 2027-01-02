## Implementation

- [x] Report `service_disabled` for disabled integrations in the project permission snapshot.
- [x] Show one integration-off notice on the Palimpsest workspace (nine locales).
- [x] Default Kolla `afterglow_service_palimpsest_enabled` to `enable_palimpsest`; update the Kolla README.
- [x] Rewrite the Palimpsest guide's role section and the permissions API doc.

## Verification

- [x] Backend permissions endpoint test, frontend packages page tests, Kolla contract, architecture guard and `npm run test:gate`.
  - `PATH="$PWD/backend/.venv/bin:$PATH" AFTERGLOW_TEST_PROJECT_NAME=afterglow-test-plm-hub-run npm run test:gate` passed before rebase (backend unit 16,007, frontend 9,036, contract 425, functional 301, Kolla 35, Ruff). After rebasing onto 1.44.1: `docs:check`, `experience:catalog:check`, `page.permissions.test.ts` (24) and `test_role_visibility.py`/`test_service_authorization.py` (87) passed.
  - Kolla default rendered with `ansible -m debug` on the deploy host: `enable_palimpsest=true|yes` → `true`, `false`/unset → `false`.
- [x] Production: enable the integration on the DMS Lab controllers and verify a member-role session reaches Build & Run (import, VM start, delete).
  - 2026-12-13 13:50–13:58 UTC: `globals.d/zz-afterglow-palimpsest-integration.yml` (`afterglow_service_palimpsest_enabled: true`), recovery point `/etc/kolla/afterglow-release-backups/palimpsest-integration-20261213T135049Z`; `kolla-ansible reconfigure --limit dms-controllerN --tags afterglow --skip-tags haproxy -e afterglow_start_restart=true` c1→c2→c3 rc 0, `service_palimpsest_enabled=True`, healthy, restarts 0; only the nine Afterglow containers changed.
  - Afterwards `/projects/current/permissions` returned all five Palimpsest capabilities for GPU cluster and SYSTEM with no Palimpsest role assigned; the account holds only standard roles there (`project_admin`, `project_member`, `member`, `reader`, `manager`; also a system admin). A member-only account was not exercised.
  - Dashboard (Chrome for Testing, SYSTEM project, Afterglow 1.44.1): alpine:3.20 internal import complete (`49cd5834…`), dev VM `ag-dash-vm-140316` (image 17085575…, 80 GiB boot, 8 GiB writable, cpu.2c_8g, Default) reached `volume_ready`, "서버 시작" → `ready`, exit code 0, then delete → `deleted`; Nova reports no server `fece311a…`. Two duplicate internal import jobs (`9d228dfa…`, `6139923c…`) were created by repeated submits during the check and remain.
