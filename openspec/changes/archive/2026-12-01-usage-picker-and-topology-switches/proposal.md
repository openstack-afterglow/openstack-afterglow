# Usage-period picker, expiry-action switch and topology grid switches

## Why

- Typing a `datetime-local` value for the usage-period extension is error-prone, and the native control does not show the allowed window.
- The expiry-action `<select>` hides how dangerous "delete" is until a long alert appears.
- The isometric topology grid wired NICs and routers to slab outlines. Reviewers could not see the switch-per-network model or the Internet uplink that the canvas already shows.

## What changes

- New `DateTimePicker` UI primitive: an always-visible month grid with hour and minute columns, bounded by local-minute `min`/`max`, keyboard roving focus, responsive stacking under 480px.
- `UsageScheduleFields` uses the picker.
  - Allowed window: strictly after now (and the start), up to one calendar month past the current expiry. New schedules stop at the creation-clock default.
  - The window is stated as text.
  - The backend `instance_usage` caps and `usageDraftError` remain the final validators.
- Expiry action becomes a two-block `ToggleGroup` (보관 / 삭제). Delete adds a warning icon whose tooltip carries the irreversible-deletion and storage-scope copy. Hover or focus previews it, click pins it, and Escape closes it.
- Topology grid (`topologyIsoScene`):
  - One `switch` node per network slab. All NIC, router, LB VIP and floating-IP paths attach to switches.
  - One Internet cloud linked to each external switch. Routers sit outside slabs between the external and tenant tiers, so the chain reads cloud → external switch → router → tenant switch.
  - Workloads attached to exactly two same-tier networks sit in the overlap of the two neighbouring slabs.
- New `IsoNodeKind` `switch` with glyph and i18n labels. The page maps a switch selection to its network.

## Non-goals

- No backend, API or policy change.
- No change to the lane/canvas topology views or the admin topology.

## Risk

- The creation forms can no longer pick a deadline longer than the one-month default with a reason. Backend support for that path is unchanged.
