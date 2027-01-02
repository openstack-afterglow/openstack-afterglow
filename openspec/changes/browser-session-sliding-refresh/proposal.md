## Why

Users were signed out unexpectedly. The browser kept both JWTs in tab-local sessionStorage, so a new tab or a browser restart started logged out, and the refresh deadline never moved past the first login's 7-day window. The requested policy is a 1-hour access session that a refresh token keeps alive for 7 days of inactivity and at most 30 days from the original login.

## What Changes

- Access JWT stays 1 hour (`jwt_access_ttl=3600`).
- Every token issue slides the refresh expiry to `now + jwt_refresh_ttl` (7 days). It is still bounded by the original login's absolute lifetime `session_timeout_seconds` (default and maximum raised from 7 to 30 days) and by native Keystone expiry.
- The refresh JWT moves from response bodies to an HttpOnly, SameSite=Strict `afterglow_refresh` cookie scoped to `/api/v1/auth`. `POST /auth/refresh` takes no body; logout and logout-all delete the cookie.
- All tabs of one browser share the session. Peers exchange access state over `BroadcastChannel`, serialize rotation with a Web Lock, and adopt only equal-or-later issues. New tabs and restarted browsers rejoin from a peer or the cookie.
- The SSR routing hint `afterglow_session` becomes a SameSite=Lax 30-day non-credential marker.

## Capabilities

### Modified Capabilities

- Browser session lifetime and refresh transport.

## Impact

- Backend auth endpoints, session store rotation script, settings defaults, and the example, Helm, Kolla, and K8s configs.
- The frontend refresh coordinator, auth store, and layout route guard.
- Existing sessions have no cookie and need one re-login after deployment. Holding 30 days requires a native Keystone 30-day token expiration and Fernet key retention rollout, which needs separate approval.
