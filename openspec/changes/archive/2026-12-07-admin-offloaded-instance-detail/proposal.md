# Admin shelved-offloaded instance detail

## Why

Opening an administrator instance detail for a `SHELVED_OFFLOADED` server can return 409 because Nova retains its volume BDM while Cinder's `volume.attachments` omits the reserved attachment.

## What changes

Permit this Cinder projection mismatch only in administrator instance-detail and volume-list reads, and only for `SHELVED_OFFLOADED`. Continue validating the Nova attachment's server ID and Cinder volume project. Keep reciprocal Cinder attachment checks for mutation prechecks and all other states.

## Non-goals

No user-route, mutation, schema, provider-state, or UI error-handling changes.
