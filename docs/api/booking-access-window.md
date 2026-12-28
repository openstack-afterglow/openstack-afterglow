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
