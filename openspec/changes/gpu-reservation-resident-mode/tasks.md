## Implementation Tasks

- [x] Add forward-only migration 113 (domain mode, resident instances, reservation mode/lane/account/key/floating-IP columns), manifest checksum and ORM models.
- [x] Add domain-manager mode selection with blocked switches, resident instance registry, lane-exclusive resident reservations with idempotent create/update, and owner-only SSH access in reservation responses.
- [x] Add the resident worker: keep registered VMs running with a floating IP, publish and withdraw per-reservation SSH grants through Nova metadata (withdraw before the next grant, never remove a successor's grant), and never replace a VM in error.
- [x] Add the in-VM access agent (script part, metadata only, self-expiring, managed accounts only) and on-demand cloud-init account creation; attach floating IPs to on-demand reservation instances.
- [x] Add resident time-series API and responsive timeline, access panel, manager mode and resident panels, localized error codes and nine locale catalogs.
- [x] Add pytest for lane exclusivity, mode switching, grant/revoke/handover, agent behavior and HTTP wiring; add Vitest for the timeline, access panel, mode panel, validators and error localization; run synthetic browser QA.
- [x] Update `ARCHITECTURE.md`, `docs/user-guide.md`, `CHANGELOG.md`; run architecture stamp/check.
- [ ] Commit only after `npm run test:gate` is green. It stops in this checkout at failures that reproduce on clean HEAD with the same local config (installer and local-services JS suites, `test_host_health`, `test_site_branding`), plus `IamProjects.test.ts` in an IAM area that has uncommitted changes not made for this feature.
