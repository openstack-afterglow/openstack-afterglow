"""Prepare a running PostgreSQL 16 Docker primary for two physical replicas."""

import argparse
import base64
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import PurePosixPath
import re
import stat
import subprocess
import sys
import time


ROLE = "lumen_ha_replicator"
MARK = ".afterglow-replication-preparation"
TLS = "lumen-ha-tls"
PEM = rb"-----BEGIN CERTIFICATE-----\s+.*?-----END CERTIFICATE-----"
IMAGE = r"sha256:[0-9a-f]{64}"
IDENT = r"[A-Za-z_][A-Za-z0-9_]{0,62}"
PATH = r"/[A-Za-z0-9_./-]+"
HBA = "pg_hba.conf"
AUTO = "postgresql.auto.conf"
SSL_PATHS = {"ssl_cert_file": f"{TLS}/server.crt", "ssl_key_file": f"{TLS}/server.key", "ssl": "on"}
DOCKER = ("docker", "--host", "unix:///var/run/docker.sock")
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class Refused(Exception):
    pass


class OutcomeUnknown(Refused):
    pass


def require(condition, reason):
    if not condition:
        raise Refused(reason)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Argument parser diagnostics can echo a misplaced secret argument.
        self.exit(2, "Invalid arguments. See --help.\n")


def ipv4_pair(values):
    try:
        peers = tuple(ipaddress.IPv4Network(value) for value in values)
    except ValueError:
        raise Refused("replicas must be two distinct unicast IPv4 /32 addresses") from None
    require(
        len(peers) == len(set(peers)) == 2
        and all(
            value.endswith("/32")
            and not (addr.is_loopback or addr.is_link_local or addr.is_multicast
                     or addr.is_unspecified or addr.is_reserved)
            for value, peer in zip(values, peers, strict=True)
            for addr in (peer.network_address,)
        ),
        "replicas must be two distinct unicast IPv4 /32 addresses",
    )
    return tuple(str(peer) for peer in peers)


def server_name(value):
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError:
        raise Refused("server name must be an exact unicast IPv4 certificate SAN") from None
    require(not (address.is_multicast or address.is_reserved or address.is_unspecified),
            "server name must be an exact unicast IPv4 certificate SAN")
    return address


def arguments(argv):
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("dry-run", "apply"))
    parser.add_argument("--container", required=True)
    parser.add_argument("--expected-image", required=True, help="running image content ID (sha256:…)")
    parser.add_argument("--volume", required=True, help="existing named Docker volume at PGDATA or its parent")
    parser.add_argument("--system-identifier", required=True)
    parser.add_argument("--socket-user", required=True, help="existing local socket superuser")
    parser.add_argument("--socket-database", required=True)
    parser.add_argument("--socket-directory", default="/var/run/postgresql")
    parser.add_argument("--socket-port", type=int, default=5432)
    parser.add_argument("--wal-keep-size-mb", type=int, help="persist this WAL retention floor; never lower it")
    parser.add_argument("--replica", required=True, action="append", help="exact IPv4 /32; specify twice")
    parser.add_argument("--server-name", required=True, help="exact leaf IPv4 SAN used by replicas")
    parser.add_argument("--cert", required=True)
    parser.add_argument("--ca", required=True, help="one public root CA PEM used by replicas")
    parser.add_argument("--key", required=True)
    parser.add_argument("--password-file", required=True, help="0600 file; 20–256 printable ASCII characters")
    parser.add_argument("--receipt-dir", required=True, help="fresh root-owned 0700 host directory outside PGDATA")
    parser.add_argument("--exclusive-config", action="store_true",
                        help="required for both modes: confirm no concurrent configuration edits, reloads, "
                             "or DDL affecting the dedicated role; does not acquire a lock")
    args = parser.parse_args(argv)
    require(args.exclusive_config, "dry-run and apply require --exclusive-config during the entire operation")
    require(re.fullmatch(IMAGE, args.expected_image), "expected image must be an immutable image content ID")
    require(re.fullmatch(r"[1-9][0-9]{0,19}", args.system_identifier)
            and int(args.system_identifier) < 2**64, "invalid PostgreSQL system identifier")
    for name in (args.container, args.volume):
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name), "invalid container or volume name")
    for identity in (args.socket_user, args.socket_database):
        require(re.fullmatch(IDENT, identity), "invalid local socket user or database name")
    require(safe_path(args.socket_directory), "invalid local socket directory")
    require(safe_path(args.receipt_dir), "invalid absolute receipt directory")
    require(1 <= args.socket_port <= 65535, "invalid local socket port")
    require(args.wal_keep_size_mb is None or 0 <= args.wal_keep_size_mb <= 2147483647,
            "invalid wal_keep_size in MB")
    args.replica = ipv4_pair(args.replica)
    args.server_name = server_name(args.server_name)
    require(f"{args.server_name}/32" not in args.replica,
            "primary certificate IP must not be a replica IP")
    return args


def safe_path(value):
    return (isinstance(value, str) and re.fullmatch(PATH, value) is not None
            and not value.startswith("//") and str(PurePosixPath(value)) == value
            and ".." not in PurePosixPath(value).parts)


def private_input(path, label, limit, *, secret):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            before = os.fstat(stream.fileno())
            mode = stat.S_IMODE(before.st_mode)
            require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_uid == os.geteuid()
                    and (mode == 0o600 if secret else mode in (0o600, 0o640, 0o644)),
                    f"unsafe {label} file identity or permissions")
            require(0 < before.st_size <= limit, f"invalid {label} file size")
            data = stream.read(limit + 1)
            after = os.fstat(stream.fileno())
            require(len(data) == before.st_size and before.st_mtime_ns == after.st_mtime_ns
                    and before.st_ctime_ns == after.st_ctime_ns, f"{label} changed while reading")
            return data
    except (OSError, ValueError):
        raise Refused(f"cannot open {label} file safely") from None


def command(label, argv, data=None, *, timeout=15, pass_fds=()):
    try:
        result = subprocess.run(argv, input=data if data is not None else b"", capture_output=True,
                                timeout=timeout, check=False, pass_fds=pass_fds)
    except subprocess.TimeoutExpired:
        raise OutcomeUnknown(f"{label} timed out; its final outcome is unknown") from None
    except (OSError, subprocess.SubprocessError):
        raise Refused(f"{label} failed; raw diagnostics withheld") from None
    require(result.returncode == 0, f"{label} failed; raw diagnostics withheld")
    return result.stdout


