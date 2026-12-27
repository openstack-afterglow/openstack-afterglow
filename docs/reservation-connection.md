# Booking connection notice

On the high-performance computing reservation page, **Connect** lists your currently accessible bookings. Copy the SSH account, address, or command from any row. Connect to the reservation VPN first if the row requires one. The page uses the same booking feed as the profile badge and dashboard card, reads it again on entry and then about once a minute; closing a card on the dashboard does not remove its connection details here. **Later** stops prompting for the listed ready bookings for that browser login session; **Connection details** still opens them.

`GET /api/v1/gpu-reservations/mine` remains an authenticated, owner-only, no-store feed across the caller's projects. Active bookings within their time window with an SSH username and address include `access: { user, host, command }` alongside the existing `ssh_command`. Other entries have null access and do not trigger the notice.

## Display names

Domain managers can edit the display name from the registered resource detail. `PUT /api/v1/gpu-reservations/resident-instances/{id}/display-name` accepts `{ "name": "short-label" }` and only updates the registry name and activity log. Names must be unique within the working domain and are limited to 63 characters. This does not rename the underlying server.

## CPU details

The detail page shows the guest-reported CPU model and the core count derived from its reported sockets and cores per socket. This is guest topology, not the physical host inventory or a count of logical threads. Generic hypervisor models and unreported fields are shown as unknown. The background worker uses a bounded, unprivileged `lscpu -J` read on the existing pinned SSH connection path for registered VMs and external servers. Details arrive after a successful management check; no schema migration is required.
