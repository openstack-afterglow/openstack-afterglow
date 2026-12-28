# Reservation guest tools and disconnect contract

The optional guest bootstrap uses the same installer for all reservation types. A systemd timer starts the package/download job separately from the booking, setup report and cloud-init final stage. The job checks its guest-local retry deadline (exponential backoff, one minute up to six hours). `ready`, `preserved` and `unsupported` are terminal. For operator diagnosis, inspect `journalctl -u afterglow-reservation-tools.service`. Non-systemd hosts have no background installer. Older on-demand VMs that did not receive this cloud-init are not modified remotely; newly launched on-demand VMs do not gain a management SSH key.

For `feat/resident-disconnect`, the root-only marker directory is `/var/lib/afterglow-management/guest-tools`. Before cleanup, stop and disable `afterglow-reservation-tools.timer`, stop `afterglow-reservation-tools.service`, and take the guest provisioning locks (`bootstrap.lock`, then `lock`) to exclude concurrent changes. Remove the Afterglow-owned unit definitions/installer when withdrawing management. An individual `uv.sha256` or `uvx.sha256` marker is one lowercase hex SHA-256 plus newline, written after the corresponding file was installed. Compare it to the SHA-256 of the exact regular non-symlink `/usr/local/bin/uv` or `/usr/local/bin/uvx` before removing that file. If the marker is missing, malformed, or the file has changed, keep the file. An interrupted publication without a marker must be treated as unowned. Never remove package-manager installs (`curl`, `wget`, `ca-certificates`, or dependencies) or any files in user homes. This branch does not implement the disconnect action itself.

`status` holds `<reason> <attempt> <next-epoch>` and is replaced atomically. This and the Nova console status are diagnostic only, not a proof of trusted guest state or authorization. Never export guest logs or use that status to grant access. The installer does not set `UV_CACHE_DIR`, `UV_TOOL_DIR`, or a shared environment.

## Rootless Docker for booking users

Ubuntu 22.04 and 24.04 (`amd64`, `arm64`, including the Spark target) use the same asynchronous guest installer. Rootless Docker is optional and an error never gates reservation login. A fresh engine uses the official Docker APT repository with a pinned signing-key digest. An existing engine (Docker CE or Ubuntu `docker.io`) is never restarted or replaced; a new official package installation may start its own system Docker service. Ubuntu `docker.io` ships no `dockerd-rootless.sh`, so only `docker-ce-rootless-extras` (matching the engine release where Docker publishes it) is added from Docker's repository, with `uidmap`, `slirp4netns` and `dbus-user-session`. A repository the host already configures is used as it is, because a second entry with another `Signed-By` breaks APT; an unrelated unreachable repository does not block the job. Afterglow never grants `docker` group membership. An administrator's existing groups, engine, containers and GPU settings are not modified.

Open a fresh SSH login, then use Docker **without `sudo`**. The shell sets `DOCKER_HOST` and starts the user service if you have not selected a different Docker host/context. If using a non-login shell or an already open session:

```sh
systemctl --user daemon-reload
systemctl --user start afterglow-docker.service
export DOCKER_HOST="unix://$XDG_RUNTIME_DIR/afterglow-docker/docker.sock"
docker info
docker run --rm alpine:3.22 id -u
```

The `docker info` security options should include `rootless`. Images, writable layers, volumes and container records are **per Linux account** under `~/.local/share/afterglow-docker`. Stopping the daemon or ending a booking does not delete that data. A later booking under the same Linux account may restart a saved container according to its restart policy. On a per-booking VM, normal VM/disk disposal still applies. The daemon lives under `user-<uid>.slice`; lingering is not enabled by Afterglow. The end report checks booking processes (including subordinate-UID namespaces), the managed socket and linger rather than trusting Docker's list or stopping an administrator daemon.

On a supported NVIDIA host, the toolkit is installed only after Docker and only if a usable NVIDIA driver is detected. Transactions reject driver installs and removals, and reject upgrades with two exceptions: a distribution revision (same upstream version) of the `shadow` or `dbus` source packages that `uidmap`/`dbus-user-session` require (for example `login`/`passwd`), and the NVIDIA Container Toolkit packages while installing the toolkit. An existing toolkit is reused. The integration generates an isolated CDI spec for the rootless daemon, not the legacy `--gpus all` runtime path. It never changes the global `no-cgroups` flag, runs `nvidia-ctk runtime configure`, or restarts a rootful daemon. Use a CDI name corresponding to a GPU you were assigned; `all` is intended only when all listed GPUs were allocated to your booking. For example, with assigned GPU 0 and an architecture-compatible CUDA image:

```sh
docker run --rm --device=nvidia.com/gpu=0 nvidia/cuda:12.8.1-base-ubuntu24.04 nvidia-smi
```

The number in a CDI name is the GPU number of the **whole server**, as shown on the booking. With a device limit, `nvidia-smi` in the booking session numbers the visible GPUs from 0, so a booking of GPUs 3 and 4 still uses `nvidia.com/gpu=3` and `nvidia.com/gpu=4`. The UUIDs in the session's `CUDA_VISIBLE_DEVICES`/`NVIDIA_VISIBLE_DEVICES` are not passed to containers and do not select CDI devices.