class Receipt:
    def __init__(self, path):
        self.path = PurePosixPath(path)
        self.fd = None
        self.journal = None

    @contextmanager
    def checked(self):
        require(os.geteuid() == 0, "run as root on the primary Docker host")
        self.parent = os.open("/", DIR_FLAGS)
        try:
            for part in self.path.parts[1:-1]:
                next_fd = os.open(part, DIR_FLAGS, dir_fd=self.parent)
                os.close(self.parent)
                self.parent = next_fd
                meta = os.fstat(self.parent)
                require(meta.st_uid == 0 and not meta.st_mode & 0o022,
                        "receipt parent paths must be root-owned and not writable by group or others")
            try:
                self.fd = os.open(self.path.name, DIR_FLAGS, dir_fd=self.parent)
            except FileNotFoundError:
                pass
            if self.fd is not None:
                self.check_empty()
            yield self
        except OSError:
            raise Refused("cannot safely access the host receipt directory") from None
        finally:
            if self.journal is not None:
                self.journal.close()
            if self.fd is not None:
                os.close(self.fd)
            os.close(self.parent)

    def check_empty(self):
        meta = os.fstat(self.fd)
        require(meta.st_uid == 0 and stat.S_IMODE(meta.st_mode) == 0o700 and not os.listdir(self.fd),
                "receipt directory must be root-owned, mode 0700, and empty; existing marker is not reused")

    def reserve(self):
        if self.fd is None:
            os.mkdir(self.path.name, mode=0o700, dir_fd=self.parent)
            os.fsync(self.parent)
            self.fd = os.open(self.path.name, DIR_FLAGS, dir_fd=self.parent)
        self.check_empty()
        self.journal = self.new_file("receipt.jsonl")
        os.fsync(self.fd)

    def new_file(self, name):
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode=0o600, dir_fd=self.fd)
        return os.fdopen(fd, "wb")

    def backup(self, name, data):
        with self.new_file(name) as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(self.fd)

    def event(self, event, **fields):
        self.journal.write((json.dumps({"event": event, **fields}, sort_keys=True) + "\n").encode("ascii"))
        self.journal.flush()
        os.fsync(self.journal.fileno())


def leaf_bytes(cert):
    match = re.search(PEM, cert, re.S)
    require(match is not None, "missing leaf certificate")
    try:
        return base64.b64decode(b"".join(match[0].splitlines()[1:-1]), validate=True)
    except ValueError:
        raise Refused("invalid leaf certificate encoding") from None


def der_fields(data):
    offset = 0
    while offset < len(data):
        require(offset + 2 <= len(data), "invalid certificate DER length")
        tag, size = data[offset:offset + 2]
        offset += 2
        if size & 128:
            count = size & 127
            require(1 <= count <= 4 and offset + count <= len(data), "invalid certificate DER length")
            size = int.from_bytes(data[offset:offset + count], "big")
            offset += count
        require(offset + size <= len(data), "truncated certificate DER")
        yield tag, data[offset:offset + size]
        offset += size


def der_only(data, tag):
    fields = list(der_fields(data))
    require(len(fields) == 1 and fields[0][0] == tag, "unexpected certificate DER structure")
    return fields[0][1]


def exact_san(leaf, name):
    # Inspect typed GeneralNames, not OpenSSL's ambiguous comma-delimited display.
    certificate = list(der_fields(der_only(leaf, 0x30)))
    require(len(certificate) == 3 and certificate[0][0] == 0x30, "invalid leaf certificate structure")
    extensions = [value for tag, value in der_fields(certificate[0][1]) if tag == 0xA3]
    if len(extensions) != 1:
        return False
    sans = []
    for tag, value in der_fields(der_only(extensions[0], 0x30)):
        require(tag == 0x30, "invalid certificate extension")
        fields = list(der_fields(value))
        if fields and fields[0] == (6, b"\x55\x1d\x11"):
            require(fields[-1][0] == 4, "invalid certificate SAN extension")
            sans.append(der_only(fields[-1][1], 0x30))
    return len(sans) == 1 and (0x87, name.packed) in der_fields(sans[0])


def check_certificate(cert, key, name, run=command):
    single_pem(cert, "server certificate")
    require(re.fullmatch(rb"\s*-----BEGIN (PRIVATE KEY|RSA PRIVATE KEY|EC PRIVATE KEY)-----\s+[A-Za-z0-9+/=\r\n]+-----END \1-----\s*", key),
            "server key must be an unencrypted PEM private key")
    leaf = leaf_bytes(cert)
    require(exact_san(leaf, name), "certificate does not have the exact required IPv4 SAN")
    dates = run("checking certificate validity", ["openssl", "x509", "-noout", "-dates"], cert)
    try:
        start, end = (datetime.strptime(line.split("=", 1)[1], "%b %d %H:%M:%S %Y GMT").replace(tzinfo=timezone.utc)
                      for line in dates.decode("ascii").splitlines())
    except (IndexError, ValueError):
        raise Refused("could not verify certificate validity dates") from None
    require(start <= datetime.now(timezone.utc) < end, "server certificate is not currently valid")
    cert_pub = run("reading certificate public key", ["openssl", "x509", "-noout", "-pubkey"], cert)
    key_pub = run("checking private key", ["openssl", "pkey", "-passin", "pass:", "-pubout", "-check"], key)
    public_pem = rb"-----BEGIN PUBLIC KEY-----.*?-----END PUBLIC KEY-----"
    cert_public, key_public = (re.search(public_pem, data, re.S) for data in (cert_pub, key_pub))
    require(cert_public and key_public and cert_public[0] == key_public[0], "server certificate and key do not match")
    return leaf


def single_pem(data, label):
    matches = list(re.finditer(PEM, data, re.S))
    require(len(matches) == 1 and matches[0][0] == data.strip(), f"{label} must contain exactly one PEM certificate")


def verify_ca(cert, ca, address, run):
    single_pem(ca, "public root CA")
    # A Linux anonymous file keeps dry-run read-only and binds OpenSSL to the validated bytes.
    require(hasattr(os, "memfd_create"), "CA verification requires a Linux operator host")
    with os.fdopen(os.memfd_create("primary-public-ca"), "w+b") as stream:
        stream.write(ca)
        stream.flush()
        stream.seek(0)
        run("checking leaf trust with the supplied CA", [
            "openssl", "verify", "-no-CApath", "-no-CAstore", "-CAfile", f"/proc/self/fd/{stream.fileno()}",
            "-purpose", "sslserver", "-verify_ip", str(address), "/dev/stdin",
        ], cert, pass_fds=(stream.fileno(),))


def scram_verifier(data):
    password = data.removesuffix(b"\n").removesuffix(b"\r")
    require(re.fullmatch(rb"[!-~]{20,256}", password), "replication password does not match the required file format")
    salt = os.urandom(16)
    salted = hashlib.pbkdf2_hmac("sha256", password, salt, 4096)
    client = hmac.digest(salted, b"Client Key", "sha256")
    server = hmac.digest(salted, b"Server Key", "sha256")
    enc = base64.b64encode
    return b"SCRAM-SHA-256$4096:" + enc(salt) + b"$" + enc(hashlib.sha256(client).digest()) + b":" + enc(server)


