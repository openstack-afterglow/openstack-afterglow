# Release Afterglow 1.44.0

## Why
The image studio loaded models and settings slowly, kept results far down the page and had no shared gallery; chat could not create images on request.

## What Changes
- Tag `1.44.0` at `c6b67d32` (contains 1.43.1 and the other session's 1.43.2/1.43.3). Docker Build & Push and Helm Chart Release succeeded. Digests: api `sha256:b0fb10e4…`, frontend `sha256:f4fa1152…`, worker `sha256:c88a102b…`. GitHub Release 1.44.0 (ko/en).
- Gates on the release tree: frontend 9,034 tests, backend 16,007 tests (clean checkout), contract tests, Ruff, architecture and experience-catalog checks.
- Rollout 2026-12-13 UTC after Lumen 0.6.33: recovery point `1.44.0-20261213T122926Z`, pin `zzzz-afterglow-1.44.0.yml`, pull and prechecks rc 0, rolling `reconfigure --limit <host> --tags afterglow --skip-tags haproxy -e afterglow_start_restart=true` on controller1, 3, 2 (12:31:17–12:39:41Z), each gated on `/api/v1/health` 200; new digests, `RestartCount` 0, no unhealthy containers, public health 200.
- Lumen side verified on production with a temporary user (deleted afterwards): gallery `mine`/`shared`, share on/off, gallery asset stream 200; chat `generate_image` produced an image part in two runs after Lumen 0.6.34 (13:10:13–13:17:12Z).

## Verification limits
The dashboard was verified with local mocks at 1440 and 390 px (dark/light), not with a production session; the owner confirms it. First-load latency still includes about 1–2 s of Lumen authentication per request.
