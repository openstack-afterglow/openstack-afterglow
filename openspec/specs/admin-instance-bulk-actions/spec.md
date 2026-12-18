# admin-instance-bulk-actions Specification

## Purpose
Let system administrators start, stop and delete selected instances from the administrator instance list across projects, and see why individual instances failed.

## Requirements
### Requirement: Bulk actions use administrator per-instance paths
Bulk start, stop and delete in the administrator instance list SHALL call the administrator-only per-instance endpoints (`POST /api/v1/admin/instances/{id}/start|stop`, administrator delete) with at most four concurrent requests, and SHALL NOT use project-scoped instance endpoints.

#### Scenario: Instance owned by another project
- **WHEN** a system administrator bulk-stops instances that belong to several projects
- **THEN** each instance is stopped through the administrator path and none fails for project ownership

### Requirement: Failed bulk items show a safe status per instance
Bulk actions SHALL continue after individual failures and SHALL list each failed instance name with its HTTP status. A Nova 4xx action failure SHALL map to that status with a generic detail; Nova response bodies SHALL NOT be shown, and 5xx details SHALL follow the shared sanitization.

#### Scenario: Nova rejects one start for its state
- **WHEN** Nova answers 409 to one instance in a bulk start
- **THEN** the other instances are started and the list shows that instance with HTTP 409 and no Nova message text
