"""Host observer parser, credential, transport and complete CLI-path contracts.

No installed ip/lldp/traceroute or remote service is needed. Child process tests
use disposable local executables; transport is inspected without network access.
These tests are authored with the feature, not evidence of an executed collector.
"""

from __future__ import annotations

import ast
import errno
import importlib.util
import json
import os
import socket
import ssl
import sys
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

from tests.python_script import python_head

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/host_observer.py"
spec = importlib.util.spec_from_file_location("host_observer_cli", SCRIPT)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)

HOST = "compute:compute-01.example"
TOKEN = "private-observer-secret-0123456789abcdef"
BOOT = "c0fcf975-76f5-4d29-9981-c9ba91ee8932"
JOB_ID = "e14057c1-e5c1-4d2b-9601-701c07444283"
PEER = {"target_host_id": "storage:storage-02", "address": "192.0.2.2", "port": 9100}
COUNTERS = (
    b"Inter-|   Receive                                                |  Transmit\n"
    b" face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n"
    b"  eth0: 12345 17 0 0 0 0 0 0 67890 23 0 0 0 0 0 0\n"
)
LINK = {"ifindex": 2, "ifname": "eth0", "address": "02:00:00:00:00:01", "operstate": "UP"}
ADDRESS = {**LINK, "addr_info": [{"local": "192.0.2.10", "prefixlen": 24}, {"local": "2001:db8::10", "prefixlen": 64}]}
NEIGHBOR = {"dev": "eth0", "dst": "192.0.2.1", "lladdr": "02:00:00:00:00:02", "state": ["REACHABLE"]}
ROUTE = {"dev": "eth0", "dst": "default", "gateway": "192.0.2.1", "metric": 100}
LLDP_NEIGHBOR = {
    "chassis": {"switch-a": {"id": {"type": "mac", "value": "02:00:00:00:01:00"}, "name": "switch-a"}},
    "port": {"id": {"type": "ifname", "value": "Ethernet1"}},
}
LLDP = {"lldp": {"interface": [{"eth0": LLDP_NEIGHBOR}]}}


def job(**changes):
    now = cli.time.time()
    return {
        "id": JOB_ID,
        "target": "192.0.2.99",
        "max_hops": 16,
        "timeout_seconds": 40,
        "status": "running",
        "created_at": now - 1,
        "expires_at": now + 180,
        **changes,
    }


def json_bytes(value):
    return json.dumps(value).encode()


def mock_capture(monkeypatch, *, faults=None):
    faults = faults or {}
    commands = []

    def read(path, maximum=cli.MAX_BYTES):
        if "netif/lldp" in str(path):
            return Path(path).read_bytes()  # The networkd fallback reads a real (tmp) state file.
        return (BOOT + "\n").encode() if str(path).endswith("boot_id") else COUNTERS

    def command(argv, timeout=cli.COMMAND_TIMEOUT):
        commands.append(argv)
        key = tuple(argv)
        if key in faults:
            raise cli.ObserverError(faults[key])
        values = {
            ("ip", "-j", "link", "show"): [LINK],
            ("ip", "-j", "address", "show"): [ADDRESS],
            ("ip", "-j", "neigh", "show"): [NEIGHBOR],
            ("ip", "-j", "route", "show", "table", "all"): [ROUTE],
            ("ip", "-j", "-6", "route", "show", "table", "all"): [{"dev": "eth0", "dst": "2001:db8::/64"}],
            ("lldpcli", "-f", "json", "show", "neighbors"): LLDP,
            # The detailed view repeats the neighbours and may add 802.1 VLAN rows.
            ("lldpcli", "-f", "json", "show", "neighbors", "details"): faults.get("details", LLDP),
        }
        if key[0] == "systemctl":
            # No networkd fallback unless a test opts in; never ask the machine running the tests.
            if "networkd" not in faults:
                raise cli.ObserverError("command_missing")
            return faults["networkd"]
        return json_bytes(values[key])

    monkeypatch.setattr(cli, "read_bounded", read)
    monkeypatch.setattr(cli, "run_command", command)
    monkeypatch.setattr(cli, "physical_interface", lambda *args: None)
    return commands


def test_cli_has_only_standard_library_and_no_shell():
    tree = ast.parse(SCRIPT.read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= sys.stdlib_module_names
    assert "shell=True" not in SCRIPT.read_text()
    assert "os.system" not in SCRIPT.read_text()


@pytest.mark.parametrize("mode", [0o000, 0o400, 0o640, 0o644, 0o666, 0o700])
def test_token_file_requires_exact_0600(tmp_path, mode):
    path = tmp_path / "token"
    path.write_text(TOKEN)
    path.chmod(mode)
    with pytest.raises(cli.ObserverError, match="invalid_token_file"):
        cli.load_token(path)


def test_token_file_owned_regular_and_newline(monkeypatch, tmp_path):
    path = tmp_path / "token"
    path.write_text(TOKEN + "\n")
    path.chmod(0o600)
    assert cli.load_token(path) == TOKEN
    monkeypatch.setattr(cli.os, "geteuid", lambda: os.stat(path).st_uid + 1)
    with pytest.raises(cli.ObserverError, match="invalid_token_file"):
        cli.load_token(path)


def test_token_file_rejects_symlink_and_fifo(tmp_path):
    path = tmp_path / "token"
    path.write_text(TOKEN)
    path.chmod(0o600)
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(cli.ObserverError, match="invalid_token_file"):
        cli.load_token(link)
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo, mode=0o600)
    with pytest.raises(cli.ObserverError, match="invalid_token_file"):
        cli.load_token(fifo)


@pytest.mark.parametrize(
    "token", ["", " secret", "secret\n", "a\rb", "a b", "秘密", "x" * 31, "x" * 257, "x" * 31 + "."]
)
def test_environment_token_rejects_header_injection_and_overflow(monkeypatch, token):
    monkeypatch.setenv("HOST_OBSERVER_TOKEN", token)
    with pytest.raises(cli.ObserverError, match="invalid_token"):
        cli.load_token(None)


def test_environment_token_and_file_precedence(monkeypatch, tmp_path):
    monkeypatch.setenv("HOST_OBSERVER_TOKEN", TOKEN)
    assert cli.load_token(None) == TOKEN
    path = tmp_path / "token"
    path.write_text("different-token-0123456789abcdef-file")
    path.chmod(0o600)
    assert cli.load_token(path) == "different-token-0123456789abcdef-file"
    path.write_text("x" * 257)
    with pytest.raises(cli.ObserverError, match="invalid_token"):
        cli.load_token(path)


@pytest.mark.parametrize(
    "url",
    [
        "http://observer.example",
        "//observer.example",
        "https://user:secret@observer.example",
        "https://observer.example?secret=yes",
        "https://observer.example#fragment",
        "https://observer.example:0",
        "https://observer.example:65536",
        "https://observer.example/../private",
        "https://observer.example/%2e%2e/",
        "https://observer.example\\evil",
        "https://observer.example\n",
        "https://",
    ],
)
def test_https_base_url_validation(url):
    with pytest.raises(cli.ObserverError, match="invalid_base_url"):
        cli.validate_base_url(url)


def test_https_trust_exact_host_identity_and_prefix():
    client = cli.ApiClient("https://observer.example:8443/console/", HOST, TOKEN)
    assert (client.host, client.port) == ("observer.example", 8443)
    assert client.path == "/console/api/v1/monitoring/host-observations/" + HOST.replace(":", "%3A")
    assert client.context.check_hostname
    assert client.context.verify_mode == ssl.CERT_REQUIRED
    for host in ["", "../other", HOST + "/other", "wrong\nhost"]:
        with pytest.raises(cli.ObserverError, match="invalid_host_id"):
            cli.ApiClient("https://observer.example", host, TOKEN)


class Response:
    def __init__(self, data=b'{"job":null}', status=200):
        self.status = status
        self.data = data
        self.reads = 0

    def read1(self, maximum):
        self.reads += 1
        chunk, self.data = self.data[:maximum], self.data[maximum:]
        return chunk


def mock_https(monkeypatch, response, failure=None):
    connections = []

    class Connection:
        def __init__(self, host, port, timeout, context):
            self.host, self.port, self.timeout, self.context = host, port, timeout, context
            self.sock = SimpleNamespace(settimeout=lambda value: None)
            self.requests = []
            self.closed = False
            connections.append(self)

        def request(self, method, path, body, headers):
            self.requests.append((method, path, body, headers))
            if failure:
                raise failure

        def getresponse(self):
            return response

        def close(self):
            self.closed = True

    monkeypatch.setattr(cli.http.client, "HTTPSConnection", Connection)
    return connections


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308, 401, 403, 500])
def test_http_never_redirects_auth_or_reads_error_bodies(monkeypatch, status):
    response = Response(b"URL https://secret.example/ TOKEN " + TOKEN.encode(), status=status)
    connections = mock_https(monkeypatch, response)
    with pytest.raises(cli.ObserverError, match="^http_status$"):
        cli.ApiClient("https://observer.example", HOST, TOKEN).request("GET", "/jobs")
    assert len(connections) == 1
    assert len(connections[0].requests) == 1
    assert response.reads == 0
    assert connections[0].closed


