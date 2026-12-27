# Reservation guest tools and disconnect contract

The optional guest bootstrap uses the same installer for all reservation types. A systemd timer starts the package/download job separately from the booking, setup report and cloud-init final stage. The job checks its guest-local retry deadline (exponential backoff, one minute up to six hours). `ready`, `preserved` and `unsupported` are terminal. For operator diagnosis, inspect `journalctl -u afterglow-reservation-tools.service`. Non-systemd hosts have no background installer. Older on-demand VMs that did not receive this cloud-init are not modified remotely; newly launched on-demand VMs do not gain a management SSH key.

For `feat/resident-disconnect`, the root-only marker directory is `/var/lib/afterglow-management/guest-tools`. Before cleanup, stop and disable `afterglow-reservation-tools.timer`, stop `afterglow-reservation-tools.service`, and take the guest provisioning locks (`bootstrap.lock`, then `lock`) to exclude concurrent changes. Remove the Afterglow-owned unit definitions/installer when withdrawing management. An individual `uv.sha256` or `uvx.sha256` marker is one lowercase hex SHA-256 plus newline, written after the corresponding file was installed. Compare it to the SHA-256 of the exact regular non-symlink `/usr/local/bin/uv` or `/usr/local/bin/uvx` before removing that file. If the marker is missing, malformed, or the file has changed, keep the file. An interrupted publication without a marker must be treated as unowned. Never remove package-manager installs (`curl`, `wget`, `ca-certificates`, or dependencies) or any files in user homes. This branch does not implement the disconnect action itself.

`status` holds `<reason> <attempt> <next-epoch>` and is replaced atomically. This and the Nova console status are diagnostic only, not a proof of trusted guest state or authorization. Never export guest logs or use that status to grant access. The installer does not set `UV_CACHE_DIR`, `UV_TOOL_DIR`, or a shared environment.

## Rootless Docker for booking users

Ubuntu 22.04 and 24.04 (`amd64`, `arm64`, including the Spark target) use the same asynchronous guest installer. Rootless Docker is optional and an error never gates reservation login. A fresh engine uses the official Docker APT repository with a pinned signing-key digest. Compatible existing engines are reused without restarting/replacing them; a new official package installation may start its own system Docker service. Afterglow never grants `docker` group membership. An administrator's existing groups, engine, containers and GPU settings are not modified.

Open a fresh SSH login, then use Docker **without `sudo`**. The shell sets `DOCKER_HOST` and starts the user service if you have not selected a different Docker host/context. If using a non-login shell or an already open session:

```sh
systemctl --user daemon-reload
systemctl --user start afterglow-docker.service
export DOCKER_HOST="unix://$XDG_RUNTIME_DIR/afterglow-docker/docker.sock"
docker info
docker run --rm alpine:3.22 id -u
```

The `docker info` security options should include `rootless`. Images, writable layers, volumes and container records are **per Linux account** under `~/.local/share/afterglow-docker`. Stopping the daemon or ending a booking does not delete that data. A later booking under the same Linux account may restart a saved container according to its restart policy. On a per-booking VM, normal VM/disk disposal still applies. The daemon lives under `user-<uid>.slice`; lingering is not enabled by Afterglow. The end report checks booking processes (including subordinate-UID namespaces), the managed socket and linger rather than trusting Docker's list or stopping an administrator daemon.

On a supported NVIDIA host, the toolkit is installed only after Docker and only if a usable NVIDIA driver is detected. Missing-package transactions reject driver installs and all upgrades/removals. An existing toolkit is reused. The integration generates an isolated CDI spec for the rootless daemon, not the legacy `--gpus all` runtime path. It never changes the global `no-cgroups` flag, runs `nvidia-ctk runtime configure`, or restarts a rootful daemon. Use a CDI name corresponding to a GPU you were assigned; `all` is intended only when all listed GPUs were allocated to your booking. For example, with assigned GPU 0 and an architecture-compatible CUDA image:

```sh
docker run --rm --device=nvidia.com/gpu=0 nvidia/cuda:12.8.1-base-ubuntu24.04 nvidia-smi
```

On a shared host where the existing per-booking device limit is enabled, an ancestor device-cgroup filter still applies to every descendant, including a delegated systemd scope or a rootless namespace. Adding a CDI device or using `--privileged` inside a rootless engine cannot grant access denied by that ancestor. The inherited filter is the security boundary, not the list printed by `nvidia-smi` or CDI. The existing policy remains unchanged if GPU limits are disabled; a per-booking VM sees hardware assigned by the hypervisor. Verify on hardware with a booked device that works and an unbooked device that is denied; the local CPU tests exercise a loopback SSH login and systemd user-slice teardown in a disposable guest container, not on a real server. They do not cover Spark, NVIDIA CDI execution, or AppArmor enforcement.

The API retains `guest_tools.state` and `retry_at` and adds an optional `guest_tools.docker`: `state`, `retry_at`, and `stages` (`engine`, `toolkit`, `gpu`). `docker_ready` describes CPU-only setup; on a NVIDIA host a generated CDI configuration is marked unverified, not ready. Operators can inspect the guest-tools service journal for APT and configuration diagnostics; users can inspect `journalctl --user -u afterglow-docker.service` for daemon start failures. The existing booking end report can return `rootless: "stopped"` or issue `rootless_cleanup_incomplete`. Older per-booking VMs without managed access cannot be retrofitted remotely.

On a reachable external-server disconnect Afterglow first closes booking accounts, then withdraws the rootless integration with provisioning locked. It removes only checksum-matching files it published in known locations and inhibits automatic reprovisioning. Package installs, subordinate-ID assignments, administrator-modified files, user data and the legacy guest-tools timer are retained. If the host is unreachable, there is no remote cleanup claim. An administrator who deliberately reconnects the same host must clear `rootless-disabled` and `docker-status` in the root-only guest-tools directory to opt into provisioning again.
