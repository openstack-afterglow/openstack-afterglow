# Delete finished Hub image jobs

## Why

Repeated Build & Run submissions can leave duplicate completed image jobs and published images in a project. Members could not remove them from Afterglow, and operators had to consider direct database edits.

## What changes

- Admit `DELETE /image-jobs/{job_id}` (canonical UUID, empty body) in the browser JWT Hub allowlist.
- Add a delete action to finished (`complete` or `error`) job rows. The confirmation requires the exact job ID because job names may repeat.
- Treat 204 and an already-absent 404 as deleted; keep the row on 409 refusals and on 5xx, timeout, or transport uncertainty. A late list response does not restore a deleted row.

## Contract and impact

Requires Palimpsest Hub 0.3.47, which adds owner-scoped `DELETE /v1/image-jobs/{job_id}`. Hub deletes job, ordinary/legacy publication metadata and retention references, keeps shared layer bytes, and refuses jobs referenced by instances, launches, managed or extension images with 409. No Afterglow migration or configuration change.
