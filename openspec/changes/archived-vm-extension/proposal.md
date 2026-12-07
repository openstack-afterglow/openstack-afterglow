# OpenSpec Proposal: archived-vm-extension

## Why
A VM whose expiry action shelved it stays `shelve_requested` forever: the scheduler cannot write the final `complete`
marker because Nova rejects metadata updates in `SHELVED_OFFLOADED` (HTTP 409). The extension API then refuses the
state, so an archived VM cannot be extended and the guarded unshelve (`require_resume_schedule`) cannot be unlocked.

## What Changes
1. `instance_usage.effective_schedule` reads an offloaded server's shelve marker as `complete` (response `archived`).
2. An extension of an offloaded server is stored as a durable `deferred` intent (no Nova write, 202); reviewed requests
   that finish against an offloaded server also end as `deferred`.
3. The owner's unshelve (project and admin routes) restores the server under the usage lease and applies the deferred
   extension only after Nova reports ACTIVE; a failed or slow restore leaves the intent deferred and Nova untouched.
4. UI shows the archived hint and the scheduled-extension notice; nine locale catalogs gain three keys.

## Out of Scope
- Fixing the GPU/audio PCI alias pairing and `vfio-pci` host binding that made some restores fail; operational follow-up.
- Clearing a stuck marker on a server that is not offloaded (still operator reconciliation).
