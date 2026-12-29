# Topology workbench

Replace the default flat map on both virtual topology routes with a scoped, angular workbench. Keep the legacy views as explicit alternatives (including their existing editing flows).

- Domain → project → virtual switch → subnet → attached devices. Multi-homed devices appear at each relevant network/subnet in the palette, but once per focused canvas. Keep unattached devices discoverable. Unknown ownership is not inferred from a shared-network attachment.
- Fit a bounded page of peers instead of laying out the entire cloud. Show aggregate counts while collapsed; use port-identified orthogonal links in a switch drill-down. Keep camera and layout separate from telemetry updates.
- Preserve existing API scope and mutation authorization. Read richer port and security-group data only for selected resources. Scope local position overrides to the owner and scene; do not save operational data.
- Distinguish missing evidence from zero traffic or denied traffic. Evaluate directional fixed-IP connectivity against loaded port state, router adjacency, and both endpoints’ policies; unsupported or invisible evidence yields unknown. This is configuration analysis, not a probe.
- Use keyboard-operable palette and toolbar, responsive panels, and nine locale catalogs. Compare before/after with synthetic data only.

Live packet observation is intentionally separate: [ADR 0004](../../../../docs/adr/0004-on-demand-packet-metadata.md).
