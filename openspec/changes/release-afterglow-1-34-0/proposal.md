# Afterglow 1.34.0

## Why

Publish the checked-in dev changes since 1.33.0 so the GPU guest monitoring installer, GPU dashboard, and entry-screen changes are available as a numbered release, and prepare the authorized DMS Lab rollout.

## What Changes

Synchronize package and Helm metadata for minor release `1.34.0` and add bilingual changelog entries. The release includes the canonical GPU guest installer served from `frontend/static`, Prometheus service discovery `instance_id` with the `/api/v1/sd` scrape path, instance metrics for legacy and ratio/byte DCGM counters, the Helm and Kubernetes GPU dashboard bundle, mobile system theme, the shared entry-artwork scale frame, and the operator-only Lumen PostgreSQL standby tooling.

There is no new SQL migration; the latest remains `111-instance-usage-approval`. The Lumen standby tooling is not applied by Kolla `reconfigure`, and automatic promotion and application routing remain out of scope. Publication is not proof of a production rollout, which needs the existing approvals and prerequisites.
