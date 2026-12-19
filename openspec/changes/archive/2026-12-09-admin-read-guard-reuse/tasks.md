## Tasks

- [x] Share the authentication operation with `require_admin` for GET/HEAD only, bound to the exact principal of the request.
- [x] Keep the native token exchange and the system:all grant live in a fresh operation.
- [x] Reuse the shared service token for the admin-project connection of `get_admin_os_conn`.
- [x] Regression tests: reuse counts, revoked role/group/token refused, boundaries, shared token reuse and replacement.
- [x] Update test doubles for the new `shared_token` keyword.
- [x] Update ARCHITECTURE.md and CHANGELOG.md; run the backend unit suite, lint and the architecture guard.
