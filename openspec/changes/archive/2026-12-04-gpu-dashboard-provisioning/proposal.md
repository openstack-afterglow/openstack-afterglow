# GPU dashboard provisioning for Helm and Kubernetes

## Why

The canonical GPU Grafana dashboard exists under `monitoring/grafana/provisioning/dashboards/instance-gpu.json`, but Helm only packages `helm/afterglow/files/dashboards/*.json` and does not include it. The Kubernetes Grafana ConfigMap provisions only infrastructure dashboards. Thus corrected GPU queries still do not appear in those deployment paths.

## What changes

- Package the GPU instance dashboard in Helm's Grafana ConfigMap.
- Provision the same dashboard in the Kubernetes monitoring bundle and generated Kustomize output.
- Mount generated and existing infrastructure dashboard ConfigMaps together in Grafana.
- Assert the canonical dashboard UID and corrected GPU utilization/memory expressions in each distribution copy and rendered output.

## Non-goals

- No dashboard layout change, Grafana authentication change, production deployment, or live cluster mutation.