def test_http_payload_and_response_are_bounded(monkeypatch):
    connections = mock_https(monkeypatch, Response(b"x" * (cli.MAX_BYTES + 1)))
    client = cli.ApiClient("https://observer.example", HOST, TOKEN)
    with pytest.raises(cli.ObserverError, match="output_limit"):
        client.request("GET", "/jobs")
    assert connections[0].closed
    with pytest.raises(cli.ObserverError, match="output_limit"):
        client.request("POST", "/reports", {"oversized": "x" * cli.MAX_BYTES})
    assert len(connections) == 1


def test_http_certificate_and_socket_errors_are_safe(monkeypatch):
    mock_https(monkeypatch, Response(), ssl.SSLError("private URL " + TOKEN))
    with pytest.raises(cli.ObserverError, match="^http_failed$"):
        cli.ApiClient("https://observer.example", HOST, TOKEN).request("GET", "/jobs")
    mock_https(monkeypatch, Response(), TimeoutError(TOKEN))
    with pytest.raises(cli.ObserverError, match="^http_timeout$"):
        cli.ApiClient("https://observer.example", HOST, TOKEN).request("GET", "/jobs")


def test_http_exact_auth_and_json(monkeypatch):
    connections = mock_https(monkeypatch, Response(b'{"accepted":true}'))
    client = cli.ApiClient("https://observer.example", HOST, TOKEN)
    assert client.request("POST", "/reports", {"value": 1}) == {"accepted": True}
    method, path, body, headers = connections[0].requests[0]
    assert method == "POST" and path == client.path + "/reports"
    assert json.loads(body) == {"value": 1}
    assert headers["Authorization"] == "Bearer " + TOKEN
    assert connections[0].timeout == 10


def test_capture_actual_dual_stack_evidence_and_counter_positions(monkeypatch):
    commands = mock_capture(monkeypatch)
    report = cli.capture_report()
    assert report["boot_id"] == BOOT
    interface = report["interfaces"][0]
    assert interface == {
        "name": "eth0",
        "mac": LINK["address"],
        "operstate": "UP",
        "ifindex": 2,
        "physical": None,
        "mtu": LINK.get("mtu"),
        "master": None,
        "speed_mbps": None,
        "addresses": ["192.0.2.10/24", "2001:db8::10/64"],
        "rx_bytes": 12345,
        "rx_packets": 17,
        "tx_bytes": 67890,
        "tx_packets": 23,
    }
    assert report["neighbors"][0]["state"] == "REACHABLE"
    assert report["routes"][0]["gateway"] == "192.0.2.1"
    assert report["routes"][1]["destination"] == "2001:db8::/64"
    assert report["lldp"][0] == {
        "interface": "eth0",
        "chassis_id": "02:00:00:00:01:00",
        "port_id": "Ethernet1",
        "system_name": "switch-a",
        "management_address": None,
        "port_description": None,
    }
    assert report["sources"].pop("flows") == "unsupported"
    assert set(report["sources"].values()) == {"measured"}
    assert len(cli.encode_json(report)) <= cli.MAX_BYTES
    assert all("get" not in command and "traceroute" not in command for command in commands)


def test_missing_and_failed_sources_are_not_measured_empty(monkeypatch):
    mock_capture(
        monkeypatch,
        faults={
            ("lldpcli", "-f", "json", "show", "neighbors"): "command_missing",
            ("ip", "-j", "neigh", "show"): "timeout",
            ("ip", "-j", "-6", "route", "show", "table", "all"): "command_failed",
        },
    )
    report = cli.capture_report()
    assert report["sources"]["lldp"] == "unsupported" and report["lldp"] == []
    assert report["sources"]["neighbors"] == "error" and report["neighbors"] == []
    assert report["sources"]["routes"] == "error"
    assert report["routes"] == [cli.parse_routes([ROUTE])[0]]


@pytest.mark.parametrize(
    "parser,value",
    [
        (cli.parse_interfaces, [LINK] * (cli.MAX_SOURCE_INTERFACES + 1)),
        (
            lambda value: cli.parse_interfaces(value, addresses=True),
            [{**ADDRESS, "addr_info": ADDRESS["addr_info"] * 17}],
        ),
        (cli.parse_neighbors, [NEIGHBOR] * 257),
        (cli.parse_routes, [ROUTE] * 257),
        (cli.parse_lldp, {"lldp": {"interface": [{"eth0": LLDP_NEIGHBOR}] * 129}}),
        (cli.parse_interfaces, [{**LINK, "ifname": "x" * 33}]),
        (cli.parse_interfaces, [{**LINK, "ifindex": True}]),
        (cli.parse_neighbors, [{**NEIGHBOR, "dst": "lookup.example"}]),
        (cli.parse_neighbors, [{**NEIGHBOR, "dev": "eth0\nsecret"}]),
        (cli.parse_routes, [{**ROUTE, "metric": -1}]),
        (cli.parse_lldp, {"lldp": {"interface": [{"eth0": {"chassis": {}, "port": {}}}]}}),
    ],
)
def test_parsers_reject_invalid_values_and_cardinality(parser, value):
    with pytest.raises(cli.ObserverError, match="invalid_source"):
        parser(value)


def test_lldp_dict_and_multiple_neighbor_shapes():
    value = {"lldp": {"interface": {"eth0": [LLDP_NEIGHBOR, LLDP_NEIGHBOR]}}}
    assert len(cli.parse_lldp(value)) == 2
    assert cli.parse_lldp({"lldp": {}}) == []


@pytest.mark.parametrize(
    "data",
    [
        COUNTERS.replace(b"12345", b"-1"),
        COUNTERS.replace(b"12345", b"18446744073709551616"),
        COUNTERS + COUNTERS.splitlines()[-1] + b"\n",
        b"not proc counters",
    ],
)
def test_counter_parse_failure_is_not_zero(data):
    with pytest.raises(cli.ObserverError, match="invalid_source"):
        cli.parse_counters(data)


def test_counter_changes_and_resets_stay_cumulative():
    before = cli.parse_counters(COUNTERS)["eth0"]
    after = cli.parse_counters(COUNTERS.replace(b"12345", b"3"))["eth0"]
    assert before["rx_bytes"] == 12345 and after["rx_bytes"] == 3
    assert "rates" not in before  # Backend applies boot/reset/time guards, not this script.


def test_json_rejects_nonfinite_and_deep_or_oversized_input(monkeypatch):
    # Reject excessive nesting explicitly even if the interpreter would accept
    # it. A too-deep document must never reach the recursive JSON decoder.
    loads = cli.json.loads

    def forbidden_decoder(*args, **kwargs):
        pytest.fail("Over-deep input reached json.loads")

    with monkeypatch.context() as context:
        context.setattr(cli.json, "loads", forbidden_decoder)
        for depth in (cli.MAX_JSON_DEPTH + 1, 2000):
            with pytest.raises(cli.ObserverError, match="^invalid_source$"):
                cli.decode_json(b"[" * depth + b"]" * depth)
    assert cli.json.loads is loads
    for data in (
        b'{"number":NaN}',
        b'{"number":Infinity}',
        b'{"number":-Infinity}',
        b'{"broken":}',
        b"[}",
        b'"unterminated',
        b'"\xff"',
    ):
        with pytest.raises(cli.ObserverError, match="^invalid_source$"):
            cli.decode_json(data)
    with pytest.raises(cli.ObserverError, match="^output_limit$"):
        cli.decode_json(b"x" * (cli.MAX_BYTES + 1))
    with pytest.raises(cli.ObserverError, match="^invalid_source$"):
        cli.encode_json({"number": float("inf")})


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-32"])
def test_json_depth_boundary_counts_containers_not_escaped_strings(encoding):
    leaf = {"text": '[{]}"\\' * (cli.MAX_JSON_DEPTH + 1)}
    value = leaf
    for index in range(cli.MAX_JSON_DEPTH - 1):
        value = [value] if index % 2 else {"child": value}
    assert cli.decode_json(json.dumps(value).encode(encoding)) == value
    with pytest.raises(cli.ObserverError, match="^invalid_source$"):
        cli.decode_json(json.dumps([value]).encode(encoding))


@pytest.mark.parametrize(
    "changes",
    [
        {"target": "hostname.example"},
        {"target": "192.0.2.0/24"},
        {"target": "-I"},
        {"target": "fe80::1%eth0"},
        {"max_hops": 17},
        {"max_hops": 0},
        {"max_hops": 15},
        {"max_hops": True},
        {"timeout_seconds": 41},
        {"timeout_seconds": 0},
        {"timeout_seconds": 39},
        {"timeout_seconds": 1.5},
        {"id": "../arbitrary"},
        {"status": "queued"},
        {"expires_at": 1},
        {"created_at": float("nan")},
        {"expires_at": float("inf")},
        {"command": "curl secret"},
    ],
)
def test_job_bounds_and_literal_only_validation(changes):
    with pytest.raises(cli.ObserverError, match="^invalid_job$"):
        cli.validate_job(job(**changes))


def test_job_accepts_real_contract_and_canonicalizes_ipv6():
    validated = cli.validate_job(job(target="2001:0db8::99"))
    assert validated["target"] == "2001:db8::99"
    assert validated["max_hops"] == 16 and validated["timeout_seconds"] == 40


