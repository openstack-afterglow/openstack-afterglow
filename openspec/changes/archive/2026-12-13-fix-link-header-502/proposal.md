# Fix 502 on pages with a large Link preload header

## Why

Full document loads of some pages returned "502 Bad Gateway: The server returned an invalid or incomplete response." (reported 2026-12-13; HAProxy log: afterglow-frontend_back `invalid response`, error at position 15698). HAProxy `show errors` showed `HTTP/1.1 200 OK` whose header block was 15,694 bytes, of which the `link` header was 14,788 bytes (SvelteKit's modulepreload/preload list: about 150 modules and 48 stylesheets). That exceeds the ingress buffer (default `tune.bufsize` 16384 minus the rewrite reserve, about 15,360). Reproduced in production through the router listener: the 8 routes with headers of 15,369 bytes or more returned 502 (`/dashboard/chat/projects`, `/dashboard/network/topology`, `/admin/topology`, `/dashboard/chat`, `/dashboard/compute/instances`, `/admin/chat/tools`, `/admin/chat/models`, `/admin/monitoring/aodh/settings`); the next largest, `/admin/instances` at 15,217, returned 200. About 15 more routes were within 2 KB of the limit.

## What Changes

- `frontend/src/hooks.server.ts` `applySecurityHeaders` deletes the `link` response header on every path that applies it (public, authenticated, mockup and the app shell fallback). The same preload hints stay in the document `<head>`, the header was `nopush` only, so behaviour is unchanged.
- SvelteKit's `preload` resolve option was not used: it drops the JS hints from the HTML head as well.
- Not changed: HAProxy `tune.bufsize` (operator package, needs an ingress restart) and the near-simultaneous restart of all three API backends during deployments (separate finding, no change).

## Verification

Three new hook tests (public page, authenticated page, app shell fallback) fail on the old hook and pass now; full frontend suite and gates. Production check after rollout: the 8 routes through `127.0.0.1:18082` return 200.
