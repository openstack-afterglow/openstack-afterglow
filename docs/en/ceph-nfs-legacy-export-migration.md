# Ceph NFS legacy export migration runbook (DMS Lab, maintenance window)

Written 2026-12-17 UTC for the `nfs-cephfs` NFS cluster. The Korean original, [`docs/ceph-nfs-legacy-export-migration.md`](../ceph-nfs-legacy-export-migration.md), carries the full commands and is authoritative. The procedure stops every NFS client for a few minutes and has not been run end to end yet; the export-12 canary is its first validation.

## Why

- Ceph 20.2.5 `ceph nfs export rm` reads `fsal.cmount_path` of every export and fails with `EINVAL 'cmount_path'` while any export lacks it.
- Legacy exports 1–12 (Afterglow layer shares, RO, one cephx user `nfs.nfs-cephfs.<id>` each) lack it.
- Effect: Manila NFS share delete and NFS access deny fail; Afterglow cannot delete NFS shares, and a VM with a managed NFS grant can be blocked by the revocation guard (409). CephFS native shares are unaffected.

## Known constraints (2026-12-17)

- `nfs export apply` rejects adding `cmount_path` alone; the export must also move to the shared user `nfs.nfs-cephfs.manila.3786030a` (caps `mds allow rw path=/`).
- Switching export 12 live restarted the three NFS-Ganesha 5.9 daemons, and export 12 then failed with `start_reclaim failed` / `Unable to mount Ceph cluster ... Operation not permitted`. [INFERENCE] Ganesha reclaimed the previous MDS session (entity `client.nfs.nfs-cephfs.12`) under a different user. Export 12 was restored to its legacy user, followed by `ceph orch restart nfs.nfs-cephfs` and `ceph mgr fail`; MDS then showed all 12 legacy users with open sessions on storage1, storage2 and storage4.

## Procedure outline (run inside `sudo cephadm shell` on dms-ceph1)

1. Back up `nfs export ls --detailed`, every `export-*` and `conf-*` RADOS object in `.nfs`/`nfs-cephfs`, and `ceph auth get client.nfs.nfs-cephfs.1..12`. Keep the files root-only; they contain keys.
2. Record `ceph orch ps --daemon_type nfs` and the active MDS `session ls`.
3. `ceph orch pause`. It is unverified whether this prevents the restart after apply; if daemons restart anyway, stop them before continuing.
4. Canary: apply export 12 with `cmount_path: "/"` and the shared `user_id`.
5. `ceph orch stop nfs.nfs-cephfs`; evict remaining `nfs.nfs-cephfs.*` MDS sessions (`ceph tell mds.<active> client evict id=<id>`) until none remain; `ceph orch start nfs.nfs-cephfs`.
6. Verify: 3/3 daemons running, shared-user sessions open on all three hosts, and no `start_reclaim failed|Unable to mount|Could not create export|validation errors` in any Ganesha log. On failure, roll back immediately.
7. Repeat steps 4–6 for exports 1–11.
8. `ceph orch resume`; `ceph mgr fail` so the mgr export cache matches RADOS; keep the legacy cephx users until a day of clean operation.

## Rollback (per export)

Put the backed-up `export-<N>` object back with `rados put`, then `ceph orch restart nfs.nfs-cephfs` and `ceph mgr fail`. Expect legacy-user sessions open on all three hosts.

## After migration

Since 2026-12-17 `cephfsnfstype` is private, with access only for the `admin` project (owner of the 12 layer shares), so members cannot create NFS shares. Re-open it first with `openstack share type set cephfsnfstype --public True`.

Then, as a temporary member: create a `cephfsnfstype` share, add an IP rule (expect `active`), revoke it, and delete the share (expect it gone, not `error_deleting`). Optionally delete a test VM with a managed NFS grant. Record the receipt in `docs/testing.md`.
