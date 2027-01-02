## Why

After 1.44.1, production `/api/v1/flavors/composer-options` still took a median of 4.7-5.2 s (goal: under 3 s).

Timeline of one evaluation in the c2 backend container (all HTTP calls with start offsets, 3.0 s in total):

- 0-0.7 s: Keystone directory reads and Placement usages for the domain pool snapshot.
- 0.7-1.3 s: Nova quota, availability zones, services, aggregates, hypervisors.
- 1.3-3.1 s: Placement: 14 `allocation_candidates` (1.3 s), 11 provider inventories (0.24 s) and 10 resource-class checks, all one after another.

The capacity evaluation needs nothing from the pool snapshot or the quota, yet it ran after them. Placement serves concurrent reads in parallel (5 uwsgi processes): 14 candidate queries took 1,060 ms serially and 162 ms with 7 threads.

An authenticated request also pays about 1.1 s before its handler runs (`/announcements/unread-count`, a trivial query, has a production p50 of 1.17 s). That floor explains why production is about 1.6 s slower than the container reproduction; it is a separate, security-sensitive path (live Keystone validation) and is not changed here.

## What changes

- `flavor_capacity._prefetch`: when a projection has two or more distinct shapes, read every shape and then the inventories of the eligible CPU/RAM suppliers with up to 8 threads. The verdict loop stays the sequential authority; a failed shape is re-raised for its first flavor so the cause is reported as before.
- `flavor_eligibility.evaluate_project_flavors`: start the host-capacity evaluation as a task before the pool snapshot, quota and GPU reads and await it afterwards; cancel it when the evaluation exits early.

## Impact

No API shape, database, or configuration change. Create admission for one flavor keeps the serial Placement reads.
