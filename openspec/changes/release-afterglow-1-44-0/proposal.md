# Release Afterglow 1.44.0

## Why
The image studio loaded slowly, hid results far down the page and offered no shared gallery. Chat could not create images on request.

## What changes
- Image generation dashboard with compact options, inline result with model/tokens/cost, organization gallery and per-image sharing.
- Cached and parallel model/capability loading.
- Chat renders `generate_image` tool results.
- Requires Lumen 0.6.33 (migration 047).
