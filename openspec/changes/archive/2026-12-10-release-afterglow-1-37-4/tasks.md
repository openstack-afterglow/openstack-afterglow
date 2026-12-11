# Tasks

- [x] Synchronize versions to 1.37.4, CHANGELOG, ARCHITECTURE and API docs
- [x] Exact-SHA CI green (`638d9a08`), immutable tag 1.37.4, GitHub Release (2026-12-10 17:59 UTC), images and Helm published
- [x] Lumen 0.6.26 rolled out first (17:23-17:29 UTC) and verified (digests, restart 0, migrate silent, ready 200, shared Keystone client 0.59 s then ~0.04 s)
- [x] Per-controller reconfigure 17:50-17:58 UTC; digests api `45ce7802ab97`, frontend `9eb7b13e2834`, worker `b3d236dfce27`; census 260/172/262, 0 unhealthy, public health 200, new route unauthenticated 401. mysqldump was not possible (account permission 1044); no DB change
- [ ] Administrator confirmation of the domain statistics owner list, chat statistics layout and tools page latency (user)
