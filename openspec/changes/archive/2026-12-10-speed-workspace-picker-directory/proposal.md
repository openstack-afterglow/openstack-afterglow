## Why

Opening the workspace chooser can spend time on repeated native Keystone project reads. Manager project rows also fetch each display label serially, even though the chooser later rechecks the directory after refreshing authority. The attached SSO screenshot separately shows `GET /api/v1/auth/login-options` returning 503 after about 22 seconds; source inspection identifies uncached DB and Keystone reads, but does not establish which production dependency failed.

## What Changes

- Prefetch manager project display rows concurrently with bounded fan-out, while preserving ordered validation and fail-closed behavior.
- Avoid per-project display-name reads for the initial manager candidate snapshot; the endpoint still performs its live post-authority-recheck read before returning.
- Keep the SSO catalog's live native enabled-state and storage checks. Do not cache stale providers or mask 503s; determine the production 503 cause from service-side logs before changing that contract.
- Reuse the existing chooser snapshot and backend scoped-cache behavior; do not introduce a second cache policy.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `workspace-display-cache`: reduce manager directory read latency without weakening live authority checks.

## Impact

- Backend: `backend/app/api/identity/auth.py`, `backend/app/services/project_display.py`.
- Tests: `backend/tests/test_workspace_directory.py` and `backend/tests/test_domain_auth.py`.
- Documentation: workspace architecture and OpenSpec checklist.
- No API, schema, authorization, or frontend behavior changes.
