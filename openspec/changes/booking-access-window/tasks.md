# Tasks

- [x] Reserve migration and wire immutable bootstrap/verification.
- [x] Store and surface domain policy and actual early/compute login bounds.
- [x] Enforce early/compute transitions, early cancellation, and same-account precedence.
- [ ] Preserve non-GPU sessions and open a verified post window after compute.
- [x] Update console and MCP connection guidance and API docs.
- [x] Verify the implemented early path with backend, Ubuntu guest and console checks.

### Implementation checkpoint

- [x] Add an internal guest grant that requires verified GPU denial before opening a fresh booking account and cannot downgrade a live compute grant.
- [ ] Enforce timed compute withdrawal while preserving non-GPU work. Changing `DeviceAllow` controls new opens, but does not revoke open or passed device files or GPU mappings. `/proc` and driver observations alone do not establish that a surviving process has no such reference.

The resident worker now uses the early mode for new or edited bookings on ready resident and external guests. Early connections end at promotion and require a fresh login. On-demand boot timing and full booking-end cleanup are unchanged. Post access deliberately remains closed rather than claiming GPU references were withdrawn.