# Do not select Config.Env, dump inspect, or forward psql/Docker diagnostics.
INSPECT = r'{"id":{{json .Id}},"image":{{json .Image}},"running":{{json .State.Running}},"mounts":{{json .Mounts}}}'
FILE_IDENTITY = """
SELECT json_build_object(
 'data', current_setting('data_directory'), 'hba', current_setting('hba_file'),
 'config', current_setting('config_file'), 'ident', current_setting('ident_file'),
 'port', current_setting('port')::int,
 'loaded_us', (extract(epoch FROM pg_conf_load_time()) * 1000000)::bigint
);
"""
STATE = f"""
WITH file_settings AS MATERIALIZED (SELECT * FROM pg_file_settings)
SELECT json_build_object(
 'system', (SELECT system_identifier::text FROM pg_control_system()),
 'started', pg_postmaster_start_time(), 'loaded', pg_conf_load_time(),
 'loaded_us', (extract(epoch FROM pg_conf_load_time()) * 1000000)::bigint,
 'version', current_setting('server_version_num')::int, 'recovery', pg_is_in_recovery(),
 'admin', (SELECT rolsuper FROM pg_roles WHERE rolname = current_user),
 'role', EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}'),
 'data', current_setting('data_directory'), 'hba', current_setting('hba_file'),
 'config', current_setting('config_file'), 'port', current_setting('port')::int,
 'ident', current_setting('ident_file'),
 'lc_messages', (SELECT json_build_array(setting, source) FROM pg_settings WHERE name = 'lc_messages'),
 'listen', current_setting('listen_addresses'), 'ssl', current_setting('ssl'),
 'listen_source', (SELECT source FROM pg_settings WHERE name = 'listen_addresses'),
 'cert', current_setting('ssl_cert_file'), 'key', current_setting('ssl_key_file'),
 'wal_keep', (SELECT setting::int FROM pg_settings WHERE name = 'wal_keep_size'),
 'wal_source', (SELECT source FROM pg_settings WHERE name = 'wal_keep_size'),
 'wal_ok', current_setting('wal_level') IN ('replica', 'logical')
       AND current_setting('max_wal_senders')::int - (SELECT count(*) FROM pg_stat_replication) >= 2
       AND current_setting('synchronous_standby_names') = '',
 'ssl_configured', EXISTS (SELECT 1 FROM file_settings WHERE name LIKE 'ssl%')
         OR EXISTS (SELECT 1 FROM pg_settings WHERE name LIKE 'ssl%' AND source <> 'default'),
 'file_errors', (SELECT coalesce(jsonb_agg(jsonb_build_array(sourcefile, sourceline, name, setting, applied, error)
                 ORDER BY seqno), '[]') FROM file_settings WHERE error IS NOT NULL),
 'listen_rows', (SELECT coalesce(jsonb_agg(jsonb_build_array(sourcefile, sourceline, name, setting, applied, error)
                  ORDER BY seqno), '[]') FROM file_settings WHERE name = 'listen_addresses'),
 'restart_pending', (SELECT coalesce(jsonb_agg(jsonb_build_array(name, context, source) ORDER BY name), '[]')
                     FROM pg_settings WHERE pending_restart),
 'unloaded_config', EXISTS (SELECT 1 FROM (SELECT DISTINCT sourcefile FROM file_settings) AS files
                WHERE (pg_stat_file(files.sourcefile, true)).modification > pg_conf_load_time()),
 'config_digest', (SELECT md5(jsonb_agg(jsonb_build_array(sourcefile, name, setting) ORDER BY seqno)::text)
     FROM file_settings WHERE name NOT IN ('ssl', 'ssl_cert_file', 'ssl_key_file', 'wal_keep_size')),
 'managed', (SELECT coalesce(jsonb_agg(jsonb_build_array(sourcefile, name, setting) ORDER BY seqno), '[]')
     FROM file_settings WHERE name IN ('ssl', 'ssl_cert_file', 'ssl_key_file', 'wal_keep_size')),
 'hba_rules', (SELECT json_agg(json_build_array(rule_number, file_name, type, database, user_name,
                   address, netmask, auth_method, error IS NOT NULL) ORDER BY rule_number NULLS LAST)
               FROM pg_hba_file_rules)
);
"""


def expected_mount(info, args, pgdata):
    require(info.get("running") is True and info.get("image") == args.expected_image,
            "container is not running the expected image")
    require(re.fullmatch(r"[a-f0-9]{64}", info.get("id", "")), "invalid immutable container ID")
    require(safe_path(pgdata), "unsafe PostgreSQL data directory")
    path = PurePosixPath(pgdata)
    mounts = info.get("mounts") or []
    covering = [mount for mount in mounts if path.is_relative_to(mount["Destination"])]
    require(len(covering) == 1, "PGDATA does not have exactly one covering Docker mount")
    mount = covering[0]
    require(mount.get("Type") == "volume" and mount.get("Name") == args.volume
            and mount.get("RW") is True and safe_path(mount.get("Destination")),
            "PGDATA does not use the expected writable Docker volume")
    require(not any(m is not mount and PurePosixPath(m["Destination"]).is_relative_to(path) for m in mounts),
            "nested mount under PGDATA prevents safe file replacement")
    require(safe_path(mount.get("Source")), "Docker did not provide a safe local volume source path")
    receipt = PurePosixPath(args.receipt_dir)
    volume_sources = (PurePosixPath(mount["Source"]), PurePosixPath(os.path.realpath(mount["Source"])))
    require(not receipt.is_relative_to(path) and not any(receipt.is_relative_to(p) for p in volume_sources),
            "host receipt directory must be outside PostgreSQL storage")


def source_state(state, expected_system, server_ip):
    require(state["system"] == expected_system, "PostgreSQL system identifier does not match")
    require(160000 <= state["version"] < 170000 and not state["recovery"] and state["admin"],
            "expected a running PostgreSQL 16 primary with a local socket superuser")
    require(not state["role"], "the dedicated replication role already exists")
    require(state["wal_ok"], "the primary must already allow two asynchronous physical replication senders")
    require(state["ssl"] == "off" and not state["ssl_configured"],
            "existing PostgreSQL configuration is invalid or has an explicit SSL setting")
    require(not state["unloaded_config"], "existing configuration has an unreviewed pending change")
    locale, locale_source = state["lc_messages"]
    require(locale in {"C", "POSIX", "C.UTF-8", "C.utf8", "en_US.utf8"}
            and locale_source in {"default", "environment variable", "configuration file", "command line"},
            "PostgreSQL server lc_messages must use a supported English locale without a session override")
    if state["file_errors"] or state["restart_pending"]:
        rows = state["listen_rows"]
        expected_tail = ["listen_addresses", "*", False, "setting could not be applied"]
        require(
            len(rows) == 1 and state["file_errors"] == rows
            and rows[0][0] == state["config"] and isinstance(rows[0][1], int) and rows[0][1] > 0
            and rows[0][2:] == expected_tail
            and state["restart_pending"] == [["listen_addresses", "postmaster", "command line"]]
            and state["listen_source"] == "command line" and state["listen"] == str(server_ip),
            "unexpected PostgreSQL file error or pending restart setting",
        )


