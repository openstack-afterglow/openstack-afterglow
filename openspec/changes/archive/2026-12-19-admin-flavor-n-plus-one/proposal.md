# Remove the administrator flavor N+1 and the reconciler role re-reads (1.55.15)

## Why
Production (DMS Lab, 2026-12-20 KST, read-only HAProxy measurements): system administrators saw 3–5 s page transitions. Each admin request that listed flavors made ~808 Nova calls in 1–2 s: `os-flavor-access` for each of 224 private flavors (`_project_visible_flavors`, 8 threads) plus `os-extra_specs` and `GET /flavors/{id}` per flavor, because an access-checked connection skipped the 2.61 native listing and SDK Flavor resources lack `extra_specs`. Slow endpoints: `/api/v1/instances` 3.4–5.4 s, `/instances/metrics-summary-batch` 4.5–7.2 s, `/dashboard/quotas` 2–3 s; light endpoints on the same worker also exceeded 1 s during bursts.

Separately, the backup account reconciler called `_direct_roles` (Keystone `GET /users/{id}/groups` + `GET /role_assignments?user.id=`) once per project per 15 s cycle although one call already covers every project: 49 pairs per cycle, ≈6,600 Keystone calls/hour.

## Decision (authorization)
No authorization decision is cached (the existing "Never cache these authorization decisions" rule stays). Option (a), a short-lived ACL cache, was rejected: Afterglow can invalidate only its own ACL writes, not `openstack flavor unset --project`, so a revoked grant would stay admissible for the TTL. Only option (b) is applied:
- Name/spec resolution of flavors already attached to visible servers is not an admission decision → `list_catalog_flavors` (one native listing, zero ACL reads). `_resolve_names` reads no catalog at all when Nova embedded every `original_name`. Dashboard GPU/usage resolution and the metrics summary's current flavor also use the catalog.
- Single-flavor admission (user create, async create, admin async create) → `find_project_flavor`: one native listing and one fresh ACL read for the requested private flavor only.
- Resize suggestion in the metrics summary → `first_project_visible_flavor`: ACL reads in best-fit order, stopping at the first grant.
- Strict project choice lists (`list_flavors`, `project_flavor_visibility`) now use the native 2.61 listing for rows and extra_specs too, still reading every private ACL fresh. A row without an explicit boolean `os-flavor-access:is_public` falls back to the SDK path instead of guessing.

## Reconciler
Reuse the cycle-start `_direct_roles` result for each project's unchanged-project check. Re-read fresh before any planned role write, after every write (readback), immediately before the grace-expired member revoke, and immediately before publishing readiness. Safety semantics are unchanged: no write is decided on the cycle-start observation.

## Impact
`backend/app/services/nova.py`, `backend/app/api/compute/{instances,instance_metrics}.py`, `backend/app/api/common/dashboard.py`, `backend/app/api/identity/admin_instances.py`, `backend/app/services/backup_account_reconciler.py`, tests, ARCHITECTURE, CHANGELOG, version files. No API, schema, configuration or deployment change.
