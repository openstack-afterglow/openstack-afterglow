## Implementation Tasks

- [x] Inspect workspace chooser cache, backend directory reads, and SSO `login-options` failure path.
- [x] Add bounded concurrent prefetch for manager project display rows; preserve ordered validation and live recheck.
- [x] Exercise manager directory behavior through the isolated Keystone TCP test path.
- [x] Run `uv run pytest tests/test_workspace_directory.py tests/test_domain_auth.py -q` (`156 passed`).
- [x] Update architecture documentation; architecture stamp and staged checks passed. Production-only SSO diagnosis remains unconfirmed without service-side logs.
