# Verification

- Focused backend pytest: 314 passed, 1 skipped (no test database URL). Covered reservation activation, resident/external registration, bootstrap rendering, retry and advisory detail API.
- Ubuntu 22.04 and 24.04 aarch64 Docker: 4 passed, using real apt and official downloads. Covered existing package versions, root ownership and executable modes, per-user cache, repeat runs, preservation, checksum rejection, offline backoff and real dpkg lock contention.
- Separate Ubuntu 24.04 systemd container: installed via the generated timer (`enabled`, `active`, then guest status `ready` and both executable versions `0.14.0`). No SSH was used for these container checks. All created test containers were removed.
- Frontend Vitest: 66 passed across resident detail, external server and reservation components. Svelte check: 0 errors, 15 unrelated warnings. All nine locales, experience catalog, Bash syntax, focused Ruff, and architecture freshness passed.
- Not exercised: real OpenStack/SSH/cloud-init end-to-end, existing SSH setup-container suite, dnf, non-aarch64-gnu binaries, full test gate, and disconnect cleanup (not in this branch).
