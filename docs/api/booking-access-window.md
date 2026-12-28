# HPC booking SSH access policy

`GET` and `PUT /api/v1/gpu-reservations/settings/booking-access-window` require a
manager in the authenticated domain. No domain ID can be supplied by the caller.
Both responses are private (`Cache-Control: no-store`). `PUT` replaces all four
settings: `pre_enabled`, `pre_minutes`, `post_enabled`, `post_minutes`. Durations
are integers from 0 through 120; enabled flags are booleans. An unconfigured domain
defaults to `true` and 15 minutes on both sides. A zero duration disables that side.

Responses include `post_available` (true) and `post_unavailable_reason` (null),
kept for clients of the first version. The early setting is latched when a
booking is made or edited. The setting for access after a booking is read when
the booking ends, so a change also applies to bookings that run now; a window
that is already open keeps its end.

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
is `closed`, `pre`, `compute`, or `post`. `starts_at` and `ends_at` are the available
phase's UTC limits, or null when closed. `pre_limit` contains a finite rejection
reason when supplied by the guest. SSH credentials for a confirmed early phase
are scoped to the same booking account and stop accepting new login at the
booked start even if the control plane is delayed. Existing early connections
are closed on transition: reconnect after the compute grant. Do not start a
long transfer that needs to cross that transition. During early access SSH,
SFTP, and SSH-based rsync use the usual endpoint and keys.

Cancellation withdraws early access; if the guest cannot be reached, SSH keys
still expire at the booked start and the worker retries withdrawal.

## After the booking

At the scheduled end and at "finish now" the worker sends one `post` request to
the guest, which does the following under the lock of the account script:

1. New logins stop, and the full GPU deny policy is applied to
   `user-<uid>.slice` and tested from inside of it. From here on nothing of the
   account can open a GPU, also not through a `--privileged` rootless container.
2. Containers of the account's rootless daemon that hold a GPU or have a GPU node
   bound into them are stopped through that daemon. This includes `--privileged`
   containers, because they are given every node of the host.
3. Processes of the account (by UID, session cgroup, login UID and owner of the
   user namespace, so subordinate UIDs count) that hold a GPU get SIGTERM and up
   to three seconds. Then the slice is paused with the cgroup freezer, every
   process is examined, and what still holds a GPU gets SIGKILL through a pidfd.
   Paused processes cannot fork or pass a file on, so the last look stays true.
   Descriptor tables of all threads, mappings (`map_files`, by device number and
   not by name), files that were sent over a Unix socket and not received,
   `io_uring` with registered files, DMA buffers and VFIO devices are looked at.
4. The booked GPUs are checked like after a full cleanup. Only then login is
   opened again, with keys that expire at the end of the window.

Everything else of the account goes on: open SSH sessions, running copies, tmux,
CPU programs, the rootless daemon and containers without a GPU. New sessions no
longer have `CUDA_VISIBLE_DEVICES`. If any step fails or its answer is unclear,
the guest closes the account and the worker runs the full cleanup in the same
pass; the GPUs stay reserved until that is confirmed, as before. A request that
was interrupted is never sent again.

After the confirmation the GPUs belong to the next booking, which can start in
the same scheduler pass. The full cleanup follows at the end of the window and
does not ask about GPUs, which may be in use by somebody else. The window ends
early when the same person's next booking on that server starts: one account
serves one booking, so back-to-back bookings have no window and the user has to
reconnect. An extension is not possible after the end. Every regular check
applies and tests the deny policy again, and closes the account if that fails.
VPN access and borrowed or shared volumes stay until the end of the window; the
VPN policy may be withdrawn and restored for some seconds at the booked end.

`login_window.phase` is `post` during the window and `ends_at` its end; `/mine`
lists the ended booking until then. `session_end_status` is `login_open`. A
resize or removal of the server and switching it off wait for the window.

### Not guaranteed

- Without a working control plane nothing happens at the booked end: programs go
  on until the worker is back, as before. No other booking is started meanwhile.
  Likewise the keys expire on time, but open sessions end with the next pass.
- The scheduler works in passes with 30 seconds between them. A next booking
  starts in the first pass after its start, plus about four seconds for ending
  GPU use (measured in containers) and as long as 45 seconds when programs do not end.
- A program that hides a descriptor in a connection that nobody accepted yet
  cannot be seen from `/proc`. It could keep an open handle; it cannot open a new one.
  The same holds for a handle given to a process of another account, which is
  only noticed when that process holds one of the booked GPUs.
- CPU, memory, disk and network are still used by the lingering session.
- Bookings that began before this version was installed end with the full cleanup.
- No test ran on NVIDIA hardware. The device policy and `/proc` were tested with
  other character devices under the names of GPU nodes.

The MCP reservation connection tool returns `login_phase`, `login_starts_at`,
`login_ends_at`, `compute_starts_at`, `compute_ends_at`, and
`reconnect_at_compute_start` for this same owner-only context.
