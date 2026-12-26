# Checklist

- [x] Backend: `approval` column + migration 111 + bootstrap schema; DTO exposes it.
- [x] Backend: route beyond-month user extensions/updates to `system` pending requests; admin paths apply directly.
- [x] Backend: user creation paths create with default schedule and submit a `system` request.
- [x] Backend: admin list/review endpoints; domain review refuses `system` rows; pytest coverage.
- [x] Frontend: picker uncapped; range/notice texts; admin mode; pending system message.
- [x] Frontend: `/admin/usage-requests` page + nav + i18n (9 locales) + tests.
- [x] Docs: DESIGN.md, ARCHITECTURE.md, CHANGELOG.md; re-stamp.
- [x] Run `npm run test:gate`; browser check of admin page and picker notice.
