# Release checklist

- [x] Commit the remaining dev work and synchronize 1.35.0 metadata.
- [x] Pass the full local gate and exact-SHA CI (see evidence).
- [x] Publish the numeric tag and bilingual GitHub Release; verify images, aliases and Helm.
- [x] Production rollout to the DMS Lab controllers (backup, migration 112, Kolla reconfigure units).
- [x] Verify the IOMMU host play is installed in the operator package and registered in stock `kolla-host.yml`.

## Publication evidence

- Source `76098ca318242bb4252df21e000bb9025100fdfa`; annotated tag `1.35.0` points to it. Dev CI (Docker Build & Push x2, Claude Code Review) and the tag workflows (Docker Build & Push, Helm Chart Release) succeeded on that SHA.
- `afterglow-api`, `afterglow`, and `afterglow-worker` `1.35.0` and `latest` digests match (`8f537529…`, `47bcd98e…`, `e354ab4e…`); all are `linux/amd64` with revision label `76098ca3`. The OCI Helm chart and app version are both `1.35.0`.
- Local gate: docs, experience catalog, orchestration/Kolla contract/CLI install JS tests, contract (329), functional (301), lint:backend, frontend (8853) and backend unit passed. The default `-n 4 --dist worksteal` backend run failed on a different single timing-sensitive test in each of three runs (`test_domain_projects`, `test_notion_worker`, `test_redis_failover_retry`); each passes alone, and the same suite with `-n 2` passed 15,820 tests with 0 failures.

## Production rollout evidence (2026-12-08 UTC)

- Recovery point `/etc/kolla/afterglow-release-backups/1.35.0-qdcurbhm`: `afterglow_kolla` dump (117 tables, `Dump completed`, sha256 and `gzip -t` verified), Kolla inputs archive, pre-run container census, previous pin. Schema `verify-only` rc 0 on all controllers before and after.
- Operator package `afterglow-kolla` 1.33.0 to 1.35.0 (lock changed only that package); pin `globals.d/zzzz-afterglow-1.35.0.yml` with the three release digests. `install.sh` registered `afterglow-host-bootstrap.yml` in stock `kolla-host.yml`. It also created `globals.d/90-openstack-afterglow-globals.yml` pointing at a stale `config/afterglow/globals.yml` (22 variables not otherwise effective); that link was removed before any reconfigure.
- Compute (`--limit compute`, 04:06-04:15 UTC): rc 2, only `dms-compute1` failed at `hacluster : Ensure stonith is disabled` (pre-existing; `hacluster_pacemaker` absent on controller1). No compute container was created, removed, or recreated (238 before and after, same IDs).
- Control (`--limit control --tags afterglow,lumen,waygate,drover --skip-tags haproxy -e afterglow_start_restart=true`, 04:15-04:19 UTC): rc 0, failed 0. `palimpsest` was left out of the tag list because it is being operated in another session. Window census: only the nine Afterglow containers were recreated; all healthy, restarts 0; no HAProxy, ProxySQL, keepalived, Lumen, Waygate, Drover, or Palimpsest container changed. The SSH host key for the hostname `dms-controller2` is mismatched on the deploy host, so the before/after census skipped it and the per-IP window census covered it.
- Migration `112-gpu-reservations` applied (`gpu_reservations`, `gpu_reservation_capacity_locks`; 117 to 119 tables).
- Runtime: public health 200, login 200, anonymous `/api/v1/gpu-reservations` 401, the new dashboard route redirects to login, installer script served with bytes identical to the repository file, Lumen health/ready 200, each controller's backend health 200.
- Observed after start: one `Managed flavor reconciliation unavailable` (`DispatcherUnavailable`) on controller2 about 30 seconds after start, not repeated; and the known sporadic 503s on traffic-event ingest.
- IOMMU: `kolla-ansible bootstrap-servers --list-tasks` lists play 4 on `compute` ("Configure Afterglow IOMMU settings on selected compute hosts"). A check-mode run limited to `dms-compute1` with `--skip-tags baremetal` executed that play with all 31 IOMMU tasks skipped (opt-in variable unset), rc 0, no change. Read-only helper runs on all twelve compute hosts resolved GPU slots and same-slot functions on eleven; `dms-compute10` refused as designed (`10de:228e` also exists at `0000:04:00.1` outside the approved slots).
- Not done: enabling `afterglow_iommu_enabled` on any host, any reboot, or `bootstrap-servers` outside check mode; production user-path testing of GPU reservations (requires an authenticated project session).
