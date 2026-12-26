## Implementation

- [x] SQL126, API intents, scoped authorization and quota.
- [x] Reconciled worker and fail-closed guest volume operations.
- [x] Resident detail UI and nine locales.
- [x] API and user documentation.
- [x] Verify the requested targets against fetched dev `088d262c31e4a00c3a647fb313ae3c7ead1b2794`.

## Verification

- Space-free `/tmp` copy: frozen uv sync, 119 related pytest cases, both Ruff checks; SvelteKit sync, 59 related Vitest cases, and Svelte check (0 errors, 15 warnings in unchanged files). i18n check and scan, experience catalog, and architecture checks passed.
- Disposable privileged Ubuntu container: real loop-disk format, no overwrite of a foreign ext4 filesystem, busy unmount, 1→2 GiB growth with data retained, and idempotent mount/unmount/fstab cleanup. Container removed.
- Disposable MariaDB 11.4: fresh bootstrap, restore a missing SQL126 table, repeat bootstrap and read-only verification. Service removed.
- Cinder/Nova, SSH status handling, provider failure recovery and crash boundaries used fakes; resident-volume UI used jsdom. No live OpenStack, managed systemd-over-SSH, or physical mobile browser check.
