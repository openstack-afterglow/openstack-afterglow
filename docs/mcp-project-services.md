# Afterglow MCP project service coverage

Project `reader` can inspect resources; `member` or higher can also create, modify and delete, only when the connection grants that operation and the native service permits it. Internal action identifiers are not assignable service roles. Native ownership and operator policy still apply.

| Service | Afterglow project API | MCP coverage target |
| --- | --- | --- |
| Drover | Cluster inventory, provisioning, scaling and deletion; node group list/detail/create/change/delete; cluster templates, health, certificates, workloads, shell, kubeconfig | Cluster and node group lifecycle and metadata. Kubeconfig and shell require the existing dashboard flow; no credentials or Kubernetes Secret tools. Cluster upgrade only if the native API exposes it. |
| Waygate | Gateway list/detail/create/change/delete, diagnostics, VPN client list/create/change/delete and profile download, network attachments, backup/restore, agent controls | Gateway and client lifecycle and safe metadata. Profiles are downloaded through the existing owner-checked dashboard; no embedded private key, agent token or backup bundle. |
| Palimpsest | Project package list/detail/version list/detail, tag resolution and native writes, own package key list/issue/revoke, binary download/publish, namespace management, build and execution | Project package/version metadata and supported tag writes, own key metadata/revocation. One-time key issuance stays in the dashboard/CLI so a usable secret is never returned or discarded by MCP. Binary publish/download stay in the package client. |

Global administration, agent/callback routes, diagnostics, routing and unrelated workload/build APIs are outside this project-tool expansion.
