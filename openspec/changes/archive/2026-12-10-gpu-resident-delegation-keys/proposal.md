# GPU resident delegation, key linking and detail page

## Why

Production 1.36.2 feedback: resident instances never got created (worker 401 rescoping the service account into a tenant project), booking failed for key pair names with spaces, OpenStack key pairs should be linked into My SSH keys automatically, the spec picker kept stale state after adding a resident, there was no resident detail view, and the page scroll state looked wrong.

## What Changes

- Keystone trust from the manager to the service account when a resident is added (migration 116 `trust_id`); worker connects via the trust.
- Nova-compatible `key_name` validation.
- One key picker: OpenStack key pairs (automatic) plus extra registered keys.
- Composer reset and flavor/quota reload after a successful resident add.
- Resident detail route `/dashboard/compute/gpu-reservations/resident/[id]`.
- Page scroll fix.
