## Why

The first two production composer-options requests (see `log-request-phase-timings`) took 2.7 s and 4.7 s. Host capacity (`ms_capacity_read`) was 1.5-1.7 s of that and sat on the critical path. The capacity evaluation read its Nova facts (os-services, os-aggregates, hypervisors) one after another, then the Placement provider roots, then the shapes, then the inventories, although the Nova facts do not depend on the Placement reads.

Split measured in the c2 production container (idle, full 295-flavor catalog, 17 shapes): Nova facts about 280 ms (hypervisors 209, services 50, aggregates 20), provider roots 23 ms, shapes plus inventories about 300 ms. Parallelizing only the three Nova reads would save about 70 ms, because the hypervisor listing is 75% of them; overlapping the facts with the Placement reads saves about 230 ms.

## What changes

- `_HostFacts.fetch` runs its three reads concurrently and then consumes them in the serial order, so the first failure or malformed record reported is the same one.
- `_project` reads the Nova facts in the background while it reads the provider roots and the shapes, and waits for them only where the host verdicts first need them (the inventory plan). If the roots fail too, the facts failure is reported first, as before.
- Request log phases: `ms_capacity_session`, `ms_capacity_roots`, `ms_capacity_shapes`, `ms_capacity_facts` (overlaps the others), `ms_capacity_inventories`; the phase cap is 32.

## Impact

No API, database or setting change; the same read-only requests under the same deadline. The verdicts are identical (295 flavors compared old against new in the production container). Peak concurrency per evaluation rises from 8 to 11 requests, on different hosts (Nova 3, Placement 8).
