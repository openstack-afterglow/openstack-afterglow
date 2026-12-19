## Implementation

- [x] Add the exact JWT browser Hub allowlist, bounded admission and lifecycle requests, and private instance and image-job responses without changing legacy or package-key behavior.
- [x] Add localized Build & Run forms, job receipts, instance options, scoped monitoring, and explicit lifecycle controls with safe reconciliation.
- [x] Cover the gateway wire contract and frontend UUID, API method, and lifecycle action rules with regression tests.
- [x] Update the Palimpsest guide, architecture, and Unreleased changelog.

## Verification

- [x] Run changed backend pytest selectors and relevant compatibility coverage; record the exact commands, results, and scope.
  - From `backend/`: `AFTERGLOW_ALLOW_INSECURE=1 uv run --offline --extra dev python -m pytest -q tests/contracts/test_palimpsest_hub_proxy.py` — 95 passed, including encoded slash, dot segments, OPTIONS, trailing newline, no-store, and lifecycle body limit coverage.
  - From `backend/`: `AFTERGLOW_ALLOW_INSECURE=1 uv run --offline --extra dev python -m pytest -q tests/test_palimpsest_packages.py -k 'key_gateway or key_offset_conflict or key_duplicate_project or credential_redirect'` — 15 passed, 183 deselected.
  - From `backend/`: `uv run --offline --extra dev ruff check app/api/palimpsest/hub.py tests/contracts/test_palimpsest_hub_proxy.py && uv run --offline --extra dev ruff format --check app/api/palimpsest/hub.py tests/contracts/test_palimpsest_hub_proxy.py` — passed.
- [x] Run the changed frontend unit selectors and applicable frontend check/lint commands; record the exact commands and results.
  - From `frontend/`: `npx --offline vitest run src/lib/api/palimpsestHubRun.test.ts src/lib/components/palimpsest/hubRunRules.test.ts src/lib/components/palimpsest/HubBuildRunWorkspace.svelte.test.ts src/routes/palimpsest/packages/__tests__/page.permissions.test.ts` — 35 passed across 4 files, including scoped confirmation and post-hold reconciliation tests. Dashboard loading tests emitted jsdom canvas warnings.
  - From `frontend/`: `npm run check` — 0 errors, 15 warnings outside the changed files. No standalone frontend lint script is defined.
  - From `frontend/`: `npm run i18n:check && npm run i18n:scan` — 0 catalog errors, 0 catalog warnings, 0 hard-coded Korean lines.
  - From the worktree root: `npm run experience:catalog:check` and `OPENSPEC_TELEMETRY=0 openspec validate palimpsest-hub-build-run --type change --strict --no-interactive` — passed.
- [x] Review integrated source and refresh the architecture stamp; run the architecture guard and `npm run test:gate` as applicable. Record failures or commands not run.
  - `PATH="$PWD/backend/.venv/bin:$PATH" AFTERGLOW_TEST_PROJECT_NAME=afterglow-test-plm-hub-run npm run test:gate` — passed in the worktree without `.env` or `afterglow.conf`. Backend unit: 15,979 passed, 107 skipped; frontend: 9,024 passed across 657 files; contract: 391 passed; local functional: 301 passed, 46 skipped; backend Ruff passed. The gate removed its disposable MariaDB, PostgreSQL, Redis and network.
  - Initial `AFTERGLOW_TEST_PROJECT_NAME=afterglow-test-plm-hub-run UV_OFFLINE=1 npm run test:gate` stopped in orchestration because the system `python3` lacked `tomllib`. With the backend environment on `PATH`, the offline retry stopped at Kolla fixture `uv lock --refresh`, which is incompatible with `UV_OFFLINE=1`. The final gate command above corrected both preconditions.
  - The gate's early docs check used the pre-confirmation snapshot. The final scoped dialog change separately passed the 34 focused frontend tests, `npm run check`, and a refreshed `npm run docs:check` (`2e0c56630016b55c49614b88c964d698409483739268a8d4d3ea6e5484feb568`).
  - After review fixes, `python3 scripts/check_architecture.py --stamp --summary 'Reviewed Palimpsest Hub route narrowing, lifecycle body limits, private image-job responses and scoped uncertain-action reconciliation.' && npm run docs:check` passed (`28bb4e6e9b45b3eb9533cd905f400e598f886b48d69837e54400c92c4ed4f915`). The full gate was not rerun after review fixes.
- [x] Record real Hub/provider verification separately from local tests. No live Hub, Docker Hub, Keystone or OpenStack calls were made; end-to-end effects remain unverified.
  - Synthetic Chromium smoke used the current-source loopback frontend and intercepted fixture API responses. It verified registry and VM receipts, the explicit two-phase Start action, and no page/panel horizontal overflow at 390/767/768/1023/1024/1440 px. It did not qualify a real provider or a full theme/locale matrix.
- [x] Live verification (2026-12-13, Afterglow 1.44.1 on DMS Lab after enabling `afterglow_service_palimpsest_enabled`): in the SYSTEM project the dashboard imported `docker.io/library/alpine:3.20` as `internal` (complete), created a dev VM (17085575… boot image, 80 GiB, 8 GiB writable, cpu.2c_8g, Default network) that reached `volume_ready`, started it with "서버 시작" to `ready` (exit 0) and deleted it to `deleted`; Nova shows no remaining server.
