## ADDED Requirements

### Requirement: Finished image job deletion

Afterglow SHALL admit `DELETE /image-jobs/{job_id}` for browser JWT callers under `/api/v1/palimpsest/hub`, with a canonical hyphenated UUID and no request body, and forward it to Hub `/v1/image-jobs/{job_id}`. The Build & Run workspace SHALL offer deletion only for `complete` or `error` jobs to callers with write authority, and SHALL require typing the exact job ID before dispatch. Hub SHALL remain the authority for ownership and reference checks.

#### Scenario: Confirmed deletion removes the row

- **WHEN** the caller confirms deletion with the exact job ID and Hub returns 204, or 404 because the job is already absent
- **THEN** the row is removed and later list responses do not restore it

#### Scenario: Refused or uncertain deletion keeps the row

- **WHEN** Hub returns 409, or the request ends with 5xx, timeout or transport failure
- **THEN** the row remains, the refusal or unknown outcome is shown, and the request is not resent automatically

#### Scenario: Unsafe delete requests are rejected

- **WHEN** a browser caller sends DELETE to `/image-jobs`, a malformed ID, an extra segment, an encoded slash, or a non-empty body
- **THEN** Afterglow returns 403 or 413 without proxying
