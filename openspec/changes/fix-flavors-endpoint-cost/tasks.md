## Implementation Tasks

- [x] Profile the three endpoints in the c2 backend container: raw vs SDK flavor listing, Keystone logins, Placement calls, proxy lookup.
- [x] Raw-JSON fast path for flavor list and visibility with SDK fallback; ACL-checked connections unchanged.
- [x] Shared service token for compute-pool operator reads; drop a rejected token on 401.
- [x] Tests: fast path equals SDK path, irregular response, paginated (rel=next) listing and incomplete row fall back, ACL-checked connection never uses the unfiltered listing, operator uses the shared token, 401 invalidates and 500 does not.
- [x] Real-data comparison on c2: list_flavors 1205/508 -> 503/14 ms (wall/CPU), visibility 833/429 -> 460/10 ms, composer-options 3.55 -> 2.97 s with logins 5 -> 0; results identical to the SDK path for 295 flavors.
- [x] Architecture note and changelog.
- [ ] Release, roll out, and re-measure production request latency for the three endpoints; then archive this change.
- [ ] Follow-up candidate, not in this change: bounded parallelism for the sequential Placement `allocation_candidates` calls and `flavor_capacity` shape CPU.
