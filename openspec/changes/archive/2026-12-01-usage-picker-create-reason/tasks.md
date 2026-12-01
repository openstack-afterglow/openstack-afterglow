# Checklist

- [x] Remove the creation upper bound from `UsageScheduleFields`; keep reason-gated submission past the default.
- [x] Show `pickerNone` and disable the picker when the extension cap is already past.
- [x] Add `pickerFrom` / `pickerNone` in all 9 locales.
- [x] Restore reason-gated creation tests (`AssetSearchPanel`, dockerfile-lint) and add field tests.
- [x] Update `DESIGN.md`, `ARCHITECTURE.md`, `CHANGELOG.md`; re-stamp.
- [x] Run `npm run test:gate`.