def wal_floor(state, requested):
    if requested is None:
        return state["wal_keep"]
    require(state["wal_source"] in ("default", "configuration file"), "wal_keep_size has a higher-priority setting")
    on_disk = state["wal_keep"]
    for _, setting, value in state["managed"]:
        if setting != "wal_keep_size":
            continue
        match = re.fullmatch(r"\s*([0-9]+)\s*(kB|MB|GB|TB)?\s*", value)
        require(match is not None, "existing wal_keep_size file value cannot be safely compared")
        n, unit = match.groups()
        multiplier = {None: 1024, "kB": 1, "MB": 1024, "GB": 1024**2, "TB": 1024**3}[unit]
        on_disk = (int(n) * multiplier + 1023) // 1024
    require(requested >= max(state["wal_keep"], on_disk), "requested wal_keep_size would lower existing retention")
    return requested


def loopback_rule(address, netmask):
    try:
        host = ipaddress.ip_address(address)
        mask = ipaddress.ip_address(netmask)
        # Do not treat a hostname, samehost, or a broad netmask as exact loopback.
        return host.version == mask.version and host.is_loopback and int(mask) == 2**host.max_prefixlen - 1
    except ValueError:
        return False


def source_rules(state, socket_database):
    rules = state["hba_rules"]
    require(rules and all(r[1] == state["hba"] and not r[8] for r in rules),
            "HBA is invalid, empty, or has included rules")
    for rule in rules:
        _, _, kind, databases, users, address, netmask, method, _ = rule
        require(kind not in ("hostssl", "hostnossl"), "existing HBA has SSL-sensitive client rules")
        can_match = any(user in (ROLE, "all") or user.startswith("/") for user in users)
        if kind == "local":
            # pg_hba_file_rules drops quoting. A literal database named replication
            # could still match a quoted "replication" rule.
            physical_only = databases == ["replication"] and socket_database != "replication"
            require(method != "reject" or not can_match or physical_only,
                    "existing local HBA reject could make the dedicated role activation probe ambiguous")
            continue
        if "replication" in databases:
            require(method == "reject" or not can_match or loopback_rule(address, netmask),
                    "existing network HBA rules would authorize the new role outside the two replicas or loopback")
    return rules


def role_hba_rules(peers):
    for peer in peers:
        yield "hostnossl", ("replication",), peer, "reject"
        yield "hostssl", ("replication",), peer, "scram-sha-256"
    for kind, cidr in (("local", ""), ("host", "0.0.0.0/0"), ("host", "::/0")):
        yield kind, ("all", "replication"), cidr, "reject"


def hba_prefix(peers):
    lines = [f"# {MARK}"]
    for kind, databases, cidr, method in role_hba_rules(peers):
        address = f"{cidr} " if cidr else ""
        lines.append(f"{kind} {','.join(databases)} {ROLE} {address}{method}")
    return ("\n".join(lines) + "\n").encode("ascii")


def exact_candidate_rules(observed, before, peers, hba):
    expected = []
    for kind, databases, cidr, method in role_hba_rules(peers):
        network = ipaddress.ip_network(cidr) if cidr else None
        address = str(network.network_address) if network else None
        netmask = str(network.netmask) if network else None
        expected.append([hba, kind, list(databases), [ROLE], address, netmask, method, False])
    return observed is not None and [rule[1:] for rule in observed] == expected + [rule[1:] for rule in before]


# Operate as the image's PostgreSQL OS account. Never traverse symlinked PGDATA/config paths.
FS = r'''
set -eu
export LC_ALL=C
umask 077
pgdata=$1 marker=$2 tls=$3 proc_pid1=$4
shift 4
cd "$pgdata"
valid() {
    test -f "$1" && test ! -L "$1" && test "$(stat -c %h "$1")" = 1 \
        && test "$(stat -c %u "$1")" = "$(id -u)" || return 1
    case "$(stat -c %a "$1")" in 600|640|644) ;; *) return 1 ;; esac
}
digest() { hash=$(sha256sum < "$1") && printf '%s\n' "${hash%% *}"; }
check() { valid "$1" && test "$(digest "$1")" = "$2"; }
auth_syntax() {
    for auth_file in pg_hba.conf pg_ident.conf; do
        valid "$auth_file" || return 1
        awk '
            {
                line = $0
                # PostgreSQL joins physical lines before interpreting comments.
                if (line ~ /\\[[:space:]]*$/) exit 1
                sub(/#.*/, "", line)
                sub(/^[[:space:],]+/, "", line)
                if (tolower(line) ~ /^include/ || index(line, "@") || index(line, "\\") ||
                    index(line, sprintf("%c", 34)) || index(line, sprintf("%c", 39))) exit 1
            }
        ' "$auth_file" || return 1
    done
}
absent() { test ! -e "$1" && test ! -L "$1"; }
root_ok() {
    test "$(pwd -P)" = "$pgdata" && test "$(stat -c %u .)" = "$(id -u)" || return 1
    case "$(stat -c %a .)" in 700|750) ;; *) return 1 ;; esac
}
postmaster_environment() {
    test -f postmaster.pid && test ! -L postmaster.pid || return 1
    IFS= read -r postmaster_pid < postmaster.pid || return 1
    test "$postmaster_pid" = 1 || return 1
    postgres=$(command -v postgres) || return 1
    test "$proc_pid1/exe" -ef "$postgres" || return 1
    # Check only whether a NUL-separated LANGUAGE entry has any value, even a newline.
    # The sentinel distinguishes end-of-file from an unreadable or failed procfs read.
    { od -An -v -tx1 < "$proc_pid1/environ" && printf '%s\n' end_of_environment; } 2>/dev/null |
        awk '
            $0 == "end_of_environment" { complete = 1; next }
            {
                for (i = 1; i <= NF; i++) {
                    if ($i == "00") { prefix = ""; count = 0 }
                    else if (count < 9) { prefix = prefix $i; count++ }
                    else if (prefix == "4c414e47554147453d") { nonempty_language = 1 }
                }
            }
            END { exit !(complete && !nonempty_language) }
        '
}
replace_hba() {
    expected=$1 proposed=$2
    check pg_hba.conf "$expected"
    tmp=$(mktemp "./.afterglow-hba.XXXXXXXX")
    trap 'rm -f -- "$tmp"' 0
    trap 'exit 1' HUP INT TERM
    cp --preserve=all -T -- pg_hba.conf "$tmp"
    cat > "$tmp"
    check "$tmp" "$proposed"
    sync "$tmp"
    check pg_hba.conf "$expected"
    mv -fT -- "$tmp" pg_hba.conf
    sync .
}
root_ok
case "$1" in
    inspect)
        postmaster_environment
        absent "$marker"
        absent "$tls"
        for leftover in ./.afterglow-hba.*; do absent "$leftover"; done
        valid pg_hba.conf
        valid postgresql.auto.conf
        valid postgresql.conf
        valid pg_ident.conf
        auth_syntax
        if grep -F 'afterglow-replication-preparation' pg_hba.conf >/dev/null; then
            exit 1
        else
            test "$?" = 1
        fi
        if grep -F 'afterglow-replication-preparation' postgresql.auto.conf >/dev/null; then
            exit 1
        else
            test "$?" = 1
        fi
        for file in pg_hba.conf postgresql.auto.conf postgresql.conf pg_ident.conf; do
            test "$(date -r "$file" +%s%6N)" -le "$2"
            digest "$file"
        done
        command -v openssl >/dev/null
        ;;
    reserve)
        postmaster_environment
        check pg_hba.conf "$2"
        check postgresql.auto.conf "$3"
        check postgresql.conf "$4"
        absent "$tls"
        mkdir -- "$tls"
        sync .
        ;;
    snapshot)
        case "$2" in pg_hba.conf|postgresql.auto.conf) ;; *) exit 1 ;; esac
        check "$2" "$3"
        test "$(stat -c %s "$2")" -le 16777216
        cat -- "$2"
        ;;
    verify)
        check pg_hba.conf "$2"
        check postgresql.auto.conf "$3"
        check postgresql.conf "$4"
        ;;
    asset)
        case "$2" in server.crt|server.key) ;; *) exit 1 ;; esac
        test -d "$tls" && test ! -L "$tls" && test "$(stat -c '%u:%a' "$tls")" = "$(id -u):700" || exit 1
        (set -C; cat > "$tls/$2")
        sync "$tls/$2" "$tls"
        digest "$tls/$2"
        ;;
    auth_syntax)
        auth_syntax
        ;;
    hba_check)
        check pg_hba.conf "$2"
        ;;
    reload_guard)
        postmaster_environment
        check postgresql.conf "$2"
        check pg_hba.conf "$3"
        check pg_ident.conf "$4"
        ;;
    install)
        postmaster_environment
        check postgresql.conf "$4"
        replace_hba "$2" "$3"
        ;;
    restore)
        postmaster_environment
        if check pg_hba.conf "$2"; then exit 0; fi
        replace_hba "$3" "$2"
        ;;
    *) exit 1 ;;
esac
'''