def test_trace_parser_keeps_unknown_gaps_and_honest_reachability():
    hops, reached = cli.parse_trace(
        b"traceroute to 192.0.2.99\n 1 192.0.2.1 0.25 ms\n 2 *\n 4 192.0.2.99 1.23 ms\n", "192.0.2.99", 16
    )
    assert hops == [
        {"hop": 1, "ip": "192.0.2.1", "rtt_ms": 0.25},
        {"hop": 2, "ip": None, "rtt_ms": None},
        {"hop": 3, "ip": None, "rtt_ms": None},
        {"hop": 4, "ip": "192.0.2.99", "rtt_ms": 1.23},
    ]
    assert reached
    assert cli.parse_trace(b"1 192.0.2.99 0.1 ms !H\n", "192.0.2.99", 16)[1] is False
    assert cli.parse_trace(b"1 *\n2 *\n", "192.0.2.99", 16)[1] is False
    with pytest.raises(cli.ObserverError):
        cli.parse_trace(b"17 *\n", "192.0.2.99", 16)


def test_local_allowlist_denies_without_any_command(monkeypatch):
    monkeypatch.setattr(cli, "run_command", lambda *args, **kwargs: pytest.fail("Denied trace ran a command"))
    result = cli.execute_trace(job(), frozenset())
    assert result["status"] == "unsupported" and result["error"] == "local_target_denied"
    assert result["hops"] == [] and not result["reached"]


def test_trace_uses_real_route_get_and_bounded_numeric_one_probe_args(monkeypatch):
    commands = []

    def command(argv, timeout=cli.COMMAND_TIMEOUT):
        commands.append((argv, timeout))
        if argv[0] == "ip":
            return b'[{"dev":"bond1","gateway":"192.0.2.254"}]'
        return b"1 192.0.2.254 0.1 ms\n2 *\n3 192.0.2.99 0.8 ms\n"

    monkeypatch.setattr(cli, "run_command", command)
    result = cli.execute_trace(job(), {"192.0.2.99"})
    assert commands[0][0] == ["ip", "-j", "route", "get", "192.0.2.99"]
    assert commands[1][0] == ["traceroute", "-n", "-q", "1", "-m", "16", "-w", "1", "-4", "192.0.2.99"]
    assert 0 < commands[0][1] <= 5 and 0 < commands[1][1] <= 40
    assert result["source_interface"] == "bond1" and result["next_hop"] == "192.0.2.254"
    assert result["status"] == "complete" and result["reached"] and result["error"] is None


@pytest.mark.parametrize(
    "code,status,error",
    [
        ("command_missing", "unsupported", "traceroute_missing"),
        ("timeout", "error", "timeout"),
        ("command_failed", "error", "command_failed"),
        ("output_limit", "error", "command_failed"),
    ],
)
def test_trace_failure_codes_do_not_expose_command_output(monkeypatch, code, status, error):
    def command(argv, timeout=cli.COMMAND_TIMEOUT):
        if argv[0] == "ip":
            return b'[{"dev":"eth0"}]'
        raise cli.ObserverError(code, b"1 *\nprivate URL TOKEN " + TOKEN.encode())

    monkeypatch.setattr(cli, "run_command", command)
    result = cli.execute_trace(job(), {"192.0.2.99"})
    assert result["status"] == status and result["error"] == error
    assert result["next_hop"] is None and not result["reached"]
    assert TOKEN not in json.dumps(result)
    assert result["hops"] == ([] if status == "unsupported" else [{"hop": 1, "ip": None, "rtt_ms": None}])


def test_route_unavailable_stops_before_active_trace(monkeypatch):
    commands = []

    def command(argv, timeout=cli.COMMAND_TIMEOUT):
        commands.append(argv)
        return b'[{"type":"unreachable"}]'

    monkeypatch.setattr(cli, "run_command", command)
    result = cli.execute_trace(job(), {"192.0.2.99"})
    assert result["error"] == "route_unavailable" and result["status"] == "error"
    assert len(commands) == 1 and commands[0][0] == "ip"


def local_command(monkeypatch, tmp_path, code):
    path = tmp_path / "command"
    path.write_text(python_head() + code)
    path.chmod(0o700)
    monkeypatch.setattr(cli.shutil, "which", lambda name, path: str(tmp_path / "command"))
    return path


def test_command_bounded_output_real_local_process(monkeypatch, tmp_path):
    local_command(monkeypatch, tmp_path, "import os\nwhile True: os.write(1, b'x' * 8192)\n")
    with pytest.raises(cli.ObserverError, match="^output_limit$"):
        cli.run_command(["test-command"], timeout=2)


def test_command_timeout_real_local_process_preserves_partial_hops(monkeypatch, tmp_path):
    path = local_command(monkeypatch, tmp_path, "import os, time\nos.write(1, b'1 *\\n')\ntime.sleep(20)\n")
    process = cli.subprocess.Popen(
        [str(path)],
        stdin=cli.subprocess.DEVNULL,
        stdout=cli.subprocess.PIPE,
        stderr=cli.subprocess.STDOUT,
        env={"PATH": cli.SAFE_PATH, "LC_ALL": "C"},
        start_new_session=True,
    )
    try:
        # Test preservation of existing output, not Python startup within 300ms.
        # Keep the real pipe/process and the original reader deadline unchanged.
        with cli.selectors.DefaultSelector() as ready:
            ready.register(process.stdout, cli.selectors.EVENT_READ)
            assert ready.select(10), "local output fixture did not become ready"
        monkeypatch.setattr(cli.subprocess, "Popen", lambda *args, **kwargs: process)
        with pytest.raises(cli.ObserverError, match="^timeout$") as error:
            cli.run_command(["test-command"], timeout=0.3)
        assert error.value.output == b"1 *\n"
        assert process.poll() is not None
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close()


def test_command_environment_never_inherits_secrets(monkeypatch, tmp_path):
    monkeypatch.setenv("HOST_OBSERVER_TOKEN", TOKEN)
    monkeypatch.setenv("OTHER_SECRET", TOKEN)
    local_command(
        monkeypatch,
        tmp_path,
        "import json, os, sys\nprint(json.dumps({'env': dict(os.environ), 'argv': sys.argv[1:]}))\n",
    )
    value = json.loads(cli.run_command(["test-command", "literal"]))
    assert "HOST_OBSERVER_TOKEN" not in value["env"] and "OTHER_SECRET" not in value["env"]
    assert value["env"]["PATH"] == cli.SAFE_PATH and value["env"]["LC_ALL"] == "C"
    assert value["argv"] == ["literal"]
    assert TOKEN not in json.dumps(value)


def test_command_missing_and_nonzero_safe(monkeypatch, tmp_path):
    monkeypatch.setattr(cli.shutil, "which", lambda *args, **kwargs: None)
    with pytest.raises(cli.ObserverError, match="^command_missing$"):
        cli.run_command(["ip", "-j", "address"])
    local_command(monkeypatch, tmp_path, "import sys\nprint('private token " + TOKEN + "')\nsys.exit(7)\n")
    with pytest.raises(cli.ObserverError, match="^command_failed$"):
        cli.run_command(["test-command"])


class CycleClient:
    def __init__(self, trace_job=None, report_failure=False):
        self.trace_job, self.report_failure = trace_job, report_failure
        self.calls = []

    def request(self, method, suffix, payload=None):
        self.calls.append((method, suffix, payload))
        if suffix == "/reports" and self.report_failure:
            raise cli.ObserverError("http_failed")
        return {"job": self.trace_job, "peer_targets": []} if suffix == "/jobs" else {"accepted": True}


def test_real_cycle_report_poll_result_path(monkeypatch):
    mock_capture(monkeypatch)
    client = CycleClient(job())
    # No local allowlist means a real unsupported result, not omission of a job.
    assert cli.run_cycle(client, frozenset())
    assert [(method, suffix) for method, suffix, _ in client.calls] == [
        ("GET", "/jobs"),
        ("POST", "/reports"),
        ("POST", "/jobs/" + JOB_ID + "/result"),
    ]
    assert client.calls[1][2]["interfaces"][0]["rx_bytes"] == 12345
    assert client.calls[1][2]["sources"]["peer_probes"] == "unsupported"
    assert client.calls[2][2]["error"] == "local_target_denied"


def test_report_failure_still_polls_and_reports_job(monkeypatch, capsys):
    mock_capture(monkeypatch)
    client = CycleClient(job(), report_failure=True)
    assert not cli.run_cycle(client, frozenset())
    assert len(client.calls) == 3
    assert capsys.readouterr().err == "host_observer: http_failed\n"


def test_malformed_jobs_are_not_executed_or_posted(monkeypatch, capsys):
    mock_capture(monkeypatch)
    client = CycleClient(job(target="lookup.example"))
    monkeypatch.setattr(cli, "execute_trace", lambda *args: pytest.fail("Invalid job executed"))
    assert not cli.run_cycle(client, frozenset())
    assert len(client.calls) == 2
    assert capsys.readouterr().err == "host_observer: invalid_job\n"


