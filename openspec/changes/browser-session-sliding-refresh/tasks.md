## Implementation Tasks

- [x] Slide refresh expiry on every issue; keep the 30-day absolute cap and native expiry bound.
- [x] Move the refresh JWT to an HttpOnly cookie on all token-issuing endpoints; clear it on logout.
- [x] Accept cookie refresh only from the exact configured frontend Origin with same-site Fetch Metadata.
- [x] Raise `session_timeout_seconds` default and clamp to 30 days in settings, examples, Helm, Kolla, and the K8s generator.
- [x] Share the browser session across tabs (BroadcastChannel, Web Lock, restore on load).
- [x] Update the backend pytest and frontend vitest coverage for cookie refresh, sliding expiry, cap, and tab sync.
- [x] Update ARCHITECTURE, security, deployment, and auth API docs.
- [x] Allow the console-log app shell through SSR without the marker and restore a same-origin peer session before client route guards.
- [x] Recheck same-origin peers after terminal cookie-refresh failures before clearing the shared SSR marker; renew the marker on authenticated peer requests and tab focus.
- [ ] Native Keystone 30-day token expiration and Fernet key retention rollout (separate operator approval).
