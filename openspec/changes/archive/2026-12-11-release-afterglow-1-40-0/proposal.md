# Release Afterglow 1.40.0

## Why
Ship the Claude-style chat layout (only user turns are bubbles; assistant answers span the full column) together with the 1.39.0 manager-only API key page.

## What Changes
- Tag `1.40.0` at `07b51ee6`, cut from the last released base so another session's unreleased session-refresh work was not shipped. Docker Build & Push and Helm Chart Release succeeded. Digests: api `sha256:1914f04e…`, frontend `sha256:f155cb6d…`, worker `sha256:b90c82e1…`. GitHub Release 1.40.0 (ko/en).
- Rollout 2026-12-11 UTC after Lumen 0.6.30: recovery point `1.40.0-20261211T150320Z`, pin `zzzz-afterglow-1.40.0.yml`, pull and prechecks rc 0, rolling `reconfigure --limit <host> --tags afterglow --skip-tags haproxy -e afterglow_start_restart=true` on controller1, 3, 2 (15:05:09–15:13:12Z), each gated on `/api/v1/health` 200.
- Result: container counts unchanged (235/260/264), only the Afterglow containers restarted, no unhealthy containers, public health 200. Lumen probes: non-manager gets 403 on `service-keys` and `service-keys/member-keys`; chat completions with a domain service key completed in 3.6–6.2 s.

## Verification limits
The authenticated manager page and the new chat layout were checked with local mocks in a headless browser, not with a production session; the owner confirms them.
