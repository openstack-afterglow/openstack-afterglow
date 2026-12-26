# palimpsest-member-role-access Specification

## Purpose
TBD - created by archiving change palimpsest-member-role-access. Update Purpose after archive.
## Requirements
### Requirement: Standard project roles grant Palimpsest access

Afterglow SHALL derive Palimpsest capabilities only from the native Palimpsest policy verdict for the caller's current standard project roles. It SHALL NOT require, offer or assign separate Palimpsest service roles; retired `palimpsest_*` and `palimpsest-*` role names SHALL remain unassignable.

#### Scenario: Project member uses Palimpsest

- **WHEN** a user holds `member` (directly or through `project_member`/`project_admin`/`project_owner`) in the current project and the integration is enabled
- **THEN** the permission snapshot contains the capabilities that native Palimpsest returns for that role, without any additional role assignment

### Requirement: Disabled integration is not a denial

`/api/v1/projects/current/permissions` SHALL report `service_permission_errors[service] = "service_disabled"` for every native service integration disabled on this dashboard, without calling that service's policy. A native policy read failure for an enabled service SHALL keep its own error code.

#### Scenario: Palimpsest integration disabled

- **WHEN** `[services] palimpsest` is false
- **THEN** the response has `service_permissions.palimpsest = []` and `service_permission_errors.palimpsest = "service_disabled"`
- **AND** the Palimpsest workspace shows a single integration-off notice instead of its tabs and per-tab permission denials

#### Scenario: Native policy unreachable

- **WHEN** the integration is enabled and the native policy read fails
- **THEN** the error keeps the native reason and the Palimpsest workspace tabs stay visible

### Requirement: Kolla enables the integration with Palimpsest

The Kolla role default for `afterglow_service_palimpsest_enabled` SHALL follow `enable_palimpsest`. An explicit operator value SHALL take precedence.

#### Scenario: Palimpsest deployed without an explicit toggle

- **WHEN** `enable_palimpsest` is true and `afterglow_service_palimpsest_enabled` is not set
- **THEN** the rendered Afterglow configuration has `[services] palimpsest = true`
