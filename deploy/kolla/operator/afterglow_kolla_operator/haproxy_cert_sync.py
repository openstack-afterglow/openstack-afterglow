#!/usr/bin/env python3
"""Push the operator's renewed external certificate to every Kolla HAProxy with a graceful reload.

certbot renews the Let's Encrypt lineage on the deployment host, but Kolla only
copies ``/etc/kolla/certificates/haproxy.pem`` into HAProxy during a
``loadbalancer`` reconfigure, which restarts HAProxy and Keepalived. This tool
closes that gap:

1. Validate the lineage (key matches the leaf, chain links, required names,
   remaining validity).
2. Update the operator copy that Kolla reads on the next reconfigure.
3. On each load balancer host (the external VIP holder last), replace Kolla's
   config source ``/etc/kolla/haproxy/haproxy.pem`` (copied in again on every
   container start) and the live file, check the configuration, and reload
   HAProxy's master-worker process gracefully. Established connections finish
   on the old worker; the listening sockets stay open.
4. Confirm a new worker and the serial through the stats socket on each host
   and through the external VIP for each verification hostname.

Hosts already serving the lineage serial are skipped, so the same command runs
from the certbot deploy hook and from a daily timer. A deployed certificate
that is close to expiry fails the run, so a broken renewal shows up as a failed
systemd unit before HAProxy serves an expired certificate.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization

LIVE_PATH = "/etc/haproxy/certificates/haproxy.pem"
SOURCE_PATH = "/etc/kolla/haproxy/haproxy.pem"
SOCKET_PATH = "/var/lib/kolla/haproxy/haproxy.sock"

# Runs as root on each load balancer host. Reads the PEM bundle from stdin.
# The Kolla stats socket is not admin level, so `set ssl cert` is refused; the
# certificate is installed as a file and HAProxy's master-worker process is
# reloaded gracefully (SIGUSR2 through dumb-init). The master keeps the
# listening sockets, new connections go to the new worker, and the old worker
# finishes its established connections.
REMOTE_PROGRAM = r"""
import json, os, subprocess, sys, tempfile, time
LIVE, SOURCE, SOCK, CONTAINER = sys.argv[1:5]
bundle = sys.stdin.read()
assert bundle.startswith("-----BEGIN CERTIFICATE-----") and bundle.endswith("\n")

def runtime(command):
    return subprocess.run(
        ["docker", "exec", "-i", CONTAINER, "socat", "-t", "10", "stdio", "unix-connect:" + SOCK],
        input=command + "\n", capture_output=True, text=True, timeout=60, check=True,
    ).stdout

def worker_pid():
    for line in runtime("show info").splitlines():
        if line.startswith("Pid:"):
            return line.split(":", 1)[1].strip()
    return None

st = os.stat(SOURCE)
with open(SOURCE) as handle:
    current = handle.read()
if current != bundle:
    prev = os.path.join(os.path.dirname(SOURCE), ".haproxy.pem.prev")
    with open(prev, "w") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(current)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(SOURCE), prefix=".haproxy.pem.")
    with os.fdopen(fd, "w") as handle:
        handle.write(bundle)
    os.chmod(tmp, st.st_mode & 0o777)
    os.chown(tmp, st.st_uid, st.st_gid)
    os.replace(tmp, SOURCE)
subprocess.run(
    ["docker", "exec", "-i", "-u", "root", CONTAINER, "sh", "-c",
     'umask 077; cat > "$1.new" && chown haproxy:haproxy "$1.new" && mv "$1.new" "$1"', "sh", LIVE],
    input=bundle, text=True, timeout=60, check=True,
)
check = subprocess.run(
    ["docker", "exec", CONTAINER, "haproxy", "-c", "-f", "/etc/haproxy/haproxy.cfg", "-f", "/etc/haproxy/services.d/"],
    capture_output=True, text=True, timeout=60,
)
if check.returncode != 0:
    print(json.dumps({"error": "configuration check failed: " + (check.stdout + check.stderr)[-300:]}))
    sys.exit(0)
