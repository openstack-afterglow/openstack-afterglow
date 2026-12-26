# haproxy-external-tls Specification

## Purpose

Keep the external Kolla HAProxy certificate current without manual copies or container restarts.

## Requirements
### Requirement: Renewed external certificates reach every HAProxy without a container restart

The deployment host SHALL apply a renewed external certificate lineage to every Kolla `loadbalancer` host by replacing Kolla's source file and the live file, checking the configuration, and reloading HAProxy's master-worker process gracefully, the external VIP holder last, and SHALL verify the served serial per host and through the external VIP.

#### Scenario: Renewal is applied hitlessly

- **WHEN** certbot renews the lineage
- **THEN** the deploy hook starts the sync, each host starts a new HAProxy worker serving the new serial, and the VIP serves the new serial for every verification hostname
- **AND** the HAProxy container is not restarted and Keepalived is not touched

#### Scenario: Unsafe certificates are refused

- **WHEN** the private key does not match the leaf, the chain is unordered, a served hostname is not covered, or fewer than 14 days remain
- **THEN** nothing is deployed and the unit fails

#### Scenario: A failed host stops the rollout

- **WHEN** the configuration check fails or no new worker starts on a host
- **THEN** that host is not signalled (for a failed check), later hosts are skipped, and the unit fails