def test_once_mode_is_complete_cycle_and_no_sleep(monkeypatch):
    mock_capture(monkeypatch)
    client = CycleClient(job())
    monkeypatch.setattr(cli.sys, "platform", "linux")
    monkeypatch.setenv("HOST_OBSERVER_TOKEN", TOKEN)
    monkeypatch.setattr(cli, "ApiClient", lambda *args: client)
    monkeypatch.setattr(cli.time, "sleep", lambda *args: pytest.fail("Once mode slept"))
    assert cli.main(["--base-url", "https://observer.example", "--host-id", HOST, "--once"]) == 0
    assert len(client.calls) == 3


def test_normal_mode_reports_polls_results_without_overlapping(monkeypatch):
    mock_capture(monkeypatch)
    client = CycleClient(job())
    monkeypatch.setattr(cli.sys, "platform", "linux")
    monkeypatch.setenv("HOST_OBSERVER_TOKEN", TOKEN)
    monkeypatch.setattr(cli, "ApiClient", lambda *args: client)

    class ImmediateWorker:
        def collect(self):
            return False

        def submit(self, api, trace_job, targets):
            cli.submit_trace(api, trace_job, targets)

        def close(self):
            pass

    monkeypatch.setattr(cli, "TraceWorker", ImmediateWorker)
    sleeps = []
    clock = [0.0]

    def sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds
        if len(sleeps) == 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(cli.time, "sleep", sleep)
    monkeypatch.setattr(cli.time, "monotonic", lambda: clock[0])
    assert cli.main(["--base-url", "https://observer.example", "--host-id", HOST]) == 130
    assert len(client.calls) == 6
    assert sleeps == [10, 10]


@pytest.mark.parametrize(
    "extra",
    [
        ["--token", TOKEN],
        ["--interval", "9"],
        ["--interval", "nan"],
        ["--trace-target", "lookup.example"],
        ["--trace-target", "192.0.2.0/24"],
        ["--base", "https://private.example/secret"],
    ],
)
def test_cli_invalid_arguments_never_echo_secrets(capsys, extra):
    assert cli.main(["--base-url", "https://observer.example", "--host-id", HOST, *extra]) == 1
    captured = capsys.readouterr()
    assert captured.err == "host_observer: invalid_arguments\n"
    assert captured.out == ""


def test_cli_local_literal_allowlist_and_default_interval():
    args = cli.parse_args(
        [
            "--base-url",
            "https://observer.example",
            "--host-id",
            HOST,
            "--trace-target",
            "192.0.2.99",
            "--trace-target",
            "2001:0db8::99",
        ]
    )
    assert args.interval == 10
    assert args.trace_targets == frozenset({"192.0.2.99", "2001:db8::99"})


def test_active_trace_worker_keeps_reports_and_prevents_second_job(monkeypatch):
    mock_capture(monkeypatch)
    entered, release = Event(), Event()
    first, queued = job(), job(id="956e750e-0808-4019-9cdd-f54d0e72513b", status="queued")

    class QueueClient(CycleClient):
        def request(self, method, suffix, payload=None):
            value = super().request(method, suffix, payload)
            if suffix == "/jobs":
                value = {
                    "job": {**self.trace_job, "status": "running"} if self.trace_job else None,
                    "peer_targets": [PEER],
                }
                self.trace_job = None  # Model the destructive claim, not a static response.
            elif suffix == "/jobs?claim=false":
                value = {"job": None, "peer_targets": [PEER]}
            return value

    client = QueueClient(first)
    probes = []

    def probe(targets, rotation):
        probes.append(targets)
        return [cli.unknown_peer(target) for target in targets]

    monkeypatch.setattr(cli, "probe_peers", probe)
    real_execute = cli.execute_trace

    def execute(trace_job, targets):
        entered.set()
        assert release.wait(timeout=3)
        return real_execute(trace_job, targets)

    monkeypatch.setattr(cli, "execute_trace", execute)
    worker = cli.TraceWorker()
    try:
        assert cli.run_cycle(client, frozenset(), worker)
        assert entered.wait(timeout=3)
        client.trace_job = queued
        assert worker.collect()
        assert cli.run_cycle(client, frozenset(), worker)
        assert client.trace_job == queued  # Busy polling must not claim and discard it.
        assert [suffix for _, suffix, _ in client.calls] == ["/jobs", "/reports", "/jobs?claim=false", "/reports"]
        assert probes == [[PEER], [PEER]]  # Peer admission/probing is not held behind the trace.
        assert client.calls[-1][2]["peer_probes"][0]["target_host_id"] == PEER["target_host_id"]
        with pytest.raises(cli.ObserverError, match="trace_busy"):
            worker.submit(client, queued, frozenset())
        release.set()
        worker.future.result(timeout=3)
        assert not worker.collect()
        assert cli.run_cycle(client, frozenset(), worker)
        assert client.trace_job is None  # The queued trace is claimed once capacity is free.
    finally:
        release.set()
        worker.close()
    results = [
        (suffix, payload) for method, suffix, payload in client.calls if method == "POST" and suffix.endswith("/result")
    ]
    assert [suffix for suffix, _ in results] == [
        "/jobs/" + first["id"] + "/result",
        "/jobs/" + queued["id"] + "/result",
    ]
    assert all(payload["error"] == "local_target_denied" for _, payload in results)


def test_failed_trace_submission_is_safely_collected(monkeypatch, capsys):
    mock_capture(monkeypatch)
    worker = cli.TraceWorker()
    monkeypatch.setattr(cli, "submit_trace", lambda *args: (_ for _ in ()).throw(cli.ObserverError("http_failed")))
    client = CycleClient()
    try:
        worker.submit(client, job(), frozenset())
        worker.executor.shutdown(wait=True)
        assert not cli.run_cycle(client, frozenset(), worker)
        assert worker.future is None
        assert len(client.calls) == 2
        assert capsys.readouterr().err == "host_observer: http_failed\n"
    finally:
        worker.close()


def test_capture_timestamp_matches_final_counter_sample(monkeypatch):
    mock_capture(monkeypatch)
    clock = [100.0]
    command = cli.run_command

    def delayed_command(*args, **kwargs):
        clock[0] += 4
        return command(*args, **kwargs)

    monkeypatch.setattr(cli, "run_command", delayed_command)
    monkeypatch.setattr(cli.time, "time", lambda: clock[0])
    report = cli.capture_report()
    # Seven passive commands (the six tables plus the lldpcli detailed view) precede the counters.
    assert report["captured_at"] == 128.0


def test_ipv6_route_selection_and_trace_family(monkeypatch):
    commands = []

    def command(argv, timeout=cli.COMMAND_TIMEOUT):
        commands.append(argv)
        return b'[{"dev":"eth6","gateway":"fe80::1"}]' if argv[0] == "ip" else b"1 2001:db8::99 0.5 ms\n"

    monkeypatch.setattr(cli, "run_command", command)
    result = cli.execute_trace(job(target="2001:db8::99"), {"2001:db8::99"})
    assert commands[0] == ["ip", "-j", "-6", "route", "get", "2001:db8::99"]
    assert commands[1][-2:] == ["-6", "2001:db8::99"]
    assert result["source_interface"] == "eth6" and result["next_hop"] == "fe80::1"
    assert result["reached"]


@pytest.mark.parametrize(
    "target",
    [
        {**PEER, "address": "lookup.example"},
        {**PEER, "address": "192.0.2.0/24"},
        {**PEER, "address": "0.0.0.0"},
        {**PEER, "address": "224.0.0.1"},
        {**PEER, "address": "fe80::1"},
        {**PEER, "address": "fe80::1%eth0"},
        {**PEER, "address": "127.0.0.1"},
        {**PEER, "address": "::1"},
        {**PEER, "address": "255.255.255.255"},
        {**PEER, "port": 0},
        {**PEER, "port": 65536},
        {**PEER, "port": True},
        {**PEER, "port": "9100"},
        {**PEER, "target_host_id": "host/other"},
        {**PEER, "target_host_id": "compute:" + "a" * 254},
        {**PEER, "credentials": "secret"},
    ],
)
def test_peer_admission_rejects_dns_scans_injection_and_bounds(target):
    with pytest.raises(cli.ObserverError, match="^invalid_peer_targets$"):
        cli.validate_peer_targets([target])


def test_peer_admission_cardinality_identity_and_ipv6():
    with pytest.raises(cli.ObserverError, match="invalid_peer_targets"):
        cli.validate_peer_targets([PEER] * 65)
    with pytest.raises(cli.ObserverError, match="invalid_peer_targets"):
        cli.validate_peer_targets([PEER, PEER])
    longest = {**PEER, "target_host_id": "controller:" + "a" * 253, "address": "2001:0db8::99"}
    result = cli.validate_peer_targets([longest])
    assert result == [{**longest, "address": "2001:db8::99"}]
    client = cli.ApiClient("https://observer.example", "controller:" + "a" * 253, TOKEN)
    assert client.path.endswith("controller%3A" + "a" * 253)


def test_peer_success_and_refusal_real_numeric_loopback_without_dns(monkeypatch):
    monkeypatch.setattr(cli.socket, "getaddrinfo", lambda *args, **kwargs: pytest.fail("Peer performed DNS"))
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        # Tests call the low-level probe with loopback; operator admission itself
        # rejects loopback. No remote sockets or payload are exercised here.
        target = {**PEER, "address": "127.0.0.1", "port": port}
        result = cli.probe_peer(target, cli.time.monotonic() + 8)
        assert result["status"] == "up" and result["error"] is None
        assert result["latency_ms"] >= 0
        connection, _ = listener.accept()
        with connection:
            connection.settimeout(1)
            assert connection.recv(1) == b""  # Collector closed without payload.
    refused = cli.probe_peer(target, cli.time.monotonic() + 8)
    assert refused["status"] == "down" and refused["error"] == "connection_refused"
    assert refused["latency_ms"] is None


