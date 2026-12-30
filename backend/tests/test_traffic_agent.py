"""The node agent without a kernel: folding stays exact, retries stay idempotent, failures stay contained.

The kernel program itself is exercised by scripts/traffic_agent/lab on an isolated VM.
"""

import hashlib
import importlib
import ipaddress
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.models.network_traffic import NodeReport

ROOT = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(ROOT))
agent = importlib.import_module("traffic_agent.agent")
bpf = importlib.import_module("traffic_agent.bpf")
sys.path.remove(str(ROOT))

TAP = ("aaaaaaaa-11", "163e000001")
NOW = 1_798_600_000


def config(tmp_path, **changes):
    path = tmp_path / "agent.json"
    path.write_text(json.dumps({"host_id": "compute1", "url": "https://afterglow.example", **changes}))
    return agent.load_config(path)


def raw(peer="198.51.100.7", port=443, flags=1, proto=6, family=4):
    packed = ipaddress.ip_address(peer).packed.ljust(16, b"\0") if peer else bytes(16)
    return (7, family, proto, flags, port, packed)


VALUE = (10, 1000, 20, 5000, 3, 0, 0, 2, 1, 0)  # in packets/bytes, out packets/bytes, SYN, SYN+ACK, RST


def test_shipped_bytecode_was_built_from_the_reviewed_source():
    built = json.loads((ROOT / "traffic_agent/tap_counter.json").read_text())
    source = (ROOT / "traffic_agent/tap_counter.bpf.c").read_bytes()
    assert built["source_sha256"] == hashlib.sha256(source).hexdigest(), "run scripts/traffic_agent/build.sh"
    program = built["programs"]["tap_counter"]
    assert {name for _, name in program["relocations"]} == set(bpf.MAPS)
    assert (bpf.KEY.size, bpf.VALUE.size, bpf.PORT.size) == (28, 56, 12)


