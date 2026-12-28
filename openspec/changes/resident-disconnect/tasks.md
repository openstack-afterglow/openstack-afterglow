# Tasks

- [x] Verify the dev merge and inspect the existing implementation.
- [ ] Demonstrate safe, repeatable guest cleanup in Ubuntu containers.
- [x] Document the operation, verify all nine locales and refresh architecture.
- [x] Run related backend and frontend regressions and the full frontend type check.
- [ ] Run the opt-in Docker guest cleanup and MariaDB cases in an approved test environment.

Focused verification on dev 1.58.37: 352 backend tests passed (38 opt-in Docker cases skipped, 3 DB cases deselected), 117 frontend tests passed, and Svelte check reported 0 errors. No real server was contacted.