before = worker_pid()
subprocess.run(["docker", "kill", "--signal", "USR2", CONTAINER], capture_output=True, timeout=60, check=True)
after = before
for _ in range(60):
    time.sleep(0.5)
    try:
        after = worker_pid()
    except subprocess.SubprocessError:
        continue
    if after and after != before:
        break
print(json.dumps({"before_pid": before, "after_pid": after, "shown": runtime("show ssl cert " + LIVE)}))
"""

# Read-only state probe, also run as root on each host.
PROBE_PROGRAM = r"""
import json, subprocess, sys
LIVE, SOURCE, SOCK, CONTAINER, VIP = sys.argv[1:6]
shown = subprocess.run(
    ["docker", "exec", "-i", CONTAINER, "socat", "-t", "10", "stdio", "unix-connect:" + SOCK],
    input="show ssl cert " + LIVE + "\n", capture_output=True, text=True, timeout=60, check=True,
).stdout
with open(SOURCE) as handle:
    source = handle.read()
addresses = subprocess.run(["ip", "-o", "addr", "show"], capture_output=True, text=True, timeout=30).stdout
print(json.dumps({"shown": shown, "source": source, "has_vip": (" " + VIP + "/") in addresses}))
"""


class SyncError(RuntimeError):
    """A validation or deployment step failed; nothing after it was attempted on that host."""


@dataclass(frozen=True)
class Lineage:
    bundle: str
    serial: str
    not_after: dt.datetime
    names: tuple[str, ...]

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.bundle.encode()).hexdigest()


def serial_hex(certificate: x509.Certificate) -> str:
    return format(certificate.serial_number, "X")


def name_covered(name: str, sans: tuple[str, ...]) -> bool:
    """RFC 6125 matching: a wildcard covers exactly one left-most label."""
    name = name.lower().rstrip(".")
    for san in sans:
        san = san.lower().rstrip(".")
        if san == name:
            return True
        if san.startswith("*.") and "." in name:
            label, rest = name.split(".", 1)
            if label and label != "*" and rest == san[2:]:
                return True
    return False


def load_lineage(
    fullchain: bytes, private_key: bytes, required_names: list[str], min_valid: dt.timedelta, now: dt.datetime
) -> Lineage:
    chain = x509.load_pem_x509_certificates(fullchain)
    if not chain:
        raise SyncError("fullchain contains no certificate")
    leaf = chain[0]
    for child, parent in zip(chain, chain[1:], strict=False):
        if child.issuer != parent.subject:
            raise SyncError("fullchain is not ordered leaf-to-issuer")
    key = serialization.load_pem_private_key(private_key, password=None)
    der = serialization.Encoding.DER
    spki = serialization.PublicFormat.SubjectPublicKeyInfo
    if key.public_key().public_bytes(der, spki) != leaf.public_key().public_bytes(der, spki):
        raise SyncError("private key does not match the leaf certificate")
    try:
        sans = tuple(
            leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        )
    except x509.ExtensionNotFound as exc:
        raise SyncError("leaf certificate has no subjectAltName") from exc
    missing = [name for name in required_names if not name_covered(name, sans)]
    if missing:
        raise SyncError(f"leaf certificate does not cover {', '.join(missing)}")
    if leaf.not_valid_before_utc > now:
        raise SyncError("leaf certificate is not valid yet")
    if leaf.not_valid_after_utc - now < min_valid:
        raise SyncError(f"leaf certificate expires {leaf.not_valid_after_utc.isoformat()}, inside the minimum validity")
    # Same bytes as `cat fullchain.pem privkey.pem`, the format already deployed.
    bundle = fullchain.decode() + ("" if fullchain.endswith(b"\n") else "\n") + private_key.decode()
    if not bundle.endswith("\n"):
        bundle += "\n"
    return Lineage(bundle, serial_hex(leaf), leaf.not_valid_after_utc, sans)


def bundle_serial(bundle: str) -> str | None:
    try:
        return serial_hex(x509.load_pem_x509_certificate(bundle.encode()))
    except ValueError:
        return None


def runtime_serial(shown: str) -> str | None:
    """Serial from HAProxy ``show ssl cert <file>``; None if the transaction view is absent."""
    for line in shown.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "Serial" and value.strip():
            return value.strip().upper().lstrip("0") or "0"
    return None


def check_swap(result: dict, serial: str) -> None:
    if "error" in result:
        raise SyncError(result["error"])
    if not result.get("after_pid") or result.get("after_pid") == result.get("before_pid"):
        raise SyncError("HAProxy did not start a new worker after the reload signal")
    if runtime_serial(result["shown"]) != serial.lstrip("0"):
        raise SyncError("HAProxy serves an unexpected serial after the reload")


def atomic_replace(path: Path, data: str, backup_dir: Path) -> bool:
    """Write ``data`` keeping mode and owner; keep the previous bytes in ``backup_dir``. True if changed."""
    st = path.stat()
    current = path.read_text()
    if current == data:
        return False
    backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    previous = backup_dir / f"{path.name}.{bundle_serial(current) or 'unknown'}.{stamp}"
    previous.write_text(current)
    previous.chmod(0o600)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w") as handle:
        handle.write(data)
    os.chmod(tmp, st.st_mode & 0o777)
    if os.geteuid() == 0:
        os.chown(tmp, st.st_uid, st.st_gid)
    os.replace(tmp, path)
    return True


def inventory_hosts(inventory: str, group: str, ansible_inventory: str) -> list[tuple[str, str]]:
    raw = subprocess.run(
        [ansible_inventory, "-i", inventory, "--list"], capture_output=True, text=True, timeout=120, check=True
    ).stdout
    data = json.loads(raw)
    hostvars = data.get("_meta", {}).get("hostvars", {})
    names = sorted(_group_hosts(data, group))
    if not names:
        raise SyncError(f"inventory group {group} is empty")
    return [(name, hostvars.get(name, {}).get("ansible_host", name)) for name in names]


def _group_hosts(data: dict, group: str, seen: set[str] | None = None) -> set[str]:
    seen = seen or set()
    if group in seen:
        return set()
    seen.add(group)
    entry = data.get(group, {})
    hosts = set(entry.get("hosts", []))
    for child in entry.get("children", []):
        hosts |= _group_hosts(data, child, seen)
    return hosts


def ssh_python(address: str, program: str, args: list[str], stdin: str, ssh_user: str | None) -> dict:
    remote = "sudo -n python3 -c " + _quote(program) + " " + " ".join(_quote(arg) for arg in args)
    command = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", address, remote]
    if ssh_user and os.geteuid() == 0:
        command = ["runuser", "-u", ssh_user, "--", *command]
    out = subprocess.run(command, input=stdin, capture_output=True, text=True, timeout=180)
    if out.returncode != 0:
        raise SyncError(f"{address}: remote step failed rc={out.returncode}: {out.stderr.strip()[-300:]}")
    return json.loads(out.stdout.strip().splitlines()[-1])


def _quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def served_serial(vip: str, hostname: str, timeout: float = 10.0) -> str:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with (
        socket.create_connection((vip, 443), timeout=timeout) as raw,
        context.wrap_socket(raw, server_hostname=hostname) as tls,
    ):
        der = tls.getpeercert(binary_form=True)
    return serial_hex(x509.load_der_x509_certificate(der))


def sync(args: argparse.Namespace) -> dict:
    now = dt.datetime.now(dt.UTC)
    lineage_dir = Path(args.lineage)
    lineage = load_lineage(
        (lineage_dir / "fullchain.pem").read_bytes(),
        (lineage_dir / "privkey.pem").read_bytes(),
        args.require_name,
        dt.timedelta(days=args.min_valid_days),
        now,
    )
    report: dict = {
        "checked_at": now.isoformat(),
        "serial": lineage.serial,
        "not_after": lineage.not_after.isoformat(),
        "bundle_sha256": lineage.digest,
        "dry_run": args.dry_run,
        "hosts": {},
        "vip": {},
    }
    if args.dry_run:
        report["operator_copy_current"] = Path(args.operator_cert).read_text() == lineage.bundle
    elif atomic_replace(Path(args.operator_cert), lineage.bundle, Path(args.state_dir) / "backups"):
        report["operator_copy"] = "updated"
    else:
        report["operator_copy"] = "current"

    failures = []
    remote_args = [LIVE_PATH, SOURCE_PATH, SOCKET_PATH, args.container]
    pending = []
    for name, address in inventory_hosts(args.inventory, args.group, args.ansible_inventory):
        try:
            probe = ssh_python(address, PROBE_PROGRAM, [*remote_args, args.vip], "", args.ssh_user)
        except (SyncError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            failures.append(f"{name}: {exc}")
            report["hosts"][name] = {"action": "failed", "error": str(exc)[:300]}
            continue
        live, source = runtime_serial(probe["shown"]), bundle_serial(probe["source"])
        if live == lineage.serial.lstrip("0") and probe["source"] == lineage.bundle and not args.force:
            report["hosts"][name] = {"action": "current", "serial": live}
        elif args.dry_run:
            report["hosts"][name] = {"action": "would-update", "live_serial": live, "source_serial": source}
        else:
            pending.append((probe["has_vip"], name, address, live))
    # Reload hosts without the external VIP first, so a failure stops before the active node.
    for has_vip, name, address, live in sorted(pending):
        if failures:
            report["hosts"][name] = {"action": "skipped", "reason": "an earlier host failed"}
            continue
        try:
            result = ssh_python(address, REMOTE_PROGRAM, remote_args, lineage.bundle, args.ssh_user)
            check_swap(result, lineage.serial)
            report["hosts"][name] = {
                "action": "updated",
                "previous_serial": live,
                "serial": lineage.serial,
                "vip": has_vip,
                "worker_pid": [result["before_pid"], result["after_pid"]],
            }
        except (SyncError, subprocess.SubprocessError, json.JSONDecodeError, KeyError) as exc:
            failures.append(f"{name}: {exc}")
            report["hosts"][name] = {"action": "failed", "error": str(exc)[:300]}

    for hostname in args.verify_host:
        observed = None
        for _ in range(6):
            try:
                observed = served_serial(args.vip, hostname)
            except OSError as exc:
                observed = f"error: {exc}"
            if observed == lineage.serial or args.dry_run:
                break
            time.sleep(5)
        report["vip"][hostname] = observed
        if observed != lineage.serial and not args.dry_run:
            failures.append(f"VIP {hostname}: serves {observed}, expected {lineage.serial}")

    report["failures"] = failures
    if not args.dry_run:
        state = Path(args.state_dir)
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        (state / "status.json").write_text(json.dumps(report, indent=1) + "\n")
    return report


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--lineage", default=os.environ.get("RENEWED_LINEAGE", "/etc/letsencrypt/live/dmslab.re.kr"))
    p.add_argument("--operator-cert", default="/etc/kolla/certificates/haproxy.pem")
    p.add_argument("--inventory", default="/etc/kolla/multinode")
    p.add_argument("--group", default="loadbalancer")
    p.add_argument("--ansible-inventory", default="/etc/kolla/.venv/bin/ansible-inventory")
    p.add_argument("--ssh-user", default="pieroot", help="SSH as this user when running as root (certbot hook)")
    p.add_argument("--container", default="haproxy")
    p.add_argument("--vip", default="172.30.0.254")
    p.add_argument("--verify-host", action="append", default=None)
    p.add_argument("--require-name", action="append", default=None)
    p.add_argument("--min-valid-days", type=int, default=14)
    p.add_argument("--state-dir", default="/var/lib/afterglow-haproxy-cert-sync")
    p.add_argument("--lock-file", default="/run/afterglow-haproxy-cert-sync.lock")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true", help="install and reload even if a host is current")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    args.verify_host = args.verify_host or ["cloud.dmslab.re.kr", "palimpsest.dmslab.re.kr"]
    args.require_name = args.require_name or ["dmslab.re.kr", "cloud.dmslab.re.kr", "palimpsest.dmslab.re.kr"]
    with open(args.lock_file, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another haproxy certificate sync is running", file=sys.stderr)
            return 75
        try:
            report = sync(args)
        except (SyncError, OSError, subprocess.SubprocessError) as exc:
            print(f"haproxy certificate sync failed: {exc}", file=sys.stderr)
            return 1
    print(json.dumps(report, indent=1))
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