@pytest.mark.parametrize(
    "failure,status,error",
    [
        (TimeoutError("private"), "down", "timeout"),
        (OSError(errno.ENETUNREACH, "private"), "down", "network_unreachable"),
        (OSError(errno.EHOSTUNREACH, "private"), "down", "network_unreachable"),
        (OSError(errno.EMFILE, "private"), "unknown", "probe_error"),
    ],
)
def test_peer_socket_failures_are_truthful_bounded_and_safe(monkeypatch, failure, status, error):
    sockets = []

    class Connection:
        def __init__(self, family, kind):
            self.family, self.kind = family, kind
            sockets.append(self)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.closed = True

        def settimeout(self, seconds):
            self.timeout = seconds

        def connect(self, address):
            self.address = address
            raise failure

    monkeypatch.setattr(cli.socket, "socket", Connection)
    monkeypatch.setattr(cli.socket, "getaddrinfo", lambda *args: pytest.fail("DNS requested"))
    result = cli.probe_peer(PEER, cli.time.monotonic() + 8)
    assert result["status"] == status and result["error"] == error
    assert result["latency_ms"] is None and "private" not in json.dumps(result)
    assert sockets[0].family == socket.AF_INET and sockets[0].kind == socket.SOCK_STREAM
    assert sockets[0].address == ("192.0.2.2", 9100)
    assert 0 < sockets[0].timeout <= 3 and sockets[0].closed


def test_peer_deadline_unattempted_is_unknown_and_opens_no_socket(monkeypatch):
    monkeypatch.setattr(cli.socket, "socket", lambda *args: pytest.fail("Expired work opened a socket"))
    result = cli.probe_peer(PEER, cli.time.monotonic() - 1)
    assert result["status"] == "unknown" and result["error"] == "source_unavailable"
    assert result["latency_ms"] is None


def test_peer_batch_has_eight_workers_one_deadline_and_rotates(monkeypatch):
    clock = [100.0]
    attempted = []
    pools = []
    monkeypatch.setattr(cli.time, "monotonic", lambda: clock[0])

    class InlineExecutor:
        def __init__(self, max_workers, thread_name_prefix):
            pools.append(max_workers)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def submit(self, function, target, deadline):
            value = function(target, deadline)
            return SimpleNamespace(result=lambda: value)

    def fake_probe(target, deadline):
        if clock[0] >= deadline:
            return cli.unknown_peer(target)
        attempted.append(target["target_host_id"])
        clock[0] += min(3.0, deadline - clock[0])
        return {**target, "status": "down", "error": "timeout", "checked_at": cli.time.time(), "latency_ms": None}

    monkeypatch.setattr(cli, "ThreadPoolExecutor", InlineExecutor)
    monkeypatch.setattr(cli, "probe_peer", fake_probe)
    targets = [{**PEER, "target_host_id": f"compute:node-{index}"} for index in range(64)]
    result = cli.probe_peers(targets, rotation=8)
    assert pools == [8] and clock[0] == 108
    assert attempted == ["compute:node-8", "compute:node-9", "compute:node-10"]
    assert len(result) == 64 and all(row["status"] == "unknown" for row in result[3:])


