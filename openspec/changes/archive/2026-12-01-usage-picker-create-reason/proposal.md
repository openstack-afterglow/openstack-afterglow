# Usage-period picker: uncapped creation with reason, empty extension window

## Why

- The previous change capped new schedules at the one-month default. Creation must keep accepting a later expiry with a reason, as before.
- A schedule whose expiry plus one month has already passed had every cell disabled and showed an inverted range text.

## What changes

- New schedules have no picker upper bound; past the default the existing reason field and `reasonRequired` validation apply. The text states the start and the default expiry.
- Edits keep the one-calendar-month extension cap. When that cap is already past, the picker is disabled and the text says no time can be chosen (backend `validate_schedule_update` rejects any extension there).

## Non-goals

- No backend change.
