# Booking connection notice

On the high-performance computing reservation page, **Connect** lists your currently accessible bookings. Copy the SSH account, address, or command from any row. Connect to the reservation VPN first if the row requires one. The page uses the same booking feed as the profile badge and dashboard card, reads it again on entry and then about once a minute; closing a card on the dashboard does not remove its connection details here. **Later** stops prompting for the listed ready bookings for that browser login session; **Connection details** still opens them.

`GET /api/v1/gpu-reservations/mine` is an owner-only, no-store feed for the caller's current domain: resident (registered instance and external server) bookings from any project, and per-booking VM bookings of the current project only. It never returns another domain's bookings. Active bookings within their time window with an SSH username and address include `access: { user, host, command }` alongside the existing `ssh_command`. Other entries have null access and do not trigger the notice.

## Phone schedule and booking form

On phones, **Today**, **Filters**, **Help** and **Register usage** stay above the resident schedule while it scrolls. The first visit opens **Before you book**; you can reopen it whenever you need the guidance. **Filters** includes search, sorting, graph, reservation-only and compact settings, and the schedule/list switch. **Help** explains eligibility, readings and gestures.

The schedule shows six hours at normal zoom. Swipe sideways to move through time. To book an available slot, hold a free lane still, then drag to select the start and end. The full-screen booking form keeps its actions at the bottom while you scroll through fields and GPU choices. The desktop layout and booking rules have not changed.

## Ownership and required role

| Booking | Who it belongs to | Where it can be viewed, edited, cancelled, finished and extended |
| --- | --- | --- |
| Resident (registered instance or external server) | `user_id` + token `domain_id` | Any project of that domain |
| Per-booking VM (on demand) | `user_id` + `domain_id` + `project_id` | Only the project that holds the VM and quota |

Create and change requests (`POST /api/v1/gpu-reservations`, `POST …/resident`, `PUT …/{id}`, `PUT …/resident/{id}`, `POST …/{id}/cancel`, `…/finish`, `…/extension`, `GET …/{id}/extension`) need `member` or higher on the project of the request; `reader` can only view. Another user's or domain's booking answers `404 gpu_reservation_not_found`. `instance_id` stays `null` outside the booking's project. Selecting a keypair by name reads the keypairs of the requesting project. Each change writes an activity log row under the requesting project with `extra.booking_project_id`. The worker opens or keeps resident access only while the user has `member` or higher on some project of the booking's domain. Reservation VPN gateway creation and configuration download still require membership of the gateway's project.

## Display names

Domain managers can edit the display name from the registered resource detail. `PUT /api/v1/gpu-reservations/resident-instances/{id}/display-name` accepts `{ "name": "short-label" }` and only updates the registry name and activity log. Names must be unique within the working domain and are limited to 63 characters. This does not rename the underlying server.

## CPU details

The detail page shows the guest-reported CPU model and the core count derived from its reported sockets and cores per socket. This is guest topology, not the physical host inventory or a count of logical threads. Generic hypervisor models and unreported fields are shown as unknown. The background worker uses a bounded, unprivileged `lscpu -J` read on the existing pinned SSH connection path for registered VMs and external servers. Details arrive after a successful management check; no schema migration is required.