On a shared host where the existing per-booking device limit is enabled, an ancestor device-cgroup filter still applies to every descendant, including a delegated systemd scope or a rootless namespace. Adding a CDI device or using `--privileged` inside a rootless engine cannot grant access denied by that ancestor. The inherited filter is the security boundary, not the list printed by `nvidia-smi` or CDI. The existing policy remains unchanged if GPU limits are disabled; a per-booking VM sees hardware assigned by the hypervisor. Verify on hardware with a booked device that works and an unbooked device that is denied; the local CPU tests exercise a loopback SSH login and systemd user-slice teardown in a disposable guest container, not on a real server. They do not cover Spark, NVIDIA CDI execution, or AppArmor enforcement.

The API retains `guest_tools.state` and `retry_at` and adds an optional `guest_tools.docker`: `state`, `retry_at`, and `stages` (`engine`, `toolkit`, `gpu`). `docker_ready` (CPU) and `docker_gpu_configured` (NVIDIA) are reported only after a temporary locked account `afterglow-check` (UID 60600-60999) started the same user service and `docker info` answered as rootless; on GPU hosts the CDI spec must exist and, where the engine lists discovered devices, include `nvidia.com/gpu`. The account and its home are removed immediately; the check is repeated only when the engine, kernel, installer or configuration changes. It does not run a container or prove GPU computation.

Each installer is identified by a hash of the guest scripts. When a release changes them, the scheduler sends the bootstrap again over management SSH and the guest retries once even after a finished verdict (`docker_preserved`, `docker_ready`, ...). On-demand VMs have no management SSH and are not updated. Operators can inspect the guest-tools service journal for APT and configuration diagnostics; users can inspect `journalctl --user -u afterglow-docker.service` for daemon start failures. The existing booking end report can return `rootless: "stopped"` or issue `rootless_cleanup_incomplete`. Older per-booking VMs without managed access cannot be retrofitted remotely.

On a reachable external-server disconnect Afterglow first closes booking accounts, then withdraws the rootless integration with provisioning locked. It removes only checksum-matching files it published in known locations and inhibits automatic reprovisioning. Package installs, subordinate-ID assignments, administrator-modified files, user data and the legacy guest-tools timer are retained. If the host is unreachable, there is no remote cleanup claim. An administrator who deliberately reconnects the same host must clear `rootless-disabled` and `docker-status` in the root-only guest-tools directory to opt into provisioning again.

## Rootless Docker for existing login accounts

Servers that already had people on them (rootful Docker, users in the `docker` group) also offer rootless Docker to those accounts. It is opt-in: the system daemon, its containers, the `docker` group, default contexts, `DOCKER_HOST` and shell files are not changed, so `docker ps` shows what it showed before.

```sh
docker --context rootless info
docker --context rootless run --rm alpine:3.22 id -u
docker context use rootless          # optional; back with: docker context use default
```

The same note is on the server in `/etc/afterglow-rootless/README`. Nothing pushes it to users; an administrator has to tell them.

**Who.** `getent passwd` accounts with UID in `UID_MIN..UID_MAX` of `/etc/login.defs` (and at least 1000), a shell listed in `/etc/shells` that is not `nologin`/`false`, an existing home owned by that UID, and an unexpired account. Booking accounts (resident access records and the on-demand cloud user) are excluded; they keep the flow above. Directory (LDAP/SSSD) accounts that NSS does not enumerate are not covered.

**What is added.** Subordinate UID/GID ranges where the account has none of at least 65536 (new ranges above all existing ones; existing lines are never changed), a docker context named `rootless` that is not selected (an existing context of that name is kept), and the marker `/etc/afterglow-rootless/users/<user>-<uid>`. Host-wide: `afterglow-user-docker.socket` and `.service` user units, their CDI drop-in on NVIDIA hosts, and the `sockets.target.wants` link. Each account's additions are recorded in `/var/lib/afterglow-management/guest-tools/users/<user>-<uid>`.

**Why a socket unit.** No daemon and no lingering: an enrolled login has one idle socket in its own systemd; the daemon starts at the first request and ends with the last session (containers do not keep running after logout unless an administrator or the user already enabled lingering). For someone logged in at enrollment the installer runs `systemctl --user daemon-reload` and starts the socket, so the first command works.

**Later accounts.** The guest timer runs the enrollment about every minute once the host is `docker_ready` or GPU-ready, so new accounts are covered without a new release.

**GPU limits.** The booking GPU limit and the end-of-booking cleanup apply to booking accounts (`user-<uid>.slice` of that account). Existing accounts never had such a limit, and rootless CDI gives them the GPUs they could already open directly or through the rootful engine; it is not a new restriction either. Their daemon and containers run in their own slice and reach neither a booking account's slice nor its socket. Their processes on a booked GPU are still reported by the end report as `booked_gpu_busy`, as any process of theirs is today. Membership of the `docker` group remains a way to any device on the host; this feature neither adds nor removes it.

**Taking it back** (on the server, as root):

```sh
s=/var/lib/afterglow-management/guest-tools
bash $s/rootless-users.sh remove alice   # one account; it is not enrolled again (delete $s/users-optout/alice to allow)
bash $s/rootless-users.sh remove-all     # every account; withdrawing the server does this too
```

`remove-all` alone is undone by the next timer run; disconnecting the server disables rootless provisioning first. Subordinate ranges are deleted only while the account has no rootless/Podman data or daemon; otherwise they stay recorded. A context the user changed or has selected is kept. A `~/.docker` that only the context brought with it is removed while it is empty. Running daemons and data in home directories are never stopped or deleted.
