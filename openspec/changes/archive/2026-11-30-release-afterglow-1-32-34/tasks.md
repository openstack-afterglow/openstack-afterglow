# Release checklist

- [x] Include the explicitly approved landing/login/console entry-scene changes alongside Valkey monitoring and JWT clock-skew handling in the 1.32.34 changelog.
- [x] Record release source SHA `80c5d5cdd93e9727e6beedf8153c26723681ee33`; exact-SHA `dev` CI run `46506858749` passed.
- [x] Create and push immutable numeric tag `1.32.34`; tag Docker workflow `46508030344` and Helm workflow `46508030322` passed.
- [x] Publish bilingual GitHub Release: https://github.com/openstack-afterglow/openstack-afterglow/releases/tag/1.32.34.
- [x] Verify API/frontend/worker `1.32.34` and `latest` aliases have matching OCI digests; run isolated `linux/amd64` container version checks.
- [x] Verify OCI Helm chart version/appVersion `1.32.34` and record chart digest.
- [x] Run the required `npm run test:gate`; record result, test scope, and configuration limits.
- [x] Record that no production deployment or live OpenStack test occurred; published runnable image platform is `linux/amd64` only.

## Evidence

- `npm run test:gate` passed after using Homebrew Python 3.14 and isolated test configuration overrides. Functional tests: 301 passed, 46 skipped, 147 deselected. Ruff passed; 924 files were already formatted.
- Exact-SHA `dev` CI run `46506858749` passed for `80c5d5cdd93e9727e6beedf8153c26723681ee33`.
- Tag Docker run `46508030344` passed; `amd64` image builds and manifest jobs passed for backend, frontend, and worker. Live OpenStack tests were skipped.
- Tag Helm run `46508030322` passed. `helm show chart oci://ghcr.io/openstack-afterglow/charts/afterglow --version 1.32.34` reported version/appVersion `1.32.34`, digest `sha256:467a2a6f355a8b38fdbb97a9f889f32872e219f6726d99955abe1decc9b405db`.
- GHCR `1.32.34` / `latest` OCI index digests matched:
  - `afterglow-api`: `sha256:44f41ded062e200498267603922847949a69f45192a2739dc9fa3e8039269c29`
  - `afterglow`: `sha256:22cb1bf0c60fd4680f871e77331d485586ac91ad35e5c5a9a7e9b4154fc58d41`
  - `afterglow-worker`: `sha256:4eb731e72d3c6bf19b7af38c6a6a4b56ab9d322bb5ba3fc3556f52ad66ff9cad`
- `docker run --platform linux/amd64 --rm --network none --read-only ...` version checks reported `1.32.34` for all three images under amd64 emulation on an arm64 workstation. No arm64 image was published or verified.
- GitHub Release states production deployment was not performed, current production version was not checked, deprecated/removed features are none, and database schema/migrations are unchanged.