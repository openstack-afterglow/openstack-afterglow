## Why

The first production composer-options requests took 2.7 s and 4.7 s. Run through the real `flavor_composition.options` path in a production container (129 variants, 14 shapes) the serial part before the capacity evaluation and the shape reads are the parts that still add up: the pool directory read (`ms_directory`, about 250 ms, seven Keystone calls one after another), 14 shape reads in two rounds of eight workers, and, per authenticated request, a tail of six Keystone reads after the prefetch (the Default project's groups, their members and the manager users).

## What changes

- `managed_flavors._directory_projects` lists the projects of the domains up to four at a time (`_DIRECTORY_FANOUT`). The domains are still judged in order, so the first invalid record or failed list reported is the one the serial reads reported.
- `flavor_capacity._PREFETCH_WORKERS` 8 -> 16: the composer's 14 shapes are read in one round. The keystoneauth adapter pool is 32, no pool-full warning appeared with 16 workers.
- The authentication prefetch gains a third stage. `domain_projects.manager_proof_warmers` returns the group/member reads (`_sources`) and the manager-user reads the manager proof will make, and the prefetch runs them side by side within the same four-reads-at-a-time bound. The domain's managed group (`_projection`) joins stage two. The ordered pass is unchanged and finds the answers in the per-request read memo.

## Not changed

`has_manager` still proves the whole manager set on every request and `is_domain_manager` is still always computed (security policy decision in `shorten-auth-read-chain`). Shape results and pool/quota reads are not cached across requests. `ms_capacity_read` in production (1.5-1.7 s on the first two requests) against 0.35-0.6 s in the container is not explained yet; the `ms_capacity_*` sub-phases of 1.46.1 will show it on the next real request.

## Impact

No API, database or setting change; the same read-only requests, a few more of them at once within existing bounds.
