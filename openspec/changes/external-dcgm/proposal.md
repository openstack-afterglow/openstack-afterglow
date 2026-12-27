## Goal
Collect official NVIDIA DCGM exporter samples from Ubuntu external GPU servers using the existing management SSH path. Keep GPU workloads and the host driver outside Afterglow’s package operation.

## Design
New registrations queue installation; managers may request it on existing registrations and retry a blocked install. Use only the host’s already-configured APT repositories, without a driver transaction. Own a dedicated loopback-only exporter and record assets on the guest so normal disconnection removes only owned assets. No external scrape port or Prometheus target. Keep existing SSH history, distinguish missing values from zero, and fall back to nvidia-smi when DCGM is not available.
