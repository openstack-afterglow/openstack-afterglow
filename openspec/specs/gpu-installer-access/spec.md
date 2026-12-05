# gpu-installer-access Specification

## Purpose
Ensure the canonical GPU monitoring installer is included in the frontend client assets and served anonymously before SSR authentication. Preserve existing authentication behavior for requests that miss the asset and for unmatched script paths.
## Requirements
### Requirement: Anonymous download of the canonical GPU installer
The production frontend build SHALL include the canonical installer at `build/client/install-gpu-monitoring.sh`. The adapter-node handler SHALL serve an existing client asset at the exact `/install-gpu-monitoring.sh` path before prerendered and SSR handlers, independent of `hooks.server.ts` exemptions. If the asset is absent, the request falls through to the existing SSR authentication behavior. Unmatched script paths SHALL retain their existing authentication policy.

#### Scenario: Canonical installer is packaged
- **WHEN** an unauthenticated client requests `/install-gpu-monitoring.sh` and the deployed client assets include the canonical file
- **THEN** adapter-node returns HTTP 200 with the canonical installer bytes before invoking SSR hooks

#### Scenario: Canonical installer is missing from client assets
- **WHEN** an unauthenticated request for `/install-gpu-monitoring.sh` misses the client asset handler and reaches SSR
- **THEN** the existing SSR authentication behavior redirects the request to `/login`
- **AND** the response is not represented as the canonical installer

#### Scenario: Unmatched script path
- **WHEN** an unauthenticated client requests an unmatched script path such as `/install-gpu-monitoring.shx`
- **THEN** the existing authentication behavior remains in effect

