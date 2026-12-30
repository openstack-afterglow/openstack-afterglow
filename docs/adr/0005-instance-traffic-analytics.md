# ADR 0005: Instance traffic analytics from packet headers

Status: accepted for source, not deployed (issue #207). ADR 0004 (on-demand packet viewer) is separate and stays proposed.

## Decision

Count packets in the kernel with a socket filter (eBPF) on every instance tap, fold the counters on the node, and send
windows of totals to Afterglow once a minute. No packet, or part of one, reaches user space.

- **Collector:** `scripts/traffic_agent`. The program reads Ethernet, IP and the first 14 bytes of TCP/UDP, and adds to a
  fixed hash map. A socket filter works on the kernel's reference to a packet, so it cannot drop, delay or change the
  instance's traffic. When the process ends, the kernel closes the sockets.
- **Attribution:** by instance port (tap and MAC), never by network. 60% of the VM ports are on networks that several
  projects share.
- **Privileges:** an unprivileged user with `CAP_BPF` and `CAP_NET_RAW`. No `CAP_NET_ADMIN`, no listening port, no change to OVS,
  Neutron, libvirt, tc or iptables. TaaS stays off.

## Alternatives, measured

Isolated VM (`tarsus-trafficlab`: 8 vCPU, kernel 6.8, OVS 3.3, the hybrid path tap - qbr + iptables/conntrack - br-int - qbr - tap).
12 rounds in random order, each compared with "no collector" in the same round. 64-byte UDP for packet cost, iperf3 for TCP.
The host is shared, so TCP throughput varies by more than most differences: the baseline's middle half is 18.7-24.3 Gb/s.

| Collector | Added per packet, whole path (median, middle half) | Extra `ovs-vswitchd` CPU at 50k packets/s | TCP change (median) | Why (not) |
|---|---|---|---|---|
| **eBPF socket filter on the tap** | 909 ns (543-1571), two taps | 0 | -2% | chosen |
| eBPF on tcx, same tap | 434 ns (162-779), two taps | 0 | -5% | needs `CAP_NET_ADMIN` and sits in the forwarding path |
| OVS sFlow 1/512 | 237 ns (-5-1231) | 0.7% of a core | -5% | copies 128 bytes, so payload; too coarse for one VM |
| OVS sFlow 1/64 | 467 ns (192-680) | 2.2% | -3% | same |
| OVS IPFIX 1/64 | 190 ns (-176-539) | 3.5% | -16% | no TCP flags; `ovs-vswitchd` does the work |
| conntrack accounting | 161 ns (-316-486) | 0 | -3% | cheapest, but host-wide sysctl, short connections lost between dumps, no port |

The kernel's own accounting (`bpf_stats`) is steadier: the program takes **266 ns per packet and tap** for one conversation and
**384 ns** with random ports. At 50,000 packets/s the added CPU was within noise (0.001 core). At the 100,000 packets/s where sampling
starts, the program itself uses about 3-4% of one core.

Agent process in its systemd unit: 18 MB (cgroup), 32 MB resident; 0.15 s CPU in 102 s including its start. `kill -9` during a
1,800-packet ping: 0 lost. A marker sent as payload appeared neither in reports nor in the process memory.

sFlow and IPFIX would also change `br-int`, which Neutron owns.

## Limits

| | |
|---|---|
| Kernel maps | 16,384 conversations per generation and node, 1,024 new ones per tap and minute; the rest is summed without address and port |
| Sampling | above 100,000 packets/s one packet in 2^n is counted and scaled back; above 2,000,000 the agent detaches for 5 minutes |
| Agent | 150,000 rows for the node (measured: at most 60 MB); unit caps `CPUQuota=10%`, `MemoryMax=128M`, `OOMScoreAdjust=800` |
| Sent | per port the top 40 (5 minutes) or 80 (1 hour) conversations plus a quarter by attempts; exact sums of the rest |
| Kept | 5-minute windows 24 hours, 1-hour windows 7 days, in Redis with expiry; at most about 1.5 MB per port |
| Off | per node: a file on the node, or a button and a setting in Afterglow (within a minute). For all: `[network_traffic].enabled=false` |

## Who may see it

- `member` and above: instance ports of their own project, also inside a shared network. `reader`: nothing.
- Resident GPU servers used by several people: project managers.
- System administrators: a view of 30 minutes with a reason. It is written to the activity of every project it covers *before* it
  opens; if that fails, nothing opens. Every role of a covered project sees who looked and why. This keeps ADR 0004's rule that an
  operator has no silent bypass.

Peer addresses are personal data in many cases. They are shown because the owner asked for source and destination IPs; they are kept
at most 7 days and never logged.

## Consequences

- Packets that a security group drops on the way in never reach the tap and are not counted.
- A stolen node key lets its holder add false numbers for ports. It gives no read access; keys are per node and can be replaced.
- Ports without hardware taps (SR-IOV, DPDK, vhost-user) are not covered. None exist here today.
- The lab used veth pairs and OVS 3.3; production has vhost taps and OVS 3.7.1. The pilot on one node has to confirm the numbers.
