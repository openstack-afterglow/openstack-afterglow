## Implementation Tasks

- [x] Measure the capacity split in the production container before choosing the change.
- [x] Concurrent `_HostFacts.fetch` with serial-order failure semantics; facts overlapped with roots and shapes in `_project`.
- [x] Request log sub-phases for the capacity stages.
- [x] Tests: three Nova reads concurrent and identical to the serial result; facts read while Placement is read and inventories not planned before them; a facts failure is the one reported when Placement also fails. Mutations of each rule are caught (an equivalent mutant is a facts failure swallowed during planning, which the verdict loop re-raises).
- [x] Existing single-shape test narrowed: it now forbids the shape/inventory pool only, because the facts read always overlaps the roots read.
- [x] Architecture note and changelog.
- [x] Release 1.46.1 (tag `1.46.1` -> `df07c2b0e`; api `sha256:c4f5ffdf...`, frontend `sha256:34979596...`, worker `sha256:1667a526...`; no migration) and roll out c1, c2, c3 one at a time, each verified (healthy, restarts 0, no ERROR/CRITICAL/Traceback in the verification window, HAProxy UP, public health 5/5). Recovery point `/etc/kolla/afterglow-release-backups/1.46.1-20261214T093211Z`. The tag also carries the already released 1.45.0 and 1.46.0 frontend changes from `dev`.
- [x] Compare `ms_capacity_*` and composer-options totals from real production requests (no `/api/v1/flavors*` request reached a controller in the first 15 minutes after the rollout).
  Evidence: Real requests (UTC 12-17 02:21-02:22, 1.53.1) had `ms_capacity_wait` 0. c2/c3 containers on 1.55.3 (admin connection, one request at a time, real project and server; not a user request): create path median 505-606 ms handler time (first run 1,128-1,168 ms, of which cold `ms_directory` 531-618 ms), resize path median 615-653 ms. `ms_capacity_wait` median 8 ms (max 245 ms), `ms_capacity_total` 414 ms, `ms_capacity_facts` median 279 ms in parallel with roots and shapes.

## Container measurement (c2, 8 alternating runs each, identical results)

| | old | new |
|---|---|---|
| one evaluation, median / min / max | 567 / 491 / 684 ms | 348 / 304 / 409 ms |
| three concurrent evaluations, median / max | 813 / 936 ms | 694 / 779 ms |

New phases (last run): roots 27, shapes 247, facts 203 (overlapped), inventories 42 ms. Shapes are now the largest block (17 queries over 8 workers, three rounds). Worker counts 8, 10 and 17 were within noise (343-370, 304-356, 245-306 ms) and were not changed.

## After the rollout

- Deployed module in the c2 container (8 runs, full catalog): median 459 ms, min 363, max 556; phases `roots` 22, `shapes` 277, `facts` 255, `inventories` 51 ms. The earlier old-versus-new comparison ran at a quieter moment (348 ms median), so treat 350-460 ms against 567 ms as the range; the order of the improvement is what the data supports, not a precise factor.
- Production traffic in the first 15 minutes: 10 authenticated requests, no flavors request, `traffic/events` 111 requests with no 503.
- Two `Managed flavor reconciliation unavailable` (`DispatcherUnavailable`) ERROR lines appeared on c1 three and six minutes after its restart, the same pattern as the 1.44.4 rollout (17:27 and 17:30Z, five and eight minutes after c1's restart). Not in the path of this change; it recurs after the c1 restart and clears on its own.
