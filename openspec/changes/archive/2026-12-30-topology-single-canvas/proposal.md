# Topology workbench on a single canvas

The workbench shipped in 1.58.42 opened on domain cards and showed one level at a time, with raw UUIDs and piled-up port addresses. Replace that navigation with one GNS3-style canvas.

- Show every device in the response with its links on open. No drill-down and no paging.
- Lay out tiers (external and shared networks, routers, switches, instances) per project. Cards, titles and labels never overlap; cables never run behind a card or along another network's cable.
- Show addresses on hover, focus or selection only, inside the neighbouring cards.
- Name owners: the administrator response gains `owners[]` for every project it mentions. User responses stay unchanged and never reveal another project's name.
- Keep the inspector, connectivity check, instance actions, project scoping and the lane, grid and canvas views.
- No layout dependency: tiers are fixed, so a small packer and grid router replace elkjs (about 1.4 MB).

Supersedes the navigation part of `2026-12-30-topology-workbench`.
