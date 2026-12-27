# Booking connection notice

On the high-performance computing reservation page, **Connect** lists your currently accessible bookings. Copy the SSH account, address, or command from any row. Connect to the reservation VPN first if the row requires one. **Later** stops prompting for the listed ready bookings for that browser login session; **Connection details** still opens them.

`GET /api/v1/gpu-reservations/mine` remains an authenticated, owner-only, no-store feed across the caller's projects. Active bookings within their time window with an SSH username and address include `access: { user, host, command }` alongside the existing `ssh_command`. Other entries have null access and do not trigger the notice.
