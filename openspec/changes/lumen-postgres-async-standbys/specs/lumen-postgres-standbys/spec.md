## ADDED Requirements

### Requirement: Passive encrypted physical replicas

Operators SHALL be able to seed exactly two PostgreSQL physical standbys from the explicitly identified Lumen primary using a dedicated replication account and TLS server identity verification.

#### Scenario: Replicas follow the existing primary

- **WHEN** two authorized empty standby volumes are seeded
- **THEN** each standby SHALL remain in recovery and asynchronously replay WAL from the designated primary without changing the application DSN or ProxySQL.

#### Scenario: A standby is unavailable

- **WHEN** either standby stops or loses its connection
- **THEN** primary writes SHALL NOT wait for that standby and the operator SHALL be able to detect the disconnected receiver.

### Requirement: Preserve existing data and prevent implicit promotion

The provisioning workflow SHALL fail closed when existing storage or identities cannot be proven safe and SHALL NOT automatically promote or rebuild a standby.

#### Scenario: Existing volume has unknown ownership or lineage

- **WHEN** a target volume or container already exists with unverified ownership or a different PostgreSQL system identifier
- **THEN** the workflow SHALL fail without replacing or deleting it.

#### Scenario: The primary becomes unavailable

- **WHEN** the primary or cluster communication is unavailable
- **THEN** no standby SHALL be promoted until an independently verified fencing and leader-routing design is deployed.
