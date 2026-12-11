# Checklist

- [x] Add `DateTimePicker` primitive (bounded month grid + hour/minute columns, keyboard, responsive) and export it from `ui/index.ts`.
- [x] Replace the usage-period `datetime-local` input with the picker; future-only, max one calendar month past the current expiry (new schedules: default).
- [x] Replace the expiry-action select with a 보관/삭제 `ToggleGroup`; delete shows a warning icon tooltip (hover/focus/click/Escape).
- [x] Add a switch node per topology network slab; connect NICs, LB VIPs, router interfaces and floating IPs to switches.
- [x] Add the Internet cloud → external switch → router → tenant switch chain with north at the upper right.
- [x] Place dual-homed same-tier workloads in the overlap of neighbouring slabs.
- [x] Add i18n keys in all 9 locales (`common`, `usage-schedule`, `iso-view`).
- [x] Update component tests and consumers (`UsageScheduleFields`, `UsageScheduleSection`, `AssetSearchPanel`, dockerfile-lint, `topologyIsoScene`) and add `DateTimePicker` tests.
- [x] Update `DESIGN.md` (§Forms, §Isometric grid view) and `ARCHITECTURE.md`; re-stamp.
- [x] Browser check at 1440, 820 and 375 px in tutorial mode (picker, warning tooltip, topology grid).
- [x] Run `npm run test:gate`.
