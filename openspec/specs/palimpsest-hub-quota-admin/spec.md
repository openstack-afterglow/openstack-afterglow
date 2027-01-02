# Palimpsest Hub Quota Administration

## Purpose

Expose authoritative Hub image-publication limits without replacing native authorization or deployment configuration.

## Requirements

### Requirement: Live scoped Hub publication quotas
Afterglow SHALL authorize access as a current human system administrator, pass only original project-scoped identity to fixed Hub quota routes, and display the Hub's tier defaults and effective limits. Administrators MAY edit supported defaults and set or reset supported subject overrides. Unknown upstream responses SHALL NOT be treated as observed quota values.

#### Scenario: Reset returns to the assigned tier
- **WHEN** an administrator resets an active user/public or project/internal override
- **THEN** Afterglow invokes the Hub's override DELETE and rereads effective limits without changing the subject's tier or global defaults.

#### Scenario: Unsupported project-private and deployment-only settings
- **WHEN** the Hub provides no project-private quota scope or authoritative live worker configuration
- **THEN** Afterglow explains those limitations and offers no edits or guessed values for those controls.
