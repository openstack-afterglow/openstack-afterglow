# Admin bulk instance action routing and error details

## Why

The administrator instance list sends bulk operations to the project-scoped endpoint. That endpoint rejects instances owned by other projects, while the UI discards individual failure details. System administrators need the administrator-owned mutation paths and actionable per-instance errors.

## What changes

- Route bulk start, stop, and delete through existing administrator-only per-instance endpoints, with at most four concurrent requests.
- Keep partial success and show each failed instance name with its safe HTTP status.
- Map Nova 4xx action failures to safe status-only diagnostics; retain existing 5xx sanitization.
- Document the routing and error-display contract; add focused frontend and backend tests.

## Scope

No new endpoint, permission, schema, or migration. Nova 5xx details remain redacted by the shared HTTP exception policy.
