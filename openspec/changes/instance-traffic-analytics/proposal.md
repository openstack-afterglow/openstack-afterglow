# Instance traffic analytics (#207)

## Why
Users and administrators cannot see who an instance talks to, over which ports, and how much.

## What changes
- A node agent counts packet headers in the kernel per instance port and sends bounded totals. No payload.
- Backend: ingest per node key, Redis windows (24 hours fine, 7 days coarse), reports by port, recorded administrator views.
- Pages for the project and the administrator, links from instance and network, a tutorial step, nine languages.
- A separate playbook to install, switch off and remove the agent.

## Out of scope
HTTP fields (paths, user agents, status codes), DNS names, SNI, a packet viewer (ADR 0004), alerts.

## Impact
Off by default. No SQL migration. Design and measurements: `docs/adr/0005-instance-traffic-analytics.md`.
