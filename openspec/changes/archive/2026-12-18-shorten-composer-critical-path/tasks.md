## Implementation Tasks

- [x] Reproduce the real composer path in a production container (`flavor_composition.options`: 129 variants, 14 shapes, directory 250 ms, pool 280-450 ms, quota 60-120 ms, capacity 350-590 ms) and the warmed authentication chain with a per-call trace (the tail after the prefetch was six Keystone calls).
- [x] Parallel project lists in the pool directory, ordered judgement.
- [x] Shape worker count 8 -> 16 (A/B, alternating runs: shape reads 299 -> 203 ms; 10 workers no gain).
- [x] Authentication prefetch stage three (groups and members, manager users) and `_projection` in stage two.
- [x] Tests: directory lists concurrent and bounded with the same result, failure/invalid-domain precedence both ways; warm covers the group-managed Default project for a plain member with identical read set and zero reads left for the ordered pass; the group read and the manager user read overlap. Mutations (no stage three, serial stage three, serial directory, list errors raised first) are caught.
- [x] Architecture note and changelog.
- [x] Release 1.46.2 (tag `1.46.2` -> `cb2a22188`; api `sha256:6a5056e4...`, frontend `sha256:7965cf67...`, worker `sha256:92b3bfdd...`; no migration; the tag also carries the Kolla `haproxy_cert_sync.py` tool already on `dev`) and roll out c1, c2, c3 one at a time, each verified (healthy, restarts 0, no ERROR/CRITICAL/Traceback in the window, HAProxy UP, public health 5/5). Recovery point `/etc/kolla/afterglow-release-backups/1.46.2-20261214T105056Z`.
- [x] Compare `ms_auth`, `ms_directory`, `ms_capacity_*` and composer-options totals from real requests (none reached a controller in the first 25 minutes after the rollout).
  Evidence: Real requests (UTC 12-15 16:01-16:02 on 1.51.0, UTC 12-17 02:21-02:22 on 1.53.1): `ms_directory` 146-168 ms warm, `ms_capacity_wait` 0 after the 1.53.1 changes, composer-options totals median 2,148 ms with 5 of 6 under 3 s (the 7,124 ms outlier was an authentication spike). c2/c3 containers on 1.55.3 (admin connection, one request at a time, real project and server; not a user request): create path median 505-606 ms handler time (first run 1,128-1,168 ms, of which cold `ms_directory` 531-618 ms), resize path median 615-653 ms. 

## Container measurements (c2, alternating old and new code in one process)

| | old | new |
|---|---|---|
| composer options (21 runs), median / p25 / p75 | 760 / 716 / 854 ms | 635 / 556 / 726 ms |
| `ms_directory` median | 253 ms | 149 ms |
| `ms_capacity_shapes` median | 315 ms | 223 ms |
| ordinary member authentication chain (10 runs), median | 312 ms (415 ms without any prefetch) | 220 ms |
| native calls left for the ordered pass after the prefetch | 6 | 0 |

## After the rollout (production logs, 1.46.2, first 10 minutes, 29 authenticated requests, 20:00 KST)

- `ms_auth` p50 1,016 / p90 1,866 ms, `ms_auth_warm` p50 690, `ms_native_wait` p50 1.4 / max 17 ms, `ms_native_exec` p50 903 ms; no ERROR lines; `traffic/events` 82 requests, no 503.
- This does not show the container gain. The samples are small and from different hours (overnight 1.44.4: p50 780; daytime 1.46.1, n=10: 1,265; daytime 1.46.2: 1,016), and Keystone was slower in the evening (`ms_native_exec` 903 against 709 overnight). The warm stage itself grew (416 -> 690 ms) while the ordered tail stayed about 330 ms, so the extra reads are not free under production latency. Treat the container result (220 ms against 312 ms) as the measured effect and the production effect as unconfirmed.

## What the remaining tail is

A full `validate_session` for an unscoped login token and a project in the c2 container: 535 ms without any prefetch, 339 ms with it (222 ms prefetch plus 117 ms). After the prefetch the ordered pass still makes four Keystone calls: the unscoped token exchange (`POST /v3/auth/tokens`), the target project read, the user's effective assignments on that project, and the project-scoped token exchange. In production this tail is about 330 ms.

Candidates, not done because each touches token handling or reads for a caller-chosen project:

- Start the unscoped exchange next to the prefetch (it needs nothing from it) with an operation-local memo, so the ordered pass finds the access info instead of POSTing again. The project-scoped exchange must stay after the membership check.
- Read the target project and the user's effective assignments on it from the verified JWT's project id while the prefetch runs. A caller-chosen `X-Project-Id` stays unread until the ordered pass.

## In-flight matrix for the new prefetch (c2 container, full `validate_session`, per-chain wall time, median ms)

Checked after production showed the prefetch stage growing (416 -> 690 ms) with an unchanged ordered tail. Three runs, each alternating the variants; "old" is 1.46.1 (two-stage prefetch), "new" is 1.46.2 (three stages).

| in flight | run | no prefetch | old | new |
|---|---|---|---|---|
| 1 | 1 (6 rounds) | 520 | 376 | 345 |
| 1 | 2 (14 rounds) | 550 | 380 | 339 |
| 1 | 3 (20 rounds, reversed order) | 556 | 383 | 339 |
| 2 | 1 | 507 | 548 | 734 |
| 2 | 2 | 593 | 457 | 380 |
| 2 | 3 | 670 | 516 | 413 |
| 3 | 1 | 589 | 700 | 659 |
| 3 | 2 | 708 | 549 | 468 |
| 4 | 1 | 625 | 672 | 665 |

The new prefetch is the fastest at one in flight in every run. At two in flight it is the fastest in two runs of three and the slowest in the first (6 rounds, 12 samples per cell, p90 919 ms), so the threshold of 2 stays; a lower one is not supported by this data. At three and four in flight the prefetch gives little or nothing, as before.

Production share: in the first hours after the 1.46.2 rollout 153 of 153 authenticated requests carried `ms_auth_warm` (100%; traffic was low enough that no request met a busy worker). `ms_auth` p50 951, p90 1,362 ms; prefetch p50 633, remainder p50 287 ms.

What this does not explain: production calls are about 2.5 to 3 times slower than the same calls from the idle container for every service, not only after the prefetch (Keystone tail about 70-80 ms per call against about 29 ms; Placement/Nova capacity read 1.5-1.7 s against 0.35-0.6 s). That points at production load on the services or the path to them rather than at the prefetch's own concurrency. A production A/B (a time-boxed share of requests skipping the prefetch) is the only way to settle the prefetch's production effect; it needs a release and is not done.
