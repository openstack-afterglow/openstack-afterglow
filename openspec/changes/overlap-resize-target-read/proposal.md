## Why

The first twelve real composer-options requests in production (1.49.0, resize wizard, UTC 12-15 08:11-08:18) had a total p50 of 3,261 ms: `ms_auth` 1,446 + `ms_resize` 910 + `ms_options` 894 (the rest is about 10 ms). Only 4 of 12 were under 3 s. `ms_resize` is `owned_resize_target`: the owned server read, the state check, then the project flavor catalog read, one after another, before any of the options work starts. In a production container the server read takes 212 ms and the catalog read 603 ms.

## What changes

- `instances.owned_resize_target` starts the caller's project catalog read while it reads the server. The ownership and state checks still run first and win: a denied or unresizable server reports its own error whatever the catalog read did; a catalog failure surfaces only for a server that passed both.
- `composer_options` starts the target resolution as a task and passes it to `flavor_composition.options(resize_pending=)`, which runs policy, directory, state and probes (about 180 ms at p50) meanwhile and awaits the target, shielded, only before the evaluation.
- The route always awaits the task before returning, so a foreign, missing or non-resizable instance fails the request with the same error even when the options work returned early; the task is cancelled when the options work fails. Requests without `instance_id` take the unchanged path.
- Log: `ms_resize` is the time the target took (overlapped), `ms_resize_wait` the time the evaluation waited for it.

## Not changed

The admin path (`admin_instances._admin_resize_context`, which pins "no read after denial") and the `/compositions` routes. The catalog read itself (603 ms for a project connection that needs access checks) and the authentication cost.

## Impact

No API, database or setting change. A denied caller now triggers one speculative read of their own project's flavor catalog whose result is discarded; it reads nothing outside the caller's own scope.
