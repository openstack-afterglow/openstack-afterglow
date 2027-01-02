# Admin snapshot stale serving and staged overview loading

## Why

Production logs after 1.35.4 (2026-12-11) showed that polls of `GET /admin/gpu-hosts` alternated between 1.2-1.5 s and 6-8 s about every 40 s, and the overview page's five concurrent reads took up to 4.6 s. The slow gpu-hosts answers were cache expiries: the hypervisors page polls every 30 s and `ttl_normal` is also 30 s, so each poll found the entry just expired and waited for the Nova/Placement collection itself. The five overview reads all wait on the same Keystone authority resolution.

## What Changes

- `cached_call_stale_while_revalidate` (opt-in, additive): a value is stored for `ttl + stale_ttl` with a separate `<key>:fresh` marker; after the marker expires the stored value is answered at once and renewed once per process and key in the background. A miss, `refresh=true` and `invalidate()` never serve a stale value, and a renewal that started before an invalidation cannot overwrite it (existing flight fence).
- `afterglow:admin:hypervisors` and `afterglow:admin:gpu_hosts` use it. Renewals run on `run_with_admin_connection`, a verified admin-project connection on the shared service token (the scope check of `get_admin_os_conn` is now one shared function). `overview` is excluded because its collectors read per-caller connection attributes.
- The admin overview requests `overview` and `notifications` first and the domain, identity and event panels after they settled (also after a failure); a replaced session never starts the follow-up reads.
- Not changed: authority resolution, cache TTLs, response formats, SQL, configuration. The cross-request authority cache (option A) stays on hold.

## Verification

`test_cache_stale_while_revalidate.py` (11), `test_admin_snapshot_stale_serving.py` (including renewal on a different connection and scope refusal), updated `Overview.lifecycle.test.ts`. Mutation checks: no invalidation fence, no stale detection and the old concurrent page loading each fail the new tests.
