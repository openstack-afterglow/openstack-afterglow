# System-admin approval for usage schedules longer than one month

## Why

Users need schedules longer than one calendar month. A longer period must be approved by a system administrator through a separate request. System administrators set any period directly from the admin pages.

## What changes

- Requests:
  - Request rows get an `approval` column: `domain` is the existing domain-policy review; `system` is the new system-admin review.
  - Migration 111 adds the column.
- User extensions:
  - A user extension or update whose expiry is more than one calendar month past the current expiry returns `202 pending` with a `system` request.
  - This happens regardless of the domain policy. The schedule is not changed until approval.
- User creation:
  - Affected paths: instance create (sync and async), catalog consume and MCP compute create.
  - When the expiry is beyond one month and a reason is given, the VM is created with the default one-month schedule.
  - A `system` request is then submitted for the requested expiry.
- Admin endpoints:
  - Covered: admin create, admin library consumers, admin schedule update and extend.
  - They apply periods longer than one month directly, still requiring a reason.
- New `/api/v1/admin/usage-extension-requests` list and review endpoints for `system` requests, behind `require_admin`.
  - Domain reviewers see `system` rows read-only and cannot decide them.
- Frontend:
  - The picker has no upper bound.
  - The range text and an info notice explain when a choice becomes a system-admin request. Admin mode explains direct setting instead.
  - A new admin page `/admin/usage-requests` approves or rejects `system` requests.

## Non-goals

- The domain-policy review for extensions within one month is unchanged.
