# Resident resource limits

Cap CPU, memory and tasks of each booking on a shared resident server at its share of the booked GPUs (#214). Use cgroup v2 properties of the booking account's own user slice, so that logins, user services and rootless containers are covered and no other session changes. The setting belongs to one server and is off by default; the caps go away with the booking. Nothing is ended, reloaded, remounted or restarted to apply them, and a cap that cannot be set never decides about access.

Disk usage is out of scope: quota cannot be turned on for a mounted root file system, and rootless containers and project IDs get around it. See `docs/resident-resource-limits.md` for the measurements and the proposal.
