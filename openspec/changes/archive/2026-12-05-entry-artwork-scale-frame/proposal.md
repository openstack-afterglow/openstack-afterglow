# OpenSpec Proposal: entry-artwork-scale-frame

## Why
User review (2026-12-05): at the verified viewports the entry scenes read as one design, but at other aspect
ratios the ring size and glyph field of the landing, login and console entry stages visibly differ. Each
AfterglowOrbit sized its ring (`min(.25w, .218h, 235)`) and glyph cell (`w / 200`) from its own box, and
numbered glyph columns from the left edge, so stages of different widths drew different pictures.

## What Changes
1. `afterglowGeometry` / scene `resize` accept an optional scale frame; with it the radius is
   `min(.25 × frame width, .218 × frame height)` (no fixed ceiling) and the glyph cell `max(7, frame width / 200)`.
2. Glyph columns are numbered from the stage centre and the water shimmer uses centre-relative x, so a
   narrower stage is an exact centre crop of a wider one.
3. `AfterglowOrbit basis` measures a hidden probe sized by `--afterglow-basis-width/height`; `sharedClock`
   reads the page clock minus the instance's own pauses.
4. `EntryStage` sets the frame to `--entry-stage-narrow-width` (layout.css: 100vw, 50vw from 1024px,
   `100vw × 1.2 / 2.2` from 1600px — the AuthStudioShell identity column) × `100dvh − --entry-nav-height`.

## Out of Scope
- LoadingState and VM preparation keep box-based scale with the 235px ceiling.
- No layout, copy, API or deployment change.
