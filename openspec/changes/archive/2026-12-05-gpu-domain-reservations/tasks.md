## Implementation Tasks

- [x] Define reservation input/status/data contracts and add forward-only SQL migration after migration 111; update manifest checksum and migration ledger tests.
- [x] Add domain/project-scoped reservation API with overlap/capacity validation, owner authorization, cancellation, and no-store responses.
- [x] Add durable scheduled provisioning coordination; launch at T-10 when fresh profile capacity is available. Before a subsequent launch, shelve-offload only the previous reservation-owned instance; preserve volumes and never mutate unrelated Nova instances. Retry at scheduled time when unrelated capacity is occupied and preserve unknown outcomes without replay.
- [x] At reservation end, shelve-offload a still-running reservation instance only when a later reservation needs that domain profile. Otherwise leave it running and show the warning. Track GPU utilization, GPU memory, average GPU temperature, guest root-filesystem use, disk allocation, disk I/O, and network I/O with truthful provider statuses.
- [x] Add responsive reservation calendar/list, domain capacity, linked-instance metrics, and all supported locale strings using existing UI primitives and chart policy.
- [x] Add focused pytest coverage for domain/project overlap limits and half-open boundaries, project identity masking, T-10 and start-time launch gating, unlaunched capacity claims, uncertain create, cancellation response, end warning, and monitoring status fidelity; add focused frontend tests and synthetic browser QA.
- [x] Update `ARCHITECTURE.md`, relevant docs, and `CHANGELOG.md`; run architecture stamp/check, focused tests, and callers. Keep `npm run test:gate` as the pre-commit gate.
