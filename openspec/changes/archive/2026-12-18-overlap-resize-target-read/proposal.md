## Why

The first twelve real composer-options requests in production (1.49.0, resize wizard, UTC 12-15 08:11-08:18) had a total p50 of 3,261 ms: `ms_auth` 1,446 + `ms_resize` 910 + `ms_options` 894 (the rest is about 10 ms). Only 4 of 12 were under 3 s. `ms_resize` is `owned_resize_target`: the owned server read, the state check, then the project flavor catalog read, one after another, before any of the options work starts. In a production container the server read takes 212 ms and the catalog read 603 ms.

## What changes

- `instances.owned_resize_allocation` (composer routes: composer-options, compositions, history, resolve): the same ownership and state checks in the same order as `owned_resize_target`, then the project catalog only for a server without Nova's embedded flavor snapshot. `current_flavor` never reads the catalog when the snapshot is present, and the composer routes discarded the catalog `owned_resize_target` returned. In the production c2 container all 63 servers carried the snapshot (58 ACTIVE, 1 SHUTOFF, 4 SHELVED_OFFLOADED). A denied or unresizable server never triggers a catalog read. `resize-flavors` and the POST resize use the catalog and keep `owned_resize_target` unchanged.
- `composer_options` starts the target resolution as a task and passes it to `flavor_composition.options(resize_pending=)`, which runs policy, directory, state and probes (about 180 ms at p50) meanwhile and awaits the target, shielded, only before the evaluation.
- The route always awaits the task before returning, so a foreign, missing or non-resizable instance fails the request with the same error even when the options work returned early; the task is cancelled when the options work fails. Requests without `instance_id` take the unchanged path.
- Log: `ms_resize` is the time the target took (overlapped), `ms_resize_wait` the time the evaluation waited for it.

## Not changed

The admin path (`admin_instances._admin_resize_context`, which pins "no read after denial"), `resize-flavors`, the POST resize, and the authentication cost.

## Impact

No API, database or setting change, and no read that the previous code did not make: the catalog read is only ever skipped.
