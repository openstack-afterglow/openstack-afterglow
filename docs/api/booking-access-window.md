# HPC booking SSH access policy

`GET` and `PUT /api/v1/gpu-reservations/settings/booking-access-window` require a
manager in the authenticated domain. No domain ID can be supplied by the caller.
Both responses are private (`Cache-Control: no-store`). `PUT` replaces all four
settings: `pre_enabled`, `pre_minutes`, `post_enabled`, `post_minutes`. Durations
are integers from 0 through 120; enabled flags are booleans. An unconfigured domain
defaults to `true` and 15 minutes on both sides. A zero duration disables that side.

Responses include `post_available` and `post_unavailable_reason`. On current
Ubuntu guests `post_available` is false: the device limit does not revoke live
GPU references, so leaving arbitrary booking processes alive is not safe. Post
preferences are stored but do not promise any additional login time.

## Resident and external bookings

New and edited bookings latch the domain's early policy. Existing bookings
are unchanged until edited. This policy does not wake a powered-off server or
advance an on-demand VM's boot. Openings can lag the requested start until the
worker reaches the server, and require a pinned host, a valid booking key and a
verified default-deny device policy in the account's systemd slice. The device
limit toggle for compute reservations does not disable this check. An earlier
compute booking for the same account takes priority. Bookings by other accounts
keep their own GPU allocation. No booked time or quota is extended.

Owner booking responses and `/api/v1/gpu-reservations/mine` expose `login_window`
for resident and external bookings. `requested_start` is not a promise; `phase`
is `closed`, `pre`, or `compute`. `starts_at` and `ends_at` are the available
phase's UTC limits, or null when closed. `pre_limit` contains a finite rejection
reason when supplied by the guest. SSH credentials for a confirmed early phase
are scoped to the same booking account and stop accepting new login at the
booked start even if the control plane is delayed. Existing early connections
are closed on transition: reconnect after the compute grant. Do not start a
long transfer that needs to cross that transition. During early access SSH,
SFTP, and SSH-based rsync use the usual endpoint and keys.

Cancellation withdraws early access; if the guest cannot be reached, SSH keys
still expire at the booked start and the worker retries withdrawal. Finish now
and scheduled expiration use existing full cleanup; no post interval is opened.
The MCP reservation connection tool returns `login_phase`, `login_starts_at`,
`login_ends_at`, `compute_starts_at`, `compute_ends_at`, and
`reconnect_at_compute_start` for this same owner-only context.
