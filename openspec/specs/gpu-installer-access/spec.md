# gpu-installer-access Specification

## Purpose
Serve the canonical GPU monitoring installer anonymously at `/install-gpu-monitoring.sh`, rendered with the serving Afterglow's public origin as its default registration URL. Preserve existing authentication behavior for unmatched script paths.
## Requirements
### Requirement: Anonymous download of the canonical GPU installer
The backend SHALL render `backend/app/data/install-gpu-monitoring.sh` once at startup, replacing its served-origin placeholder with the plain `app.frontend_base_url` origin (or keeping it when none is configured), and serve it at `GET /api/v1/install/install-gpu-monitoring.sh`. The frontend SHALL serve the exact `/install-gpu-monitoring.sh` path without authentication by proxying that backend path, forwarding only `If-None-Match`. Unmatched script paths SHALL retain their existing authentication policy.

#### Scenario: Served installer defaults to the serving origin
- **WHEN** an unauthenticated client downloads `/install-gpu-monitoring.sh` from an Afterglow whose public origin is configured
- **THEN** the response is the canonical installer with that origin as its default Afterglow URL, independent of the request Host header

#### Scenario: Backend unavailable
- **WHEN** the backend does not answer or returns something other than a `text/plain` script
- **THEN** the frontend returns HTTP 502 and no script body

#### Scenario: Unmatched script path
- **WHEN** an unauthenticated client requests an unmatched script path such as `/install-gpu-monitoring.shx`
- **THEN** the existing authentication behavior remains in effect

### Requirement: One-line piped install
The installer SHALL begin with a POSIX `sh` prologue. When it runs from a pipe (`sh`, or Bash reading stdin) and knows an Afterglow origin (the served default or `AFTERGLOW_URL`), it SHALL download `<origin>/install-gpu-monitoring.sh` over HTTPS (HTTP only for an `http://` origin) into a temporary file, run that file with Bash and the same arguments with stdin from `/dev/null`, remove the file and exit with its status. The `install` command SHALL equal `--unattended --reboot --migrate-dcgm`, so `curl -sfL https://<afterglow>/install-gpu-monitoring.sh | sudo sh -s - install` installs the driver when none works, installs DCGM, keeps `afterglow-gpu`, registers, and reboots and resumes when the driver needs it.

#### Scenario: Piped install with a served origin
- **WHEN** a downloaded installer is piped into `sh -s - install` as root
- **THEN** it runs a fetched file copy with Bash, so reboot resume and the kept `afterglow-gpu` copy work, and leaves no temporary copy

#### Scenario: Piped into sh without an origin
- **WHEN** a source copy without a served origin is piped into `sh` and `AFTERGLOW_URL` is unset
- **THEN** it exits 1 with an error naming the missing Afterglow URL and changes nothing

#### Scenario: Download fails
- **WHEN** the piped run cannot download the installer copy
- **THEN** it exits 1 without running anything

### Requirement: Installer self-registers the exporter with service discovery
The GPU installer SHALL take its Afterglow origin from `--afterglow-url`, then `AFTERGLOW_URL`, then the URL a previous run remembered, then the origin that served it, and SHALL report the instance UUID from the OpenStack metadata service to `POST /api/v1/sd/dcgm/register` after the exporter is ready, including when a rerun finds it already working. The endpoint SHALL accept no credential and SHALL register an instance only after reading its status and scrape address from Nova (a private fixed IPv4 on a network without a floating IP, else the floating IPv4, else a fixed address) and observing a `DCGM_FI_DEV_GPU_UTIL` sample on that address's exporter port. Registered instances SHALL appear in the SD targets response with the address and labels taken from Nova. A failed or skipped registration SHALL NOT fail the install.

#### Scenario: Ready exporter is registered
- **WHEN** the installer runs with `--afterglow-url` on an ACTIVE instance whose exporter port serves GPU metrics to Afterglow
- **THEN** the endpoint returns HTTP 200 with the Nova-derived target
- **AND** the next SD targets response contains a `dcgm_exporter` group labeled `registered="true"` for that instance

#### Scenario: Exporter cannot be verified
- **WHEN** the instance does not exist, is not ACTIVE, has no fixed IP, or Afterglow cannot read a GPU sample from its exporter port
- **THEN** the endpoint returns 404, 409 or 502 and stores nothing
- **AND** the installer prints a warning, exits successfully, and tells the operator to rerun it

#### Scenario: No Afterglow origin
- **WHEN** the installer runs without `--afterglow-url`, `AFTERGLOW_URL`, a remembered URL or a served origin
- **THEN** it skips registration and makes no registration request

#### Scenario: Stale registration
- **WHEN** a registered instance is absent from Nova and was registered more than 10 minutes ago
- **THEN** the next SD targets request removes the registration

#### Scenario: Inactive instance
- **WHEN** an instance is not `ACTIVE` in Nova (for example `SHUTOFF` or `SHELVED_OFFLOADED`)
- **THEN** the SD targets response omits its `node_exporter` and `dcgm_exporter` groups
- **AND** its registration is kept while Nova still lists it, so it is scraped again once `ACTIVE`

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

