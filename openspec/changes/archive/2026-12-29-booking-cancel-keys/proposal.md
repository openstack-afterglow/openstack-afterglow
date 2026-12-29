# Booking cancellation, later SSH keys and the tutorial button

## Why

A booking cancelled before its start stayed on the schedule, one cancelled after it kept its planned end, and a user who could not log in had no way to add another key.

## What changes

- A booking cancelled before its start is hidden from everybody; the row stays.
- A booking cancelled after its start ends like "End now", with the status cancelled. Earlier rows are shown until their recorded cancellation.
- The owner adds SSH keys to a scheduled or active resident booking (web, API, MCP); the management account installs them and the state is reported.
- The tutorial button is beside the registration button.
- A changed passwd comment no longer takes the keys of a running booking.

## Not changed

No database migration. The `_old` account handling. On-demand bookings take no later keys, because their instances have no management account.