def test_peer_cache_failure_is_bounded_unknown_never_reprobed(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(cli.time, "monotonic", lambda: clock[0])
    cache = cli.PeerTargetCache()
    assert cache.unavailable() == []
    cache.update([PEER])
    clock[0] = 119
    result = cache.unavailable()
    assert result[0]["status"] == "unknown" and result[0]["error"] == "source_unavailable"
    assert result[0]["latency_ms"] is None
    clock[0] = 121
    assert cache.unavailable() == [] and cache.targets == []


def test_cycle_probes_finish_before_passive_counter_capture(monkeypatch):
    mock_capture(monkeypatch)
    clock = [100.0]
    order = []
    monkeypatch.setattr(cli.time, "time", lambda: clock[0])
    capture = cli.capture_report

    def delayed_probe(targets, rotation):
        order.append("probe")
        # Second worker batch and deadline-queued unknowns finish at +8, the
        # previously broken case when checked_at exceeded captured_at+5.
        clock[0] += 8
        return [cli.unknown_peer(target) for target in targets]

    def captured():
        order.append("capture")
        return capture()

    class Client(CycleClient):
        def request(self, method, suffix, payload=None):
            value = super().request(method, suffix, payload)
            return {"job": None, "peer_targets": [PEER]} if suffix == "/jobs" else value

    monkeypatch.setattr(cli, "probe_peers", delayed_probe)
    monkeypatch.setattr(cli, "capture_report", captured)
    client = Client()
    assert cli.run_cycle(client, frozenset())
    report = client.calls[1][2]
    assert order == ["probe", "capture"]
    assert report["captured_at"] == 108
    assert report["peer_probes"][0]["checked_at"] <= report["captured_at"]
    assert report["sources"]["peer_probes"] == "error"


def test_peer_api_failure_reports_cached_unknown_then_empty_error(monkeypatch, capsys):
    mock_capture(monkeypatch)
    clock = [100.0]
    monkeypatch.setattr(cli.time, "monotonic", lambda: clock[0])
    cache = cli.PeerTargetCache()
    cache.update([PEER])
    monkeypatch.setattr(cli, "probe_peers", lambda *args: pytest.fail("API failure actively probed cached admission"))

    class Client(CycleClient):
        def request(self, method, suffix, payload=None):
            self.calls.append((method, suffix, payload))
            if suffix == "/jobs":
                raise cli.ObserverError("http_failed")
            return {"accepted": True}

    client = Client()
    assert not cli.run_cycle(client, frozenset(), peer_cache=cache)
    report = client.calls[-1][2]
    assert report["peer_probes"][0]["error"] == "source_unavailable"
    assert report["sources"]["peer_probes"] == "error"
    clock[0] = 121
    assert not cli.run_cycle(client, frozenset(), peer_cache=cache)
    assert client.calls[-1][2]["peer_probes"] == []
    assert client.calls[-1][2]["sources"]["peer_probes"] == "error"
    assert capsys.readouterr().err == "host_observer: http_failed\nhost_observer: http_failed\n"


def test_missing_interfaces_remove_dangling_evidence_and_mark_sources(monkeypatch):
    mock_capture(
        monkeypatch,
        faults={
            ("ip", "-j", "link", "show"): "command_failed",
            ("ip", "-j", "address", "show"): "command_failed",
        },
    )
    report = cli.capture_report()
    assert report["interfaces"] == []
    for source in ("neighbors", "routes", "lldp"):
        assert report[source] == [] and report["sources"][source] == "error"


def test_busy_compute_keeps_physical_nics_and_counts_omitted_vm_ports(monkeypatch, tmp_path):
    from app.models.infrastructure_topology import Observation

    mock_capture(monkeypatch)
    command = cli.run_command
    (tmp_path / "class/net/eth0/device").mkdir(parents=True)
    links = [{**LINK, "ifname": f"tap{index}"} for index in range(70)] + [{**LINK, "ifname": "eth0"}]

    def busy(argv, timeout=cli.COMMAND_TIMEOUT):
        if argv[:3] in (["ip", "-j", "link"], ["ip", "-j", "address"]):
            return json_bytes(links)
        if argv[:3] == ["ip", "-j", "neigh"]:
            return json_bytes([NEIGHBOR, {**NEIGHBOR, "dev": "tap69"}])
        return command(argv, timeout)

    monkeypatch.setattr(cli, "run_command", busy)
    report = cli.capture_report(sys_root=tmp_path)
    names = [item["name"] for item in report["interfaces"]]
    assert len(names) == 64 and names[0] == "eth0" and "tap69" not in names
    assert report["interfaces_omitted"] == 7 and report["evidence_omitted"] == 1
    # An omitted interface is counted coverage, not a corrupted neighbour source.
    assert report["sources"]["addresses"] == "measured" and report["sources"]["neighbors"] == "measured"
    assert [item["interface"] for item in report["neighbors"]] == ["eth0"]
    Observation.model_validate({**report, "peer_probes": []})


def test_budget_limited_peer_is_unknown_not_a_measured_timeout(monkeypatch):
    monkeypatch.setattr(cli.socket, "socket", lambda *args: pytest.fail("Short-budget work opened a socket"))
    result = cli.probe_peer(PEER, cli.time.monotonic() + cli.PEER_TIMEOUT - 0.5)
    assert result["status"] == "unknown" and result["error"] == "source_unavailable"
    assert result["latency_ms"] is None


def test_trace_error_cannot_claim_reached_target(monkeypatch):
    def command(argv, timeout=cli.COMMAND_TIMEOUT):
        if argv[0] == "ip":
            return b'[{"dev":"eth0"}]'
        raise cli.ObserverError("command_failed", b"1 192.0.2.99 0.1 ms\n")

    monkeypatch.setattr(cli, "run_command", command)
    result = cli.execute_trace(job(), {"192.0.2.99"})
    assert result["status"] == "error" and not result["reached"]


def test_job_rejects_private_redis_claim_fields():
    with pytest.raises(cli.ObserverError, match="invalid_job"):
        cli.validate_job({**job(), "result": None, "claimed_at": cli.time.time()})


def test_report_sample_fence_handles_slow_then_fast_peer_cycle(monkeypatch):
    clock = [110.0]
    sleeps = []
    cache = cli.PeerTargetCache()
    cache.last_sample_at = 108.0
    monkeypatch.setattr(cli.time, "monotonic", lambda: clock[0])

    def sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(cli.time, "sleep", sleep)
    cache.await_sample_slot()
    assert sleeps == [3.0] and clock[0] == 113.0
    cache.await_sample_slot()
    assert sleeps == [3.0]  # No sleep once minimum sample separation is satisfied.


def test_expiring_trace_reserves_submission_and_runs_no_command(monkeypatch):
    now = cli.time.time()
    monkeypatch.setattr(cli, "run_command", lambda *args, **kwargs: pytest.fail("Insufficient lease ran a command"))
    result = cli.execute_trace(job(expires_at=now + 5), {"192.0.2.99"})
    assert result["status"] == "error" and result["error"] == "timeout"
    assert not result["reached"] and result["hops"] == []
    assert result["completed_at"] >= now


def test_trace_short_lease_reduces_whole_command_deadline(monkeypatch):
    now = cli.time.time()
    commands = []

    def command(argv, timeout=cli.COMMAND_TIMEOUT):
        commands.append((argv, timeout))
        return b'[{"dev":"eth0"}]' if argv[0] == "ip" else b"1 *\n"

    monkeypatch.setattr(cli, "run_command", command)
    result = cli.execute_trace(job(expires_at=now + 20), {"192.0.2.99"})
    assert result["status"] == "complete" and not result["reached"]
    assert 0 < commands[1][1] <= 9


def test_collector_payloads_match_actual_backend_models(monkeypatch):
    from app.models.infrastructure_topology import Observation, TraceResult

    mock_capture(monkeypatch)
    client = CycleClient(job())
    assert cli.run_cycle(client, frozenset())
    report = Observation.model_validate(client.calls[1][2])
    result = TraceResult.model_validate(client.calls[2][2])
    assert report.interfaces[0].rx_bytes == 12345
    assert report.sources.peer_probes == "unsupported"
    assert result.status == "unsupported" and result.error == "local_target_denied"


@pytest.fixture
def observer_settings():
    from app.models.infrastructure_topology import HostObserverIdentity

    return SimpleNamespace(
        monitoring_infrastructure_topology_enabled=True,
        monitoring_infrastructure_topology_observers=[HostObserverIdentity(host_id=HOST, token=TOKEN)],
        monitoring_infrastructure_topology_trace_targets=["192.0.2.99"],
        monitoring_infrastructure_topology_retention_seconds=3600,
        monitoring_infrastructure_topology_peer_targets=[],
        os_auth_url="https://keystone.example/v3",
        os_region_name="RegionOne",
        os_project_name="admin",
    )


@pytest.mark.asyncio
async def test_real_claimed_redis_shape_is_filtered_by_backend_before_collector(observer_settings):
    from app.services import infrastructure_topology as topology
    from app.services.cache import _get_redis

    redis = await _get_redis()
    submitted = await topology.submit_trace(HOST, "192.0.2.99", settings=observer_settings, redis=redis)
    response = await topology.poll_job(HOST, settings=observer_settings, redis=redis)
    claimed = json.loads(await redis.get(topology._keys(HOST, observer_settings)["job"]))
    assert claimed["status"] == "running" and claimed["result"] is None and "claimed_at" in claimed
    assert set(response) == {"job", "peer_targets"}
    assert set(response["job"]) == {"id", "target", "max_hops", "timeout_seconds", "status", "created_at", "expires_at"}
    assert cli.validate_job(response["job"])["id"] == submitted["id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("annotation,failure", [(" !X", None), (" !H", None), ("", "command_failed"), ("", "timeout")])
async def test_actual_unsuccessful_terminal_target_evidence_is_persisted(
    monkeypatch, observer_settings, annotation, failure
):
    from app.models.infrastructure_topology import TraceResult
    from app.services import infrastructure_topology as topology
    from app.services.cache import _get_redis

    redis = await _get_redis()
    submitted = await topology.submit_trace(HOST, "192.0.2.99", settings=observer_settings, redis=redis)
    claimed = (await topology.poll_job(HOST, settings=observer_settings, redis=redis))["job"]
    output = ("1 192.0.2.1 0.25 ms\n2 192.0.2.99 1.23 ms" + annotation + "\n").encode()

    def command(argv, timeout=cli.COMMAND_TIMEOUT):
        if argv[0] == "ip":
            return b'[{"dev":"eth0","gateway":"192.0.2.1"}]'
        if failure is not None:
            raise cli.ObserverError(failure, output)
        return output

    monkeypatch.setattr(cli, "run_command", command)
    result = TraceResult.model_validate(cli.execute_trace(cli.validate_job(claimed), {"192.0.2.99"}))
    assert result.status == ("error" if failure else "complete") and result.reached is False
    assert result.hops[-1].ip == "192.0.2.99" and result.hops[-1].rtt_ms == 1.23
    assert result.error == failure
    assert await topology.finish_trace(HOST, submitted["id"], result, settings=observer_settings, redis=redis) == {
        "accepted": True
    }
    stored = json.loads(await redis.get(topology._keys(HOST, observer_settings)["job"]))
    history = json.loads((await redis.lrange(topology._keys(HOST, observer_settings)["traces"], 0, 0))[0])
    assert stored["result"] == result.model_dump() and stored["status"] == result.status
    assert history == stored


def test_ipv6_peer_numeric_sockaddr_and_no_dns_or_payload(monkeypatch):
    sockets = []

    class Connection:
        def __init__(self, family, kind):
            self.family = family
            sockets.append(self)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def settimeout(self, seconds):
            self.timeout = seconds

        def connect(self, address):
            self.address = address

    monkeypatch.setattr(cli.socket, "socket", Connection)
    monkeypatch.setattr(cli.socket, "getaddrinfo", lambda *args: pytest.fail("DNS requested"))
    target = {**PEER, "address": "2001:db8::2"}
    result = cli.probe_peer(target, cli.time.monotonic() + 8)
    assert result["status"] == "up" and result["error"] is None
    assert sockets[0].family == socket.AF_INET6
    assert sockets[0].address == ("2001:db8::2", 9100, 0, 0)
    assert 0 < sockets[0].timeout <= 3


def test_actual_peer_report_matches_backend_honest_status_model(monkeypatch):
    from app.models.infrastructure_topology import Observation

    mock_capture(monkeypatch)

    class Client(CycleClient):
        def request(self, method, suffix, payload=None):
            value = super().request(method, suffix, payload)
            return {"job": None, "peer_targets": [PEER]} if suffix == "/jobs" else value

    def measure(targets, rotation):
        return [{**targets[0], "status": "up", "checked_at": cli.time.time(), "latency_ms": 1.25, "error": None}]

    monkeypatch.setattr(cli, "probe_peers", measure)
    client = Client()
    assert cli.run_cycle(client, frozenset())
    report = Observation.model_validate(client.calls[1][2])
    assert report.sources.peer_probes == "measured"
    assert report.peer_probes[0].status == "up" and report.peer_probes[0].latency_ms == 1.25


def test_peer_worker_resource_failure_is_unknown_not_peer_down(monkeypatch):
    def unavailable_executor(*args, **kwargs):
        raise RuntimeError("private resource details " + TOKEN)

    monkeypatch.setattr(cli, "ThreadPoolExecutor", unavailable_executor)
    result = cli.probe_peers([PEER])
    assert result[0]["status"] == "unknown" and result[0]["error"] == "source_unavailable"
    assert result[0]["latency_ms"] is None and TOKEN not in json.dumps(result)


def test_unexpected_cli_failure_has_fixed_non_sensitive_diagnostic(monkeypatch, capsys):
    monkeypatch.setattr(cli.sys, "platform", "linux")
    monkeypatch.setenv("HOST_OBSERVER_TOKEN", TOKEN)

    def failed_client(*args):
        raise RuntimeError("https://private.example/ " + TOKEN)

    monkeypatch.setattr(cli, "ApiClient", failed_client)
    assert cli.main(["--base-url", "https://observer.example", "--host-id", HOST, "--once"]) == 1
    captured = capsys.readouterr()
    assert captured.err == "host_observer: observer_failed\n" and captured.out == ""


def test_lldp_management_and_port_metadata_are_passive_only():
    value = json.loads(json.dumps(LLDP))
    chassis = value["lldp"]["interface"][0]["eth0"]["chassis"]["switch-a"]
    chassis["mgmt-ip"] = ["2001:0db8::2", "192.0.2.2"]
    value["lldp"]["interface"][0]["eth0"]["port"]["descr"] = "uplink compute rack"
    neighbor = cli.parse_lldp(value)[0]
    assert neighbor["management_address"] == "192.0.2.2"
    assert neighbor["port_description"] == "uplink compute rack"
    assert set(neighbor) == {
        "interface",
        "chassis_id",
        "port_id",
        "system_name",
        "management_address",
        "port_description",
    }


def flow_snapshot(ts=1000):
    return {
        "collector_id": "boot.config.instance",
        "captured_at": ts,
        "overflow": False,
        "rows": [
            {
                "source_host_id": HOST,
                "target_host_id": "storage:node-b",
                "interface": "eth0",
                "direction": "egress",
                "packets": str(2**64 - 1),
                "bytes": str(2**63 + 1),
            },
        ],
    }


def publish_snapshot(tmp_path, monkeypatch, value):
    path = tmp_path / "snapshot.json"
    path.write_bytes(json_bytes(value))
    path.chmod(0o640)
    original = cli.os.fstat

    def root_stat(fd):
        result = original(fd)
        return SimpleNamespace(st_mode=result.st_mode, st_uid=0, st_nlink=result.st_nlink, st_size=result.st_size)

    monkeypatch.setattr(cli.os, "fstat", root_stat)
    # Parsing fixtures emulate an already qualified directory; ancestry is checked separately.
    monkeypatch.setattr(cli, "flow_snapshot_directory", lambda parent: os.open(parent, os.O_RDONLY | os.O_DIRECTORY))
    return path


def test_restricted_handoff_uint64_roundtrip_and_schema(monkeypatch, tmp_path):
    value = flow_snapshot()
    path = publish_snapshot(tmp_path, monkeypatch, value)
    assert cli.read_flow_snapshot(path, {"eth0"}, now=1000) == value
    with pytest.raises(cli.ObserverError, match="invalid_flow_snapshot"):
        cli.read_flow_snapshot(path, {"eth99"}, now=1000)
    with pytest.raises(cli.ObserverError, match="invalid_flow_snapshot"):
        cli.read_flow_snapshot(path, {"eth0"}, now=1031)


@pytest.mark.parametrize(
    "mutation", ["overflow-type", "uint64", "numeric-counter", "duplicate", "extra-field", "outside-interface"]
)
def test_flow_handoff_rejects_unbounded_or_ambiguous_input(monkeypatch, tmp_path, mutation):
    value = flow_snapshot()
    if mutation == "overflow-type":
        value["overflow"] = 1
    elif mutation == "uint64":
        value["rows"][0]["packets"] = str(2**64)
    elif mutation == "numeric-counter":
        value["rows"][0]["packets"] = 2**63
    elif mutation == "duplicate":
        value["rows"] *= 2
    elif mutation == "extra-field":
        value["payload"] = "never accepted"
    else:
        value["rows"][0]["interface"] = "eth99"
    path = publish_snapshot(tmp_path, monkeypatch, value)
    with pytest.raises(cli.ObserverError, match="invalid_flow_snapshot"):
        cli.read_flow_snapshot(path, {"eth0"}, now=1000)


def test_handoff_requires_root_owned_readonly_group_file_no_symlink_or_fifo(monkeypatch, tmp_path):
    path = publish_snapshot(tmp_path, monkeypatch, flow_snapshot())
    for mode in (0o440, 0o600, 0o644, 0o660, 0o666):
        path.chmod(mode)
        with pytest.raises(cli.ObserverError, match="invalid_flow_snapshot"):
            cli.read_flow_snapshot(path, {"eth0"}, now=1000)
    path.chmod(0o640)
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(cli.ObserverError, match="invalid_flow_snapshot"):
        cli.read_flow_snapshot(link, {"eth0"}, now=1000)
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo, 0o640)
    with pytest.raises(cli.ObserverError, match="invalid_flow_snapshot"):
        cli.read_flow_snapshot(fifo, {"eth0"}, now=1000)
    hardlink = tmp_path / "hardlink"
    os.link(path, hardlink)
    with pytest.raises(cli.ObserverError, match="invalid_flow_snapshot"):
        cli.read_flow_snapshot(path, {"eth0"}, now=1000)
    hardlink.unlink()
    mode = path.stat().st_mode
    monkeypatch.setattr(cli.os, "fstat", lambda fd: SimpleNamespace(st_mode=mode, st_uid=1000))
    with pytest.raises(cli.ObserverError, match="invalid_flow_snapshot"):
        cli.read_flow_snapshot(path, {"eth0"}, now=1000)


def test_handoff_rejects_writable_ancestry_even_for_an_otherwise_valid_snapshot(tmp_path):
    path = tmp_path / "snapshot.json"
    path.write_bytes(json_bytes(flow_snapshot()))
    path.chmod(0o640)
    tmp_path.chmod(0o777)
    with pytest.raises(cli.ObserverError, match="invalid_flow_snapshot"):
        cli.read_flow_snapshot(path, {"eth0"}, now=1000)


def test_configured_flow_failure_keeps_host_evidence_and_source_error(monkeypatch):
    mock_capture(monkeypatch)
    report = cli.capture_report(flow_snapshot_file=Path("/missing/snapshot.json"))
    assert report["sources"]["flows"] == "error" and "flows" not in report
    assert report["interfaces"][0]["rx_bytes"] == 12345


@pytest.mark.parametrize(
    "identity",
    [
        {"ifindex": None},
        {"mac": None},
        {"mac": "invalid"},
        {"mac": "00:00:00:00:00:00"},
        {"mac": "01:00:00:00:00:01"},
    ],
)
def test_flow_handoff_without_stable_interface_identity_preserves_host_evidence(monkeypatch, tmp_path, identity):
    from app.models.infrastructure_topology import Observation

    mock_capture(monkeypatch)
    monkeypatch.setattr(cli, "physical_interface", lambda *args: True)
    parse_interfaces = cli.parse_interfaces

    def parse(value, **kwargs):
        interfaces = parse_interfaces(value, **kwargs)
        interfaces["eth0"].update(identity)
        return interfaces

    monkeypatch.setattr(cli, "parse_interfaces", parse)
    path = publish_snapshot(tmp_path, monkeypatch, flow_snapshot(cli.time.time()))
    report = cli.capture_report(flow_snapshot_file=path)
    assert report["sources"]["flows"] == "error" and "flows" not in report
    assert report["interfaces"][0]["rx_bytes"] == 12345
    assert report["interfaces"][0].items() >= identity.items()
    assert report["neighbors"] == cli.parse_neighbors([NEIGHBOR])
    assert report["routes"] == cli.parse_routes([ROUTE, {"dev": "eth0", "dst": "2001:db8::/64"}])
    assert report["lldp"] == cli.parse_lldp(LLDP)
    assert all(state == "measured" for source, state in report["sources"].items() if source != "flows")
    Observation.model_validate(report)


def test_configured_flow_handoff_matches_backend_observation(monkeypatch, tmp_path):
    from app.models.infrastructure_topology import Observation

    mock_capture(monkeypatch)
    monkeypatch.setattr(cli, "physical_interface", lambda *args: True)
    path = publish_snapshot(tmp_path, monkeypatch, flow_snapshot(cli.time.time()))
    report = cli.capture_report(flow_snapshot_file=path)
    parsed = Observation.model_validate(report)
    assert parsed.sources.flows == "measured" and parsed.flows.rows[0].packets == str(2**64 - 1)
    assert (
        cli.parse_args(
            ["--base-url", "https://example.test", "--host-id", HOST, "--flow-snapshot-file", str(path)]
        ).flow_snapshot_file
        == path
    )


def test_physical_interface_qualification_rejects_virtual_master_alias_and_unknown(tmp_path):
    sys_root = tmp_path / "sys"
    device = sys_root / "devices/pci0000/ethernet"
    device.mkdir(parents=True)
    path = sys_root / "class/net/enp2s0"
    path.mkdir(parents=True)
    (path / "device").symlink_to(device)
    for name, value in (("type", "1"), ("ifindex", "2"), ("iflink", "2")):
        (path / name).write_text(value)
    assert cli.physical_interface("enp2s0", sys_root) is True
    (path / "iflink").write_text("3")
    assert cli.physical_interface("enp2s0", sys_root) is False
    (path / "iflink").write_text("2")
    for master in ("bonding", "bridge"):
        (path / master).mkdir()
        assert cli.physical_interface("enp2s0", sys_root) is False
        (path / master).rmdir()
    (path / "type").unlink()
    assert cli.physical_interface("enp2s0", sys_root) is None
    virtual = sys_root / "class/net/bond0"
    virtual.mkdir()
    assert cli.physical_interface("bond0", sys_root) is False
    assert cli.physical_interface("missing", sys_root) is None


def test_link_facts_mtu_master_and_speed(tmp_path):
    rows = cli.parse_interfaces(
        [
            {"ifname": "eth0", "ifindex": 2, "mtu": 9000, "master": "bond0", "operstate": "UP"},
            {"ifname": "bond0", "ifindex": 3, "mtu": 70000, "master": "bad name!", "operstate": "UP"},
        ]
    )
    assert (rows["eth0"]["mtu"], rows["eth0"]["master"]) == (9000, "bond0")
    assert (rows["bond0"]["mtu"], rows["bond0"]["master"]) == (None, None)
    net = tmp_path / "class/net"
    (net / "eth0").mkdir(parents=True)
    (net / "eth0/speed").write_text("25000\n")
    (net / "eth1").mkdir()
    (net / "eth1/speed").write_text("-1\n")
    assert cli.link_speed("eth0", tmp_path) == 25000
    assert cli.link_speed("eth1", tmp_path) is None
    assert cli.link_speed("missing", tmp_path) is None


# --- 802.1 VLAN TLVs (Port VLAN ID, VLAN Name) from the LLDP neighbour --------------------


def lldp_tlv(kind, body):
    return ((kind << 9) | len(body)).to_bytes(2, "big") + body


def lldp_frame(*, pvid=7, names=((7, b"servers"), (30, b"")), system=b"switch-a", port=b"Ethernet1"):
    """A documentation-only LLDPDU as systemd-networkd stores it (Ethernet header + TLVs)."""
    frame = bytes.fromhex("0180c200000e") + bytes.fromhex("020000000100") + b"\x88\xcc"
    frame += lldp_tlv(1, b"\x04" + bytes.fromhex("020000000100"))
    frame += lldp_tlv(2, b"\x05" + port)
    frame += lldp_tlv(3, (120).to_bytes(2, "big"))
    frame += lldp_tlv(5, system)
    frame += lldp_tlv(8, b"\x05\x01" + bytes([192, 0, 2, 2]) + b"\x02" + (1).to_bytes(4, "big") + b"\x00")
    frame += lldp_tlv(4, b"uplink compute rack")
    if pvid is not None:
        frame += lldp_tlv(127, b"\x00\x80\xc2\x01" + pvid.to_bytes(2, "big"))
    for number, name in names:
        frame += lldp_tlv(127, b"\x00\x80\xc2\x03" + number.to_bytes(2, "big") + bytes([len(name)]) + name)
    frame += lldp_tlv(127, b"\x00\x12\x0f\x04" + (9216).to_bytes(2, "big"))  # 802.3 TLVs are ignored.
    return frame + lldp_tlv(0, b"")


def networkd_file(*frames):
    return b"".join(len(frame).to_bytes(8, "little") + frame for frame in frames)


def detailed(vlan):
    value = json.loads(json.dumps(LLDP))
    value["lldp"]["interface"][0]["eth0"]["vlan"] = vlan
    return value


def test_lldpcli_detail_rows_add_advertised_pvid_and_vlan_names(monkeypatch):
    from app.models.infrastructure_topology import Observation

    rows = [{"vlan-id": "7", "pvid": "yes", "value": "servers"}, {"vlan-id": "30", "pvid": "no", "value": "storage"}]
    mock_capture(monkeypatch, faults={"details": detailed(rows)})
    report = cli.capture_report()
    assert report["lldp"][0]["pvid"] == 7
    assert report["lldp"][0]["vlans"] == [{"id": 7, "name": "servers"}, {"id": 30, "name": "storage"}]
    assert "vlans_truncated" not in report["lldp"][0]
    parsed = Observation.model_validate(report).lldp[0]
    assert parsed.pvid == 7 and [(row.id, row.name) for row in parsed.vlans] == [(7, "servers"), (30, "storage")]


@pytest.mark.parametrize(
    "vlan,expected",
    [
        ({"vlan-id": "20", "pvid": "yes"}, {"pvid": 20}),  # Port VLAN ID TLV only.
        ({"vlan-id": "20", "value": "storage"}, {"vlans": [{"id": 20, "name": "storage"}]}),
        ({"vlan-id": "0", "pvid": "yes"}, {}),  # 0 means "no port VLAN id".
        ({"vlan-id": "5000", "pvid": "yes"}, {}),
        (None, {}),
    ],
)
def test_lldpcli_vlan_shapes_never_invent_a_vlan(vlan, expected):
    neighbor = cli.parse_lldp(detailed(vlan) if vlan is not None else LLDP, vlans=True)[0]
    assert {key: neighbor[key] for key in ("pvid", "vlans", "vlans_truncated") if key in neighbor} == expected


def test_lldpcli_detail_failure_keeps_neighbours_without_vlan_evidence(monkeypatch):
    mock_capture(monkeypatch, faults={("lldpcli", "-f", "json", "show", "neighbors", "details"): "timeout"})
    report = cli.capture_report()
    assert report["sources"]["lldp"] == "measured" and report["lldp"] == cli.parse_lldp(LLDP)
    many = [{"vlan-id": str(number), "value": f"v{number}"} for number in range(1, 80)]
    neighbor = cli.parse_lldp(detailed(many), vlans=True)[0]
    assert len(neighbor["vlans"]) == cli.MAX_LLDP_VLANS and neighbor["vlans_truncated"] is True


def test_stored_lldp_frame_decodes_identity_pvid_and_vlan_names():
    neighbor = cli.parse_lldp_frame(lldp_frame())
    assert neighbor == {
        "chassis_id": "02:00:00:00:01:00",
        "port_id": "Ethernet1",
        "system_name": "switch-a",
        "management_address": "192.0.2.2",
        "port_description": "uplink compute rack",
        "pvid": 7,
        "vlans": [{"id": 7, "name": "servers"}, {"id": 30, "name": None}],
    }
    plain = cli.parse_lldp_frame(lldp_frame(pvid=None, names=()))
    assert "pvid" not in plain and "vlans" not in plain
    assert "pvid" not in cli.parse_lldp_frame(lldp_frame(pvid=0, names=()))
    for broken in (b"", lldp_frame()[:40], b"\x00" * 14 + lldp_frame()[14:], lldp_frame()[:14] + lldp_tlv(0, b"")):
        with pytest.raises(cli.ObserverError, match="invalid_source"):
            cli.parse_lldp_frame(broken)


def networkd(tmp_path, data, index=2):
    directory = tmp_path / "systemd/netif/lldp"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / str(index)).write_bytes(data)
    return tmp_path


