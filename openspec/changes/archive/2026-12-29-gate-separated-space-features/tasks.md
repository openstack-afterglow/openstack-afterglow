## Implementation
- [x] API, MCP and deferred work
- [x] Navigation, quota and direct routes
- [x] Regression tests, localization, experience catalogue and architecture review

## Verification

The local gate lanes were run separately. No live OpenStack or deployment was performed.

- Backend unit: **19,415 passed, 284 skipped**, four xdist workers with the repository's unit selectors. On macOS the original worktree path contains spaces; the final run used the existing venv via a temporary no-space alias and passed a no-space scratch path to the guest shell fixtures. The earlier 51 path-dependent failures did not recur. No test selection or assertions were changed by the alias.
- Frontend: **10,237 Vitest tests in 762 files and 9 script tests passed**. The production build passed. `svelte-check` reported 0 errors and 21 warnings.
- Contract: **514 passed, 5 skipped**. Local MariaDB/PostgreSQL/Redis functional: **416 passed, 56 skipped, 327 deselected**. Test containers, volumes and networks were checked for absence after cleanup.
- `npm run test:target:js`: orchestration **290 passed, 1 existing TODO**; Kolla **37 passed**, image-ref checks **13 passed**, install CLI **80 passed, 36 skipped**. Python 3.12 was used for the JS harness; Kolla's test fixture uses canonical file URIs for paths with spaces.
- Ruff check and format check passed. i18n check (all nine locales) and scan, experience catalogue check, and working/staged architecture checks passed. The changelog entry is in `[Unreleased]`.
