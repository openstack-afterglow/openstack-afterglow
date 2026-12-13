# Tasks

- [x] Synchronize versions to 1.43.3, CHANGELOG, ARCHITECTURE
- [x] Exact-SHA CI, tag, GitHub Release, images and Helm (tag 1.43.3 = 2743e597; push and tag CI green; images api 196fa3e6 / frontend 723881f0 / worker 828a782a)
- [x] Roll out to the DMS Lab controllers (c1 → c2 → c3): the reconfigure ran rc 0 but a concurrent 1.44.0 pin took precedence; controllers run 1.44.x, which contains this release unchanged
- [x] Owner confirmation of the Build & Run screen: alpine import, dev VM start, delete — verified on 1.44.1 after the integration was enabled (see palimpsest-member-role-access)
