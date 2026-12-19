# GPU installer service-discovery self-registration

## Why

The GPU installer sets up the DCGM exporter but nothing tells Afterglow service discovery (SD) that the guest is ready. SD only exposes `dcgm_exporter` targets for VMs whose flavor name starts with the GPU prefix, so GPU guests on other flavors, or guests prepared by hand, are never scraped, and operators cannot tell from SD whether an exporter actually works.

## What Changes

- Add `POST /api/v1/sd/dcgm/register`. It takes only an instance UUID, reads status and fixed IP from Nova, probes the exporter port for a GPU sample itself, and only then records the registration (rate limited, no credential in the guest).
- `GET /api/v1/sd/prometheus/targets` merges registered instances as `dcgm_exporter` groups using Nova-derived IP and labels, without duplicating flavor-based groups, and prunes old registrations of instances that no longer exist.
- The installer accepts `--afterglow-url` / `AFTERGLOW_URL`, reads the instance UUID from the OpenStack metadata service, and registers after the exporter is ready, including on a rerun that finds it already working. A failed or skipped registration never fails the install.
- Document the contract and correct the installer docs: the script is a static client asset, so it needs no login.

## Non-goals

- No change to the DMSLab Kolla `openstack_sd_configs` Prometheus jobs; only jobs reading this endpoint through `http_sd_configs` see registrations.
- No change to the cloud-init GPU bootstrap generated for Afterglow-created VMs.
- No owner credential for registration; trust comes from the server-side Nova lookup and exporter probe.
