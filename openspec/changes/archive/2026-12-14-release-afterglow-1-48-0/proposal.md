# Release Afterglow 1.48.0: faster first permission check

## Why
The chat page waited 10–35 s in production. Every authenticated BFF request pays a full native authority check (~20 Keystone calls), so a first-paint burst of ~20 requests slows each one, and the permission snapshot waited for the slowest native policy endpoint (Waygate 1.4 s typical, 9.8 s observed).

## What Changes
- `GET /api/v1/projects/{current|id}/permissions` bounds each native policy read to 2.5 s (`policy_timeout`), accepts `services=` to re-read named services without a bound, and runs the role read and the policy reads concurrently.
- The permission store merges a follow-up read for timed-out services; they stay unavailable (not denied) meanwhile.
- Chrome reads (announcement badge, profile image, tour status, usage reminders) wait up to 4 s while the page's project authority read is in flight.
