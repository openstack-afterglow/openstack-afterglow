# Notify users when the creation-time approval request fails

## Why

Creation with a period beyond one month submits a system-approval request after the VM exists. A failed submission was visible only in the activity log, so users did not know they had to request again.

## What changes

- `submit_creation_request` returns `submitted` / `failed` (or `None` without a long period).
- Async create sends it as `usage_request` on the `completed` progress message; sync create sets `X-Afterglow-Usage-Request` (exposed via CORS); catalog consume stores it in `resource_snapshot.usage_request` before turning active and returns it from consume status; MCP `vm_create` output adds `usage_request`.
- VM create flow: a sticky warning toast with an action opening the instance's Extend period dialog on failure; an info toast on submission. Catalog operation card: a warning `Alert` with the same link, or an info `Alert`.

## Non-goals

- No retry automation; the user requests again from the extension dialog.
