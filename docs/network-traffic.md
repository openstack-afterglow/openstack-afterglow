# Instance traffic

Traffic of instances from packet headers: bytes, packets and connection attempts over time, direction, IPv4/IPv6, protocol, ports,
peer addresses, countries, resets and unanswered connections. Payload, DNS names, SNI and URLs are never read.
Design and measurements: [ADR 0005](adr/0005-instance-traffic-analytics.md).

- Project: **Network > Instance traffic** (`/dashboard/network/instance-traffic`), also linked from an instance and a network.
- Administrator: **Monitoring > Instance traffic** (`/admin/monitoring/instance-traffic`): opens a view with a reason, and lists the nodes.

## Reading the numbers

| Number | Meaning |
|---|---|
| Connection attempts | TCP SYN; for UDP and others, a conversation that is new in the 5-minute window |
| Unanswered | SYN without SYN+ACK. Often a closed port, a firewall or a scan |
| Resets | TCP RST in both directions |
| Port | the lower of the two ports, if below 32768. The name is a guess from the number |
| Internal | not a public address, or inside `internal_cidrs` |
| Not listed by address | small conversations that were summed. Totals stay exact |

Counting starts when the agent starts. There is no earlier history. Packets refused by a security group on the way in are not included.

## Configure Afterglow

```toml
[network_traffic]
enabled = true
fine_hours = 24   # 1-72
coarse_days = 7   # 1-31
paused_nodes = []
```

While `enabled` is false the menu entries, links and tutorial stay hidden, and the API answers 404.

Each node has its own key. Generate it with `openssl rand -hex 32` and give the list to the backend as a secret:
`NETWORK_TRAFFIC__NODES=[{"host_id":"compute1","key":"..."}]` (Helm: `secrets.networkTrafficNodes`). `host_id` is the inventory name.
Countries use `[traffic_analytics].geoip_mmdb`; without it the panel says so. No SQL migration.

Redis needs at most about 1.5 MB per instance port (busy, many peers), usually 0.3 MB.

## Install on compute nodes

Requirements: Linux 6.8 (the only kernel tested; BTF is not needed), Python 3.10+, systemd 247+, x86-64 or arm64. Nothing is compiled on the node.
Kolla containers, OVS, Neutron and libvirt are not touched, and `kolla-ansible deploy/reconfigure` does not run this playbook.

```bash
# protected vars: afterglow_traffic_agent_url, afterglow_traffic_agent_keys, afterglow_traffic_agent_internal_cidrs
ansible-playbook -i /etc/kolla/multinode -e @/etc/kolla/globals.yml -e @/etc/kolla/afterglow-traffic.yml \
  deploy/kolla/traffic-agent.yml --limit compute1
```

`--limit` is required, one node at a time by default. The playbook asks the kernel to verify the program before anything is attached.
Within two minutes the node is listed as **collecting** on the administrator page.

Pilot: one node for 24 hours. Compare before and after: node CPU, `systemctl show afterglow-traffic-agent -p CPUUsageNSec -p MemoryPeak`,
and throughput and latency between two test instances. Continue only if the difference is within normal variation.

## Stop and roll back

| Scope | How | Effect |
|---|---|---|
| One node, from Afterglow | Administrator page: **Stop collecting**, or `paused_nodes` | detaches within a minute |
| One node, on the node | `touch /etc/afterglow-traffic/off` | detaches within 10 seconds, without Afterglow |
| One node, playbook | `-e afterglow_traffic_agent_action=off` | stops and disables the unit |
| One node, everything | `-e afterglow_traffic_agent_action=remove` | removes unit, files, key and account |
| The feature | `[network_traffic].enabled=false` | pages and ingest answer 404; stored counters expire by themselves |

Stopping never interrupts instances: the kernel closes the sockets, nothing else was changed.

## When something is wrong

| Sign | Check |
|---|---|
| **No report** | `journalctl -u afterglow-traffic-agent`: `http_401` key or `host_id`, `http_409` clock more than 5 minutes off, `http_failed` network or certificate |
| **Paused for overload** | above 2,000,000 packets/s; resumes after 5 minutes |
| Sample "1 of n" | above 100,000 packets/s; numbers are scaled back and approximate |
| An instance is missing | resident GPU server (project managers only), or its node has no agent |

While Afterglow is away the agent keeps 30 minutes of 5-minute windows and 2 hours of hourly ones, then drops the oldest.

## API

All responses are `no-store`. `404 network_traffic_disabled` while switched off.

| Request | Who | Result |
|---|---|---|
| `GET /api/v1/network-traffic/targets` | member | own instances and networks |
| `GET /api/v1/network-traffic/report/{overview,peers,services,distribution,instances}` | member | one panel. `range=1h,6h,24h,7d`, `instance_id`, `network_id`, `direction`, `family`, `protocol`, `scope`, `port`, `peer`, `country` |
| `GET /api/v1/network-traffic/access-log` | every project role | administrators who looked, and the reason |
| `GET /api/v1/admin/network-traffic/nodes`, `PUT .../nodes/{host_id}/paused` | administrator | node states; stop or resume |
| `GET /api/v1/admin/network-traffic/targets`, `POST .../views` | administrator | names; open a recorded view (`scope`, `target_id`, `reason`) |
| `GET /api/v1/admin/network-traffic/views/{view_id}/report/{section}` | the administrator who opened it | as above, 30 minutes |
| `POST /api/v1/monitoring/network-traffic/nodes/{host_id}` | node key | counters, at most 256 KiB |

An instance or network of another project answers `404`, like one that does not exist.

## Change the kernel program

Edit `tap_counter.bpf.c`, run `scripts/traffic_agent/build.sh` on Linux with clang, and commit `tap_counter.json`; a test compares the hash.
Repeat the measurements with `scripts/traffic_agent/lab` on an isolated VM named `tarsus-trafficlab`, never on a compute node.
