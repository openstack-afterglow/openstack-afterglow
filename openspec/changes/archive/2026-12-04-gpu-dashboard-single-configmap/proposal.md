# Preserve standalone Grafana directory apply

## Why

The documented Kubernetes procedure applies `deploy/k8s-template/monitoring/grafana/` directly. That path does not run parent monitoring Kustomize generators, so a GPU dashboard stored only in a generated ConfigMap would leave Grafana's dashboard directory incomplete.

## What changes

- Add the GPU dashboard JSON key to the existing `grafana-dashboards` ConfigMap, preserving the current single ConfigMap volume.
- Keep the Helm dashboard bundle copy synchronized with the canonical GPU dashboard.
- Assert UID and updated DCGM queries across canonical, Helm, Kubernetes ConfigMap, and generated Kustomize outputs.
- Remove the parent-only GPU ConfigMap generator and projected volume additions.

## Non-goals

- No changes to the documented directory apply commands, dashboard UID, Grafana provisioning path, or live cluster.
