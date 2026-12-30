#!/usr/bin/python3
"""Header-only traffic counters for the instances of one compute node.

A socket filter on every instance tap counts packets inside the kernel (tap_counter.bpf.c) and never hands a
packet to user space. Once a minute this process takes the counters, folds them into bounded windows and sends
those to Afterglow. It opens no listening port, changes no network setting and keeps nothing on disk; when it
stops or crashes, the kernel closes the sockets and the instances never notice.

Runs as an unprivileged user with CAP_BPF and CAP_NET_RAW only (afterglow-traffic-agent.service).
"""

from __future__ import annotations

import argparse
import functools
import http.client
import ipaddress
import json
import os
import re
import signal
import ssl
import struct
import sys
import threading
import time
import urllib.parse
import uuid
from pathlib import Path

if __package__:
    from . import bpf
else:
    import bpf

TAP = re.compile(r"tap([0-9a-f]{8}-[0-9a-f]{2})")
HOST_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,62}")
FINE, COARSE = 300, 3600
TICK, DRAIN = 10, 60
LOCAL, FOLDED, GROUP, PRIVATE = 1, 2, 4, 8  # Bits of a row's flags; the kernel uses the same ones.
MAX_TAPS = 256
MAX_ROWS = 150_000  # All windows of the node together: about 45 MB of the unit's 128 MB.
TIGHT = 100  # Conversations kept per window while the node is over MAX_ROWS.
MAX_BODY = 256 * 1024
MAX_PENDING = {FINE: 6, COARSE: 2}  # Closed windows kept while Afterglow cannot be reached.
DEFAULTS = {
    "enabled": True,
    "internal_cidrs": [],
    "exclude_taps": [],
    "top_rows": {str(FINE): 40, str(COARSE): 80},
    "max_keys_per_window": 2000,
    "sample_above_pps": 100_000,
    "detach_above_pps": 2_000_000,
}


class AgentError(Exception):
    """A fixed code, never an address or a payload."""


def load_config(path) -> dict:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        required = {"host_id", "url"}
        if not isinstance(value, dict) or not required <= set(value) <= required | set(DEFAULTS) | {"ca_file"}:
            raise ValueError
        config = {**DEFAULTS, "ca_file": None, **value}
        if not isinstance(config["host_id"], str) or not HOST_ID.fullmatch(config["host_id"]):
            raise ValueError
        url = urllib.parse.urlsplit(config["url"])
        if url.scheme != "https" or not url.hostname or url.username or url.query or url.fragment:
            raise ValueError
        config["internal_cidrs"] = [ipaddress.ip_network(cidr) for cidr in config["internal_cidrs"]]
        if len(config["internal_cidrs"]) > 64 or any(net.prefixlen == 0 for net in config["internal_cidrs"]):
            raise ValueError
        config["top_rows"] = {step: int(config["top_rows"][str(step)]) for step in (FINE, COARSE)}
        if any(not 1 <= rows <= 200 for rows in config["top_rows"].values()):
            raise ValueError
        for name, low, high in (
            ("max_keys_per_window", 100, 20_000),
            ("sample_above_pps", 1_000, 10_000_000),
            ("detach_above_pps", 10_000, 100_000_000),
        ):
            if type(config[name]) is not int or not low <= config[name] <= high:
                raise ValueError
        if type(config["enabled"]) is not bool or not all(isinstance(tap, str) for tap in config["exclude_taps"]):
            raise ValueError
        return config
    except (OSError, ValueError, TypeError, KeyError):
        raise AgentError("invalid_config") from None


def sample_mask(packets_per_second: float, limit: int) -> int:
    """0 counts everything; 2^n-1 counts one packet in 2^n and scales it back."""
    share = 1
    while packets_per_second / share > limit and share < 256:
        share *= 2
    return share - 1


class Scope:
    def __init__(self, cidrs):
        self.networks = cidrs
        self.internal = functools.lru_cache(maxsize=8192)(self._internal)

    def _internal(self, address: str) -> bool:
        ip = ipaddress.ip_address(address)
        return not ip.is_global or any(ip.version == net.version and ip in net for net in self.networks)


