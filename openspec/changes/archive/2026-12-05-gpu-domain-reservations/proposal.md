## Why

The prototype provides a shared calendar for reserving individual GPU resources, conflict checks, early completion, and live/history telemetry. Afterglow already owns domain GPU policy and instance GPU telemetry, but users cannot reserve GPU capacity before an instance exists. Add a domain-scoped workflow that reserves an approved GPU profile and provisions a Nova instance for the reservation, rather than requiring a pre-running VM.

## What Changes

- Add persistent domain/project/user GPU reservations with an approved GPU profile, requested count, requested instance configuration, start/end time, lifecycle status, and linked Nova instance.
- Reject overlapping requests that exceed a domain profile's capacity. Keep reservations isolated by exact native domain and project authority.
- Ten minutes before the requested start, create the instance when fresh domain GPU capacity is free. If an earlier reservation still owns the requested profile capacity, shelve-offload that reservation's instance before provisioning the next one. If capacity is occupied by an unrelated instance, do not mutate it; retry the creation at the requested start and surface an unavailable/uncertain outcome if placement still fails.
- At reservation end, look ahead for a later reservation of the same domain GPU profile. If one exists, shelve-offload the current reservation's still-running instance before the next launch; preserve its volumes and never delete it. If no later reservation exists, leave the instance running and show a warning.
- Add a domain GPU calendar/list and capacity view, with per-instance GPU utilization/memory, guest root-filesystem used percentage, disk allocation, disk I/O, and network I/O history. Reuse existing Prometheus/Gnocchi metrics where available; report missing, partial, or unavailable measurements honestly.
- Reuse approved profiles, existing project GPU admission, standard Nova/Placement allocation, existing instance creation safeguards, and background work coordination. Do not claim control over direct Nova API/CLI requests.
- Exclude prototype-only PC enrollment agents, shared-host SSH accounts, and password issuance. Afterglow users access the Nova instance through existing project authentication and supported SSH mechanisms.

## Capabilities

### New Capabilities
- `domain-gpu-reservations`: time-bounded domain GPU reservations, scheduled instance creation, calendar/capacity views, and reservation-linked GPU monitoring.

### Modified Capabilities
- None. Existing domain pool policy and GPU quota authority remain authoritative and are not rewritten.

## Impact

- Add a forward-only backend SQL migration and persistent reservation model/service/API.
- Register a coordinated background worker that launches due reservations through existing Afterglow instance provisioning policy.
- Add a responsive frontend reservation/monitoring route, localized strings, and tests.
- Update `ARCHITECTURE.md` and relevant GPU/instance documentation. Native Nova/Placement remains the actual GPU allocator. A reservation may reclaim only an Afterglow reservation-owned instance, and only when a later booking needs that profile. Reclamation uses shelve-offload, preserves disks, and never deletes. Unrelated Nova allocations remain untouched and can make a launch unavailable.
- Scheduled creation must not persist plaintext passwords, bearer tokens, or arbitrary user-data. Store only the allow-listed instance configuration needed for this GPU workflow; use existing SSH-key/GitHub access paths.
