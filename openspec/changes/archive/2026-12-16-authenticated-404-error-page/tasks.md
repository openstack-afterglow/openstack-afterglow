# Tasks: authenticated-404-error-page

- [x] Remove `shouldSpaFallback`/`serveAppShell` from `frontend/src/hooks.server.ts`.
- [x] Replace fallback tests in `hooks.server.test.ts` with authenticated 404 preservation tests.
- [x] Update `ARCHITECTURE.md` and `docs/security.md`.
- [x] Release a patch version and roll out to production.
- [x] Verify signed-in direct loads of `/zz-missing`, `/dashboard/zz-missing` and `/dashboard/chat/projects/abc` on production.

## Rollout record (2026-12-16 UTC)

- Commit `83c9592c1`, tag `1.54.5`, GitHub Release. CI (Layered Tests, image build) passed on the exact SHA. Images (revision `83c9592c1f71780fe179322843a91dbd4d65cb6b`, also `latest`): api `sha256:157bded1…`, frontend `sha256:a6fe88d5…`, worker `sha256:5d0a4278…`.
- Recovery point `/etc/kolla/afterglow-release-backups/1.54.5-20261216T162229Z` (census, `afterglow_kolla` dump via VIP, kolla inputs, previous 1.54.3 pin). Pin `/etc/kolla/globals.d/zzzz-afterglow-1.54.5.yml`.
- `kolla-ansible reconfigure --limit dms-controllerN --tags afterglow --skip-tags haproxy -e afterglow_start_restart=true` on controller1 → controller3 → controller2 (user-approved per-controller order), each `failed=0`, containers healthy. Census diff: only the nine Afterglow containers changed. Backend logs: 0 ERROR/503 lines in the 10 minutes after rollout; VIP `/api/v1/health` 200.
- Production, signed in (agent-browser): direct loads of `/zz-missing`, `/dashboard/zz-missing` (root error page, HTTP 404) and `/dashboard/chat/projects/abc` (console error boundary with sidebar, HTTP 404) show "페이지를 찾을 수 없습니다" with "홈으로 이동" (`/dashboard`) and "이전 페이지로"; 390 px width has no horizontal overflow.
