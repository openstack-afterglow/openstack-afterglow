# Release Afterglow 1.54.0

## Why
Ship short read authentication reuse, the MCP OpenStack coverage expansion, MCP guard parity fixes and Lumen refusal reasons (change `2026-12-15-short-auth-reuse`).

## What changes
- Version 1.54.0 across package.json, frontend, backend pyproject/uv.lock and Helm chart.
- Images built by the Docker Build & Push workflow from the tag; DMS Lab rollout via a Kolla pin file, one controller at a time (c1, c3, c2).

## Impact
Requires Lumen 0.6.47 for refusal reasons in chat; older Lumen keeps the generic failure.
