## Implementation Tasks

- [x] Read the first twelve production composer-options requests: total p50 3,261 ms = auth 1,446 + resize 910 + options 894; capacity is no longer the critical path (`ms_capacity_wait` p50 16 ms).
- [x] Measure the two reads of `owned_resize_target` in a production container: server 212 ms, catalog 603 ms, serial 816 ms, concurrent 592 ms (15 runs).
- [x] Check production servers: 63 of 63 carry the embedded flavor snapshot, so the 603 ms catalog read is dead weight for the composer. (A first version read the catalog concurrently with the server; replaced by skipping it, which also removes the speculative read for denied callers.)
- [x] `owned_resize_allocation` for the composer routes, catalog only without a snapshot, checks first; `owned_resize_target` unchanged.
- [x] Resize target as a task overlapped with the options pre-work, awaited before the evaluation, always awaited before the response, cancelled on failure.
- [x] Tests: embedded flavor means no catalog read (and the instance's own allocation is used); no snapshot reads the catalog for its flavor; a denied (404) or unresizable (409) server is refused before any catalog read; a catalog failure surfaces only for an owned resizable server without a snapshot; an invalid snapshot fails closed without the catalog; the target resolves only after the directory read began (serial code would time out) and the evaluation receives it; a rejected target fails the route (also when the options work returned early); the task is cancelled when the options fail; no instance means no target. Mutations (always read the catalog, catalog before the checks, never read it, target awaited first, no final await, no cancel) are caught.
- [x] Architecture note and changelog.
- [x] Release, roll out c1, c2, c3 one at a time, and compare `ms_resize`, `ms_resize_wait` and composer-options totals from real requests (the watcher reports them).
  Evidence: Released and rolled out (1.53.1 onward, now 1.55.3). No real resize composer request reached a controller since; measured in the containers instead. c2/c3 containers on 1.55.3 (admin connection, one request at a time, real project and server; not a user request): create path median 505-606 ms handler time (first run 1,128-1,168 ms, of which cold `ms_directory` 531-618 ms), resize path median 615-653 ms. `ms_resize` median 194-209 ms overlapped with the options work, `ms_resize_wait` median 36-56 ms (max 103 ms), so the resize target no longer adds its own 0.9 s in series.

## Measurement

c2 container: `get_server` 212-215 ms median, `list_flavors` 603 ms, serial 816 ms; with the snapshot the target costs the server read only (about 215 ms), and that overlaps about 180 ms of options pre-work. Expected `ms_resize` plus `ms_resize_wait` in production: roughly 250 ms instead of 910 ms.

## Next candidates (not done)

- Authentication tail (about 330 ms): the unscoped token exchange next to the prefetch, the JWT project's reads.
- `ms_quota` after `ms_pool` (about 100 ms).
