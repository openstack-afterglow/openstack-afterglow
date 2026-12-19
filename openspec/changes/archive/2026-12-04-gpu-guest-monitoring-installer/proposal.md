# GPU guest monitoring installer and scrape identity

## Why

GPU monitoring cloud-init only runs during VM creation and preserves any installed driver without checking whether it works. Existing guests therefore lack a supported repair path. Prometheus discovers DCGM exporters, but discovered target labels omit `instance_id`, while the API and Grafana queries filter on that label. The Helm scrape configuration also calls a path that does not match the mounted API route.

## What changes

- Add a standalone, interactive Ubuntu GPU guest installer that reports GPU model, OS release, architecture, and NVIDIA driver health; keeps a working driver by default; supports an explicit upgrade choice and forced driver package branch; and installs/enables packaged DCGM services only after `nvidia-smi` succeeds.
- Support only repository-backed Ubuntu releases and architectures; fail closed for unsupported systems, missing GPU, unavailable packages, or unusable driver state. Document reboot requirements and curl usage.
- Attach Nova server UUID as `instance_id` to discovered Prometheus targets so DCGM series match authorized API and Grafana queries.
- Correct Helm's service-discovery URL to the mounted `/api/v1/sd/prometheus/targets` route.

## Non-goals

- No changes to VM creation cloud-init, driver installation in cloud-init, dashboard design, exporter ports, firewall/security-group policy, Prometheus credentials, or OS support beyond explicitly verified Ubuntu releases.
- No live OpenStack deployment or guest mutation.
