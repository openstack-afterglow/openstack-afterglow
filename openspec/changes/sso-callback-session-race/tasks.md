# Tasks: sso-callback-session-race

- [x] Skip `restoreBrowserSession()` on `/auth/callback` in `routes/+layout.svelte`.
- [x] Tolerate restored/adopted sessions during the code exchange in `routes/auth/callback/+page.svelte`.
- [x] Tests: `ProviderCallback.test.ts` (restored, adopted-then-rotated, readiness change publish; logout/scope/token-cleared/unmount revoke; approval shown after another session), `rootLayoutAuthGuard.test.ts`.
- [x] `ARCHITECTURE.md`, `CHANGELOG.md`.
- [ ] Release and verify a real SSO sign-in on production with a live previous session.
