# Prometheus SD scrape address and DCGM label (1.42.2)

## Why
Existing GPU VMs on both `public_provider` and `private_provider` were scraped at the first fixed address (the public one); traffic leaves through the gateway and the exporter security group (scrape CIDR 172.30.0.0/24) drops it, although the internal address answers. The SD label `gpu` also overwrote DCGM's per-device `gpu` index.

## What changes
- `_scrape_address`: first private IPv4, else first IPv4, else first fixed address; used by SD targets and the DCGM self-registration probe.
- SD label `gpu` -> `gpu_flavor`.
- Operations: attach `node_exporter`/`dcgm_exporter` security groups to existing active GPU VMs; owners run the installer where no exporter is listening.
