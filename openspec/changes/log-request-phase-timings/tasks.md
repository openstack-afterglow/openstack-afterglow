## Implementation Tasks

- [x] Measure serialization of the composer response (8-14 ms): not the gap.
- [x] `request_phases` module, middleware collection, `log_request` fields.
- [x] Instrument auth, connection, composer-options and the eligibility/capacity stages.
- [x] Tests: accumulation, cap, propagation through tasks and threads, no leakage between requests, failed handler, real filter and JSON formatter keep the fields.
- [x] Architecture note and changelog.
- [ ] Release 1.44.3, roll out c1, c2, c3.
- [ ] On the first real composer-options request, read `ms_*` from the log line and name where the 2 s gap goes; decide the next change from that (the `_HostFacts` parallelization only if the numbers call for it).
