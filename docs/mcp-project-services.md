# Afterglow MCP project service coverage

Reconnect and consent again, or issue a new personal MCP key, to get catalogue v3. Existing connections keep the v1 or v2 tool list. The new catalogue adds **23 tools: 10 reads and 13 mutations**. The matrix below includes four reads already in the older catalogues.

| Service | Afterglow project API | MCP: reader or higher | MCP: member or higher |
| --- | --- | --- | --- |
| Drover (`afterglow_k3s_*`) | Cluster list/detail/create/scale/delete; node group list/detail/create/change/delete; health, templates, certificates, workloads, shell and kubeconfig | `cluster_list/get`, `nodegroup_list/get` | `cluster_create/scale/delete`, `nodegroup_create/update/delete` |
| Waygate (`afterglow_waygate_*`) | Gateway and VPN client lifecycle, own profile download, diagnostics, network attachments, backup/restore and agent controls | `server_list/get`, `client_list/get` | `server_create/update/delete`, `client_create/update/delete` |
| Palimpsest (`afterglow_palimpsest_*`) | Project package and version inventory/detail, tag resolution, own key list/issue/revoke, binary publish/download, namespace registration, build and execution | `package_list/get`, `version_list/get`, `tag_resolve`, `key_list` | `key_revoke` (own keys only) |

The server intersects the approved project operation with live delegated Keystone roles and the native service policy. An internal action identifier is not an assignable service role. The public mutation call returns a preview and confirmation; only a matching confirmed call under the same idempotency key may dispatch. The MCP invocation ledger records results and uncertainty; accepted changes also have a project activity entry. An accepted Drover create with a native operation ID does not mean provisioning finished.

**Not exposed:** Drover has no project cluster upgrade route in the reviewed API. Kubeconfig and shell remain in the dashboard, as do Waygate's owner-checked VPN profile downloads; these carry credentials. No MCP tool returns an inline VPN profile, agent token, encrypted backup bundle or private key. Palimpsest does not expose separate tag mutation routes: publishing can update tag aliases but requires a staged binary upload and is not offered by the JSON MCP transport. Binary downloads stay in the package client. Key issuance stays in the dashboard/CLI because the one-time secret is needed at issuance. Global administration, agent/callback routes, diagnostics, routing and unrelated workload/build APIs are outside this expansion.
