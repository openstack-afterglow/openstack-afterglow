# Fix NFS file storage create (1.54.6)

## Why
The July policy cut-over (`db20c8a73`) made `POST /api/v1/file-storage` require a tenant share network for every NFS request. DMS Lab's only NFS type, `cephfsnfstype` (CephFS via NFS-Ganesha), has `driver_handles_share_servers=False`; the wizard correctly sends no network for it, so every NFS create failed with 422. Share type policy failures (`ResourcePolicyValidationError`) also fell through to the generic 500 handler.

## What changes
- Require and validate a share network only when the selected NFS share type has DHSS=True (unknown DHSS keeps the requirement).
- Explicit share type outside the protocol policy: 422. Omitted share type with no default policy: 503 `file_storage_share_type_policy_unconfigured`. Policy store unavailable: 503 `resource_policy_unavailable`.
- Skip the share type catalogue read for an untyped CephFS request.

## Impact
`backend/app/api/storage/file_storage.py`, tests, API docs (KO/EN), ARCHITECTURE. MCP share create proxies the same route.

## Follow-up (1.54.7)
Manila exposes `storage_protocol`/`share_backend_name` only to admins. The member view of `cephfsnfstype` therefore fell back to name matching, which checked `ceph` first and classified it CEPHFS, so tenant-scope NFS policy validation rejected it and the wizard offered only CephFS. NFS markers are now checked first.
