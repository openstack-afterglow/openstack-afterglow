# Admin ERROR instance recovery panel

## Why

ERROR instances (including GPU instances whose PCI allocation was lost and instances on failed hosts) had to be found and analyzed one at a time, and generic recovery could restart guests that cannot recover in place. Operators need a fleet-wide view, safe automatic recovery, and a trail of attempts.

## What changes

- Recovery analysis requires an assigned compute host and a single up `nova-compute`; GPU flavors also require a retained Placement PCI/GPU allocation. Confirmed failures become manual `scheduling_failed`, `host_down`, or `gpu_unavailable` scenarios.
- `GET /admin/instance-recovery/errors` diagnoses every ERROR server with its latest recorded attempt; `GET /admin/instances/{id}/recovery-history` returns recorded attempts.
- The admin instances page adds an ERROR recovery panel with acknowledged sequential batch recovery through the existing locked, re-analyzed, audited `recover` endpoint.
- Host relocation capacity treats missing `DISK_GB` inventory as unconstrained and volume-backed servers as zero root-disk demand.

## Scope

No new storage, no automatic background recovery, no rebuild/recreate of unscheduled servers, and no claim of guest health beyond Nova observation.
