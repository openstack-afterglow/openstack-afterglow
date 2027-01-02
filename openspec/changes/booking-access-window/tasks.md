# Tasks

- [x] Reserve migration and wire immutable bootstrap/verification.
- [x] Store and surface domain policy and actual early/compute login bounds.
- [x] Enforce early/compute transitions, early cancellation, and same-account precedence.
- [ ] Preserve non-GPU sessions and open a verified post window after compute.
- [x] Update console and MCP connection guidance and API docs.
- [x] Verify the implemented early path with backend, Ubuntu guest and console checks.

### Implementation checkpoint

- [x] Add an internal guest grant that requires verified GPU denial before opening a fresh booking account and cannot downgrade a live compute grant.
- [x] Enforce timed compute withdrawal while preserving non-GPU work: deny new opens first, then end every holder of a descriptor, mapping or queued file while the account's slice is frozen, and look again. Fail closed to the full cleanup.
- [x] Hand the GPUs to the next booking once the guest confirmed that; end the window at the next booking of the same person.
- [x] Test with processes that really hold a device in Ubuntu 22.04 and 24.04 guests, and the scheduler order and times.

The resident worker now uses the early mode for new or edited bookings on ready resident and external guests. Early connections end at promotion and require a fresh login. On-demand boot timing is unchanged. What is not guaranteed after a booking is listed in `docs/api/booking-access-window.md`.
