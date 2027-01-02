# OpenSpec Proposal: domain-iam-owner-and-grades

## Why
Domain managers could not change a user's default grade from `/dashboard/iam/users`, and there was no owner concept above manager: any manager could change every other manager. Operators also wanted tables to keep the column header on top while loading, with the loading indicator under the header.

## What Changes
1. **Grades.** `GET /api/v1/iam/users` returns each user's Default-project grade (`reader`, `member`, `manager`), `is_owner`, and `grade_editable`. `PUT /api/v1/iam/users/{id}/grade` moves a user between grades. Any manager may move a non-manager between reader and member. Granting, revoking or changing the manager grade is owner-only. Grades granted by groups, inheritance or privileged/system accounts are read-only.
2. **Owner.** One Afterglow owner per organization domain (`domain_owners`, primary key `domain_id`, migration `118_domain_owners.sql`). Succession is `POST /api/v1/iam/ownership/transfer`: caller must be the current owner, target must be a current manager, and one SQL commit moves ownership. The previous owner stays a manager. The creator of a new organization becomes its owner. Existing domains have no owner until a system administrator calls `PUT /api/v1/admin/domains/{domain_id}/owner` (target must be a current manager); until then manager-grade changes return 409 `domain_owner_required` and reader/member changes still work.
3. **Owner protection.** The owner cannot be disabled, deleted, evicted, or have the manager role revoked until ownership moves (409 `domain_owner_transfer_required`).
4. **Tables.** Domain IAM tables (users, groups, group members, projects, project members, invitations, recovery) render the header first and the loading state as the first body row (`TableLoadingRow`); a refresh with rows present keeps the inline indicator.

## Impact / Risks
- Additive schema. A new writer on an old schema fails owner checks with 503 `domain_owner_storage_unavailable` for disable/delete/evict until `117` is applied; an old writer on the new schema is unaffected because it never reads the table. Apply `117` before rolling the new backend.
- The owner is an Afterglow concept; Keystone sees only the `manager` role. A manager removed by another path (native CLI, group change) leaves a stale owner row; it is treated as no owner (`owner_required`) until a system administrator designates a current manager.
- Owner designation in a creation flow is best effort after the native create succeeded: a SQL fault is logged and the domain is created without an owner rather than orphaning native objects.
- Other tables (login providers, admin and dashboard tables) keep their previous loading layout.

## Out of Scope
Per-project owners, group-derived grade edits, automatic owner inference from existing managers, deployment.
