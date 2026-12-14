## Implementation Tasks

- [x] Reproduce the real composer path in a production container (`flavor_composition.options`: 129 variants, 14 shapes, directory 250 ms, pool 280-450 ms, quota 60-120 ms, capacity 350-590 ms) and the warmed authentication chain with a per-call trace (the tail after the prefetch was six Keystone calls).
- [x] Parallel project lists in the pool directory, ordered judgement.
- [x] Shape worker count 8 -> 16 (A/B, alternating runs: shape reads 299 -> 203 ms; 10 workers no gain).
- [x] Authentication prefetch stage three (groups and members, manager users) and `_projection` in stage two.
- [x] Tests: directory lists concurrent and bounded with the same result, failure/invalid-domain precedence both ways; warm covers the group-managed Default project for a plain member with identical read set and zero reads left for the ordered pass; the group read and the manager user read overlap. Mutations (no stage three, serial stage three, serial directory, list errors raised first) are caught.
- [x] Architecture note and changelog.
- [ ] Release, roll out c1, c2, c3 one at a time, and compare `ms_auth`, `ms_directory`, `ms_capacity_*` and composer-options totals from real requests.

## Container measurements (c2, alternating old and new code in one process)

| | old | new |
|---|---|---|
| composer options (21 runs), median / p25 / p75 | 760 / 716 / 854 ms | 635 / 556 / 726 ms |
| `ms_directory` median | 253 ms | 149 ms |
| `ms_capacity_shapes` median | 315 ms | 223 ms |
| ordinary member authentication chain (10 runs), median | 312 ms (415 ms without any prefetch) | 220 ms |
| native calls left for the ordered pass after the prefetch | 6 | 0 |
