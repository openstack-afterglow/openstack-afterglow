# Lumen PostgreSQL 16 standbys

Run from the repository root:

```sh
ansible-playbook -i <inventory> deploy/kolla/postgres-standbys/standbys.yml -e @<vars.yml>
```

Inventory group `lumen_postgres_standbys` must contain both and only the two distinct Linux standby machines. The primary must also be in the inventory, outside that group. Use the same primary specification on both targets. Set these non-secret variables:

| Variable | Value |
| --- | --- |
| `lumen_standby_primary_host` | One exact primary IP or DNS name matching its TLS certificate |
| `lumen_standby_primary_port` | PostgreSQL server port used both from the standby hosts and with the primary's Unix socket |
| `lumen_standby_primary_system_id` | PostgreSQL system identifier as a quoted decimal string |
| `lumen_standby_primary_inventory_host` | Inventory name of the primary Docker host |
| `lumen_standby_primary_container` | Primary container name |
| `lumen_standby_primary_admin_user` | Bootstrap/local probe superuser with access to both receiver statistics views |
| `lumen_standby_primary_database` | Existing database for the local read-only probe |
| `lumen_standby_image` | Exact approved image `repository@sha256:…`, preloaded on both hosts |
| `lumen_standby_credential_dir` | Per-host absolute, durable credential directory, outside `/run` and `/tmp` |

The rootful Linux Docker client and server on each standby must support API 1.45 or newer. The directory and CA must be `root:999`, modes `0750` and `0640`; `.pgpass` must be UID `999`, mode `0600`. Stage one exact `host:port:replication:lumen_ha_replicator:password` record; escape any literal `:` or `\` as libpq requires. Do not pass its contents to Ansible. The directory is mounted read-only at `/run/lumen-repl`; the upstream connection always uses `verify-full`.

For credential rotation, replace `ca.crt` and `.pgpass` individually inside the existing directory while preserving their required owner and mode. Do not replace or rename the directory itself: Docker can keep the old directory mounted even when its path now points elsewhere, and startup verification or reapply will refuse the mismatch.

The primary must already allow that replication role and have TLS configured at `lumen-ha-tls/server.{key,crt}`, no additional tablespaces, empty `synchronous_standby_names`, and `wal_keep_size` of at least 1 GiB. The delegated primary probe uses its local `/var/run/postgresql` socket and the configured primary port. Standbys bind only `127.0.0.1:5432` on their own hosts and a private `/tmp` Unix socket.

To avoid writing the primary key even during an interrupted backup, seeding extracts a filtered tar stream and uses `-X fetch`. This does not reserve WAL through a replication slot. Under high WAL volume, the required WAL can be recycled during backup, or an early seed can lose required WAL while the other seed is still running. The 1 GiB floor is not a guarantee. The play fails rather than starting incomplete data, silently switching sources, or creating a slot; partial resources stay in place for operator review. No automatic cleanup, reseed, promotion, or application routing switch is performed.

A stopped data-only holder pins each new volume during seeding. On success the play removes that holder only after the final standby container is attached. On failure a stopped holder can remain to keep the partial volume quarantined.

The play verifies both TLS receivers are streaming asynchronously at completion. It does not continuously enforce the primary's replication settings. A later primary recovery-setting change is refused on reapply instead of overwriting the running standby's configuration; coordinate such changes separately.
