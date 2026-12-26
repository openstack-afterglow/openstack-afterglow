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
