## Why

After 1.44.2 the container reproduction of a composer evaluation takes 1.1-1.7 s, but production `/api/v1/flavors/composer-options` was 4.7-5.2 s on 1.44.1 against 2.97 s in the container, and 5.5 s against 3.55 s on 1.44.0: a stable gap of about 2 s that the container harness cannot see. A trivial authenticated route (`/announcements/unread-count`) has a production p50 of 1.0-1.3 s, so authentication explains about 1 s of it; the rest is not located. Response serialization is not part of it (8-14 ms for 129 variants).

`request.state.auth_ms` is measured but only reaches the `Server-Timing` header, which production logs never show, so the first real request cannot say where the remaining second goes.

## What changes

- `utils/request_phases`: a per-request `ContextVar` dict of stage durations with `phase("name")` and `record(name, ms)`; asyncio tasks and `to_thread` workers add to the same request.
- The request log line gains `ms_<name>` (milliseconds, numbers only, names are code constants, at most 32 after `overlap-flavor-capacity-facts` added capacity sub-stages).
- Stages: `auth`, `conn` (`get_os_conn` connection construction), composer-options `resize`, `options` and inside it `policy`, `directory`, `state`, `probes`, `evaluate`; inside `evaluate_project_flavors` `pool`, `quota`, `capacity_total`, `capacity_wait`, `capacity_read`, `flavor_loop`.

## Impact

Logging only; no API, database or behaviour change. `duration_ms` minus the non-overlapping stages is queueing and event-loop contention.
