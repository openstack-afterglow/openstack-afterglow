# Release checklist

- [x] Merge `origin/dev` (1.35.2 release) and synchronize 1.35.3 metadata, bilingual CHANGELOG, architecture note and restamp.
- [x] Local gate layers and exact-SHA CI.
- [x] Publish the numeric tag and bilingual GitHub Release; verify images, aliases and Helm.
- [x] Production rollout to the DMS Lab controllers (backup, pin, pull, compute and control units, verification).

## Publication evidence

- Source `fff394c8ccae00db8ba0d29e5fd4dc15a1f2cb0d`; annotated tag `1.35.3`. Dev push CI (Docker Build & Push) and the tag workflows (Docker Build & Push, Helm Chart Release) succeeded on that SHA.
- `afterglow-api` `ff4b8930…`, `afterglow` `8268af10…`, `afterglow-worker` `45d6dee9…`; `1.35.3` and `latest` digests match, `linux/amd64`, revision label `fff394c8`. Helm chart and app version `1.35.3`.
- Local gate on the release tree: architecture guard, experience catalog, orchestration (except `local-services-config`), Kolla contract (35), frontend unit (647 files / 8,908 tests), contract (329), functional (301), `lint:backend` passed. Backend unit: 15,861 passed, 3 failed (`test_host_health`, `test_site_branding`); those pass on a clean HEAD tree and depend on the local untracked `afterglow.conf`. `scripts/local-services-config.test.js` (9 compose-config tests) and `test:cli:install` (19 tests) fail identically on the previous clean HEAD, so they are environment issues unrelated to this release.

## Production rollout evidence (2026-12-09 UTC)

- Starting state: 1.35.2 rolled out by another session at about 08:25 UTC; all nine Afterglow containers healthy, schema `verify-only` rc 0 on all controllers, no ansible process running.
- Recovery point `/etc/kolla/afterglow-release-backups/1.35.3-20261209T090836Z`: `afterglow_kolla` dump (121 tables, `Dump completed`, sha256 and `gzip -t` verified, dump taken from the non-writer node `.12`), Kolla inputs archive (sha256), census of the 15 controller and compute hosts by IP, and the previous pin. No migration in this release.
- Pin `globals.d/zzzz-afterglow-1.35.3.yml` with the three release digests replaced `zzzz-afterglow-1.35.2.yml` (moved into the recovery point). The `afterglow-kolla` operator package stayed at 1.35.2 because `deploy/` is identical between the tags; `install.sh` was not re-run.
- `kolla-ansible pull --limit control --tags afterglow` (09:09-09:10 UTC) rc 0; the three new digests were present on every controller.
- Compute (`--limit compute`, 09:10-09:19 UTC): rc 2, only `dms-compute1` failed at `hacluster : Ensure stonith is disabled` (known); the other eleven hosts `failed=0 changed=0`.
- Control (`--limit control --tags afterglow,lumen,waygate,drover --skip-tags haproxy -e afterglow_start_restart=true`, 09:19-09:23 UTC): rc 0, failed 0 (controller1 changed=11, controllers 2 and 3 changed=6). `palimpsest` was left out as in the three previous rollouts.
- Window census over all 15 hosts by IP (976 containers before and after): only the nine Afterglow containers changed; backend/frontend/notion-worker run the new digests on all controllers, healthy, restarts 0. Schema `verify-only` rc 0 on all controllers. Public `/api/v1/health` 200, anonymous `/api/v1/gpu-reservations` 401, `/` 200.
- Runtime proof: the running backend contains `_graph_lock(conn, wait=True)` in `domain_quotas.py` on all controllers and the frontend bundle contains the new message key. In the production backend container the configured OIDC provider's session-check load took 0.388 s cold and 1-2 ms from the cache. No ERROR log lines, no `get_token_info` error and no identity-provider warning in the first minutes on any controller.
- Not verified: an admin quota save through the real UI (needs an authenticated admin session; the lease is currently contended by the managed-flavor reconciler, so the next save also exercises the wait), and behaviour during a real IdP/DNS stall (not reproducible on demand).
