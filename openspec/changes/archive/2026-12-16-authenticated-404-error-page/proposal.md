# Proposal: authenticated-404-error-page

## Why
On production 1.54.3, opening or reloading a missing URL while signed in did not show the error page:
`hooks.server.ts` replaced every authenticated HTML 404 with the home page SSR (HTTP 200). The client
hydrates the home route's embedded data, so `/zz-missing` showed the landing page. Below the first path
segment the home HTML's relative `./_app/...` assets resolved under the requested path and returned 404, so
`/dashboard/zz-missing` and `/dashboard/chat/projects/abc` showed an unstyled, non-interactive page.

The fallback was added for routes that could only 404 during SSR because client credentials are absent.
No such route remains: the only `error(404)` loads (chat workspace ID format, docs slug) do not depend on
credentials.

## What changes
- Remove the authenticated app-shell fallback; the SvelteKit 404 response (root or console error boundary,
  HTTP 404) reaches the browser unchanged.
- Unit tests assert that authenticated 404s keep status, body and security headers.
- `ARCHITECTURE.md` and `docs/security.md` drop the fallback description.

## Out of scope
API, backend, permissions and the anonymous login redirect are unchanged.
