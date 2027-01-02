# High-performance computing booking quota

The quota counts unfinished bookings per user and domain, across every project and both reservation modes. Running and upcoming bookings count once per booking, regardless of the number of GPUs. Cancelled, completed, failed and already-ended bookings do not count. There is no separate recurring-booking creation endpoint; any caller creating one booking record consumes one slot. Edits and extensions are not new bookings.

All endpoints below are relative to `/api/v1/gpu-reservations`.

| Method and path | Authorization | Response or input |
| --- | --- | --- |
| `GET /booking-quota` | Authenticated user with authoritative domain context | Own `used`, `limit`, `next_release_at`, `next_available_at` |
| `GET /settings/booking-quota` | Domain manager | `default_limit` (`null` when unset), `system_default` (4) and `users` (`user_id`, `name`, `used`, `override`, `limit`) |
| `PUT /settings/booking-quota` | Domain manager | `{"limit": n}` sets the default per user; `null` clears it and restores the system default of 4 |
| `PUT /settings/booking-quota/users/{user_id}` | Domain manager; target must belong to their domain directory | `{"limit": n}` overrides the default for that user; `null` restores inheritance |

Without any saved value a user may hold 4 unfinished bookings (this replaces the former fixed cap of 6); the precedence is user override, then domain default, then 4. Limits are nonnegative integers up to 2,147,483,647; there is no unlimited value. Zero blocks new bookings. Lowering a limit never cancels a booking or prevents extension. Both creation service functions enforce the same policy in the transaction that inserts the booking. Replaying an already accepted booking ID does not consume another slot.

When admission fails, HTTP 409 `detail` has `code: "gpu_booking_quota_exceeded"`, `message`, and the same fields as the own-usage endpoint. Timestamps are ISO 8601 UTC. `next_release_at` is the earliest scheduled end of a counted booking. `next_available_at` is the earliest scheduled end that would take usage below a positive limit, assuming no further changes; it is null when the user is not blocked by a positive limit. Time and capacity constraints still apply independently.

Migration `147_gpu_booking_quota.sql` creates the policy table and the booking usage index. The singleton schema bootstrap applies and verifies it; run the read-only `--verify-only` check before starting the new API against an existing schema. No booking or policy backfill is required.
