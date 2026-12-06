# gpu-installer-access Specification

## Purpose
Ensure the canonical GPU monitoring installer is included in the frontend client assets and served anonymously before SSR authentication. Preserve existing authentication behavior for requests that miss the asset and for unmatched script paths.
## Requirements
### Requirement: Anonymous download of the canonical GPU installer
The production frontend build SHALL include the canonical installer at `build/client/install-gpu-monitoring.sh`. The adapter-node handler SHALL serve an existing client asset at the exact `/install-gpu-monitoring.sh` path before prerendered and SSR handlers, independent of `hooks.server.ts` exemptions. If the asset is absent, the request falls through to the existing SSR authentication behavior. Unmatched script paths SHALL retain their existing authentication policy.

#### Scenario: Canonical installer is packaged
- **WHEN** an unauthenticated client requests `/install-gpu-monitoring.sh` and the deployed client assets include the canonical file
- **THEN** adapter-node returns HTTP 200 with the canonical installer bytes before invoking SSR hooks

#### Scenario: Canonical installer is missing from client assets
- **WHEN** an unauthenticated request for `/install-gpu-monitoring.sh` misses the client asset handler and reaches SSR
- **THEN** the existing SSR authentication behavior redirects the request to `/login`
- **AND** the response is not represented as the canonical installer

#### Scenario: Unmatched script path
- **WHEN** an unauthenticated client requests an unmatched script path such as `/install-gpu-monitoring.shx`
- **THEN** the existing authentication behavior remains in effect

### Requirement: Installer self-registers the exporter with service discovery
When given an Afterglow origin, the GPU installer SHALL report the instance UUID from the OpenStack metadata service to `POST /api/v1/sd/dcgm/register` after the exporter is ready, including when a rerun finds it already working. The endpoint SHALL accept no credential and SHALL register an instance only after reading its status and fixed IP from Nova and observing a `DCGM_FI_DEV_GPU_UTIL` sample on that IP's exporter port. Registered instances SHALL appear in the SD targets response with IP and labels taken from Nova. A failed or skipped registration SHALL NOT fail the install.

#### Scenario: Ready exporter is registered
- **WHEN** the installer runs with `--afterglow-url` on an ACTIVE instance whose exporter port serves GPU metrics to Afterglow
- **THEN** the endpoint returns HTTP 200 with the Nova-derived target
- **AND** the next SD targets response contains a `dcgm_exporter` group labeled `registered="true"` for that instance

#### Scenario: Exporter cannot be verified
- **WHEN** the instance does not exist, is not ACTIVE, has no fixed IP, or Afterglow cannot read a GPU sample from its exporter port
- **THEN** the endpoint returns 404, 409 or 502 and stores nothing
- **AND** the installer prints a warning, exits successfully, and tells the operator to rerun it

#### Scenario: No Afterglow origin
- **WHEN** the installer runs without `--afterglow-url` and `AFTERGLOW_URL`
- **THEN** it skips registration and makes no registration request

#### Scenario: Stale registration
- **WHEN** a registered instance is absent from Nova and was registered more than 10 minutes ago
- **THEN** the next SD targets request removes the registration

### Requirement: Installer checks, updates and reinstalls the GPU driver
The installer SHALL provide a read-only `--check` that reports the loaded driver, installed driver package, Ubuntu-recommended package and version, and exits 0 when up to date, 10 when an update is available, and 11 when no working driver exists. `--reinstall-driver` SHALL reinstall the installed driver package (and matching DKMS package) without purging unrelated NVIDIA packages and SHALL require explicit confirmation. A driver change SHALL restart running DCGM services.

#### Scenario: Check changes nothing
- **WHEN** `--check` runs, with or without root
- **THEN** no package is installed or removed and the exit code reflects driver state

#### Scenario: Reinstall needs confirmation
- **WHEN** `--reinstall-driver` runs without `--yes` and without a terminal
- **THEN** the installer exits 1 without changing packages

### Requirement: Installer offers an interactive TUI
`--tui` SHALL show the current status and ask for the driver action, DCGM installation and Afterglow URL using whiptail, dialog or plain prompts, and SHALL apply changes only after the user confirms a summary. Cancelling SHALL change nothing.

#### Scenario: User declines
- **WHEN** the user quits, declines the summary or cancels a dialog
- **THEN** no package is installed and no service is changed

### Requirement: Installer runs unattended from cloud-init
`--unattended` SHALL imply `--yes`, suppress needrestart and APT prompts, and wait for dpkg locks. With `--reboot`, a required reboot SHALL schedule a one-shot systemd unit that resumes the installer after boot without `--reboot` or `--reinstall-driver`, and the resumed run SHALL remove its unit and saved state.

#### Scenario: Reboot required
- **WHEN** the driver needs a reboot and `--unattended --reboot` was given from a saved script file
- **THEN** the installer saves itself, enables the resume unit and reboots
- **AND** after boot the installer completes setup and removes the unit and state directory

#### Scenario: Unsafe reboot request
- **WHEN** `--reboot` is given without `--yes`/`--unattended`, or the script was streamed
- **THEN** the installer exits 1 before any system change

### Requirement: Prometheus scrapes registered DCGM exporters through Afterglow service discovery
The repository SHALL carry a Kolla Prometheus override that scrapes the `dcgm_exporter` groups returned by the Afterglow SD endpoint through `http_sd_configs`, authenticating with a Bearer token variable that has no literal value in the repository and failing to render when the variable is undefined.

#### Scenario: Registered guest is scraped
- **WHEN** the override is applied with a non-empty SD token shared by Afterglow and Prometheus
- **THEN** Prometheus lists the guest's exporter in pool `dcgm-exporter-afterglow-sd` and exposes `DCGM_FI_DEV_GPU_UTIL` with its `instance_id` label

#### Scenario: Token missing
- **WHEN** the token variable is undefined at render time
- **THEN** rendering fails and no unauthenticated job is produced

