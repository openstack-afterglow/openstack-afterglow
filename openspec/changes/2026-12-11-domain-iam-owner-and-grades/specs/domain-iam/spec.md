## ADDED Requirements

### Requirement: Default grades are editable by domain managers
A domain manager SHALL be able to set another user's Default-project grade to reader, member or manager. Any manager MAY move a non-manager between reader and member. Only the domain owner SHALL grant, revoke or change the manager grade. Grades that come from groups, inheritance, privileged or system accounts SHALL be reported `grade_editable=false` and rejected.

#### Scenario: Non-owner manager edits grades
- **WHEN** a manager who is not the owner moves a reader to member
- **THEN** the change succeeds
- **WHEN** the same manager promotes a reader to manager or demotes a manager
- **THEN** the request is rejected with 403 `domain_owner_required` and no native grant changes.

### Requirement: Exactly one owner per organization domain
Each organization domain SHALL have at most one owner, enforced by the owner table's primary key. The owner SHALL be a current domain manager. Ownership SHALL move only by explicit succession to another current manager, in one SQL commit; the previous owner remains a manager. The owner SHALL NOT be disabled, deleted, evicted or demoted until ownership moves. A new organization's creator SHALL be its owner. A system administrator SHALL be able to designate the owner of a domain that has none or whose owner is no longer a manager.

#### Scenario: Succession
- **WHEN** the owner transfers ownership to another manager
- **THEN** the target is the only owner, the previous owner is a manager without owner authority, and a repeated transfer by the previous owner is rejected with 403.

#### Scenario: No owner yet
- **WHEN** an existing domain has no owner and a manager tries to change a manager grade
- **THEN** the request is rejected with 409 `domain_owner_required` while reader/member changes still succeed.

### Requirement: Table headers stay above loading state
Domain IAM tables SHALL keep the column header first while loading and SHALL show the loading indicator as the first row under the header on first load.
