## Why

Running and upcoming high-performance computing bookings consume a shared, configurable per-user allowance.

## What Changes

- Count unfinished reservations once per booking, across all projects and reservation modes within a domain.
- Start at four bookings per user; domain managers can set a domain default or an individual override. Zero blocks new bookings; the domain can explicitly choose unlimited.
- Serialize creation and quota edits, preserve existing bookings, and leave extensions outside admission.
- Show usage and the expected next opening in booking views; manage policy from reservation settings.

## Impact

Migration 147, versioned reservation API, nine locales, and updated operational and user documentation. No cloud or deployment changes.
