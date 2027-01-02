# Checklist

- [x] Move the canonical installer into `frontend/static/` and document its same-origin URL.
- [x] Update GPU utilization and framebuffer memory queries for legacy and current DCGM counter names.
- [x] Require complete GPU utilization and framebuffer memory samples before installer reports ready.
- [x] Add tests for both DCGM counter schemas, missing required samples, API/Grafana query consistency, and built same-origin asset.
- [x] Run focused installer and metric modules; build and HTTP-check the static asset; run Prometheus query tests, Helm lint, and architecture checks.
