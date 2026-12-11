# Release checklist

- [x] Scope the minor release to the checked-in dev changes; exclude uncommitted GPU monitoring work.
- [x] Synchronize package and Helm release metadata and add bilingual changelog entries.
- [x] Pass the local gate and exact-SHA dev CI before tagging.
- [x] Publish the numeric tag and bilingual GitHub Release; verify amd64 images, aliases, and Helm.
- [x] Verify the production recovery point, drain the old Afterglow writers, and deploy Afterglow with SQL111 to the three controllers.
- [x] Verify the Afterglow runtime, preserved approvals, public login surface, and authenticated Lumen workload bridge.
- [x] Restore the authorized Lumen PostgreSQL checkpoint backup after fencing workers and reconciling the queued run.
- [x] Restart and verify Lumen API and worker readiness on all three controllers.
- [ ] Resolve the existing realtime run that remains queued without an eligible worker.

## Publication evidence

- Source: `d49b3bf385f1d4f7df565d7cb186fee1c53b9cf7`. Local gate and staged architecture guard passed.
- Dev CI: `47362287566`; tag Docker CI: `47364026470`; Helm publication: `47364026591`. All passed for the exact source.
- [GitHub Release](https://github.com/openstack-afterglow/openstack-afterglow/releases/tag/1.33.0) published on 2026-12-04 at 15:31 UTC. The numeric tag was not moved.
- Verified the `1.33.0` and `latest` image digests matched, and all three runnable images reported `1.33.0` on `linux/amd64`. OCI Helm chart and app versions were both `1.33.0`.

## Production rollout evidence

- Kolla `prechecks` and `reconfigure -i /etc/kolla/multinode --limit control --tags afterglow,lumen,waygate,drover,palimpsest --skip-tags haproxy` completed on all three controllers. The full container comparison found no changes outside Afterglow and Lumen; the load-balancer cohort was unchanged.
- Rehearsed canonical SQL111 bootstrap and verification in an isolated restore of a checksum-verified DB backup. The production bootstrap ran after all three old Afterglow API/scheduler processes exited and preserved all eight approved domain requests. Production `scripts.bootstrap_schema --verify-only` passed.
- The initial precheck revealed missing operator S3 inputs; the corrected inputs reuse the previously serving Lumen API's existing credentials, bucket prefix, and encryption policy. The first cutover then exposed invalid OAuth consent URL drift and briefly interrupted Afterglow. Restoring byte-identical controller config recovered the old APIs. Synchronizing the already-serving HTTPS consent URL into the operator source yielded the same effective runtime settings on all three controllers before the successful retry.
- Afterglow API/frontend/worker each report `1.33.0` on all three controllers. Public health and the browser login surface passed. The existing Lumen workload identity received HTTP 200 from the Afterglow MCP snapshot endpoint, while anonymous requests received 401. No interactive production user session or approval mutation was exercised.
- The Lumen API, worker, and ClamAV containers were placed on all three controllers. Fresh ClamAV signatures passed Kolla's startup gate, and authenticated S3 checks reached existing project buckets. Initial Lumen API startup failed because its configured PostgreSQL endpoint refused connections; the original controller volume was absent. The Lumen `reconfigure` action skips PostgreSQL provisioning.
- On 2026-12-05 the user authorized the 2026-11-18 PostgreSQL recovery point. All three workers drained with acknowledged registrations, and the APIs and workers were stopped with restart disabled. A checksum-verified fenced MariaDB backup was taken without changing its data.
- The PostgreSQL backup was restored first on an isolated network to the new persistent `lumen_postgres_data` volume. The restored PostgreSQL 16.14 service is healthy at the original endpoint, uses the exact image digest tested during rehearsal, and has 1,216 checkpoints. Authenticated read-only probes passed from all three controllers.
- The user authorized restarting Lumen despite the queued realtime run. All three original API and worker containers were restarted; their direct readiness and public health, readiness, and OpenAPI endpoints returned HTTP 200. An ephemeral `models:read` key authenticated to each controller and the public catalog, was revoked, and then received HTTP 401.
- The existing realtime run remains queued with `last_seq=2`, no provider start, and no lease. None of the three active worker registrations matches it. Its `run.started` event is emitted when the realtime session is first queued; it does not by itself prove provider execution. No forced replay or cancellation was performed.
