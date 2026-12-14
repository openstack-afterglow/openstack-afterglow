## Implementation Tasks

- [x] Measure the capacity split in the production container before choosing the change.
- [x] Concurrent `_HostFacts.fetch` with serial-order failure semantics; facts overlapped with roots and shapes in `_project`.
- [x] Request log sub-phases for the capacity stages.
- [x] Tests: three Nova reads concurrent and identical to the serial result; facts read while Placement is read and inventories not planned before them; a facts failure is the one reported when Placement also fails. Mutations of each rule are caught (an equivalent mutant is a facts failure swallowed during planning, which the verdict loop re-raises).
- [x] Existing single-shape test narrowed: it now forbids the shape/inventory pool only, because the facts read always overlaps the roots read.
- [x] Architecture note and changelog.
- [ ] Release, roll out c1, c2, c3 one at a time, and compare `ms_capacity_*` and composer-options totals in production.

## Container measurement (c2, 8 alternating runs each, identical results)

| | old | new |
|---|---|---|
| one evaluation, median / min / max | 567 / 491 / 684 ms | 348 / 304 / 409 ms |
| three concurrent evaluations, median / max | 813 / 936 ms | 694 / 779 ms |

New phases (last run): roots 27, shapes 247, facts 203 (overlapped), inventories 42 ms. Shapes are now the largest block (17 queries over 8 workers, three rounds). Worker counts 8, 10 and 17 were within noise (343-370, 304-356, 245-306 ms) and were not changed.
