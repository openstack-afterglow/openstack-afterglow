- [x] Replace local regex search in the five requested feature areas; document retained native queries.
- [ ] Migrate remaining audited areas in groups and review headers and spanning rows.
- [ ] Run frontend tests, Svelte, localization and architecture checks.

Native lookups retained: Palimpsest Asset Search (`q` across Hub, packages and cloud environments); Hub layers (exact name, digest prefix, kind, architecture and disk format); admin library catalogue (source and name/digest `q`). Native package deep links and version pagination remain unchanged. The Swift all-folders read still fetches the whole inventory before matching literal paths locally; it does not send a search expression to Swift.
