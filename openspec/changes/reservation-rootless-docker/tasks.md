- [x] Provision rootless Docker and advisory state without changing an existing engine.
- [x] Integrate booking account enrollment, GPU isolation and end audit.
- [x] Verify local guest behavior and document test limits, ownership, and user instructions.

GPU hardware execution, Spark, and Ubuntu AppArmor policy enforcement were not verified locally.

## Local verification

- [x] Focused backend pytest (guest tools, external servers, resident access/end/limit, resident and reservation APIs): 7 files, 234 passed, 4 skipped, 5 warnings.
- [x] Backend Ruff lint and format checks passed; 1,159 files already formatted.
- [x] Frontend i18n check: 0 errors, 0 warnings, 73 namespaces, 17,174 source messages. Scan: 0 hard-coded Korean lines across 1,681 files.
- [x] Regenerated the experience catalogue and passed its consistency check; regeneration produced no diff.
- [x] Ubuntu 22.04 arm64 local guest: `ALL-OK`; rootless grant/run, synthetic device filtering, clean revoke with 0 remaining processes, same-account rebooking and second revoke. The initial GPU audit failure was caused by fixture nodes left behind without a driver. Test containers, volume and image removed.
- [x] Svelte check: fixed two stage translation-key type errors; rerun reported 0 errors and 17 unrelated warnings in 11 files.
- [x] Architecture reviewed and stamped; staged and working-tree architecture guards passed.

## Rollout fix

- [x] docker.io hosts, shadow revision upgrade (DGX Spark), repository/AppArmor conflicts, verified readiness, installer revision retry.
- [x] Guest fixture: Ubuntu 22.04/24.04 arm64 with preinstalled docker.io, conflicting site repositories and a fake GPU/CDI generator; 24.04 and 22.04 stock.
- [ ] Verify on real NVIDIA hardware and DGX Spark after deployment.
