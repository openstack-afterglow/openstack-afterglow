# Resident GPU device limits

A resident booking's GPU selection is currently only an environment hint. Enforce the selected NVIDIA PCI devices for unprivileged booking accounts on supported systemd/cgroup-v2 guests. Keep legacy access on unsupported guests and report observed state and known bypasses separately from the manager's desired setting. Scope writes to booking accounts, use existing JSON columns, and do not restart guests. Validate with fake devices and real loopback SSH in disposable guests; do not use production or real GPU instances. The future signed guest updater is a design only.

Follow-up: Default to off for every resident without an explicit manager opt-in. Upgrading with a booking already open must not touch its jobs or device policy. An off-to-on change with active or opening access requires explicit confirmation; turning it off only removes the device restriction and scheduling blocks.