def test_networkd_neighbours_are_used_only_when_lldpcli_is_missing(monkeypatch, tmp_path):
    from app.models.infrastructure_topology import Observation

    run_root = networkd(tmp_path, networkd_file(lldp_frame()))
    missing = {("lldpcli", "-f", "json", "show", "neighbors"): "command_missing"}
    commands = mock_capture(monkeypatch, faults={**missing, "networkd": b"active\n"})
    report = cli.capture_report(run_root=run_root)
    assert report["sources"]["lldp"] == "measured"
    assert report["lldp"] == [
        {
            "interface": "eth0",
            "chassis_id": "02:00:00:00:01:00",
            "port_id": "Ethernet1",
            "system_name": "switch-a",
            "management_address": "192.0.2.2",
            "port_description": "uplink compute rack",
            "pvid": 7,
            "vlans": [{"id": 7, "name": "servers"}, {"id": 30, "name": None}],
        }
    ]
    assert Observation.model_validate(report).lldp[0].pvid == 7
    assert ["systemctl", "is-active", "systemd-networkd.service"] in commands
    # An installed lldpcli stays the only LLDP source; the stored frames are not read at all.
    commands = mock_capture(monkeypatch, faults={"networkd": b"active\n"})
    report = cli.capture_report(run_root=run_root)
    assert report["lldp"] == cli.parse_lldp(LLDP) and all(command[0] != "systemctl" for command in commands)


