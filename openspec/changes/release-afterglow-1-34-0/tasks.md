# Release checklist

- [x] Scope the minor release to the checked-in dev changes since 1.33.0.
- [x] Synchronize package, lock, and Helm release metadata and add bilingual changelog entries.
- [x] Pass the exact-SHA dev and tag CI before publishing (local full gate was run at `0a972729`; the bump commit only changes metadata).
- [x] Publish the numeric tag and bilingual GitHub Release; verify amd64 images, aliases, and Helm.
- [x] Production rollout to the three DMS Lab controllers with the compute and control Kolla reconfigure units (control run with `--skip-tags haproxy` by explicit owner decision).

## Publication evidence

- Source: `fdf6ebc12301723e9c4f68bad8696d90aa0c4454`; annotated tag `1.34.0` points to it and was not moved.
- Dev CI `47536101420` and tag Docker CI `47536980868` (Layered Tests: backend, frontend 1/2 and 2/2, service contracts, version and orchestration, disposable functional) passed; Helm publication `47536980825` passed.
- [GitHub Release](https://github.com/openstack-afterglow/openstack-afterglow/releases/tag/1.34.0) published on 2026-12-05 at 15:43 UTC.
- `afterglow-api`, `afterglow`, and `afterglow-worker` `1.34.0` and `latest` digests matched (`7de27731…`, `ce4cdb80…`, `0e560844…`); all three are `linux/amd64` with revision label `fdf6ebc1`. The images report `1.34.0`, the frontend image contains `build/client/install-gpu-monitoring.sh`, and the API image carries the `instance_id` service-discovery label. The OCI Helm chart and app version are both `1.34.0`.
- Not verified: production behavior; the installer's HTTP response through the production ingress.

## Production rollout evidence

- Recovery point `/etc/kolla/afterglow-release-backups/1.34.0-32kh3yxi` taken immediately before: `afterglow_kolla` dump (117 tables, `Dump completed`, sha256 and `gzip -t` verified, isolated network-disabled restore matched 117 tables and 9 approved usage requests) and a Kolla inputs archive. The previous `zzzz-afterglow-1.33.0.yml` pin was moved into it and replaced by `globals.d/zzzz-afterglow-1.34.0.yml` with the three release digests. The `afterglow-kolla` operator package stayed at 1.33.0 because the role is unchanged between the releases.
- No migration changed (latest SQL `111`). Pre- and post-run probes: `approval varchar(16) NOT NULL DEFAULT 'domain'`, nine approved requests, none applying or uncertain, `bootstrap_schema --verify-only` rc 0 on all three controllers.
- Compute (`--limit compute`, 2026-12-05 16:15-16:24 UTC): rc 2. Compute 1 failed only at `hacluster : Ensure stonith is disabled` because `hacluster_pacemaker` does not exist on controller1; the Pacemaker cluster was already without quorum with controllers 1 and 2 offline (last change 2026-11-19). The run also recreated `hacluster_pacemaker_remote` on all twelve compute hosts from a newer `2026.1-ubuntu-noble` image; no other compute container changed.
- Control (`--limit control --tags afterglow,lumen,waygate,drover,palimpsest --skip-tags haproxy`, 16:26-16:32 UTC): rc 0, failed 0 on all three controllers. Only the nine Afterglow containers were recreated (healthy); no Lumen, Waygate, Drover, Palimpsest, or `lumen_postgres` container changed. Container configuration fingerprints and rendered config hashes were identical to before.
- Runtime: API, frontend, and worker run the release digests on all three controllers and report 1.34.0; public health 200, login 200, anonymous protected health 401, Lumen health/ready/OpenAPI 200, the Lumen workload bridge authenticated (anonymous 401, workload 200), and the public `/install-gpu-monitoring.sh` returns 200 with bytes identical to the repository file. Lumen PostgreSQL: primary TLS on, two standbys streaming async with TLS, no HBA errors.
- Not changed or verified: HAProxy and ProxySQL were skipped; a check-mode diff showed pending items unrelated to this release: Lumen HAProxy client/server/tunnel timeouts 3600s to 21600s (operator-set `lumen_api_proxy_idle_timeout_seconds`, not yet applied), Palimpsest native ProxySQL users and rules (Palimpsest 0.3.5 role output), and a mariadb monitor-user task that reports changed in check mode. The external-frontend entry in that diff is a check-mode artefact: Kolla's stock task renders `map_dom`, then the operator's `/etc/kolla/config/haproxy/services.d/external-frontend.cfg` override task re-renders the exact-host `map_str` version, which was `ok` (identical to the deployed file) on all controllers. `monitoring_sd_token` is not configured in production, so the Prometheus SD `instance_id` path is untested there. A few frontend traffic-ingest requests on controller 2 returned 503 from Redis aggregation timeouts, which fail open.