def reduce_value(proto: int, value: tuple) -> list[int]:
    """Kernel counters to the seven numbers kept: bytes and packets each way, attempts, unanswered, resets."""
    in_packets, in_bytes, out_packets, out_bytes, syn_in, syn_out, synack_in, synack_out, rst_in, rst_out = value
    return [
        in_bytes,
        out_bytes,
        in_packets,
        out_packets,
        syn_in + syn_out if proto == 6 else 0,
        max(0, syn_in - synack_out) + max(0, syn_out - synack_in),
        rst_in + rst_out,
    ]


def add(target: dict, key: tuple, numbers) -> None:
    row = target.get(key)
    if row is None:
        target[key] = list(numbers)
    else:
        for index, number in enumerate(numbers):
            row[index] += number


def fold(key: tuple, *, port: bool = False) -> tuple:
    """The row that takes over a dropped peer (and port). Everything except who it was stays exact."""
    family, proto, service, flags, _ = key
    if port:
        return family, proto, 0, (flags & (GROUP | PRIVATE)) | FOLDED, None
    return family, proto, service, flags | FOLDED, None


class Window:
    """One tap and one time step. Holds at most ``limit`` conversations and folds the rest."""

    def __init__(self, step: int, start: int):
        self.step, self.start, self.rows, self.dirty = step, start, {}, True

    def add(self, key: tuple, numbers: list[int], limit: int) -> None:
        if key not in self.rows and len(self.rows) >= limit:
            key = fold(key)
            if key not in self.rows and len(self.rows) >= limit + 200:
                key = fold(key, port=True)
        add(self.rows, key, numbers)
        self.dirty = True

    def export(self, top: int) -> list[list]:
        """The largest conversations by volume and by attempts, then folded rows. Sums stay exact."""
        named = [item for item in self.rows.items() if item[0][4] is not None]
        named.sort(key=lambda item: item[1][0] + item[1][1], reverse=True)
        kept = dict(named[:top])
        attempts = sorted(named[top:], key=lambda item: item[1][4] + item[1][5] + item[1][6], reverse=True)
        kept.update(attempts[: top // 4])
        tail: dict = {}
        for key, numbers in self.rows.items():
            if key not in kept:
                add(tail, fold(key), numbers)
        ranked = sorted(tail.items(), key=lambda item: item[1][0] + item[1][1], reverse=True)
        folded: dict = {}
        for position, (key, numbers) in enumerate(ranked):
            add(folded, key if position < 24 else fold(key, port=True), numbers)
        return [[*key, *numbers] for key, numbers in [*kept.items(), *folded.items()]]

    def close(self, top: int) -> None:
        """Nothing more is added to a closed window: keep only what is sent, also while Afterglow is away."""
        if len(self.rows) > top:
            self.rows = {tuple(row[:5]): row[5:] for row in self.export(top)}


class Book:
    """All windows of the node: the open ones and the closed ones that are not delivered yet."""

    def __init__(self, config: dict):
        self.config, self.scope = config, Scope(config["internal_cidrs"])
        self.windows: dict[tuple, Window] = {}
        self.lost = self.held = 0

    def key(self, raw: tuple) -> tuple:
        _, family, proto, flags, port, peer = raw
        if flags & (FOLDED | GROUP) or family == 0:
            return family, proto, port, flags, None
        address = str(ipaddress.ip_address(peer[:4] if family == 4 else peer))
        return family, proto, port, flags | (PRIVATE if self.scope.internal(address) else 0), address

    def record(self, tap: tuple, raw: tuple, value: tuple, at: float) -> None:
        key, numbers = self.key(raw), reduce_value(raw[2], value)
        fine = self.window(tap, FINE, at)
        if raw[2] != 6 and key not in fine.rows and key[4] is not None:
            numbers[4] = 1  # Without a handshake, a conversation new to this window counts once.
        limit = self.config["max_keys_per_window"] if self.held < MAX_ROWS else TIGHT
        for window in (fine, self.window(tap, COARSE, at)):
            before = len(window.rows)
            window.add(key, numbers, limit)
            self.held += len(window.rows) - before

    def window(self, tap: tuple, step: int, at: float) -> Window:
        start = int(at) // step * step
        return self.windows.setdefault((tap, step, start), Window(step, start))

    def due(self, now: float, *, coarse: bool) -> list[tuple]:
        """Changed windows. Each is sent whole and replaces its earlier version, so a retry never counts twice."""
        return [
            (identity, window)
            for identity, window in self.windows.items()
            if window.dirty and (window.step == FINE or coarse or window.start + COARSE <= now)
        ]

    def expire(self, now: float) -> None:
        for identity, window in list(self.windows.items()):
            age = now - window.start - window.step
            if age > TICK and not window.dirty:
                del self.windows[identity]
            elif age > MAX_PENDING[window.step] * window.step:
                del self.windows[identity]
                self.lost += 1
            elif age > 0:
                window.close(self.config["top_rows"][window.step])
        self.held = sum(len(window.rows) for window in self.windows.values())


class Reporter:
    def __init__(self, config: dict, token: str):
        url = urllib.parse.urlsplit(config["url"])
        self.host, self.port = url.hostname, url.port or 443
        self.path = url.path.rstrip("/") + "/api/v1/monitoring/network-traffic/nodes/" + config["host_id"]
        self.token = token
        self.context = ssl.create_default_context(cafile=config["ca_file"])

    def send(self, payload: dict) -> dict:
        body = json.dumps(payload, separators=(",", ":")).encode()
        if len(body) > MAX_BODY:
            raise AgentError("payload_limit")
        connection = http.client.HTTPSConnection(self.host, self.port, timeout=10, context=self.context)
        try:
            headers = {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}
            connection.request("POST", self.path, body=body, headers=headers)
            response = connection.getresponse()
            if response.status != 202:  # Never follow a redirect or repeat an error body.
                raise AgentError("http_%d" % response.status)
            answer = json.loads(response.read(4096))
            return answer if isinstance(answer, dict) else {}
        except (OSError, http.client.HTTPException, ValueError):
            raise AgentError("http_failed") from None
        finally:
            connection.close()


def batches(items: list[tuple], top_rows: dict):
    """Records in requests below the body limit; one empty request when there is nothing but the node's state."""
    batch, windows, size = [], [], 0
    for (tap, step, start), window in items:
        record = {"tap": tap[0], "mac": tap[1], "step": step, "start": start, "rows": window.export(top_rows[step])}
        length = len(json.dumps(record, separators=(",", ":")))
        if batch and size + length > MAX_BODY - 4096:
            yield batch, windows
            batch, windows, size = [], [], 0
        batch.append(record)
        windows.append(window)
        size += length + 1
    yield batch, windows


class Agent:
    def __init__(self, config: dict, reporter, artifact: str, off_file: Path, sys_net: Path = Path("/sys/class/net")):
        self.config, self.reporter, self.artifact = config, reporter, artifact
        self.off_file, self.sys_net = off_file, sys_net
        self.session = uuid.uuid4().hex[:12]
        self.book = Book(config)
        self.counter = None
        self.taps: dict[int, tuple] = {}  # ifindex: (identity, socket or None once the tap is gone)
        self.remote_off, self.tripped_until = False, 0.0
        self.mask, self.seen, self.pps = 0, 0, 0.0
        self.drained_at = time.monotonic()

    def state(self) -> str:
        if not self.config["enabled"] or self.off_file.exists():
            return "off"
        if self.remote_off:
            return "paused"
        return "tripped" if time.monotonic() < self.tripped_until else "on"

    def present(self) -> dict[int, tuple]:
        found = {}
        for name in sorted(os.listdir(self.sys_net)):
            match = TAP.fullmatch(name)
            if not match or name in self.config["exclude_taps"] or len(found) >= MAX_TAPS:
                continue
            try:
                index = int((self.sys_net / name / "ifindex").read_text())
                octets = (self.sys_net / name / "address").read_text().strip().lower().split(":")
            except (OSError, ValueError):
                continue  # Deleted while we were looking.
            if len(octets) == 6 and octets[0] == "fe":
                # libvirt gives the tap the instance's address with its first octet replaced by fe.
                found[index] = (match[1], "".join(octets[1:]), name)
        return found

    def sync(self) -> None:
        """Follow the instances of this node; a new tap is counted within one tick."""
        if self.counter is None:
            self.counter = bpf.Counter(self.artifact)
            self.counter.set_state(0, self.mask)
            self.drained_at = time.monotonic()
        present = self.present()
        for index, (identity, handle) in list(self.taps.items()):
            if handle is not None and (index not in present or present[index][:2] != identity):
                handle.close()
                self.taps[index] = (identity, None)  # Its last counters are still to be taken.
        for index, (port, mac, name) in present.items():
            if index not in self.taps:
                self.arm(index, mac)
                try:
                    self.taps[index] = ((port, mac), self.counter.attach(name))
                except OSError:
                    self.counter.delete("ports", struct.pack("=I", index))

    def arm(self, index: int, mac: str) -> None:
        self.counter.update("ports", struct.pack("=I", index), bpf.PORT.pack(bytes.fromhex("00" + mac), 0))

    def detach(self) -> None:
        for _, handle in self.taps.values():
            if handle is not None:
                handle.close()
        self.taps = {}
        if self.counter is not None:
            self.counter.close()
            self.counter = None
        self.seen, self.pps, self.mask = 0, 0.0, 0

    def drain(self, at: float) -> None:
        if self.counter is None:
            return
        previous = self.counter.active
        seen = self.counter.health()[2]
        elapsed = max(1.0, time.monotonic() - self.drained_at)
        self.pps, self.seen, self.drained_at = (seen - self.seen) / elapsed, seen, time.monotonic()
        self.mask = sample_mask(self.pps, self.config["sample_above_pps"])
        self.counter.set_state(1 - previous, self.mask)
        time.sleep(0.02)  # Programs that read the old generation number have finished.
        for raw, value in self.counter.drain(previous):
            tap = self.taps.get(raw[0])
            if tap is not None:
                self.book.record(tap[0], raw, value, at)
        for index, (identity, handle) in list(self.taps.items()):
            if handle is None:
                self.counter.delete("ports", struct.pack("=I", index))
                del self.taps[index]
            else:
                self.arm(index, identity[1])  # A new quota for the next minute.
        if self.pps > self.config["detach_above_pps"]:
            self.tripped_until = time.monotonic() + 300

    def report(self, now: float, *, coarse: bool) -> None:
        unreadable, unstored, _ = self.counter.health() if self.counter else (0, 0, 0)
        head = {
            "schema": 1,
            "session": self.session,
            "at": int(now),
            "state": self.state(),
            "taps": len(self.taps),
            "pps": int(self.pps),
            "sample": self.mask + 1,
            "unreadable": unreadable,
            "unstored": unstored,
            "lost_windows": self.book.lost,
        }
        for records, windows in batches(self.book.due(now, coarse=coarse), self.config["top_rows"]):
            answer = self.reporter.send({**head, "records": records})
            for window in windows:
                window.dirty = False
            self.remote_off = answer.get("collect") is False

    def run(self, stop: threading.Event) -> None:
        next_drain = (int(time.time()) // DRAIN + 1) * DRAIN
        failing = None
        while not stop.is_set():
            now = time.time()
            if now >= next_drain:
                next_drain = (int(now) // DRAIN + 1) * DRAIN
                self.drain(now - DRAIN / 2)
                try:
                    self.report(now, coarse=int(now) // DRAIN % 5 == 0)
                    failing = None
                except AgentError as exc:
                    if str(exc) != failing:  # One line per kind of failure, not one per minute.
                        failing = str(exc)
                        print("traffic_agent: report " + failing, file=sys.stderr, flush=True)
                self.book.expire(now)
            if self.state() == "on":
                self.sync()
            elif self.counter is not None:
                self.detach()
            stop.wait(min(TICK, max(0.2, next_drain - time.time())))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--config", type=Path, default=Path("/etc/afterglow-traffic/agent.json"))
    parser.add_argument("--off-file", type=Path, default=Path("/etc/afterglow-traffic/off"))
    parser.add_argument("--check", action="store_true", help="load and verify the kernel program, attach nothing")
    args = parser.parse_args(argv)
    artifact = str(Path(__file__).with_name("tap_counter.json"))
    agent = None
    try:
        if args.check:
            bpf.Counter(artifact).close()
            print("traffic_agent: kernel program accepted")
            return 0
        config = load_config(args.config)
        directory = os.environ.get("CREDENTIALS_DIRECTORY")
        if not directory:
            raise AgentError("missing_node_key")
        node_key = (Path(directory) / "node-key").read_text(encoding="ascii").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", node_key):
            raise AgentError("invalid_node_key")
        agent = Agent(config, Reporter(config, node_key), artifact, args.off_file)
        stop = threading.Event()
        for number in (signal.SIGTERM, signal.SIGINT):
            signal.signal(number, lambda *_: stop.set())
        agent.run(stop)
    except AgentError as exc:
        print("traffic_agent: " + str(exc), file=sys.stderr)
        return 1
    except OSError as exc:
        print("traffic_agent: %s" % (exc.strerror or "os_error"), file=sys.stderr)
        return 1
    finally:
        if agent is not None:
            agent.detach()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
