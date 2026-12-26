# Tasks

- [x] Inventory existing dashboard lists and image-job deletion; inspect Hub contract at 87bbf43.
- [x] Inspect actual published-image response and ownership/capability fields; design eligibility and job association conservatively.
- [x] Add bounded authenticated browser proxy reads and deletion with stable refusal handling; test success, refusal, foreign scope, timeout and authorization.
- [x] Add API client, controller and published-image listing with accessible, localized confirmation, sequential deletion, per-image results and refresh.
- [x] Explain that standalone layer deletion is unavailable and bytes remain; review existing image-job deletion semantics.
- [ ] Add client, controller and component tests covering all requested cases and keyboard/mobile behavior.
- [x] Update all nine locales, experience catalog, changelog, user guide, API documentation and architecture stamp.
- [ ] Run requested checks and record exact results; archive this change only after completion.

## Verification (aeae81b01)

- `python3 scripts/check_architecture.py`: passed; staged stamp checked before commit.
- `node frontend/scripts/experience-catalog.mjs --check`: passed.
- `cd frontend && node scripts/i18n.mjs check`: 0 errors, 0 warnings; 72 namespaces and 16,843 source messages.
- Frontend `npm run check` on vps in isolated, network-disabled test container: 0 errors, 15 warnings in 10 files.
- Related Vitest files (HubPublishedImages, HubBuildRunWorkspace, palimpsestHubImages): 20 passed.
- `AFTERGLOW_ALLOW_INSECURE=1 .venv/bin/python -m pytest tests/contracts/test_palimpsest_hub_proxy.py -q -p no:cacheprovider`: 146 passed, 5 warnings.
- Full `npm run test:gate`, browser keyboard/mobile checks, and live Hub integration are not verified. No production or real Hub was contacted.
