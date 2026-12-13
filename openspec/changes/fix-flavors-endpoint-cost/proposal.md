## Why

On the DMS Lab c2 controller `/api/v1/flavors`, `/flavors/composer-options` and `/flavors/compositions` took a median of 3.9 s, 5.5 s and 6.8 s, and one of them coincided with a 1.35 s event-loop outlier on the same worker.

Measured in the c2 backend container (read-only calls, scratch process):

- Listing ~295 flavors through the openstacksdk builds a Resource per flavor: ~430–510 ms of GIL-held CPU per listing, against ~10 ms for the same `GET /flavors/detail` as JSON. `/flavors` and `/compositions` pay it on every request (visibility is deliberately read fresh).
- Every compute-pool operator read opened a new admin connection with a Keystone password login (~340 ms each). One composer evaluation (129 variants) opened five: ~1.7 s of its ~3.5 s.
- Placement `allocation_candidates` (14–22 sequential calls, 1.2–2.7 s) and `flavor_capacity` Python work (~300 ms main-thread CPU) are the rest; they are not changed here.

Other candidates were measured and rejected: `requests` proxy-environment lookup costs 0.24 ms per call (~15 ms per evaluation); the earlier 0.5 s figure came from profiler overhead.

## What changes

- `nova._native_flavor_rows`: read `GET /flavors/detail?is_public=None` at microversion 2.61 as plain JSON for `list_flavors`, `list_catalog_flavors` and `project_flavor_visibility` when the connection needs no per-flavor ACL check. Anything other than a clean 200 listing, a listing Nova truncated at `max_limit` (`flavors_links` with `rel=next`), or an incomplete row, falls back to the SDK path, which follows pagination. Access-checked connections keep the SDK path and per-flavor `get_flavor_access`.
- `compute_pools._operator` uses `get_admin_project_connection(shared_token=True)` (same credential and scope as the password connection). `_Native.request` invalidates the shared token on a 401, because it calls with `allow_reauth=False`.

## Impact

No API shape, database, or configuration change. Visibility remains uncached.
