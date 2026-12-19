## ADDED Requirements

### Requirement: System administrator domain delegation
The domain detail page SHALL list effective managers, mark the current owner and offer the joined directory for direct manager grants only to system administrators.

#### Scenario: Recover a domain without an owner
- **WHEN** an administrator designates a current manager
- **THEN** that manager is the single owner, and their manager grant cannot be revoked before succession.
