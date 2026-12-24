## Why

Resident GPU bookings need private project-backed data storage that survives the end of a booking.

## What changes

- Authorize and record add, extend and confirmed removal under the reservation profile lock.
- Reconcile Cinder, Nova and pinned management SSH through SQL126 checkpoints. Refuse to remove residents holding volume rows.
- Surface progress, recoverable errors and mount paths from the resident detail page.

## Limits

Linux with systemd and a managed booking account. Ambiguous Cinder create results are never resent; this favors avoiding duplicates over completing a create whose write cannot be confirmed. Provider states that prevent reattachment require operator recovery.
