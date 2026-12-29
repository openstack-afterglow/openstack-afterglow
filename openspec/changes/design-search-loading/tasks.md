- [x] Replace local regex search in the five requested feature areas; document retained native queries.
- [ ] Migrate remaining audited areas in groups and review headers and spanning rows.
  - [x] Project buckets and file-storage detail.
  - [x] Cluster detail, administrator Swift inventory, usage report and instance observability.
  - [x] Project database detail and drawer.
  - [x] Cover the 1.58.39 table regressions with rendered tests; scan statically resolvable widths.
  - [ ] Review other audit inventory routes and validate dynamically constructed table headers/cells.
- [ ] Run frontend tests, Svelte, localization and architecture checks.

Native lookups retained: Palimpsest Asset Search (`q` across Hub, packages and cloud environments); Hub layers (exact name, digest prefix, kind, architecture and disk format); admin library catalogue (source and name/digest `q`). Native package deep links and version pagination remain unchanged. The Swift all-folders read still fetches the whole inventory before matching literal paths locally; it does not send a search expression to Swift.
