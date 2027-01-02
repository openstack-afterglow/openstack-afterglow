# Lumen PostgreSQL primary preparation

`prepare.py` prepares an existing PostgreSQL 16 primary for the two passive standbys described in `../postgres-standbys/README.md`. It does not restart PostgreSQL, change application routes, enable synchronous replication, promote a standby, or configure automatic failover.

Before applying, verify a recoverable backup and the exact primary container, image ID, volume, system identifier, and replica addresses. Stage one server certificate, its private key, the root CA trusted by the standbys, and a dedicated replication password on the primary host. The server certificate must have the primary IPv4 address as a SAN and be directly trusted by that CA. Private inputs must be root-owned regular files with mode `0600`; the receipt directory must be fresh, outside PostgreSQL storage, and under root-owned directories that are not group- or world-writable.

Exclude other configuration writers, reloads, and creation or modification of the dedicated replication role for the entire operation. `--exclusive-config` records that operator precondition; it is not a distributed lock and cannot stop an uncooperative administrator. The operator must also prevent a concurrent Kolla deployment.

Run the same arguments first with `dry-run --exclusive-config`, then with `apply --exclusive-config`:

```sh
sudo python3 deploy/kolla/postgres-primary/prepare.py dry-run --exclusive-config \
  --container "$PG_CONTAINER" --expected-image "$PG_IMAGE_ID" \
  --volume "$PG_VOLUME" --system-identifier "$PG_SYSTEM_ID" \
  --socket-user "$PG_ADMIN_USER" --socket-database "$PG_DATABASE" \
  --replica "$STANDBY_A/32" --replica "$STANDBY_B/32" \
  --server-name "$PRIMARY_IP" --cert "$SERVER_CERT" --key "$SERVER_KEY" \
  --ca "$ROOT_CA" --password-file "$REPLICATION_PASSWORD_FILE" \
  --receipt-dir "$RECEIPT_DIR" --wal-keep-size-mb 1024
```

The tool retains original HBA and PostgreSQL auto-configuration files in the root-only receipt, installs the server key under `lumen-ha-tls/` in PGDATA, configures native SSL and the WAL retention floor, and creates a least-privilege replication role. Existing full PostgreSQL backups can contain the private key and require appropriate protection. The standby seeder excludes that key from its backup stream.

If a step fails, preserve the receipt and inspect the reported live state before any retry, rollback, or PostgreSQL restart. An interrupted native configuration write can have an unknown outcome; the receipt is not an automatic restore procedure. A larger WAL retention floor does not guarantee that a long base backup retains every required segment.