@dataclass(frozen=True)
class Baseline:
    state: dict
    hba: str
    auto: str
    config: str
    ident: str
    rules: list


class Primary:
    def __init__(self, args, run=command):
        self.args = args
        self.run = run
        self.container = None

    def inspect(self, target):
        return self.json("inspecting Docker container", [*DOCKER, "inspect", "--type", "container", "--format", INSPECT, target])

    def json(self, label, argv, data=None):
        try:
            return json.loads(self.run(label, argv, data))
        except (ValueError, UnicodeError):
            raise Refused(f"{label} returned invalid data") from None

    def exec(self, *argv):
        return [*DOCKER, "exec", "-i", "--user", "postgres", self.container, *argv]

    def psql_args(self, user):
        args = self.args
        return ("env", "-i", "PATH=/usr/local/bin:/usr/bin:/bin", "LC_ALL=C", "psql",
                "-X", "-w", "-qAt", "-v", "ON_ERROR_STOP=1", "-h", args.socket_directory,
                "-p", str(self.port), "-U", user, "-d", args.socket_database)

    def psql(self):
        return self.exec(*self.psql_args(self.args.socket_user))

    def sql(self, label, query):
        return self.json(label, self.psql(), b"SET search_path TO pg_catalog, pg_temp;\n" + query.encode("ascii"))

    def state(self):
        # pg_hba_file_rules follows configured references; inspect syntax before calling it.
        self.files("auth_syntax")
        return self.sql("reading PostgreSQL primary state", STATE)

    def files(self, action, *arguments, data=None):
        label = {
            "inspect": "checking PostgreSQL PID 1, diagnostic environment and source files",
            "auth_syntax": "checking that PostgreSQL authentication files use standalone rules",
        }.get(action, f"file operation {action}")
        return self.run(label, self.exec("sh", "-c", FS, "primary-files", self.pgdata, MARK, TLS, "/proc/1",
                                        action, *arguments), data)

    def preflight(self):
        args = self.args
        info = self.inspect(args.container)
        require(info.get("running") is True and info.get("image") == args.expected_image
                and re.fullmatch(r"[a-f0-9]{64}", info.get("id", "")), "container is not running the expected image")
        self.container = info["id"]
        self.port = args.socket_port
        identity = self.sql("reading PostgreSQL configuration paths", FILE_IDENTITY)
        self.pgdata = identity["data"]
        expected_mount(info, args, self.pgdata)
        require(identity["hba"] == f"{self.pgdata}/{HBA}" and identity["config"] == f"{self.pgdata}/postgresql.conf"
                and identity["ident"] == f"{self.pgdata}/pg_ident.conf",
                "HBA, ident and PostgreSQL configuration must be standard files directly in PGDATA")
        require(identity["port"] == self.port, "the supplied socket port does not match the primary")
        digests = self.files("inspect", str(identity["loaded_us"])).decode("ascii").splitlines()
        require(len(digests) == 4 and all(re.fullmatch(r"[0-9a-f]{64}", d) for d in digests), "invalid file snapshot")
        state = self.state()
        require(all(state[field] == identity[field] for field in identity),
                "PostgreSQL configuration paths or reload time changed while checking source files")
        source_state(state, args.system_identifier, args.server_name)
        self.tls_probe_address(state["listen"])
        wal_floor(state, args.wal_keep_size_mb)
        rules = source_rules(state, args.socket_database)
        self.check_tls_probe_support()
        current = self.state()
        require(current == state, "PostgreSQL changed while checking source configuration")
        return Baseline(state, *digests, rules)

    def same_primary(self, baseline, state):
        require(not state["recovery"] and state["system"] == baseline.state["system"]
                and state["started"] == baseline.state["started"], "PostgreSQL primary identity changed during preparation")

    def reload(self, baseline, expected, hba_digest):
        current = self.state()
        self.unchanged_config(baseline, current)
        require(current == expected, "PostgreSQL state changed before configuration reload")
        self.files("reload_guard", baseline.config, hba_digest, baseline.ident)
        require(self.sql("requesting PostgreSQL configuration reload", "SELECT to_json(pg_reload_conf());") is True,
                "PostgreSQL refused reload")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            state = self.state()
            self.unchanged_config(baseline, state)
            if state["loaded"] != expected["loaded"]:
                require(not state["unloaded_config"], "unreviewed configuration changes remain after reload")
                self.files("reload_guard", baseline.config, hba_digest, baseline.ident)
                return state
            time.sleep(0.1)
        raise Refused("PostgreSQL did not report a new configuration load")

    def tls_probe_address(self, listen):
        address = str(self.args.server_name)
        bindings = {entry.strip() for entry in listen.split(",")}
        if address not in bindings:
            require(bindings.intersection({"*", "0.0.0.0"}), "certificate IPv4 SAN is not in the primary listen addresses")
            # A wildcard bind is safe only when the SAN address is local to this network namespace.
            self.run("checking wildcard TLS probe address is local", self.exec(
                "awk", "-v", f"address={address}",
                r'($1 == "|--" || $1 == "+--") && $2 == address { local = 1; next }'
                r' local && $1 == "/32" && $2 == "host" && $3 == "LOCAL" { found = 1 }'
                r' { local = 0 } END { exit !found }', "/proc/net/fib_trie"))
        return address

    def check_tls_probe_support(self):
        # OpenSSL prints its option list to stderr. Capture it without starting a connection.
        script = 'help=$(openssl s_client -help 2>&1) && printf "%s\\n" "$help"'
        listing = self.run("checking container OpenSSL s_client options",
                           self.exec("sh", "-c", script, "primary-tls-help"))
        advertised = {line.split()[0] for line in listing.splitlines() if line.strip()}
        require({b"-starttls", b"-connect", b"-showcerts", b"-purpose", b"-verify_ip", b"-verify_return_error",
                 b"-no-CApath", b"-no-CAstore", b"-CAfile"} <= advertised,
                "container OpenSSL s_client lacks required PostgreSQL TLS verification options")

    def check_live_tls(self, leaf, ca, listen):
        try:
            address = self.tls_probe_address(listen)
            # Copy only the public CA to a private ephemeral location outside PGDATA.
            script = """
set -eu
umask 077
ca=$(mktemp /tmp/primary-public-ca.XXXXXXXX)
trap 'rm -f -- "$ca"' 0
trap 'exit 1' HUP INT TERM
cat > "$ca"
openssl s_client -starttls postgres -connect "$1" -showcerts -verify_ip "$2" \\
    -purpose sslserver -verify_return_error -no-CApath -no-CAstore -CAfile "$ca" </dev/null
"""
            stdout = self.run("verifying the PostgreSQL certificate and CA on the live listener",
                              self.exec("sh", "-c", script, "primary-tls", f"{address}:{self.port}", address), ca)
        except OutcomeUnknown:
            # No PostgreSQL configuration write is in flight; guarded SSL restoration remains possible.
            raise Refused("live PostgreSQL TLS probe timed out") from None
        require(leaf_bytes(stdout) == leaf, "reloaded primary is not serving the expected certificate")

    def prove_active_hba(self):
        # pg_hba_file_rules parses disk. An explicit live reject is distinct from
        # an implicit no-entry reject, password challenge, or missing role error.
        script = r'''
expected=$1
shift
status=0
diagnostic=$("$@" -c 'SELECT 1;' </dev/null 2>&1) || status=$?
test "$status" = 2 || exit 1
case "$diagnostic" in
    "psql: error: "*"$expected") exit 0 ;;
    *) exit 1 ;;
esac
'''
        expected = (f'FATAL:  pg_hba.conf rejects connection for host "[local]", user "{ROLE}", '
                    f'database "{self.args.socket_database}", no encryption')
        try:
            self.run("verifying the active restrictive HBA",
                     self.exec("sh", "-c", script, "primary-hba-probe", expected, *self.psql_args(ROLE)))
        except Refused:
            raise Refused("could not verify the active restrictive HBA before role creation") from None

    def create_role(self, verifier):
        # COPY keeps both plaintext and verifier out of SQL statement text. Only the verifier
        # reaches the server. Disable stock statement, error-context and parameter logging first.
        sql = f"""BEGIN;
SET LOCAL search_path TO pg_catalog, pg_temp;
SET LOCAL log_statement = 'none';
SET LOCAL log_min_messages = 'panic';
SET LOCAL log_min_error_statement = 'panic';
SET LOCAL log_parameter_max_length = 0;
SET LOCAL log_parameter_max_length_on_error = 0;
SELECT set_config(name, value, true) FROM (VALUES
 ('pgaudit.log', 'none'), ('pg_stat_statements.track', 'none'), ('auto_explain.log_min_duration', '-1')
) AS settings(name, value) WHERE current_setting(name, true) IS NOT NULL;
CREATE TEMP TABLE replication_verifier (secret text NOT NULL) ON COMMIT DROP;
COPY pg_temp.replication_verifier FROM STDIN;
""".encode("ascii") + verifier + f"""
\\.
DO $create_role$
BEGIN
  IF pg_is_in_recovery() OR (SELECT system_identifier::text FROM pg_control_system()) <> '{self.args.system_identifier}' THEN
    RAISE EXCEPTION 'wrong PostgreSQL primary';
  END IF;
  EXECUTE format('CREATE ROLE {ROLE} LOGIN REPLICATION NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS PASSWORD %L',
                 (SELECT secret FROM pg_temp.replication_verifier));
END;
$create_role$;
COMMIT;
""".encode("ascii")
        self.run("creating the dedicated replication role", self.psql(), sql)

    def role_proof(self):
        return self.sql("checking the dedicated replication role", f"""
SELECT coalesce((SELECT json_build_object('exists', true, 'matches',
        rolcanlogin AND rolreplication AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolinherit OR rolbypassrls)
        AND rolvaliduntil IS NULL AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = r.oid),
        'verifier', md5(rolpassword)) FROM pg_authid r WHERE rolname = '{ROLE}'),
        json_build_object('exists', false));
""")

    def receipt(self, event, **fields):
        self.host_receipt.event(event, **fields)

    def unchanged_config(self, baseline, state):
        self.same_primary(baseline, state)
        require(all(state[field] == baseline.state[field] for field in (
            "listen", "listen_source", "listen_rows", "file_errors", "restart_pending", "config_digest",
            "config", "ident", "hba", "data", "port", "version", "lc_messages",
        )),
                "unrelated PostgreSQL settings changed or configuration no longer parses")

    def native_settings(self, baseline, wal_target, confirmed):
        settings = {name: value for name, value in SSL_PATHS.items() if name != "ssl"}
        if self.args.wal_keep_size_mb is not None:
            settings["wal_keep_size"] = f"{wal_target}MB"
        settings["ssl"] = "on"
        auto_path = f"{self.pgdata}/{AUTO}"
        remaining = list(baseline.state["managed"])
        for name, value in settings.items():
            live = self.state()
            self.unchanged_config(baseline, live)
            require(live["managed"] == remaining and live["loaded"] == baseline.state["loaded"]
                    and live["hba_rules"] == baseline.rules and live["wal_ok"] and not live["role"],
                    "PostgreSQL state changed before native configuration write")
            wal_floor(live, self.args.wal_keep_size_mb)
            self.receipt("alter_system_attempt", name=name, value=value)
            self.files("reload_guard", baseline.config, baseline.hba, baseline.ident)
            # Fixed setting names and values accepted here; no operator paths or credentials in SQL.
            try:
                self.run(f"setting {name} with ALTER SYSTEM", self.psql(),
                         f"ALTER SYSTEM SET {name} = '{value}';\n".encode("ascii"))
            except Refused as error:
                raise OutcomeUnknown(f"{error}; native write confirmation unavailable") from None
            remaining = [row for row in remaining if row[:2] != [auto_path, name]]
            remaining.append([auto_path, name, value])
            pending = self.state()
            self.unchanged_config(baseline, pending)
            require(sorted(pending["managed"]) == sorted(remaining),
                    "on-disk PostgreSQL settings differ from the confirmed native writes")
            remaining = pending["managed"]
            confirmed.append(name)
            self.receipt("alter_system_confirmed_on_disk", name=name, value=value)
        return pending

    def restore_unverified_ssl(self, baseline, confirmed):
        ssl_names = [name for name in reversed(confirmed) if name in SSL_PATHS]
        if not ssl_names:
            return "no confirmed TLS settings to restore"
        remaining = list(baseline.state["managed"])
        auto_path = f"{self.pgdata}/{AUTO}"
        values = SSL_PATHS | {"wal_keep_size": f"{self.args.wal_keep_size_mb}MB"}
        for name in confirmed:
            remaining = [row for row in remaining if row[:2] != [auto_path, name]]
            remaining.append([auto_path, name, values[name]])
        try:
            for name in ssl_names:
                live = self.state()
                self.unchanged_config(baseline, live)
                require(sorted(live["managed"]) == sorted(remaining) and live["hba_rules"] == baseline.rules
                        and not live["role"], "managed settings or HBA changed before SSL restoration")
                self.files("reload_guard", baseline.config, baseline.hba, baseline.ident)
                self.receipt("ssl_reset_attempt", name=name)
                self.run(f"restoring {name} with ALTER SYSTEM", self.psql(),
                         f"ALTER SYSTEM RESET {name};\n".encode("ascii"))
                remaining.remove([auto_path, name, values[name]])
                pending = self.state()
                self.unchanged_config(baseline, pending)
                require(sorted(pending["managed"]) == sorted(remaining),
                        "SSL reset could not be confirmed on disk")
                self.receipt("ssl_reset_confirmed_on_disk", name=name)
            require(pending["hba_rules"] == baseline.rules and not pending["role"], "HBA or role changed before restore reload")
            self.receipt("ssl_restore_reload_attempt")
            live = self.reload(baseline, pending, baseline.hba)
            require(all(live[name] == baseline.state[name] for name in ("ssl", "cert", "key"))
                    and live["hba_rules"] == baseline.rules and sorted(live["managed"]) == sorted(remaining),
                    "SSL restore reload could not be confirmed")
            self.receipt("ssl_restore_reload_confirmed", wal_keep_effective_mb=live["wal_keep"])
            return "prior SSL settings restored and reload verified; WAL setting not reset"
        except (Refused, OSError, KeyboardInterrupt, KeyError, TypeError, ValueError):
            return "SSL restoration unverified; inspect receipt before restart or further changes"

    def apply(self, baseline, cert, key, ca, leaf, verifier, host_receipt):
        self.host_receipt = host_receipt
        original_hba = None
        hba_attempt = None
        hba_installed = False
        owned_role = False
        role_status = "not attempted"
        reserved = False
        native_attempted = False
        confirmed = []
        tls_verified = False
        current_label = "exclusive reservation"
        try:
            require(self.state() == baseline.state, "PostgreSQL state changed since preflight")
            self.host_receipt.reserve()
            reserved = True
            wal_target = wal_floor(baseline.state, self.args.wal_keep_size_mb)
            self.receipt("baseline", system_identifier=baseline.state["system"], postgres_started=baseline.state["started"],
                         primary_container_id=self.container, original_hba_sha256=baseline.hba,
                         original_auto_sha256=baseline.auto, wal_keep_previous_mb=baseline.state["wal_keep"],
                         wal_keep_previous_source=baseline.state["wal_source"],
                         wal_keep_requested_mb=self.args.wal_keep_size_mb, previous_ssl="off", replicas=self.args.replica,
                         listen_address=baseline.state["listen"], listen_source=baseline.state["listen_source"],
                         lc_messages=baseline.state["lc_messages"],
                         known_listener_conflict=bool(baseline.state["file_errors"]))
            original_hba = self.snapshot(HBA, baseline.hba)
            candidate = hba_prefix(self.args.replica) + original_hba
            proposed_hba = hashlib.sha256(candidate).hexdigest()
            self.host_receipt.backup(f"{HBA}.proposed", candidate)
            self.snapshot(AUTO, baseline.auto)
            self.receipt("private_tls_directory_attempt")
            self.files("reserve", baseline.hba, baseline.auto, baseline.config)
            self.receipt("private_tls_directory_created")
            current_label = "installing private TLS files"
            for name, data in (("server.crt", cert), ("server.key", key)):
                self.receipt("private_tls_file_attempt", name=name)
                require(self.files("asset", name, data=data).strip() == hashlib.sha256(data).hexdigest().encode(),
                        "installed TLS file does not match the validated input")
                self.receipt("private_tls_file_verified", name=name)
            self.files("verify", baseline.hba, baseline.auto, baseline.config)
            require(self.state() == baseline.state, "PostgreSQL changed before native configuration writes")
            current_label = "setting and checking SSL before changing HBA"
            native_attempted = True
            pending = self.native_settings(baseline, wal_target, confirmed)
            require(pending["hba_rules"] == baseline.rules and pending["loaded"] == baseline.state["loaded"]
                    and not pending["role"], "source PostgreSQL changed before SSL reload")
            self.files("hba_check", baseline.hba)
            self.receipt("configuration_reload_attempt")
            live = self.reload(baseline, pending, baseline.hba)
            self.unchanged_config(baseline, live)
            require(live["ssl"] == "on" and live["cert"] == f"{TLS}/server.crt" and live["key"] == f"{TLS}/server.key"
                    and live["hba_rules"] == baseline.rules and live["managed"] == pending["managed"]
                    and live["wal_keep"] == wal_target and live["wal_ok"] and not live["role"],
                    "live PostgreSQL settings did not match the native writes")
            self.check_live_tls(leaf, ca, live["listen"])
            tls_verified = True
            self.receipt("live_tls_verified", wal_keep_effective_mb=live["wal_keep"])
            current_label = "installing and checking HBA"
            self.receipt("hba_install_attempt", proposed_sha256=proposed_hba)
            hba_attempt = proposed_hba
            self.files("install", baseline.hba, proposed_hba, baseline.config, data=candidate)
            hba_installed = True
            pending = self.state()
            self.unchanged_config(baseline, pending)
            require(pending["loaded"] == live["loaded"] and pending["managed"] == live["managed"]
                    and exact_candidate_rules(pending["hba_rules"], baseline.rules, self.args.replica, pending["hba"]),
                    "staged HBA did not parse as the original rules plus the exact dedicated role rules")
            state = self.reload(baseline, pending, proposed_hba)
            self.unchanged_config(baseline, state)
            require(state["hba_rules"] == pending["hba_rules"] and state["wal_ok"] and not state["role"]
                    and state["ssl"] == "on" and state["managed"] == pending["managed"],
                    "primary changed before dedicated role creation")
            self.files("hba_check", proposed_hba)
            self.receipt("hba_reload_observed", proposed_sha256=proposed_hba)
            current_label = "verifying the active restrictive HBA before role creation"
            self.prove_active_hba()
            require(self.state() == state, "PostgreSQL state changed during the active HBA probe")
            self.files("reload_guard", baseline.config, proposed_hba, baseline.ident)
            self.receipt("active_hba_reject_verified")
            current_label = "creating and verifying the dedicated role"
            self.receipt("role_creation_attempt", role=ROLE)
            role_status = "unknown"
            role_error = None
            try:
                self.create_role(verifier)
            except Refused as error:
                role_error = error
            proof = self.role_proof()
            owned_role = bool(proof.get("matches") and proof.get("verifier") == hashlib.md5(verifier).hexdigest())
            role_status = "verified" if owned_role else "present, not verified" if proof["exists"] else "absent"
            if not proof["exists"] and role_error is not None:
                role_status = "unverified; role creation may not have finished"
            require(owned_role, str(role_error) if role_error else "dedicated role verification failed")
            current_label = "writing the completion marker"
            self.receipt("complete", role=ROLE, wal_keep_effective_mb=state["wal_keep"], hba_sha256=proposed_hba)
        except (Refused, OSError, KeyboardInterrupt, KeyError, TypeError, ValueError) as error:
            reason = str(error) if isinstance(error, Refused) else "interrupted or invalid operation output"
            hba_status = "not changed"
            if owned_role:
                hba_status = "prepared; role verified"
            elif hba_attempt and not hba_installed:
                hba_status = "install outcome unverified; confirm helper exit before restoring or reloading"
            elif hba_attempt and role_status not in ("not attempted", "absent"):
                hba_status = "verified restrictive HBA retained; role present or outcome unverified"
            elif hba_attempt:
                hba_status = self.restore_hba(baseline, hba_attempt, original_hba, live["managed"])
            config = "native settings not attempted"
            if native_attempted:
                if tls_verified:
                    config = "verified TLS and WAL retained"
                elif isinstance(error, (OutcomeUnknown, KeyboardInterrupt)):
                    config = "native write/reload outcome unverified; no automatic SSL reset"
                else:
                    config = self.restore_unverified_ssl(baseline, confirmed)
            journal = "reservation unconfirmed; inspect marker directory before retrying"
            if reserved:
                journal = "journal and any completed snapshots retained in --receipt-dir"
                try:
                    observed = self.state()
                    self.same_primary(baseline, observed)
                    self.receipt("failure", phase=current_label, hba_status=hba_status, role_status=role_status,
                                 native_status=config,
                                 wal_keep_effective_mb=observed["wal_keep"], ssl_active=observed["ssl"],
                                 changed_on_disk=[name for source, name, value in observed["managed"]
                                                  if [source, name, value] not in baseline.state["managed"]])
                except (Refused, OSError, KeyboardInterrupt, KeyError, TypeError, ValueError):
                    journal += "; final state could not be recorded"
            raise Refused(f"{current_label}: {reason}; HBA: {hba_status}; {config}; role: {role_status}; {journal}") from None

    def snapshot(self, name, digest):
        data = self.files("snapshot", name, digest)
        require(hashlib.sha256(data).hexdigest() == digest, "original configuration changed while copying backup")
        self.host_receipt.backup(f"{name}.original", data)
        return data

    def restore_hba(self, baseline, proposed, original, expected_settings):
        try:
            live = self.state()
            self.unchanged_config(baseline, live)
            require(live["managed"] == expected_settings and not live["unloaded_config"],
                    "unreviewed configuration changes prevent safe HBA restore")
            if live["role"]:
                return "restrictive HBA retained; dedicated role is present"
            self.files("restore", baseline.hba, proposed, data=original)
            restored = self.state()
            require(restored["hba_rules"] == baseline.rules and not restored["role"],
                    "restored HBA rules differ or dedicated role appeared")
            self.unchanged_config(baseline, restored)
            require(restored["managed"] == expected_settings and not restored["unloaded_config"],
                    "unreviewed configuration changes prevent safe reload")
            live = self.reload(baseline, restored, baseline.hba)
            require(live["hba_rules"] == baseline.rules, "original HBA reload not verified")
            return "original bytes restored; reload observed"
        except (Refused, KeyboardInterrupt, KeyError, TypeError, ValueError):
            return "restore or reload unverified; check retained original before acting"


def prepare(args, run=command):
    cert = private_input(args.cert, "server certificate", 1024 * 1024, secret=False)
    key = private_input(args.key, "server key", 64 * 1024, secret=True)
    ca = private_input(args.ca, "public root CA", 64 * 1024, secret=False)
    leaf = check_certificate(cert, key, args.server_name, run)
    verify_ca(cert, ca, args.server_name, run)
    verifier = scram_verifier(private_input(args.password_file, "replication password", 258, secret=True))
    with Receipt(args.receipt_dir).checked() as host_receipt:
        primary = Primary(args, run)
        baseline = primary.preflight()
        if args.mode == "apply":
            primary.apply(baseline, cert, key, ca, leaf, verifier, host_receipt)
            return "Prepared PostgreSQL primary: live TLS and dedicated replication role verified. No restart performed."
        return "Dry run passed: inputs and running primary checked; no configuration or role changes made."


def main(argv=None):
    try:
        print(prepare(arguments(argv)))
    except Refused as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 1
    except (KeyError, TypeError, ValueError, KeyboardInterrupt):
        print("Refused: interrupted or invalid response; raw diagnostics withheld", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
