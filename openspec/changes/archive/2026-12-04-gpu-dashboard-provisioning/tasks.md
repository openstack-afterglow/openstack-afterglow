# Checklist

- [x] Add the canonical GPU dashboard to the Helm dashboard ConfigMap inputs.
- [x] Add the GPU dashboard as a generated Kubernetes ConfigMap and project it into Grafana's dashboard directory.
- [x] Preserve dashboard JSON source parity and assert UID plus GPU queries for canonical, Helm, and Kubernetes outputs.
- [x] Ensure generated Kustomize bundles include dashboard JSON generator inputs and projected mounts.
- [x] Run GPU dashboard contract tests, K8s render/parse, Helm render/lint, and architecture checks.
