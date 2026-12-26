# Tasks

- [x] Restrict eligible project-member candidates to enabled effective members of the domain `Default` project; preserve personal-domain behavior.
- [x] Add backend coverage for default-project filtering, cross-domain exclusion, and existing authorization checks.
- [x] Replace project-member user selects with shared searchable `SearchSelect` options containing name, email, and ID.
- [x] Update IAM UI tests for searchable identity candidates and default-only scope.
- [x] Preserve and document existing domain-only email invitation behavior (`projects: []` grants Default reader after acceptance).
- [x] Update `ARCHITECTURE.md`, `docs/api/projects.md`, `docs/api/iam.md`, `docs/user-guide.md`, and `CHANGELOG.md`.
- [x] Run backend/frontend tests, `svelte-check`, localization checks, OpenSpec validation, and architecture checks. Browser target redirected to `/login` without an authenticated session; screenshot inspection of the protected IAM surface was unavailable.
