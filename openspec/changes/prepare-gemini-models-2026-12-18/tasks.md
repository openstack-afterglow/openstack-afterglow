## Tasks

- [x] Verify Google's Markdown sources and audit frontend/backend Gemini handling.
- [x] Add realtime transcription rates, deprecated badges and synthetic catalog coverage.
- [x] Verify Gemini effort labels and existing studio/registry/proxy behavior.
- [ ] Update version, changelog and architecture; run project checks before committing.

## Local evidence (dev b6384e9ec)

- Focused Vitest: 345 passed across 11 files with a 20-second test timeout on the local host. Backend proxy/realtime contracts: 184 passed; all consumer contracts: 428 passed, 5 skipped. Disposable datastore functional tests: 301 passed, 46 skipped.
- Version alignment, architecture freshness, catalog generation check, i18n checks and Ruff passed. Svelte check: zero errors; Node-adapter production build passed. Chromium rendered the deprecated badge in all nine locales at 390px and 1280px using a synthetic registry row.
- Full gate blocked in backend units and reached the 15-minute local runner limit. The concurrency wall-clock limit and six HAProxy/host observer process tests also fail on the unchanged dev baseline in this environment. Leave the implementation local and the change open until the mandatory gate passes; do not bypass checks.
