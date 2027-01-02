## Why

The three composer-options requests of UTC 12-15 16:01-16:02 (create wizard, 1.51.0) took 3,723 / 2,665 / 4,412 ms and each carried `ms_capacity_session` of 379-447 ms. `capacity_session` is `_operator_session()`, the first thing `_project` does, before the Nova facts, the provider roots and the shapes are submitted, so it sits on the critical path of the capacity read (`ms_capacity_wait` 395-847 ms in those requests: the evaluation waited for capacity). Of 15 production composer requests, 8 had it (1.49.0: 5 of 12; 1.51.0: 3 of 3). Never more than once per worker (two workers per controller): the first evaluation after a worker started. No operator-session discard warning appeared in the 1.51.0 logs, so the session is reused; what costs is its creation, a Keystone password login (`get_admin_project_connection()` without `shared_token`, about 340-400 ms; the same cost 1.44.1 removed from the pool snapshot's operator).

## What changes

`flavor_capacity._operator_session` calls `get_admin_project_connection(shared_token=True)`: the process-wide service token that every authentication already renews single-flight, the same service credential and admin-project scope. keystoneauth discards a rejected token (the shared auth plugin invalidates the shared cache) and retries once on a 401.

## Impact

No API, database or setting change. The verdicts are identical (295 flavors compared old against new in a production container). Fewer Keystone password logins.
