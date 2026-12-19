# Admin quota save errors

## Why

The admin quota form replaced useful HTTP 409 details with a generic save-failure message, hiding whether the domain budget was exceeded, unverifiable, or blocked by an unresolved native operation.

## What Changes

- Map domain budget and unresolved-operation 409 details to localized administrator quota messages.
- Return the resolved reason in the section save result so the form displays it.
- Preserve unrelated API error messages and existing backend enforcement.

## Verification

Run the full `QuotaScopes.test.ts` module, frontend checks, i18n catalog validation and architecture freshness guard. Do not contact production APIs.
