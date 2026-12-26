# Topology workbench browser evidence

Chrome headless on loopback, Afterglow tutorial datasets (`?tutorial=admin` and `?tutorial=on`). No backend, operational API, or live packet stream was used. The legacy Canvas toggle provides the before comparison against the same admin tutorial dataset.

- `before-admin-canvas.png` — legacy canvas, 1440 × 960.
- `after-admin-overview.png` — workbench overview, 1440 × 960.
- `after-admin-switch.png` — domain → project → switch drill-down and links, 1440 × 960.
- `after-user-interface.png` — instance and expanded port inspector, 1440 × 960.
- `after-user-mobile.png` — stacked workbench, 390 × 844.

The browser check observed rendered links, port details, and no horizontal document overflow for all nine locales at 390 px. No browser runtime exception was reported. This does not test hardware input, assistive technology, Nova lifecycle completion, or tenant infrastructure.

The frontend topology, preference and tutorial regression selection passed 317 tests across 19 files; the synthetic 560-resource case verifies bounded expansion and exact port deduplication. Catalog check and lint scan reported no errors. Python syntax checks covered the four changed backend files and the new filter test. The backend endpoint test and full type check were not confirmed in this environment.
