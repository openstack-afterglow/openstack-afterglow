## ADDED Requirements

### Requirement: Backend-only persistent file descriptor limit
The Afterglow Kolla role SHALL configure the Docker container for afterglow_backend with nofile soft and hard limits of 65536 and SHALL omit this option for other services.

#### Scenario: Lifecycle reconciliation
- **WHEN** the role starts the enabled backend on deploy, reconfigure or upgrade
- **THEN** it passes `nofile:65536:65536` to the supported `community.docker.docker_container` ulimits option
- **AND** it does not pass a ulimits option for the frontend or Notion worker
