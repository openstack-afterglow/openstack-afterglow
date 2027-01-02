# Return export locations from file storage create (1.55.9)

## Why
Manila (API 2.9+) omits `export_locations` from the share body. `GET /file-storage/{id}` merges the `export_locations` sub-resource, but `manila.create_file_storage` parsed the raw share, so the create response (and the wizard's completion step, which shows `createdFs.export_locations[0]`) never had a mount path. Found during the 2026-12-19 NFS live check: create returned `export_locations: []` while Manila listed four paths.

## Root cause found after 1.55.9
The sub-resource merge alone changed nothing in production: for a member, Manila's `export_locations` entries carry no `is_admin_only` field, and `get_export_locations` / `get_export_location_details` kept only `is_admin_only is False`. Every non-admin saw an empty list everywhere (create response, detail, tools). 1.55.10 drops an entry only when `is_admin_only` is truthy.

## What changes
- `create_file_storage` merges `get_export_location_details` (best effort, as the detail path does).
- Unit test with a fake Manila client: fails without the change.

## Impact
`backend/app/services/manila.py`, `backend/tests/test_file_storage.py`, API docs (KO/EN), ARCHITECTURE, CHANGELOG.
