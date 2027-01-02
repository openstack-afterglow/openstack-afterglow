# OpenSpec Proposal: http-error-pages

## Why
A failure that the root error page could not render produced SvelteKit's bare default "500 | Internal Error" page. The existing root `+error.svelte` only distinguished 404 from everything else, offered only a link to `/`, and replaced the console navigation for any failure inside the dashboard. Unexpected errors were not logged with anything a user could quote.

## What Changes
1. `ui/HttpErrorState.svelte` + `utils/httpErrorPresentation.ts`: one localized title/explanation per status family (400, 401, 403, 404/410, 408, 429, 500, 502, 503, 504, 4xx/5xx defaults), one decorative registry glyph and one primary recovery (sign in, reload, home with back). Keys `shared:httpError.*` in nine locales; the obsolete `shell:error.*` keys are removed.
2. Root `+error.svelte` renders the `page` layout; new `dashboard`, `admin` and `palimpsest` `+error.svelte` render the `embedded` layout inside their `main` so navigation stays usable.
3. `hooks.server.ts` and new `hooks.client.ts` `handleError`: 5xx faults get a 12-hex reference (`App.Error.errorId`); the server logs one JSON line (path without query, route, exception type/message/stack). 4xx is neither tagged nor logged.
4. `src/error.html`: static, script-free, bilingual fallback in Afterglow token colors with reload/home links.

## Impact / Risks
- No API, backend, permission or deployment change. The SPA fallback and auth redirects in `hooks.server.ts` are unchanged.
- The static fallback cannot know the locale or the user's chosen theme; it follows `prefers-color-scheme` and shows Korean then English.
- Translations other than Korean are drafts and need native review.

## Out of Scope
Ingress (HAProxy) error pages shown when the frontend container itself is down, and API JSON error bodies.
