# GPU reservation manager-role access recovery

## Problem

Project role changes can fail immediately with `409 Another role change is in progress` while a background role-graph reconciliation owns the shared lease. This can prevent restoring the manager grant on the domain's Default project. GPU resident manager controls are correctly authorized from that grant, but the page also renders its default on-demand mode before settings arrive.

## Change

- Make project user/group role assignment and revocation wait on the shared graph lease, retaining its existing bounded timeout and 409 failure.
- Keep GPU manager authorization server-authoritative and based on the current Default-project manager grant.
- Do not render a mode-specific reservation surface until settings load.

## Scope

No role is granted automatically. No production role state changes. User or administrator must explicitly reassign the manager role after the code is deployed.