@pytest.mark.parametrize("active", [b"inactive\n", None])
def test_stopped_networkd_frames_are_unsupported_not_stale_evidence(monkeypatch, tmp_path, active):
    run_root = networkd(tmp_path, networkd_file(lldp_frame()))
    faults = {("lldpcli", "-f", "json", "show", "neighbors"): "command_missing"}
    if active is not None:
        faults["networkd"] = active
    mock_capture(monkeypatch, faults=faults)
    report = cli.capture_report(run_root=run_root)
    assert report["sources"]["lldp"] == "unsupported" and report["lldp"] == []
    # No state directory at all is the same answer, without asking systemd.
    assert cli.networkd_lldp({"eth0": {"ifindex": 2}}, tmp_path / "absent") == (None, "unsupported")


@pytest.mark.parametrize(
    "data",
    [
        networkd_file(lldp_frame())[:-3],  # Truncated record.
        (5000).to_bytes(8, "little") + b"\x00" * 16,  # Length beyond the file.
        networkd_file(lldp_frame()[:20]),  # Not an LLDPDU.
    ],
)
def test_malformed_networkd_state_is_a_source_error(monkeypatch, tmp_path, data):
    run_root = networkd(tmp_path, data)
    monkeypatch.setattr(cli, "run_command", lambda argv, timeout=cli.COMMAND_TIMEOUT: b"active\n")
    assert cli.networkd_lldp({"eth0": {"ifindex": 2}}, run_root) == (None, "error")
    # Files of interfaces that are not reported, and interfaces without a file, are simply skipped.
    assert cli.networkd_lldp({"eth9": {"ifindex": 9}, "eth1": {"ifindex": None}}, run_root) == ([], "measured")


def test_backend_rejects_out_of_range_or_duplicate_advertised_vlans():
    from pydantic import ValidationError

    from app.models.infrastructure_topology import Lldp

    base = {"interface": "eth0", "chassis_id": "02:00:00:00:01:00", "port_id": "Ethernet1"}
    assert Lldp(**base).pvid is None and Lldp(**base).vlans == []
    for bad in ({"pvid": 0}, {"pvid": 4095}, {"vlans": [{"id": 7}, {"id": 7}]}, {"vlans": [{"id": 5000}]}):
        with pytest.raises(ValidationError):
            Lldp(**base, **bad)
