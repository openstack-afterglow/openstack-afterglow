- [x] Version 1.53.1 metadata and CHANGELOG.
- [x] Exact-SHA CI, tag `1.53.1`, GitHub Release, image digests.
- [x] Production rollout on DMS Lab Kolla controllers and user-path verification.

## Rollout evidence (2026-12-15 UTC)

- Tag `1.53.1` -> `f7373659`; exact-SHA Docker Build & Push (with tests) and tag Docker/Helm workflows green. `1.53.1` and `latest`: api `sha256:7b814e93…`, frontend `sha256:85c18577…`, worker `sha256:80664a96…`, revision label `f7373659` on all three.
- Recovery point `/etc/kolla/afterglow-release-backups/1.53.1-20261215T182148Z`: `afterglow_kolla` dump (124 tables, gzip ok), Kolla inputs tarball, previous pin. Pin `zzzz-afterglow-1.53.1.yml` replaces `zzzz-afterglow-1.53.0.yml`.
- `pull` and `prechecks` (`--limit control --tags afterglow`) rc 0, failed 0.
- Rolling per controller (user-approved), VIP holder last: `kolla-ansible reconfigure -i multinode --limit <host> --tags afterglow --skip-tags haproxy -e afterglow_start_restart=true` on dms-controller1 (18:24-18:26Z), dms-controller3 (18:27-18:29Z), dms-controller2 (18:29-18:32Z). Each failed 0 with 0 haproxy/loadbalancer tasks; backend/frontend/notion worker run the pinned digests, healthy, restarts 0; direct backend `:18020/api/v1/health` and frontend `:18081/health` 200; VIP stayed on dms-controller2; no unhealthy container.
- Census of the three controllers (842 containers): only the nine Afterglow containers changed.
- Public `https://cloud.dmslab.re.kr/api/v1/health` 200; `/invitations/a/b` returns 404 with the new error page title; `/dashboard` without a session redirects to `/login`.
- Two `Managed flavor reconciliation unavailable` errors on dms-controller1 at 18:29:49Z and 18:32:33Z, each right after a peer controller restarted; none on any controller after 18:33Z.
- Not observed: a signed-in console error inside the dashboard layout; a real 5xx reference code in production.
