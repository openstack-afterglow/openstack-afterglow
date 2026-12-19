# Tasks

- [x] Verify the current primary, protected recovery point, and isolated asynchronous TLS replication.
- [x] Implement guarded primary TLS and replication-role preparation.
- [x] Implement guarded provisioning and revalidation for exactly two asynchronous standbys.
- [x] Verify configuration, failure paths, and real isolated PostgreSQL/Lumen behavior.
- [x] Integrate operator assets without overwriting concurrent user work.
- [x] Provision and verify both production standbys while preserving the primary and application route (2026-12-05: two async `streaming` TLS `verify-full` standbys; application DSN unchanged).
- [x] Verify WAL replay advancement and production service health (both standbys replayed from 0/4000148 to 0/4000180; API/worker on all three controllers authenticated with TLS).
- [x] Exercise primary availability during a production standby outage (2026-12-05: one standby stopped under a minute; primary writes and `lumen_api` stayed healthy; standby re-streamed in about 3s). WAL retention under a long outage and a two-standby outage remain untested.
- [ ] Resolve external fencing and separately implement and verify automatic failover.
