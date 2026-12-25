## Implementation

- [x] Add migration (SQL127), restore-safe worker and guest operations.
- [x] Add current-project volume selection and visible release/recovery status in nine locales.
- [x] Block delete, extend, attach, detach and transfer of a borrowed volume elsewhere, and deletion of a project that lent one.
- [x] Update API, user and architecture documentation.
- [x] Verify the requested targets against local `origin/dev` `69a009d5f497ff2b5909cd42762b8c421bcc369b`.

## Verification

- Space-free `/tmp` copy: backend unit suite in two halves, 17,145 passed and 149 skipped; both Ruff checks. Full Vitest run, 9,238 passed (frontend source unchanged since). Svelte check: 0 errors, 15 warnings. i18n check and scan, experience catalog, test-target validation and Kolla contract checks passed.
- Disposable privileged Ubuntu container: the real borrow script on ext4/XFS loop disks (whole disk, GPT, DOS), ownership preserved, blank/foreign/ambiguous disks refused byte for byte unchanged, busy unmount refused, stray files after a reboot kept.
- Disposable MariaDB 11.4: fresh bootstrap, restore of a missing SQL127 table, repeat, read-only verification, and rejection of a missing unique key.
- Cinder transfers, Nova attachment, SSH and crash boundaries used fakes; the page used jsdom. No live OpenStack, real resident VM or browser check.
