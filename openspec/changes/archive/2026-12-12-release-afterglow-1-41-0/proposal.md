# Release Afterglow 1.41.0

## Why
The resident GPU instance `GPU_CLUSTER_1080Ti_x2` was shown as **Error** (`gpu_resident_instance_missing`) while its VM was ACTIVE: a five-minute Keystone outage on 2026-12-11 (18:00-18:05 UTC) made the 1.40.1 worker treat any Nova lookup failure as a missing VM. Booking access also cannot work on 1.40.1 for VMs that booted without metadata. `dev` already carries the SSH-push access model and the narrowed missing-VM check.

## What changes
- Release `dev` as 1.41.0: GPU resident SSH push with per-domain management account/key and managed/linked modes; only a Nova 404 marks a resident missing (regression test for transient failures).
- Also ships the approved cookie session sliding refresh, domain owner and default grades, IAM table headers, console log fixes and the Nova cache TTL snippet.
- Migrations 117 (`gpu_resident_management`) and 118 (`domain_owners`), additive, applied in order before the new API.
- CHANGELOG: the dev-only `1.39.1` heading becomes the released `1.40.1`; the untagged GPU `1.39.0` section is folded into 1.41.0.
