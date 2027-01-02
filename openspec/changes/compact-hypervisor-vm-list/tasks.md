## 1. Implementation

- [x] 1.1 Single VM list component, chip list removed
- [x] 1.2 Compact rows (names, short ID, one-line flavor)
- [x] 1.3 One search box and one settings icon
- [x] 1.4 i18n keys for all locales, CHANGELOG, ARCHITECTURE.md text

## 2. Verification (not run yet)

- [ ] 2.1 vitest: hypervisor list and admin hypervisors page, table filter tests, design system rules
- [ ] 2.2 svelte-check and `i18n:check` / `i18n:scan`
- [ ] 2.3 Browser check with mock data at 390, 900 and 1440px
- [ ] 2.4 `python3 scripts/check_architecture.py --stamp`, then `npm run test:gate`
