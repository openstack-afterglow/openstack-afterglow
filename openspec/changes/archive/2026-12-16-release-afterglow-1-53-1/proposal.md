# Release Afterglow 1.53.1: status-specific error pages

## Why
Ship the `http-error-pages` change (83e41bf6a) to production: users saw SvelteKit's bare "500 | Internal Error" fallback and a 404-or-generic error page without recovery actions.

## What Changes
- Patch release 1.53.1 of the frontend error boundaries, `handleError` reference codes and the static `error.html` fallback. Metadata: root/frontend package, backend pyproject/uv.lock, Helm chart.

## Impact
Frontend image only in behavior; backend and worker images are rebuilt with the same source. No SQL migration, configuration or Kolla role change.
