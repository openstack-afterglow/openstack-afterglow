## Implementation Tasks

- [x] Timeline every HTTP call of a composer evaluation in the c2 container; measure Placement parallel speedup (1,060 -> 162 ms for 14 queries).
- [x] Concurrent shape and inventory reads in `flavor_capacity._project` with serial-equivalent failure reporting.
- [x] Overlap host capacity with the pool snapshot and quota in `evaluate_project_flavors`, cancelling it on early exit.
- [x] Tests: concurrency and equality with serial reads, once-per-provider inventories, failed shape reported once, inventory outage, single shape stays serial, overlap with the pool read, cancellation, capacity failure still blocks. Six mutations caught.
- [x] Container comparison: evaluation 3.0 s -> 1.0 s (5 runs each).
- [x] Architecture note and changelog.
- [ ] Release 1.44.2, roll out c1, c2, c3, and re-measure the production p50 of the three flavors endpoints; archive this change and `fix-flavors-endpoint-cost` when the composer-options goal (under 3 s) is met.
