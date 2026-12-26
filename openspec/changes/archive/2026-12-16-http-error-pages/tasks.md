# Tasks: http-error-pages

- [x] Status presentation mapping and `HttpErrorState` primitive with tests.
- [x] Root and console (`dashboard`, `admin`, `palimpsest`) error boundaries through `RouteErrorPage`.
- [x] Server/client `handleError` with reference code and server log line; tests in `hooks.server.test.ts`.
- [x] Static `src/error.html` fallback.
- [x] `shared:httpError.*` in nine locales; remove `shell:error.*`.
- [x] Docs: `DESIGN.md`, `ARCHITECTURE.md`, `CHANGELOG.md`.
- [ ] Native review of non-Korean translations.

Released in 1.53.1 and rolled out on 2026-12-15 UTC (see `release-afterglow-1-53-1`). Native review of the eight non-Korean translations remains open.
