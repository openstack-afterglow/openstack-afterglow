# Tasks

- [x] Verify the current primary, protected recovery point, and isolated asynchronous TLS replication.
- [x] Implement guarded primary TLS and replication-role preparation.
- [x] Implement guarded provisioning and revalidation for exactly two asynchronous standbys.
- [x] Verify configuration, failure paths, and real isolated PostgreSQL/Lumen behavior.
- [ ] Integrate operator assets without overwriting concurrent user work.
- [ ] Provision and verify both production standbys while preserving the primary and application route.
- [ ] Verify WAL replay advancement, primary availability during standby outage, and production service health.
- [ ] Resolve external fencing and separately implement and verify automatic failover.
