# Release Afterglow 1.42.3

## Why

Ship `fix-link-header-502` (drop SvelteKit's `Link` preload response header that pushed 8 pages over the ingress HAProxy header limit) to the DMS Lab production cloud. Production ran 1.42.2; `dev` differed from it only by docs and the tree-neutral merge that records tag 1.40.1, so the release is cut from `dev` as usual.

## What Changes

- Commit `7bea2a1b` on `dev`, push CI (Docker Build & Push) success on that exact SHA, then annotated tag `1.42.3`; Docker Build & Push and Helm Chart Release succeeded. Digests: api `sha256:effec8ec…`, frontend `sha256:70679e96…`, worker `sha256:a2a220d4…`; `latest` equals them, revision label `7bea2a1b…`; Helm chart 1.42.3. GitHub Release 1.42.3 (ko/en) is Latest.
- Rollout 2026-12-13 UTC: recovery point `1.42.3-20261213T100329Z` (DB dump, 124 tables, kolla inputs, previous pin, census); pin `zzzz-afterglow-1.42.3.yml`; `kolla-ansible pull`; compute reconfigure rc 2 with only `dms-compute1` failing at `hacluster : Ensure stonith is disabled` (known), 11 hosts `failed=0 changed=0`; control reconfigure rc 0 (10:13:48-10:18:04Z).
- Result: only the 9 Afterglow containers changed (996 before and after), new digests, healthy, `RestartCount` 0, schema verify-only rc 0 on all controllers, `/api/v1/health` 200, `/api/v1/gpu-reservations` 401, `/` 200, `get_token_info` errors 0.
- The fix itself, verified on production: the 8 routes that returned 502 before (`/dashboard/chat/projects`, `/dashboard/network/topology`, `/admin/topology`, `/dashboard/chat`, `/dashboard/compute/instances`, `/admin/chat/tools`, `/admin/chat/models`, `/admin/monitoring/aodh/settings`) now return 200 through the router listener (`127.0.0.1:18082` on controller2) and through the public address; response headers are about 850 bytes (was up to 16,300) and carry no `link` header. Requested with the `afterglow_session` marker cookie, so only the HTML shell was fetched.
- Still observed, not changed: during the control reconfigure all three `afterglow-api_back` servers went DOWN within 2 s (19:15:49-51 KST host time, `no server available`), as in the 1.41.0, 1.42.0, 1.42.1 and 1.42.2 deployments. The operator package is unchanged (no `deploy/` diff versus 1.42.2). Palimpsest is excluded.

## Verification limits

No browser session of the reporting user was used; the user should confirm the pages open. HAProxy's exact header limit (about 15,360 bytes) is inferred from default `tune.bufsize` 16384 and the observed boundary between 15,217 (200) and 15,369 (502).
