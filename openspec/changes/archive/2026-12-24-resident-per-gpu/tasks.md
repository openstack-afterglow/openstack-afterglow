# Tasks

- [x] Add nullable GPU selection, schema bootstrap and locked conflict checks.
- [x] Scope worker grant/revoke and expose per-GPU metrics.
- [x] Add GPU lanes, multi-select, translations and documentation.
- [x] Verify backend, frontend and architecture in isolation.

Base: `origin/dev` at `b8c43c9df`.

Targeted pytest: 218 passed, 41 skipped; separate disposable MariaDB bootstrap: 7 passed. Ruff, Vitest (74), Svelte check (0 errors), i18n, experience catalog and architecture checks passed. The broader `npm run test:gate` stopped on nine local-services config failures also reproduced on the unmodified base. No DCGM exporter or guest VM was contacted.
