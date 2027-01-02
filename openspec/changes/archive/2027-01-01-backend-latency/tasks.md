# Tasks

- [x] Measure production read-only: latency by process, by overlap and by SSH activity.
- [x] Measure the CPU time and loop delay of SSH connections locally.
- [x] Let waiting requests go as soon as the result is known not to be shared.
- [x] Answer the reservation clock from an older result of the same session.
- [x] Check three external servers at a time, with jitter; keep deadlines and the stall watch.
- [x] Record the duration of each phase; stop logging SSH commands.
- [x] Make test doubles start from a path with spaces.

Open: the effect in production is not measured before a deployment.
