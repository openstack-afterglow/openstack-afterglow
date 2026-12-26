## Why

On the DMS Lab c2 controller, 63–64 `POST /api/v1/monitoring/traffic/events` requests per 3 h returned 503 (`Traffic aggregation unavailable`, stage `pool_connect_command_reply`, reason `timeout`). All failures came from one of the two uvicorn workers; Valkey was healthy (PING p99 2.2 ms, EVAL mean 284 µs).

A probe of `GET /api/v1/health` every 200 ms over 4 minutes showed the cause: that worker's event loop stalls for 0.8–1.2 s every 10 s, so every request it serves (including health) is delayed, and `record_event`'s 0.25 s Redis budget expires. The 10 s cadence is the `host_health` collector, which the Redis-lease owner runs. After each probe it parses the node-exporter body with `asyncio.to_thread(parse_metrics, ...)` outside the `MAX_PARALLEL` semaphore. `prometheus_client`'s pure-Python text parser costs ~60 ms per ~150 KB body and holds the GIL; with ~30 hosts the parse threads run together and starve the loop. Measured on c2 with real bodies: 8 parallel parses lag the loop 152 ms, 32 parallel 1,083–2,355 ms.

## What changes

- `parse_metrics` hands the parser only the 12 series it reads (plus their HELP/TYPE lines). Every sample line still counts against `MAX_SAMPLES`. Results are identical on real bodies; ~56 ms → ~10 ms per body.
- `Collector.collect` allows one parse thread at a time (`parse_gate`); probes stay `MAX_PARALLEL` wide.

## Non-goals

- No change to the traffic ingest endpoint, its 0.25 s budget, or its 503 contract.
- No change to host-health discovery, probing, snapshot schema or Redis lease.
- Malformed unrelated exporter series no longer produce `metrics_invalid`; nothing reads them.
