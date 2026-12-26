# Checklist

- [x] Add the GPU dashboard JSON key to the existing Kubernetes `grafana-dashboards` ConfigMap.
- [x] Remove the parent-only generator and projected volume; preserve standalone Grafana directory apply.
- [x] Keep Helm and Kubernetes dashboard JSON copies in parity and assert UID plus DCGM queries.
- [x] Update K8s artifact rendering tests and deployment documentation.
- [x] Run K8s directory manifest, Helm render/lint, parity tests, and architecture checks.
