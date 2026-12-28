# Tasks

- [x] Reserve migration and wire immutable bootstrap/verification.
- [ ] Store and surface domain policy and reservation login bounds.
- [ ] Enforce pre/start/end/post transitions, cancellation and same-account handoff.
- [ ] Update console and MCP connection guidance and API docs.
- [ ] Verify with backend and Ubuntu guest tests and console checks.

### Implementation checkpoint

- [x] Add an internal guest grant that requires verified GPU denial before opening a fresh booking account and cannot downgrade a live compute grant.
- [ ] Enforce timed compute withdrawal while preserving non-GPU work. Changing `DeviceAllow` controls new opens, but does not revoke open or passed device files or GPU mappings. `/proc` and driver observations alone do not establish that a surviving process has no such reference.

The worker does not call the new guest mode. Resident and external booking access remains unchanged; on-demand boot timing remains unchanged.
