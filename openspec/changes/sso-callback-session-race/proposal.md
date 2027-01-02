# Proposal: sso-callback-session-race

## Why
Organization SSO (GitLab) sign-in sometimes stopped at `/auth/callback` with only "로그인 화면으로 돌아가기".
The code exchange (`POST /api/v1/auth/providers/callback`) takes about 5.5–7 s on DMS Lab. The callback page
abandoned the exchange on any auth-store change, then revoked the issued session with `POST /auth/logout`, which
also deletes the browser's refresh cookie. Changes that triggered it:
- the root layout's `restoreBrowserSession()` on `/auth/callback` (peer request, then cookie refresh of the previous session);
- a peer tab's state broadcast, including a second SSO login finishing in another tab.
Production backend logs on 2026-12-17 show two successful callbacks followed within one second by a logout of
the same session (03:18:17 and 08:44:14 UTC), each 9 s after another callback succeeded.

## What changes
- The root layout does not start `restoreBrowserSession()` on `/auth/callback`.
- While the code exchange runs, a session restored or adopted in the tab is superseded by the exchange result.
  Only `logoutInProgress`, `projectSwitching`, or a token cleared after one was present (logout elsewhere)
  abandons and revokes it. The waiting-for-readiness phase and the link/entry flows keep their strict rules.

## Out of scope
Backend endpoints, cookie attributes and the session-sharing protocol are unchanged.
