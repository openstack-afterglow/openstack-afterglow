# Lumen PostgreSQL asynchronous standbys

## Why

The Lumen checkpointer currently has one PostgreSQL primary. Its failure interrupts all Lumen APIs. The owner requested two replicas and automatic failover, but deferred automatic promotion until a non-watchdog fencing mechanism is identified.

## What Changes

Provide guarded operator tooling for two physical PostgreSQL standbys. Replication uses a dedicated least-privilege account, verified TLS, and asynchronous WAL streaming. Preserve the existing primary, application DSN, ProxySQL, data, and other Kolla services. Do not promote a standby or enable automatic failover in this change.

A standby outage must not block primary writes. Unknown, foreign, or divergent existing volumes must never be overwritten or automatically rebuilt. Automatic failover requires a separately reviewed fence, leader-aware routing, recovery testing, and explicit deployment.
