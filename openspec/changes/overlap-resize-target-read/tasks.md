## Implementation Tasks

- [x] Read the first twelve production composer-options requests: total p50 3,261 ms = auth 1,446 + resize 910 + options 894; capacity is no longer the critical path (`ms_capacity_wait` p50 16 ms).
- [x] Measure the two reads of `owned_resize_target` in a production container: server 212 ms, catalog 603 ms, serial 816 ms, concurrent 592 ms (15 runs).
- [x] Catalog read concurrent with the server read, checks first.
- [x] Resize target as a task overlapped with the options pre-work, awaited before the evaluation, always awaited before the response, cancelled on failure.
- [x] Tests: catalog read starts with the server read; denied server (404) and unresizable server (409) win over a failing catalog; a catalog failure surfaces for an owned resizable server; the target resolves only after the directory read began (serial code would time out) and the evaluation receives it; a rejected target fails the route (also when the options work returned early); the task is cancelled when the options fail; no instance means no target. Mutations (serial catalog, target awaited first, no final await, no cancel) are caught.
- [x] Architecture note and changelog.
- [ ] Release, roll out c1, c2, c3 one at a time, and compare `ms_resize`, `ms_resize_wait` and composer-options totals from real requests (the watcher reports them).

## Next candidates (not done)

- The project catalog read (603 ms) is now the larger half of the target resolution; a modern server carries its own flavor snapshot, so the catalog may not be needed for the current flavor.
- Authentication tail (about 330 ms): the unscoped token exchange next to the prefetch, the JWT project's reads.
- `ms_quota` after `ms_pool` (about 100 ms).
