# Traffic events replay

`POST /api/v1/monitoring/traffic/events` returned 503 in bursts on controller 1. The cause is the network: the uplink of its management bridge (`enp2s0`, r8169) lost link 46 times on 2027-01-01, controllers 2 and 3 never did. During each loss the backend cannot reach the Valkey master on controller 3, so `record_event` ends at its 250 ms limit with reason `timeout`. No capacity limit was involved.

Two things in the code made it worse. Each failed event was dropped, although the Lua script already deduplicates by event UUID and a replay is safe. And each 503 then waited for an activity audit insert, which also needs the network: replies took 2.3 to 13.6 s against a reporter deadline of 2 s.

Scope: a bounded memory queue with replay for frontend events, and no audit insert for this endpoint.

Out of scope: the network fault itself, backend request observations (still counted as drops), and `host-observations` reports. Those return 503 in the same windows; the host observer sends a new full report every 10 s.
