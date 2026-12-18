# GPU-safe host relocation and drain

## Why

Whole-host evacuation currently delegates placement to Nova without checking whether remaining healthy computes can accept the workload. GPU instances can be rebuilt onto hosts without a compatible free PCI device and end in ERROR. Operators also need a deliberate maintenance drain for healthy hosts.

## What changes

- Plan per-instance moves against fresh healthy host capacity before dispatch.
- Reserve planned vCPU, RAM, local disk, and compatible GPU capacity as each instance is assigned.
- Skip GPU instances when a compatible free GPU cannot be proven; do not send unsafe evacuation requests.
- Prioritize workloads deterministically when capacity is insufficient and report skipped reasons.
- Add a healthy-host drain action that prefers live migration for eligible running instances and uses cold migration when live migration is not suitable.
- Keep evacuation fencing acknowledgement and distinguish accepted requests from completed migrations.

## Scope

No automatic deployment, host fencing, Nova forced-down mutation, or claim of completed migration. Capacity and GPU inventory are fresh observations and may race with other schedulers; Nova remains final authority.
