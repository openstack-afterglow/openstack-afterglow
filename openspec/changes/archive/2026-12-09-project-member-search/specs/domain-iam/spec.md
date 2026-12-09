## ADDED Requirements

### Requirement: Project member candidates are scoped to the domain Default project

The eligible project-user endpoint MUST return only enabled, non-system users with effective membership in the same working domain's canonical enabled `Default` project. Personal domains MUST remain limited to the authenticated user. Project member selection MUST make each candidate searchable by name, email, and native user ID.

#### Scenario: Search candidates in a project selector

- **WHEN** a project manager opens a project member selector
- **THEN** the selector offers only eligible users from the working domain's `Default` project
- **AND** the manager can find each candidate by name, email, or native user ID

#### Scenario: Exclude users without Default membership

- **WHEN** an enabled user has membership in another project but not the domain's `Default` project
- **THEN** the eligible project-user endpoint does not return that user

### Requirement: Domain managers can issue a domain-only invitation

The domain IAM user-management screen MUST offer a direct domain-only email invitation using the existing invitation endpoint with an empty project plan. Acceptance MUST preserve an existing account's home domain and credentials while granting Default reader membership.

#### Scenario: Invite to the domain without selecting projects

- **WHEN** a manager submits an email with the domain-only invitation action
- **THEN** the client submits `projects: []` without opening project-role selection
- **AND** invitation acceptance grants Default reader membership
