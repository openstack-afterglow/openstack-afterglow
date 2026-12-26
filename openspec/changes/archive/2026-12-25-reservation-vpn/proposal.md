# Reservation VPN

## Why

Resident GPU instances may only have a private IP, so people who book them need a way in that ends with the booking.

## What changes

- SQL129 records per-resident VPN settings, one managed Waygate gateway per tenant network and one profile per user. No key material is stored.
- A booking creates or reuses the gateway with the caller's own token. The worker creates one closed client per user and opens only chosen instances with that user's own active booking.
- The gateway enforces destinations. A configuration is handed out once, to its owner, and only while the gateway's agent reports that it applies its rules.
- Extending, changing, cancelling and expiry are reconciled every 30 seconds. Withdrawal counts only after the gateway VM reported that it applied a state fetched after the change; removing an instance waits for that.
- Every external create is preceded by a committed step and found again by a name derived from our row ID.
- Without Waygate, or with one that has no destination policies, the feature is hidden and bookings work as before.

## Limits

Needs a Waygate release with destination policies (local branch `feat/destination-policy`, `d5725f7`). Members of the gateway's project can edit clients in Waygate itself; Afterglow only reverts its own clients. See `docs/reservation-vpn.md`.
