# GPU installer access

## ADDED Requirements

### Requirement: Prometheus scrapes registered DCGM exporters through Afterglow service discovery
The repository SHALL carry a Kolla Prometheus override that scrapes the `dcgm_exporter` groups returned by the Afterglow SD endpoint through `http_sd_configs`, authenticating with a Bearer token variable that has no literal value in the repository and failing to render when the variable is undefined.

#### Scenario: Registered guest is scraped
- **WHEN** the override is applied with a non-empty SD token shared by Afterglow and Prometheus
- **THEN** Prometheus lists the guest's exporter in pool `dcgm-exporter-afterglow-sd` and exposes `DCGM_FI_DEV_GPU_UTIL` with its `instance_id` label

#### Scenario: Token missing
- **WHEN** the token variable is undefined at render time
- **THEN** rendering fails and no unauthenticated job is produced
