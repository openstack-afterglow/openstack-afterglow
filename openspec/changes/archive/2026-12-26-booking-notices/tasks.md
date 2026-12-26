- [x] Add the bounded owner-only read API and permission/window tests.
- [x] Add shared polling, the account and dashboard notices, and focused UI tests.
- [x] Translate all supported languages, regenerate the experience catalogue, and update docs and architecture.

## Verification

- Backend: 86 passed across booking notices, reservations, resident status, and booking extension; Ruff passed for changed Python files.
- Frontend: 54 passed across booking notices, reservation components, reservation windows, and experience messages.
- Locale key/placeholder checks and generated experience catalogue check passed. Architecture review is stamped and checked.
- No full test gate, real browser layout check, or live provider/SSH test was run.
