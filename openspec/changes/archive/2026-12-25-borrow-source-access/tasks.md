## Implementation

- [x] SQL 132 access records, trust delegation, one-step role fallback, idempotent cleanup.
- [x] Refuse with `return_unavailable` or `source_quota` before the volume leaves; nine locales.
- [x] Loans without an access record keep working.
- [x] Tests that enforce Keystone's role and trust checks; MariaDB tests.
- [x] API, user, architecture documentation and changelog.

## Not verified

- Real Keystone, Cinder and Nova. The first borrow, return, and return after role loss on a real deployment are still to be tried.
