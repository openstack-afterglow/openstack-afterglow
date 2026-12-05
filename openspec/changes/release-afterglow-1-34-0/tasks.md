# Release checklist

- [x] Scope the minor release to the checked-in dev changes since 1.33.0.
- [x] Synchronize package, lock, and Helm release metadata and add bilingual changelog entries.
- [x] Pass the exact-SHA dev and tag CI before publishing (local full gate was run at `0a972729`; the bump commit only changes metadata).
- [x] Publish the numeric tag and bilingual GitHub Release; verify amd64 images, aliases, and Helm.
- [ ] Production rollout: separately authorized; not started by this change.

## Publication evidence

- Source: `fdf6ebc12301723e9c4f68bad8696d90aa0c4454`; annotated tag `1.34.0` points to it and was not moved.
- Dev CI `47536101420` and tag Docker CI `47536980868` (Layered Tests: backend, frontend 1/2 and 2/2, service contracts, version and orchestration, disposable functional) passed; Helm publication `47536980825` passed.
- [GitHub Release](https://github.com/openstack-afterglow/openstack-afterglow/releases/tag/1.34.0) published on 2026-12-05 at 15:43 UTC.
- `afterglow-api`, `afterglow`, and `afterglow-worker` `1.34.0` and `latest` digests matched (`7de27731…`, `ce4cdb80…`, `0e560844…`); all three are `linux/amd64` with revision label `fdf6ebc1`. The images report `1.34.0`, the frontend image contains `build/client/install-gpu-monitoring.sh`, and the API image carries the `instance_id` service-discovery label. The OCI Helm chart and app version are both `1.34.0`.
- Not verified: production behavior; the installer's HTTP response through the production ingress.
