# HPC verification: dev `90b2f1d30982878d2a9bc77a4ec4735784c30ee3`

`1.58.35^{commit}` and the fetched `dev` resolved to the same commit. This is a source/release-tag comparison, not a deployment check.

| Tutorial claim | Source evidence |
|---|---|
| Registered schedule dragging snaps to quarters, including the touch path | `frontend/src/lib/utils/gpuReservationWindow.ts` (`QUARTER_HOUR_MS`, `selectResidentWindow`); `GpuResidentTimeline.svelte` |
| Owner-only Connect feed, scope, schedule and code-generated command | `backend/app/api/compute/gpu_reservations.py` (`/gpu-reservations/mine`), `backend/app/services/gpu_reservations.py` and the reservation notice UI |
| VPN project access and configuration | `backend/app/services/gpu_vpn.py`, `docs/reservation-vpn.md` |
| SSH environment and device isolation | `backend/app/services/gpu_resident_access_guest.py` (the managed SSH match block); `gpu_resident_limit_guest.py` (ancestor device filter) |
| Managed Docker socket, per-account data, CDI | `backend/app/data/reservation-rootless-docker.sh`, `backend/app/services/reservation_guest_tools.py` |
| Registered booking revokes SSH, finishes account processes and preserves home | `backend/app/services/gpu_resident_access_guest.py` (`end_processes`, `rootless_disarm` and account teardown); `gpu_resident_end_report.py` |
| Per-booking VM warns on expiry and can be shelved to reclaim capacity | `backend/app/services/gpu_reservations.py` (`_create_reserved_instance`, `_preempt_previous_reservation`); `instance_usage_scheduler.py` (`reclaim_gpu_reservation_instance`) |
| No universal `/mnt/data` guarantee | The generic instance mount code handles explicit `data_mounts` (`backend/app/api/compute/instances.py`, `backend/app/services/cloudinit.py`). The PyTorch example is conditional on an already mounted, approved writable filesystem and existing Python/venv. |

No live GPU, network or cloud workload is created by the documentation or its verification. The PyTorch package matrix, actual mount availability, host driver and Docker/CDI execution must be checked on the selected host.

## Local visual verification

Chrome through `agent-browser`: 1440×900 top (absolute header, sticky sidebar, active page), middle (fixed header, focus section `#ssh`), end (footer visible), 390×844 mobile (no horizontal overflow; fixed reading bar), outline sheet with Escape dismissal, Korean `#pytorch` deep link, and `/docs` search keyboard shortcut. Five captures are in the run scratch `tutorial-screenshots/` folder. No credentials or real services used.

### Reading layout selectors

- `ReadingShell.svelte`: `.docs-shell`, `.docs-skip`, `.header-space`, `.docs-header`, `.floating`, `.leaving`, `.header-inner`, `.docs-brand`, `.docs-label`, `.header-actions`, `.home-link`, `.console-label`, `.console-icon`, `.docs-frame`, `.docs-sidebar`, `[data-more-above]`, `[data-more-below]`, `.docs-navigation`, `.current`, `.nav-group`, `.sidebar-note`, `main`, `.docs-footer`, `.reading-switch`, `.guide-switch`, `.page-list-trigger`, `.reader-dialog`, `.reader-dialog::backdrop`, `.sheet-heading`, `.sheet-outline`, `[aria-current='location']`, focus-visible, viewport and reduced-motion rules; `float-in` / `float-out`.
- `ReadingArticle.svelte`: `.guide-frame`, `.guide-article`, `.article-heading`, `.breadcrumbs`, `.guide-summary`, `.guide-steps`, `.section-callout`, `.content-links`, `.desktop-outline`, `[aria-current='location']`, heading, list, section and focus-visible rules.
- `/docs/[slug]/+page.svelte`: reference-only console actions, related guides, resources list and `.prerequisites-list` stay with the reference page; `.inline-outline` was replaced by the shared bottom sheet.
- `/services/+page.svelte`: `header`, `h1`, `section`, `h2`, `ul`, `a`.
- `/services/[service]/[slug]/+page.svelte`: `.reading-help`, `.reading-pager`, `a`.

### Changed implementation and documentation files

- `ARCHITECTURE.md`
- `backend/app/data/experience_catalog.json`
- `CHANGELOG.md`
- `docs/en/index.md`
- `docs/index.md`
- `docs/reservation-connection.md`
- `docs/reservation-guest-tools.md`
- `docs/user-guide.md`
- `frontend/src/hooks.server.ts`
- `frontend/src/lib/api/client.ts`
- `frontend/src/lib/components/AdminSidebar.svelte`
- `frontend/src/lib/components/docs/ReadingArticle.svelte`
- `frontend/src/lib/components/docs/ReadingShell.svelte`
- `frontend/src/lib/components/HeaderAccountControls.svelte`
- `frontend/src/lib/components/landing/LandingPage.svelte`
- `frontend/src/lib/config/nav.ts`
- `frontend/src/lib/docs/locales.ts`
- `frontend/src/lib/docs/paths.ts`
- `frontend/src/lib/docs/reading.ts`
- `frontend/src/lib/i18n/experienceCatalogRevision.ts`
- `frontend/src/lib/i18n/LocaleSelect.svelte`
- `frontend/src/lib/i18n/messages/bn/nav.json`
- `frontend/src/lib/i18n/messages/en/nav.json`
- `frontend/src/lib/i18n/messages/ja/nav.json`
- `frontend/src/lib/i18n/messages/ko/nav.json`
- `frontend/src/lib/i18n/messages/ms/nav.json`
- `frontend/src/lib/i18n/messages/nb/nav.json`
- `frontend/src/lib/i18n/messages/sw/nav.json`
- `frontend/src/lib/i18n/messages/vi/nav.json`
- `frontend/src/lib/i18n/messages/zh-CN/nav.json`
- `frontend/src/lib/mockup/contracts.ts`
- `frontend/src/lib/services/catalog.ts`
- `frontend/src/lib/services/hpc.ts`
- `frontend/src/routes/+layout.svelte`
- `frontend/src/routes/docs/[slug]/+page.svelte`
- `frontend/src/routes/docs/+layout.svelte`
- `frontend/src/routes/docs/+page.svelte`
- `frontend/src/routes/services/[service]/[slug]/+page.svelte`
- `frontend/src/routes/services/[service]/[slug]/+page.ts`
- `frontend/src/routes/services/[service]/+page.ts`
- `frontend/src/routes/services/+error.svelte`
- `frontend/src/routes/services/+layout.svelte`
- `frontend/src/routes/services/+layout.ts`
- `frontend/src/routes/services/+page.svelte`
- `frontend/src/routes/services/routes.test.ts`
- `openspec/changes/archive/2026-12-28-add-user-service-guides/evidence.md`
- `openspec/changes/archive/2026-12-28-add-user-service-guides/proposal.md`
- `openspec/changes/archive/2026-12-28-add-user-service-guides/tasks.md`
