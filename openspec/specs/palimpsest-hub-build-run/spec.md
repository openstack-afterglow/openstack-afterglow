# palimpsest-hub-build-run Specification

## Purpose
TBD - created by archiving change palimpsest-hub-build-run. Update Purpose after archive.
## Requirements
### Requirement: Restricted browser Hub gateway

Afterglow SHALL retain the existing legacy Hub roots and export-ticket behavior. Under `/api/v1/palimpsest/hub`, it SHALL admit only the following additional browser JWT operations and forward them through the existing service proxy to the corresponding Hub `/v1` paths:

| Method | Paths relative to the Hub prefix |
| --- | --- |
| GET | `/instance-options`, `/image-jobs`, `/image-jobs/{job_id}` |
| GET | `/instances`, `/instances/{instance_id}`, `/instances/{instance_id}/connection` |
| POST | `/registry-imports`, `/dockerfile-builds`, `/git-builds`, `/instances` |
| POST | `/instances/{instance_id}/advance`, `/instances/{instance_id}/stop`, `/instances/{instance_id}/resume`, `/instances/{instance_id}/lifecycle/renew` |
| DELETE | `/instances/{instance_id}`, `/image-jobs/{job_id}` |

Every ID path parameter SHALL match the canonical hyphenated UUID pattern. Neither extra path segments nor unlisted methods expand the allowlist. Browser traffic with a raw `X-Auth-Token` SHALL remain rejected, and native `ppk_v1_…` authorization SHALL retain its separate package-only allowlist. The browser's authenticated project and Hub's current authorization, not image visibility, SHALL determine operation eligibility.

#### Scenario: Reject unlisted native operations

- **WHEN** a browser JWT caller uses an unlisted native method/path, a malformed ID, or an extra segment on an otherwise admitted path
- **THEN** Afterglow returns the existing 403 native error without proxying the operation
- **AND** context upload and all published-image routes remain outside the browser allowlist

#### Scenario: Bound admission and prevent caching

- **WHEN** a request exceeds 8 KiB for registry import, 2 MiB for Dockerfile build, 64 KiB for Git build, 256 KiB for instance creation, or 1 KiB for advance; or contains any body bytes for stop, resume, renew, or delete
- **THEN** Afterglow returns 413 before forwarding the request, without unbounded buffering
- **AND** image-job, instance-options and admitted instance-family responses, including connection information, carry `Cache-Control: private, no-store`

### Requirement: Scoped image submissions and receipts

The workspace SHALL offer registry import, inline Dockerfile build, and pinned HTTPS Git build with explicit name, OS family/version, and visibility. Registry and Git host policy remain operator controlled by the Hub. The Dockerfile form SHALL accept optional target, build arguments, and an existing context digest, but SHALL NOT upload a context. Git SHALL require a full 40-hex revision, allow repository-relative context and Dockerfile paths, and SHALL NOT accept Git credentials. The UI SHALL assign an admission UUID before submission and reuse it only for an unchanged, unconfirmed submission in the same authenticated scope. A confirmed admission SHALL release that UUID for future submissions. Changing identity or project SHALL discard prior-scope forms, receipts, and late responses.

#### Scenario: Observe known jobs without replaying mutations

- **WHEN** an image job is queued or building, or admission has an uncertain reply
- **THEN** the workspace uses GET reconciliation rather than automatically submitting again
- **AND** it keeps known IDs distinct from the bounded list window, shows status, output digests, published image ID and safe error text as provided, and offers manual refresh
- **AND** active automatic reads start at roughly ten-second intervals, honor retry guidance, and stop after a bounded idle period

### Requirement: Explicit instance lifecycle progression

The workspace SHALL load authorized instance options and submit a named `dev` or `service` instance (`dev` by default) with boot image, flavor, network, optional SSH key, boot GiB, and writable GiB (default 8, strictly below boot size). Boot size SHALL account for the selected image's minimum disk. Creation SHALL select either an eligible completed job with its exact ordered output digests and `image_job_id`, or explicitly entered ordered layer digests subject to Hub admission. The workspace SHALL not infer launch authority from a visible publication.

#### Scenario: Separate acceptance from starting the VM

- **WHEN** the Hub accepts the instance create request
- **THEN** Afterglow observes the returned instance without dispatching another mutation
- **AND** only `booting` with `provider_phase=volume_ready`, an accepted boot volume ID, and `server_create_attempted=false` can offer explicit Start server using `advance(create-server)` with the original request and volume IDs, subject to the creator and authority gate

#### Scenario: Monitor and act without guessing provider state

- **WHEN** a caller inspects a known instance
- **THEN** controls for Stop, Resume, Renew, Delete, Remove boot volume, and Connection info follow the Hub's state, phase, ownership, and authority rules
- **AND** the explicit delete-volume advance binds the original create request and boot volume IDs and requires `delete_volume_ready`
- **AND** uncertain outcomes trigger observation, not implicit retries or replacement creates; absence from a bounded list is not evidence of deletion
- **AND** after the retry hold, a successful exact instance read releases the mutation lock without removing the unknown notice unless that read establishes the action outcome
- **AND** the UI renders structured errors and available status/result projections as text, distinguishes first result from resumed result, and does not offer a live worker or guest log stream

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
