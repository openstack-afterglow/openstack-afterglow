#!/usr/bin/env python3
"""ISOLATED LAB ONLY. Overhead of each collector on the hybrid path built by setup.sh.

sudo python3 bench.py ROUNDS OUTPUT.json. Modes are interleaved in a new order every round, because the lab
machine is shared: only differences inside a round mean anything.
"""

import json
import os
import random
import re
import statistics
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import bpf  # noqa: E402

HERE = Path(__file__).parents[1]
TAPS = {"tapa": "fa:16:3e:00:00:01", "tapb": "fa:16:3e:00:00:02"}
MODES = ["none", "socket", "tcx", "sflow512", "sflow64", "ipfix64", "acct"]


def sh(command, check=True):
    return subprocess.run(command, shell=True, check=check, capture_output=True, text=True).stdout


def busy():
    fields = [int(v) for v in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    return (sum(fields) - fields[3] - fields[4]) / os.sysconf("SC_CLK_TCK")


def process_cpu(name):
    pid = sh("pidof " + name, check=False).split()
    if not pid:
        return 0.0
    fields = Path(f"/proc/{pid[0]}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


class Mode:
    def __init__(self, name):
        self.name, self.counter, self.handles = name, None, []
        self.stop = threading.Event()

    def __enter__(self):
        if self.name in ("socket", "tcx"):
            tc = self.name == "tcx"
            artifact = HERE / ("lab/tap_counter_tc.json" if tc else "tap_counter.json")
            counter = self.counter = bpf.Counter(
                str(artifact), 3 if tc else 1, "from_instance" if tc else "tap_counter"
            )
            if tc:
                built = json.loads(artifact.read_text())
                to_instance = counter._load(built["programs"]["to_instance"], "GPL", 3)
            for tap, mac in TAPS.items():
                index = int(Path(f"/sys/class/net/{tap}/ifindex").read_text())
                counter.update("ports", struct.pack("=I", index), bpf.PORT.pack(bytes.fromhex(mac.replace(":", "")), 0))
                if tc:
                    for program, where in ((counter.program, 46), (to_instance, 47)):
                        self.handles.append(bpf._bpf(28, struct.pack("=IIII", program, index, where, 0)))
                else:
                    self.handles.append(counter.attach(tap))
            self.thread = threading.Thread(target=self.drain)
            self.thread.start()
        elif self.name.startswith("sflow"):
            sh("ovs-vsctl -- --id=@s create sflow agent=lo target='\"127.0.0.1:6343\"' header=128 "
               f"sampling={self.name[5:]} polling=0 -- set bridge br-int sflow=@s")  # fmt: skip
        elif self.name.startswith("ipfix"):
            sh(f"ovs-vsctl -- --id=@i create ipfix targets='\"127.0.0.1:4739\"' sampling={self.name[5:]} obs_domain_id=1 "
               "obs_point_id=1 cache_active_timeout=60 cache_max_flows=16384 -- set bridge br-int ipfix=@i")  # fmt: skip
        elif self.name == "acct":
            sh("sysctl -qw net.netfilter.nf_conntrack_acct=1; conntrack -F", check=False)
        time.sleep(0.5)
        return self

    def drain(self):
        while not self.stop.wait(5):
            old = self.counter.active
            self.counter.set_state(1 - old, 0)
            time.sleep(0.05)
            for _ in self.counter.drain(old):
                pass

    def __exit__(self, *_):
        self.stop.set()
        if self.counter:
            self.thread.join()
            for handle in self.handles:
                os.close(handle) if isinstance(handle, int) else handle.close()
            self.counter.close()
        sh("ovs-vsctl clear bridge br-int sflow ipfix; sysctl -qw net.netfilter.nf_conntrack_acct=0")
        time.sleep(0.3)


def received():
    return int(sh("ip netns exec b cat /sys/class/net/eth0/statistics/rx_packets"))


def pktgen(rate, seconds, random_ports=False):
    """One 64-byte UDP stream; rate 0 means as fast as one CPU can."""
    lines = {
        "kpktgend_2": ["rem_device_all", "add_device eth0"],
        "eth0": ["count 0", "pkt_size 60", "delay 0", "clone_skb 0", "dst 10.9.0.2", "src_min 10.9.0.1",
                 "src_max 10.9.0.1", "dst_mac fa:16:3e:00:00:02", "udp_src_min 40000",
                 "udp_src_max %d" % (60000 if random_ports else 40000), "udp_dst_min %d" % (1024 if random_ports else 53),
                 "udp_dst_max %d" % (30000 if random_ports else 53)]
                + (["ratep %d" % rate] if rate else []) + (["flag UDPSRC_RND", "flag UDPDST_RND"] if random_ports else []),
    }  # fmt: skip
    script = "\n".join(f"echo '{line}' > /proc/net/pktgen/{name}" for name, rows in lines.items() for line in rows)
    subprocess.run(["ip", "netns", "exec", "a", "sh", "-ec", script], check=True, capture_output=True)
    runner = subprocess.Popen(["ip", "netns", "exec", "a", "sh", "-c", "echo start > /proc/net/pktgen/pgctrl"])
    time.sleep(1)
    packets, cpu, vswitch, began = received(), busy(), process_cpu("ovs-vswitchd"), time.monotonic()
    time.sleep(seconds)
    elapsed = time.monotonic() - began
    result = {"pps": (received() - packets) / elapsed, "cores": (busy() - cpu) / elapsed,
              "vswitchd_cores": (process_cpu("ovs-vswitchd") - vswitch) / elapsed}  # fmt: skip
    subprocess.run(["ip", "netns", "exec", "a", "sh", "-c", "echo stop > /proc/net/pktgen/pgctrl"], check=True)
    runner.wait()
    return result


def tcp(seconds):
    server = subprocess.Popen(["ip", "netns", "exec", "b", "iperf3", "-s", "-1", "-A", "5"], stdout=subprocess.DEVNULL)
    time.sleep(0.4)
    cpu, began = busy(), time.monotonic()
    out = json.loads(sh("ip netns exec a iperf3 -c 10.9.0.2 -A 4 -J -t %d" % seconds))
    cores = (busy() - cpu) / (time.monotonic() - began)
    server.wait()
    return {"gbps": out["end"]["sum_received"]["bits_per_second"] / 1e9, "cores": cores}


def main():
    rounds, output = int(sys.argv[1]), sys.argv[2]
    rows = []
    for number in range(rounds):
        order = random.sample(MODES, len(MODES))
        for name in order:
            with Mode(name):
                rows.append(
                    {"round": number, "mode": name, "max": pktgen(0, 3), "rate": pktgen(50000, 4), "tcp": tcp(4)}
                )
            print(name, json.dumps(rows[-1]), flush=True)
            Path(output).write_text(json.dumps(rows))
    base = {row["round"]: row for row in rows if row["mode"] == "none"}
    for name in MODES:
        mine = [row for row in rows if row["mode"] == name]
        summary = {
            "max_ns_per_packet_added": statistics.median(1e9 / r["max"]["pps"] - 1e9 / base[r["round"]]["max"]["pps"] for r in mine),
            "max_kpps": statistics.median(r["max"]["pps"] for r in mine) / 1e3,
            "cores_added_at_50kpps": statistics.median(r["rate"]["cores"] - base[r["round"]]["rate"]["cores"] for r in mine),
            "vswitchd_cores_at_50kpps": statistics.median(r["rate"]["vswitchd_cores"] for r in mine),
            "tcp_gbps": statistics.median(r["tcp"]["gbps"] for r in mine),
            "tcp_change_percent": statistics.median(100 * (r["tcp"]["gbps"] / base[r["round"]]["tcp"]["gbps"] - 1) for r in mine),
        }  # fmt: skip
        print(name, {key: round(value, 3) for key, value in summary.items()})


def program_cost():
    """The kernel's own run-time accounting: far less noisy than throughput on a shared machine."""
    for tc, artifact in ((False, "tap_counter.json"), (True, "lab/tap_counter_tc.json")):
        sh("sysctl -qw kernel.bpf_stats_enabled=1")
        for random_ports in (False, True):
            with Mode("tcx" if tc else "socket") as mode:
                pktgen(50000, 4, random_ports)
                shown = sh("bpftool prog show")
                health = mode.counter.health()
            costs = [
                round(int(a) / int(b))
                for a, b in re.findall(r"run_time_ns (\d+) run_cnt (\d+)", shown)
                if int(b) > 100000
            ]
            print(
                artifact, "random ports" if random_ports else "one conversation", "ns per run", costs, "health", health
            )
        sh("sysctl -qw kernel.bpf_stats_enabled=0")


if __name__ == "__main__":
    program_cost()
    if len(sys.argv) > 2:
        main()