def test_folding_keeps_every_sum_and_every_large_or_noisy_peer(tmp_path):
    book = agent.Book(config(tmp_path, top_rows={"300": 4, "3600": 4}, max_keys_per_window=100))
    for number in range(400):
        value = (1, 100 + number, 0, 0, 1, 0, 0, 1, 0, 0)
        book.record(TAP, raw(peer=f"198.51.{number // 200}.{number % 200}"), value, NOW)
    scanner = (50, 40, 0, 0, 50, 0, 0, 0, 0, 0)
    window = book.windows[(TAP, 300, NOW // 300 * 300)]
    assert len(window.rows) <= 100 + 200 + 16
    rows = window.export(4)
    assert sum(row[5] for row in rows) == sum(100 + number for number in range(400))
    assert sum(row[9] for row in rows) == 400
    assert len(rows) <= 4 + 1 + 24 + 16

    small = agent.Window(300, 0)
    for number in range(20):
        small.add((4, 6, 443, 1, f"192.0.2.{number}"), [9000, 0, 1, 0, 1, 0, 0], 100)
    small.add((4, 6, 22, 1, "203.0.113.5"), agent.reduce_value(6, scanner), 100)
    assert any(row[4] == "203.0.113.5" and row[10] == 50 for row in small.export(4))


def test_memory_stays_bounded_with_many_peers_and_no_connection(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "MAX_ROWS", 1000)
    book = agent.Book(config(tmp_path))
    for number in range(3000):
        book.record(TAP, raw(peer=f"198.51.{number // 250}.{number % 250}"), VALUE, NOW)
    assert book.held == sum(len(one.rows) for one in book.windows.values()) < 1000 + 2 * (200 + 16)
    start = NOW // 300 * 300
    book.expire(start + 301)
    closed = book.windows[(TAP, 300, start)]
    assert closed.dirty and len(closed.rows) <= 40 + 10 + 24 + 16
    assert sum(row[0] for row in closed.rows.values()) == 3000 * 1000


def test_addresses_ports_and_scope(tmp_path):
    book = agent.Book(config(tmp_path, internal_cidrs=["203.0.113.0/24"]))
    assert book.key(raw(peer="8.8.8.8")) == (4, 6, 443, 1, "8.8.8.8")
    assert book.key(raw(peer="10.1.2.3"))[3] == agent.LOCAL | agent.PRIVATE
    assert book.key(raw(peer="203.0.113.9"))[3] & agent.PRIVATE
    assert book.key(raw(peer="2001:4860::1", family=6))[4] == "2001:4860::1"
    # The sender of a broadcast and an overflowed peer are never named.
    assert book.key(raw(flags=agent.GROUP))[4] is None and book.key(raw(flags=agent.FOLDED, peer=None))[4] is None


def test_connection_numbers():
    assert agent.reduce_value(6, VALUE) == [1000, 5000, 10, 20, 3, 1, 1]
    assert agent.reduce_value(17, (1, 2, 3, 4, 0, 0, 0, 0, 0, 0)) == [2, 4, 1, 3, 0, 0, 0]


def test_conversations_without_a_handshake_count_once_per_window(tmp_path):
    book = agent.Book(config(tmp_path))
    for _ in range(3):
        book.record(TAP, raw(port=53, proto=17, flags=0), (1, 60, 1, 60, 0, 0, 0, 0, 0, 0), NOW)
    assert next(iter(book.windows[(TAP, 300, NOW // 300 * 300)].rows.values()))[4] == 1


class Sender:
    def __init__(self, fail=False, answer=None):
        self.fail, self.answer, self.sent = fail, answer or {"collect": True}, []

    def send(self, body):
        if self.fail:
            raise agent.AgentError("http_failed")
        self.sent.append(json.loads(json.dumps(body)))
        return self.answer


def running(tmp_path, sender, **changes):
    return agent.Agent(config(tmp_path, **changes), sender, "unused", tmp_path / "off", tmp_path)


def test_reports_match_the_api_and_a_failure_is_retried_whole(tmp_path):
    sender = Sender(fail=True)
    node = running(tmp_path, sender)
    node.book.record(TAP, raw(peer="8.8.8.8"), VALUE, NOW)
    with pytest.raises(agent.AgentError):
        node.report(NOW, coarse=True)
    node.book.record(TAP, raw(peer="8.8.8.8"), VALUE, NOW)
    sender.fail = False
    node.report(NOW, coarse=True)
    report = NodeReport.model_validate(sender.sent[0])
    assert [(one.step, one.rows[0][5]) for one in report.records] == [(300, 2000), (3600, 2000)]
    node.report(NOW, coarse=True)
    assert sender.sent[1]["records"] == []  # Nothing changed: only the node's state is sent.


def test_undelivered_windows_are_bounded(tmp_path):
    book = running(tmp_path, Sender(fail=True)).book
    for minute in range(300):
        book.record(TAP, raw(), VALUE, NOW + minute * 60)
        book.expire(NOW + minute * 60)
    assert len(book.windows) <= 7 + 1 + 3 + 1 and book.lost > 0


def test_large_reports_are_split_below_the_body_limit(tmp_path):
    node = running(tmp_path, sender := Sender())
    for tap in range(120):
        for peer in range(60):
            address = f"2001:db8:1111:2222:3333:4444:{tap:x}:{peer:x}"
            node.book.record((f"{tap:08x}-00", "163e000001"), raw(peer=address, family=6), VALUE, NOW)
    node.report(NOW, coarse=True)
    assert len(sender.sent) > 1
    assert all(len(json.dumps(body, separators=(",", ":"))) <= agent.MAX_BODY for body in sender.sent)
    assert sum(len(body["records"]) for body in sender.sent) == 240


def test_every_off_switch_and_the_overload_breaker(tmp_path):
    node = running(tmp_path, Sender(answer={"collect": False}))
    assert node.state() == "on"
    node.report(NOW, coarse=False)
    assert node.state() == "paused"
    (tmp_path / "off").touch()
    assert node.state() == "off"
    node = running(tmp_path, Sender(), enabled=False)
    assert node.state() == "off"
    assert [agent.sample_mask(rate, 100_000) for rate in (0, 100_000, 100_001, 900_000, 10**9)] == [0, 0, 1, 15, 255]


def test_only_instance_taps_are_followed(tmp_path):
    for name, address in {
        "tap12345678-9a": "fe:16:3e:aa:bb:cc",
        "tapabcdef01-23": "fa:16:3e:aa:bb:cd",  # not a libvirt tap
        "qvo12345678-9a": "fe:16:3e:aa:bb:cc",
        "tap0": "fe:16:3e:aa:bb:cc",
        "tap11111111-11": "fe:16:3e:aa:bb:ce",
    }.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "address").write_text(address + "\n")
        (tmp_path / name / "ifindex").write_text("5\n")
    node = running(tmp_path, Sender(), exclude_taps=["tap11111111-11"])
    assert node.present() == {5: ("12345678-9a", "163eaabbcc", "tap12345678-9a")}


def test_counters_of_a_removed_tap_are_still_delivered(tmp_path, monkeypatch):
    monkeypatch.setattr(agent.time, "sleep", lambda seconds: None)
    node = running(tmp_path, Sender())
    deleted = []
    node.counter = SimpleNamespace(
        active=0, health=lambda: (0, 0, 60), set_state=lambda *_: None, drain=lambda generation: [(raw(), VALUE)],
        delete=lambda name, key: deleted.append(name), update=lambda *_: None,
    )  # fmt: skip
    node.taps = {7: (TAP, None)}
    node.drain(NOW)
    assert (TAP, 300, NOW // 300 * 300) in node.book.windows
    assert node.taps == {} and deleted == ["ports"]


@pytest.mark.parametrize(
    "changes",
    [
        {"url": "http://afterglow.example"}, {"url": "https://user:pw@afterglow.example"}, {"host_id": "../x"},
        {"internal_cidrs": ["0.0.0.0/0"]}, {"unknown": 1}, {"sample_above_pps": 0}, {"top_rows": {"300": 40}},
    ],
)  # fmt: skip
def test_bad_configuration_is_refused(tmp_path, changes):
    with pytest.raises(agent.AgentError, match="invalid_config"):
        config(tmp_path, **changes)


def test_the_unit_keeps_the_agent_unprivileged():
    unit = (ROOT / "traffic_agent/afterglow-traffic-agent.service").read_text()
    assert "User=afterglow-traffic" in unit and "CapabilityBoundingSet=CAP_BPF CAP_NET_RAW\n" in unit
    for limit in ("CPUQuota=10%", "MemoryMax=128M", "NoNewPrivileges=yes", "ProtectSystem=strict"):
        assert limit in unit
    source = (ROOT / "traffic_agent/bpf.py").read_text() + (ROOT / "traffic_agent/agent.py").read_text()
    assert "recv(" not in source and "PACKET_ADD_MEMBERSHIP" not in source
