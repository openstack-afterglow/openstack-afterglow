## Implementation

- [x] Report `service_disabled` for disabled integrations in the project permission snapshot.
- [x] Show one integration-off notice on the Palimpsest workspace (nine locales).
- [x] Default Kolla `afterglow_service_palimpsest_enabled` to `enable_palimpsest`; update the Kolla README.
- [x] Rewrite the Palimpsest guide's role section and the permissions API doc.

## Verification

- [ ] Backend permissions endpoint test, frontend packages page tests, Kolla contract, architecture guard and `npm run test:gate`.
- [ ] Production: enable the integration on the DMS Lab controllers and verify a member-role session reaches Build & Run (import, VM start, delete).
