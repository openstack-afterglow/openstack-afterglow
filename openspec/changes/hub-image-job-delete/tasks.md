## Implementation

- [x] Admit the exact image-job DELETE path with a zero-byte body limit in the browser Hub gateway.
- [x] Add `deleteJob`, controller removal state and the ID-confirmed delete button for finished jobs, with all locales.
- [x] Cover the gateway contract and frontend delete flow with regression tests.
- [x] Update the Palimpsest guide, architecture and Unreleased changelog.

## Verification

- [x] Run backend contract pytest (102 passed), frontend selectors (35 passed), i18n check, svelte check (0 errors) and `npm run test:gate` (rc 0).
- [ ] Release Palimpsest Hub 0.3.47 and this Afterglow change, then delete the duplicate SYSTEM jobs through the dashboard.
