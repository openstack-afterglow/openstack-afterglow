# Tasks: entry-artwork-scale-frame

Base: dev d49b3bf3 (1.33.0).

- [x] Scale frame in afterglowGeometry/scene resize; centre-numbered columns; centre-relative water shimmer.
- [x] AfterglowOrbit `basis` probe and `sharedClock`; EntryStage frame variables; `--entry-stage-narrow-width`.
- [x] Unit tests: frame radius/cell, centre crop equality (narrow == central part of wide), probe measurement and shared clock.
- [x] DESIGN.md, ARCHITECTURE.md, CHANGELOG [Unreleased].
- [x] Chromium measurement at 1440×900, 2560×1080, 1100×1400, 1280×1024, 1920×1200, 820×1180, 390×844: landing and login radius and glyph cell equal at every size; landing→login and login→console frames at 1100×1400 and 2560×1080 keep the ring size while it travels; every transition finished, no page errors.
- [ ] NOT RUN locally: Docker-backed contract/functional gates (CI covers).
