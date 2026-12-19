# DCGM scraping through Afterglow service discovery

## Why

The production Kolla Prometheus DCGM jobs use `openstack_sd_configs` and filter the flavor name, but that SD now yields the flavor UUID, so no GPU guest is scraped even though installer registration and Afterglow SD already list them.

## What Changes

- Add the version-controlled operator override `deploy/kolla/config/prometheus/prometheus.yml.d/dcgm-afterglow-sd.yml`: job `dcgm-exporter-afterglow-sd` with `http_sd_configs` against the Afterglow SD endpoint (Bearer token variable, internal VIP, keep `job=dcgm_exporter`).
- Document prerequisites (non-empty `sd_token` identical to `afterglow_monitoring_sd_token`), the apply order, verification and rollback in `docs/deployment.md`, and test the rendered file.

## Non-goals

- No production change in this proposal's preparation step; applying it, setting the token and restarting Prometheus need a separately approved change window.
- The existing `dcgm-exporter-internal/external` jobs and the node_exporter job are unchanged.
