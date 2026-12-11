## ADDED Requirements

### Requirement: Grants-only member edits are allowed for system-admin-only accounts

A domain manager MUST be able to add project roles to another account whose only privilege is system administrator authority, provided the edit removes none of the account's existing grants and changes no credentials.

#### Scenario: Add a role to a system administrator

- **WHEN** a domain manager adds `project_admin` to a user holding only system authority
- **THEN** the grant is applied and no existing grant is revoked

#### Scenario: Keep protection for removals and native admin holders

- **WHEN** the edit removes a grant, or the target holds native `admin`/`service` roles on a project or domain
- **THEN** the request is rejected with 403 `Privileged accounts are read-only in domain IAM`
