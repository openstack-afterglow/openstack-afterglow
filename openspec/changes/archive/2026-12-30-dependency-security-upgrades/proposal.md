## Why

The repository had 185 open Dependabot alerts in the Python and npm manifests.

## What Changes

- Upgrade to the smallest patched versions in pyproject, uv locks, package.json, package-lock.json and bun.lock.
- Also upgrade `pyasn1` (0.6.5) and `jsdom` (29.1.1, for `parse5` 8.1.1), found by `pip-audit` and `npm audit` before Dependabot raised them.
- Migrate the frontend to SvelteKit 3, the only line with fixes for the remaining kit advisories.
- Leave GHSA-rr9w-vmjp-9cg9 (Pillow) open: no fixed release exists and `ImageMath` is not used.

## Impact

Frontend build tooling and imports; no API, database or deployment topology change.
