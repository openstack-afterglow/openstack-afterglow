# Topology workbench browser evidence

Headless Chrome on loopback with synthetic data in the production response shape (`workbench/fixtures.ts`). No backend or operational API was used. File names give the role, the viewport width (1440 x 900, 1920 x 1080, 390 x 844) and the step.

- `user-*`: one project, 20 instances, 7 networks, 11 or more devices on the busiest switch.
- `admin-*`: three projects in two domains, 20 instances, 7 networks.
- `admin-100-*`: eight projects, 100 instances, 20 networks.
- Steps: `open` (first view), `switch` and `instance` (after a click), `hover`, `search`.
- `ports-*`: logical ports on the network, instance and router detail pages (dev 1.58.41, unchanged since).
- `before-admin-canvas.png`: canvas view before the workbench existed (dev 1.58.26).

- `traffic-*`: floating IPs and measured traffic (this version). `open`, `fip` (one address picked), `unattached`, `instance`, `network`, `off` (traffic off) and `no-data`; `user-100` and `admin-100` have 100 instances. The rates are synthetic and differ per NIC; some instances have none and routers never do, as in production.

The `user-*` and `admin-*` images above were taken before floating IPs and traffic were added and stay as history, together with `measurements.json`. `capture.mjs` now writes `traffic-*.png` and `traffic-measurements.json`, which adds clipped addresses, address size, arrowheads on cards, measured and unmeasured stretches, the toolbar and legend, and frame times with motion allowed.

`measurements.json` holds the values read from the page at every step: overlapping cards, overlapping visible labels, frame titles on cards, text outside its card and cables behind cards (all empty or zero), cards outside the view, zoom, name size in screen pixels and page scrolling. Hover tooltips are left out: they are a single overlay on purpose. The script also reloads after a drag and checks the saved position, and records console warnings and errors.

At 390 px, and at 1440 px with 100 instances, the first view shows every device but names are below 7 px; search, a tap or zooming in is needed to read them.

To repeat: serve `frontend` with `vite dev`, make the tutorial transport return `globalThis.__tarsusTopology` for the two topology endpoints, the next entry of `__tarsusTraffic` for `/topology/traffic` (empty maps when it is null) and `__tarsusHistories[network_id]` for its history (a local patch, not part of the product), then run

    node --experimental-strip-types capture.mjs <base url> <playwright-core dir> <fixtures.ts> <output dir>
