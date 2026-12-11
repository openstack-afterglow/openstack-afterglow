# Tasks: domain-iam-owner-and-grades

- [x] Migration `117_domain_owners.sql` + `manifest.txt`; `DomainOwner` model registered in `create_tables`.
- [x] `services/domain_owner.py` (single-row owner store, row-locked succession, guards) and `services/domain_iam_grades.py` (grades, succession, system-admin designation).
- [x] `/api/v1/iam/users` (grades), `PUT /users/{id}/grade`, `POST /ownership/transfer`; `/api/v1/admin/domains/{id}/owner` and `owner_user_id` on `/managers`.
- [x] Owner guards: disable (`domain_iam.update_user`, admin update), delete (admin), evict (`domain_membership.remove_user`), manager revoke (`domain_projects.change_manager`); creator becomes owner in `create_domain`/`bootstrap_default`.
- [x] Tests: `backend/tests/test_domain_iam_grades.py` (13); `ownership_journal` fixture and an autouse no-owner store in `conftest.py`.
- [x] Frontend: grade select, owner badge, ownership transfer, error codes, `domain-iam` keys in 9 locales, `IamUsersGrades.test.ts` (7), experience catalog regenerated.
- [x] Domain IAM tables show the header first and `TableLoadingRow` under it.
- [x] Docs: `docs/api/iam.md`, `docs/api/admin.md`, `ARCHITECTURE.md`, `docs/deployment.md`, `CHANGELOG.md`.
- [ ] NOT DONE: browser verification against a running stack (no authenticated IAM fixture was available); only component tests with mocked clients.
- [ ] NOT DONE: login-provider table and non-IAM tables keep the old loading layout.
- [ ] NOT DONE: commit, deployment, applying migration 117 to any shared database, designating owners in existing domains, archive.
