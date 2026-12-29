# Topology workbench browser evidence

Chromium headless on loopback with the Afterglow tutorial datasets (`?tutorial=on` and `?tutorial=admin`), on dev 1.58.41. No backend, operational API or packet stream was used. File names give the role or section and the viewport width: 1440 x 900, 1920 x 1080 and 390 x 844.

- `before-admin-canvas.png`: canvas view before the workbench existed (dev 1.58.26).
- `user-*`, `admin-*`: workbench with a network open; `*-instance` and `*-inspector` with an instance selected.
- `ports-*`: logical ports on the network, instance and router detail pages.

A script measured each step for both roles and all three sizes: no document or main scrollbar on the topology pages, no overlapping cards, no cable behind a card, no horizontal overflow in the panels, no console warning, error or page exception. On 390 px the camera keeps a 60% zoom, so some cards start outside the view until Fit or a drag. This does not test assistive technology or tenant infrastructure.
