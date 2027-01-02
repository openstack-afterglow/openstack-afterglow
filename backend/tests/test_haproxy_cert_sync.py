"""Operator HAProxy certificate sync: lineage validation and the hitless runtime swap."""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from tests.python_script import python_head

_TOOL = Path(__file__).resolve().parents[2] / "deploy/kolla/operator/afterglow_kolla_operator/haproxy_cert_sync.py"
_NOW = dt.datetime(2026, 12, 14, tzinfo=dt.UTC)


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("haproxy_cert_sync", _TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop(spec.name, None)


def _name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _issue(sans, *, days=60, serial=0x062CD2, start=None):
    ca_key = ec.generate_private_key(ec.SECP256R1())
    start = start or _NOW - dt.timedelta(days=1)
    ca = (
        x509.CertificateBuilder()
        .subject_name(_name("Test CA"))
        .issuer_name(_name("Test CA"))
        .public_key(ca_key.public_key())
        .serial_number(1)
        .not_valid_before(start)
        .not_valid_after(start + dt.timedelta(days=365))
        .sign(ca_key, hashes.SHA256())
    )
    key = ec.generate_private_key(ec.SECP256R1())
    leaf = (
        x509.CertificateBuilder()
        .subject_name(_name(sans[0]))
        .issuer_name(ca.subject)
        .public_key(key.public_key())
        .serial_number(serial)
        .not_valid_before(start)
        .not_valid_after(start + dt.timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(s) for s in sans]), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    fullchain = leaf.public_bytes(pem) + ca.public_bytes(pem)
    key_pem = key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return fullchain, key_pem


_REQUIRED = ["dmslab.re.kr", "cloud.dmslab.re.kr", "palimpsest.dmslab.re.kr"]


def test_bundle_is_chain_then_key_with_leaf_serial(tool):
    fullchain, key = _issue(["*.dmslab.re.kr", "dmslab.re.kr"])
    lineage = tool.load_lineage(fullchain, key, _REQUIRED, dt.timedelta(days=14), _NOW)
    certs = x509.load_pem_x509_certificates(lineage.bundle.encode())
    assert [c.subject for c in certs] == [_name("*.dmslab.re.kr"), _name("Test CA")]
    assert "PRIVATE KEY-----" in lineage.bundle.split("-----END CERTIFICATE-----")[-1]
    assert lineage.serial == "62CD2"
    assert tool.bundle_serial(lineage.bundle) == "62CD2"


@pytest.mark.parametrize(
    ("sans", "message"),
    [
        (["*.dmslab.re.kr"], "dmslab.re.kr"),  # a wildcard never covers the apex
        (["dmslab.re.kr", "*.re.kr"], "cloud.dmslab.re.kr"),
        (["dmslab.re.kr", "*.cloud.dmslab.re.kr"], "cloud.dmslab.re.kr"),
    ],
)
def test_refuses_certificates_missing_a_served_name(tool, sans, message):
    fullchain, key = _issue(sans)
    with pytest.raises(tool.SyncError, match=message):
        tool.load_lineage(fullchain, key, _REQUIRED, dt.timedelta(days=14), _NOW)


def test_refuses_a_key_from_another_certificate(tool):
    fullchain, _ = _issue(["*.dmslab.re.kr", "dmslab.re.kr"])
    _, other_key = _issue(["*.dmslab.re.kr", "dmslab.re.kr"])
    with pytest.raises(tool.SyncError, match="private key does not match"):
        tool.load_lineage(fullchain, other_key, _REQUIRED, dt.timedelta(days=14), _NOW)


def test_refuses_a_certificate_inside_the_minimum_validity(tool):
    fullchain, key = _issue(["*.dmslab.re.kr", "dmslab.re.kr"], days=10)
    with pytest.raises(tool.SyncError, match="minimum validity"):
        tool.load_lineage(fullchain, key, _REQUIRED, dt.timedelta(days=14), _NOW)


def test_refuses_an_unordered_chain(tool):
    fullchain, key = _issue(["*.dmslab.re.kr", "dmslab.re.kr"])
    first, second = fullchain.split(b"-----END CERTIFICATE-----\n")[:2]
    swapped = second + b"-----END CERTIFICATE-----\n" + first + b"-----END CERTIFICATE-----\n"
    with pytest.raises(tool.SyncError):
        tool.load_lineage(swapped, key, _REQUIRED, dt.timedelta(days=14), _NOW)


def test_runtime_serial_ignores_leading_zeros(tool):
    shown = "Filename: /etc/haproxy/certificates/haproxy.pem\nStatus: Used\nSerial: 00062CD2\nnotAfter: x\n"
    assert tool.runtime_serial(shown) == "62CD2"
    assert tool.runtime_serial("Filename: x\n") is None


def test_atomic_replace_keeps_mode_and_previous_bytes(tool, tmp_path):
    target = tmp_path / "haproxy.pem"
    target.write_text("old\n")
    target.chmod(0o640)
    assert tool.atomic_replace(target, "new\n", tmp_path / "backups") is True
    assert target.read_text() == "new\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    [backup] = (tmp_path / "backups").iterdir()
    assert backup.read_text() == "old\n" and stat.S_IMODE(backup.stat().st_mode) == 0o600
    assert tool.atomic_replace(target, "new\n", tmp_path / "backups") is False


def test_inventory_group_includes_child_groups(tool, tmp_path):
    fake = tmp_path / "ansible-inventory"
    data = {
        "_meta": {"hostvars": {"c1": {"ansible_host": "10.0.0.1"}, "c2": {}}},
        "loadbalancer": {"children": ["network"]},
        "network": {"hosts": ["c2", "c1"]},
    }
    fake.write_text(f"#!/bin/sh\necho '{json.dumps(data)}'\n")
    fake.chmod(0o755)
    assert tool.inventory_hosts("inv", "loadbalancer", str(fake)) == [("c1", "10.0.0.1"), ("c2", "c2")]


def _fake_docker(tmp_path: Path, *, config_ok: bool = True, reloads: bool = True) -> Path:
    """Emulate the haproxy container: stats socket reads, file writes, `haproxy -c`, and the reload signal."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "docker.log"
    pid = tmp_path / "pid"
    pid.write_text("18")
    script = bin_dir / "docker"
    script.write_text(
        f"""{python_head()}import sys
args = sys.argv[1:]
data = sys.stdin.read() if "-i" in args else ""
with open({str(log)!r}, "a") as handle:
    handle.write(repr(args[:6]) + "\\n")
if "socat" in args:
    if data.startswith("show info"):
        print("Version: 2.8\\nPid: " + open({str(pid)!r}).read())
    elif data.startswith("show ssl cert"):
        print("Filename: x\\nSerial: 00062CD2")
elif args[0] == "kill":
    if {reloads!r}:
        open({str(pid)!r}, "w").write("19")
elif args[:4] == ["exec", "haproxy", "haproxy", "-c"]:
    sys.exit(0 if {config_ok!r} else 1)
else:
    open(args[-1], "w").write(data)
"""
    )
    script.chmod(0o755)
    return log


def _run_remote(tool, tmp_path, bundle, **fake):
    log = _fake_docker(tmp_path, **fake)
    source = tmp_path / "source.pem"
    source.write_text("old bundle\n")
    source.chmod(0o660)
    live = tmp_path / "live.pem"
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"}
    out = subprocess.run(
        [sys.executable, "-c", tool.REMOTE_PROGRAM, str(live), str(source), "/sock", "haproxy"],
        input=bundle,
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    calls = [eval(line) for line in log.read_text().splitlines()]
    return json.loads(out.stdout), source, live, calls


def _bundle(tool):
    fullchain, key = _issue(["*.dmslab.re.kr", "dmslab.re.kr"])
    return tool.load_lineage(fullchain, key, _REQUIRED, dt.timedelta(days=14), _NOW).bundle


def test_remote_install_checks_config_before_reloading(tool, tmp_path):
    bundle = _bundle(tool)
    result, source, live, calls = _run_remote(tool, tmp_path, bundle)
    tool.check_swap(result, "62CD2")
    assert result["before_pid"] == "18" and result["after_pid"] == "19"
    kinds = ["kill" if c[0] == "kill" else "check" if "-c" in c else None for c in calls]
    assert kinds.index("check") < kinds.index("kill")
    assert calls[kinds.index("kill")] == ["kill", "--signal", "USR2", "haproxy"]
    assert source.read_text() == bundle and stat.S_IMODE(source.stat().st_mode) == 0o660
    assert (tmp_path / ".haproxy.pem.prev").read_text() == "old bundle\n"
    assert live.read_text() == bundle


def test_remote_install_does_not_reload_an_invalid_configuration(tool, tmp_path):
    result, _, _, calls = _run_remote(tool, tmp_path, _bundle(tool), config_ok=False)
    assert not any(c[0] == "kill" for c in calls)
    with pytest.raises(tool.SyncError, match="configuration check failed"):
        tool.check_swap(result, "62CD2")


def test_a_reload_without_a_new_worker_is_a_failure(tool, tmp_path, monkeypatch):
    result, _, _, _ = _run_remote(tool, tmp_path, _bundle(tool), reloads=False)
    with pytest.raises(tool.SyncError, match="new worker"):
        tool.check_swap(result, "62CD2")
