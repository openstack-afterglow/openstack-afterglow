## Goal
Support externally managed Ubuntu arm64 GPU hosts without treating unavailable GB10 telemetry as zero or counting shared memory twice.

## Scope and acceptance
Audit bootstrap, access, guest tools, packages, telemetry, power, device limits and reservation presentation. Preserve discrete GPU and x86 host behavior. Verify native Ubuntu 22.04 and 24.04 and assumed GB10 output; do not contact real hosts or deploy.
