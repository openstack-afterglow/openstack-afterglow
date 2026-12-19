- [x] Merge export locations into the create response + test
- [x] API docs KO/EN, ARCHITECTURE, CHANGELOG, version 1.55.9
- [x] 1.55.9 released and rolled; live member check showed the real cause (member responses lack is_admin_only)
- [x] 1.55.10 filter fix + tests
- [x] Gate, tag, roll DMS Lab, live member check

Rollout record (DMS Lab, UTC 2026-12-18/19):
- 1.55.9 (`0a8d53d6…` tag): api `sha256:ef8b08b7…`, frontend `6b6ff3c9…`, worker `6e830b85…`; c1 19:31:05–19:33:27 (canary, 0 5xx), c3 19:33:57–19:36:39, c2 19:36:39–19:39:06. Live member check: create 201/available, rule active and revoked, delete OK, but the create response still had `export_locations: []`.
- Root cause found by calling Manila as the member: member responses omit `is_admin_only`; the filter kept only `False`. 1.55.10 drops an entry only when the field is truthy.
- 1.55.10 (tag `4bfc01f9…`, commit `b132e61c`): api `sha256:6b0c834a…`, frontend `5e2ca84e…`, worker `cb5fbada…`; c1 20:33:21–20:35:48 (canary, 0 5xx), c3 20:36:19–20:39:01, c2 20:39:01–20:41:27, all rc=0, HAProxy skipped. CI: the tag push run failed five times at "Detect changed targets" checkout (github.com unreachable from hosted runners); a `workflow_dispatch` on the tag built the images, and the two manifest jobs needed one rerun for the same network error.
- Live member check on 1.55.10 (temp user, deleted with its projects): create 201 available 6.7 s; create response lists `.101,.104,.103` (+ non-preferred controller IP); detail page and list match; no removed host; rule active then revoked; share deleted.
