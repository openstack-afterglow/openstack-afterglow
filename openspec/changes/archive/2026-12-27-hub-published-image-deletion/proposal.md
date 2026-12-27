# Hub published image deletion

## Goal
Allow a signed-in user to find and remove eligible Hub publications, without implying that shared layer bytes are removed. Keep the Hub authoritative and never use a privileged substitute identity.

## Current dashboard and Hub contract
- HubArtifactsPanel lists legacy layers, builds and exports. A layer is not necessarily a published image; the Hub exposes no layer deletion route.
- HubBuildRunWorkspace lists image jobs and already supports deleting terminal jobs through `DELETE /v1/image-jobs/{id}`. Reuse that flow rather than duplicating it; check its handling of 404 and uncertain outcomes against the requested semantics.
- The dashboard does not currently list the Hub published-image catalog. The browser proxy does not currently allow its routes.
- Hub commit 87bbf431226cdaf401a7f941b16af06cf2466146 documents `GET /v1/published-images` and `DELETE /v1/published-images/{id}`. Direct deletion requires the caller's Keystone identity, matching creator and project, and writer capability. A job publication must instead be removed through the job. The Hub returns 404 without distinguishing missing from foreign, 409 for conflicts, 429 for rate limiting, and 204 for success. Layer rows and bytes remain.
- A timeout after deletion is an unknown result; refresh and inspect rather than reporting success or automatically retrying. Existing instances retain their layer data.

## Boundaries
No real Hub requests, deployment, push, or production resource changes. Use mocked tests. Present only actions justified by current identity and server-provided fields; the server remains authoritative. Do not infer permission merely from visibility.

## Response details and implementation risks
The list endpoint returns an object with `items`, not a bare array, and uses offset/limit pagination (maximum 200). Authenticated item projections contain `id`, `name`, `project_id`, and `created_by` only when the caller is the creator; absent `created_by` must not be interpreted as ownership. `image_value` includes manifest and nodes, so validate and bound response handling. The image-job receipt exposes `published_image_id`, but the job listing is bounded to 100; absence from that list is not proof an image has no associated job. A 409 remains authoritative.

The existing job controller forgets a job on any 404, without distinguishing an absent job from a foreign one, and checks upload capability rather than a separate delete flag. Review these behaviors against current Hub permission semantics and requested refusal reporting rather than presenting 404 as proof of successful deletion.

## Verified upstream deletion and BFF constraints
At Palimpsest `87bbf431226cdaf401a7f941b16af06cf2466146`, both image deletion routes use `_legacy_writer`, which requires `packages:write`. In `/v1/me` that action is represented by `capabilities.upload`, whereas `capabilities.delete` represents a different action (`packages:delete`). Do not substitute the latter for the writer check without changing the Hub contract. Identity and authorization must still be checked again by the Hub.

Afterglow's `service_proxy.proxy()` uses the resolved caller token and `connection_project_id` for `X-Auth-Token` and `X-Project-Id`; when the logical project differs it adds `X-Target-Project-Id`. The new catalog/delete path should fail closed before forwarding if the resolved logical and connection projects differ, instead of assuming that an administrator target can act as the user in that project. Exercise this at the real BFF boundary, including no upstream call on mismatch and denial of package-key access. No privileged or service-token fallback is acceptable.

The upstream direct-delete service uses the image ID as the image-job ID for its job-conflict check. Its 409 details at this revision include `image belongs to an image job; delete the image job`, `image is used by an instance`, `managed images cannot be deleted`, and `image is referenced by another resource`. If translated to stable BFF codes, use an exact allowlist and a generic conflict fallback; do not expose arbitrary upstream text. A 404 means absent **or** not owned in the caller project, not proof that a previous attempt succeeded. Retain the existing job on a 404 refusal and display a localized ambiguous reason. The existing job controller currently removes it on 404 and must be corrected with a regression test.

A successfully deleted job or image must be distinguished from a timeout or connection loss. For an unknown result, do not automatically resend; prompt the user to reload and inspect. A sequential multi-delete queue must account for the Hub's shared 30/minute limit and `Retry-After`, stop or explicitly reconcile uncertain results, and preserve a result for each selected row. A bounded list of 100 jobs cannot prove the absence of a matching job; treat a direct-delete 409 as authoritative.
