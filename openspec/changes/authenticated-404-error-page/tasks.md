# Tasks: authenticated-404-error-page

- [x] Remove `shouldSpaFallback`/`serveAppShell` from `frontend/src/hooks.server.ts`.
- [x] Replace fallback tests in `hooks.server.test.ts` with authenticated 404 preservation tests.
- [x] Update `ARCHITECTURE.md` and `docs/security.md`.
- [ ] Release a patch version and roll out to production.
- [ ] Verify signed-in direct loads of `/zz-missing`, `/dashboard/zz-missing` and `/dashboard/chat/projects/abc` on production.
