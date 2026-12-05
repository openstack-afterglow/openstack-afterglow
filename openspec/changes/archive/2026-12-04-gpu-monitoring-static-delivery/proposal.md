# GPU monitoring static delivery and DCGM compatibility

## Why

The GPU installer must be downloadable from the same Afterglow origin, rather than raw GitHub. The API and Grafana memory queries also request `DCGM_FI_DEV_FB_TOTAL`, which NVIDIA DCGM Exporter 4.5.3–4.8.4 does not include in its default counter file. Installer readiness currently accepts any DCGM metric, including an exporter that cannot satisfy dashboard queries.

## What changes

- Publish the single canonical installer from SvelteKit's public static directory at `/install-gpu-monitoring.sh`.
- Update backend and Grafana GPU utilization/memory PromQL to support both legacy DCGM 4.8 counter names and current byte/ratio counter names.
- Require actual utilization and memory samples in installer readiness before claiming monitoring is ready.
- Add regression coverage for the supported counter families and same-origin built asset.

## Non-goals

- No production deployment or live guest mutation in this change.
- No cloud-init, GPU assignment, scrape firewall, or dashboard layout changes.
