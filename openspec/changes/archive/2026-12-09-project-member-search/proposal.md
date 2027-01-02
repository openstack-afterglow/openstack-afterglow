# Project member search and domain enrollment

## Why

The existing project member dropdown becomes difficult to use as a domain grows. Candidates must remain limited to users already joined through that domain's `Default` project. Domain managers also need a clear domain-only invitation action; existing email/OIDC acceptance must preserve each account's home identity.

## What Changes

- Restrict eligible project candidates server-side to enabled, non-system effective members of the working domain's canonical enabled `Default` project; keep Personal self-only.
- Replace project member selects with shared `SearchSelect` controls displaying names and searchable email/native IDs.
- Add a direct domain-only action to the existing IAM invitations page using `projects: []`. Keep project-specific invitations and OIDC account linking unchanged.
- Update API, user-guide, architecture, and changelog documentation. No schema or migration change.

## Acceptance

- Backend endpoint tests prove default-project membership filtering, cross-domain exclusion, and existing authorization enforcement.
- Frontend tests cover name/ID/email candidate search and direct domain-only invitation behavior.
- Browser inspection attempted at `/dashboard/iam/users`; the local app redirected to `/login` without an authenticated session, so screenshot proof of the protected IAM surface was unavailable.
