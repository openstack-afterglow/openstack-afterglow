import base64
from contextlib import nullcontext
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import prepare as operator


PGDATA = "/pgdata"
HBA = f"{PGDATA}/{operator.HBA}"
IMAGE = "sha256:" + "a" * 64
SYSTEM = "12345"
PEERS = ("10.20.0.12/32", "10.20.0.13/32")
KEY = b"-----BEGIN " + b"PRIVATE KEY-----\nAAAA\n-----END " + b"PRIVATE KEY-----\n"
PUBLIC = b"-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----\n"
PASSWORD = b"dummy-test-password-1234"
S_CLIENT_HELP = (b" -starttls value\n -connect value\n -showcerts\n -purpose value\n -verify_ip value\n"
                 b" -verify_return_error\n -no-CApath\n -no-CAstore\n -CAfile infile\n")
DIGESTS = ("b" * 64, "c" * 64, "d" * 64, "e" * 64)


def certificate(ip=b"\x0a\x14\x00\x0b", dns=b"primary.example"):
    def der(tag, value):
        return bytes((tag, len(value))) + value

    names = der(0x30, der(0x87, ip) + der(0x82, dns))
    san = der(0x30, der(6, b"\x55\x1d\x11") + der(4, names))
    tbs = der(0x30, der(0xA3, der(0x30, san)))
    fixture = der(0x30, tbs + der(0x30, b"") + der(3, b"\x00"))
    return b"-----BEGIN CERTIFICATE-----\n" + base64.b64encode(fixture) + b"\n-----END CERTIFICATE-----\n"


def args(mode="dry-run", *extra, exclusive=True):
    options = ["--exclusive-config"] if exclusive else []
    return operator.arguments([mode, "--container", "primary", "--expected-image", IMAGE, "--volume", "existing",
                               "--system-identifier", SYSTEM, "--socket-user", "postgres", "--socket-database", "postgres",
                               "--server-name", "10.20.0.11", "--replica", PEERS[0], "--replica", PEERS[1],
                               "--cert", "/dummy/cert", "--key", "/dummy/key", "--password-file", "/dummy/password",
                               "--ca", "/dummy/ca", "--receipt-dir", "/etc/root-stage/receipt", *options, *extra])


def state():
    return dict(system=SYSTEM, started="first start", loaded="first load", loaded_us=2000000000000000,
                version=160014, recovery=False,
                admin=True, role=False, data=PGDATA, hba=HBA, config=f"{PGDATA}/postgresql.conf", port=5432,
                listen="10.20.0.11", ssl="off", cert="server.crt", key="server.key", wal_keep=0, wal_source="default",
                listen_source="configuration file", ident=f"{PGDATA}/pg_ident.conf",
                lc_messages=["en_US.utf8", "configuration file"],
                wal_ok=True, ssl_configured=False, file_errors=[], restart_pending=[], listen_rows=[], unloaded_config=False,
                config_digest="original", managed=[],
                hba_rules=[
                    [1, HBA, "local", ["replication"], ["all"], None, None, "trust", False],
                    [2, HBA, "host", ["replication"], ["all"], "127.0.0.1", "255.255.255.255", "trust", False],
                    [3, HBA, "host", ["replication"], ["all"], "::1", "ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff", "trust", False],
                    [4, HBA, "host", ["all"], ["all"], "all", None, "scram-sha-256", False],
                ])


def listener_conflict():
    result = state()
    row = [result["config"], 42, "listen_addresses", "*", False, "setting could not be applied"]
    return result | dict(listen_source="command line", file_errors=[row], listen_rows=[row],
                         restart_pending=[["listen_addresses", "postmaster", "command line"]])


def info():
    return dict(id="0" * 64, image=IMAGE, running=True,
                mounts=[dict(Type="volume", Name="existing", Destination=PGDATA, RW=True, Source="/var/lib/docker/volume")])


def wire(value):
    return json.dumps(value).encode()


class TestValidation(unittest.TestCase):
    def test_both_modes_require_operator_exclusivity(self):
        for mode in ("dry-run", "apply"):
            with self.subTest(mode=mode):
                with self.assertRaisesRegex(operator.Refused, "require --exclusive-config"):
                    args(mode, exclusive=False)
                self.assertTrue(args(mode).exclusive_config)

    def test_exact_distinct_unicast_ipv4(self):
        self.assertEqual(operator.ipv4_pair(PEERS), PEERS)
        for peer in (PEERS[0], "10.20.0.13", "10.20.0.0/24", "::1/32", "127.0.0.1/32", "255.255.255.255/32",
                     "224.0.0.1/32", "0.0.0.0/32"):
            with self.subTest(peer=peer), self.assertRaisesRegex(operator.Refused, "replicas"):
                operator.ipv4_pair([PEERS[0], peer])

    def test_wrong_or_missing_san_does_not_fall_back_to_cn(self):
        wrong = certificate(ip=b"\x0a\x14\x00\x63", dns=b"primary.example, IP Address:10.20.0.11")
        with self.assertRaisesRegex(operator.Refused, "exact required IPv4 SAN"):
            operator.check_certificate(wrong, KEY, operator.server_name("10.20.0.11"), lambda *_: self.fail("unexpected openssl"))

    def test_leaf_requires_exactly_one_pem(self):
        cert = certificate()
        second = b"-----BEGIN CERTIFICATE-----\nbroken body\n-----END CERTIFICATE-----\n"
        for input_cert in (cert + second, cert + cert, cert + second[:30]):
            with self.assertRaisesRegex(operator.Refused, "exactly one PEM"):
                operator.check_certificate(input_cert, KEY, operator.server_name("10.20.0.11"),
                                           lambda *_: self.fail("unexpected openssl"))

    def test_tls_probe_uses_the_certificate_ip_not_loopback(self):
        cert = certificate()
        calls = []

        def run(label, argv, data=None):
            calls.append((argv[8:], data))
            return cert

        primary = operator.Primary(args(), run)
        primary.container, primary.port = info()["id"], 5432
        primary.check_live_tls(operator.leaf_bytes(cert), cert, "10.20.0.11")
        [(probe, supplied_ca)] = calls
        self.assertEqual(probe[-3:], ["primary-tls", "10.20.0.11:5432", "10.20.0.11"])
        self.assertIn("openssl s_client -starttls postgres", probe[2])
        self.assertIn('-verify_ip "$2"', probe[2])
        self.assertIn('-verify_return_error -no-CApath -no-CAstore -CAfile "$ca"', probe[2])
        self.assertEqual(supplied_ca, cert)
        for listen in ("", "10.20.0.110, 127.0.0.1", "primary.example", "::"):
            with self.subTest(listen=listen), self.assertRaisesRegex(operator.Refused, "listen addresses"):
                primary.check_live_tls(operator.leaf_bytes(cert), cert, listen)
        self.assertEqual(len(calls), 1)
        for name in ("primary.example", "::1", "0.0.0.0"):
            with self.subTest(name=name), self.assertRaisesRegex(operator.Refused, "exact unicast IPv4"):
                operator.server_name(name)

    def test_tls_probe_timeout_is_definite_read_only_failure(self):
        def run(*_):
            raise operator.OutcomeUnknown("test diagnostics must not escape")

        primary = operator.Primary(args(), run)
        primary.container, primary.port = info()["id"], 5432
        cert = certificate()
        with self.assertRaisesRegex(operator.Refused, "^live PostgreSQL TLS probe timed out$") as failure:
            primary.check_live_tls(operator.leaf_bytes(cert), cert, "10.20.0.11")
        self.assertNotIsInstance(failure.exception, operator.OutcomeUnknown)

    def test_missing_openssl_tls_option_fails_preflight_capability_check(self):
        primary = operator.Primary(args(), lambda *_: S_CLIENT_HELP.replace(b" -no-CAstore\n", b""))
        primary.container = info()["id"]
        with self.assertRaisesRegex(operator.Refused, "lacks required"):
            primary.check_tls_probe_support()

    def test_active_hba_probe_accepts_only_explicit_local_reject(self):
        def run(label, argv):
            shell, flag, script, name, expected, *client = argv[8:]
            self.assertEqual(client[0:2], ["env", "-i"])
            self.assertEqual(client[client.index("-U") + 1], operator.ROLE)
            self.assertEqual(client[client.index("-h") + 1], "/var/run/postgresql")
            self.assertIn("-w", client)
            diagnostic = "psql: error: connection to server on socket failed: " + expected
            diagnostic = diagnostic.replace("pg_hba.conf rejects connection", message)
            result = subprocess.run([shell, flag, script, name, expected, "/bin/sh", "-c",
                                     'printf "%s\\n" "$1" >&2; exit "$2"', "dummy-psql", diagnostic, str(status)],
                                    capture_output=True, timeout=3, check=False)
            self.assertEqual(result.stdout + result.stderr, b"")
            if result.returncode:
                raise operator.Refused("raw diagnostics")
            return b""

        primary = operator.Primary(args(), run)
        primary.container, primary.port = info()["id"], 5432
        message, status = "pg_hba.conf rejects connection", 2
        primary.prove_active_hba()
        for message, status in (("no pg_hba.conf entry", 2), ("role does not exist", 2),
                                ("pg_hba.conf rejects connection", 0), ("no password supplied", 2)):
            with self.subTest(message=message, status=status):
                with self.assertRaisesRegex(operator.Refused, "^could not verify the active restrictive HBA before role creation$"):
                    primary.prove_active_hba()
        with patch.object(primary, "run", side_effect=operator.OutcomeUnknown("raw timeout")):
            with self.assertRaisesRegex(operator.Refused, "^could not verify the active restrictive HBA before role creation$"):
                primary.prove_active_hba()

    def test_wildcard_probe_requires_local_ipv4(self):
        fib = b"   |-- 10.20.0.110\n      /32 host LOCAL\n   |-- 10.20.0.11\n      /32 link UNICAST\n"

        def run(label, argv, data=None):
            self.assertEqual(argv[8:11], ["awk", "-v", "address=10.20.0.11"])
            self.assertEqual(argv[-1], "/proc/net/fib_trie")
            # Run the real parser against a dummy kernel routing table, not the host table.
            result = subprocess.run(argv[8:-1], input=fib, capture_output=True, timeout=3, check=False)
            if result.returncode:
                raise operator.Refused("nonlocal IPv4 SAN")
            return result.stdout

        primary = operator.Primary(args(), run)
        primary.container = info()["id"]
        with self.assertRaisesRegex(operator.Refused, "nonlocal"):
            primary.tls_probe_address("*")
        fib += b"   |-- 10.20.0.11\n      /32 host LOCAL\n"
        self.assertEqual(primary.tls_probe_address(" 0.0.0.0 "), "10.20.0.11")

    def test_secret_mode_symlink_and_hardlink_are_refused(self):
        with tempfile.TemporaryDirectory() as path:
            secret = Path(path, "secret")
            secret.write_bytes(PASSWORD)
            secret.chmod(0o644)
            with self.assertRaisesRegex(operator.Refused, "permissions"):
                operator.private_input(secret, "replication password", 258, secret=True)
            secret.chmod(0o600)
            self.assertEqual(operator.private_input(secret, "replication password", 258, secret=True), PASSWORD)
            link = Path(path, "link")
            link.symlink_to(secret)
            with self.assertRaisesRegex(operator.Refused, "open"):
                operator.private_input(link, "replication password", 258, secret=True)
            link.unlink()
            link.hardlink_to(secret)
            with self.assertRaisesRegex(operator.Refused, "identity"):
                operator.private_input(secret, "replication password", 258, secret=True)

    def test_wrong_image_volume_and_nested_mount(self):
        for change in ({"image": "sha256:" + "9" * 64}, {"running": False},
                       {"mounts": [dict(Type="volume", Name="other", Destination=PGDATA, RW=True)]},
                       {"mounts": info()["mounts"] + [dict(Type="bind", Destination=f"{PGDATA}/pg_wal")]}):
            with self.subTest(change=change), self.assertRaises(operator.Refused):
                operator.expected_mount(info() | change, args(), PGDATA)
        with self.assertRaisesRegex(operator.Refused, "outside PostgreSQL storage"):
            operator.expected_mount(info(), args("dry-run", "--receipt-dir", "/var/lib/docker/volume/receipt"), PGDATA)

    def test_wrong_system_recovery_role_and_config_are_refused(self):
        for change in (dict(system="9876"), dict(recovery=True), dict(role=True), dict(file_errors=[[None, None, None]]),
                       dict(ssl="on"), dict(ssl_configured=True), dict(wal_ok=False), dict(unloaded_config=True)):
            with self.subTest(change=change), self.assertRaises(operator.Refused):
                operator.source_state(state() | change, SYSTEM, args().server_name)

    def test_server_diagnostic_locale_has_to_be_english_and_not_session_specific(self):
        for locale in ("C", "POSIX", "C.UTF-8", "C.utf8", "en_US.utf8"):
            operator.source_state(state() | dict(lc_messages=[locale, "command line"]), SYSTEM, args().server_name)
        for override in (["ko_KR.utf8", "configuration file"], ["en_US.utf8", "user"],
                         ["C", "database"], ["C", "client"], ["C", "session"]):
            with self.subTest(override=override), self.assertRaisesRegex(operator.Refused, "lc_messages"):
                operator.source_state(state() | dict(lc_messages=override), SYSTEM, args().server_name)

    def test_only_exact_listener_conflict_is_accepted(self):
        source = listener_conflict()
        operator.source_state(state(), SYSTEM, args().server_name)
        operator.source_state(source, SYSTEM, args().server_name)
        error = source["file_errors"][0]
        for change in (
            dict(file_errors=[error, [None, None, None, None, False, "syntax error"]]),
            dict(restart_pending=source["restart_pending"] + [["port", "postmaster", "configuration file"]]),
            dict(file_errors=[], listen_rows=[]), dict(restart_pending=[]),
            dict(listen_source="configuration file"), dict(listen="10.20.0.99"),
            dict(listen_rows=[error, error]),
            dict(listen_rows=[[f"{PGDATA}/postgresql.auto.conf", *error[1:]]], file_errors=[[f"{PGDATA}/postgresql.auto.conf", *error[1:]]]),
            dict(listen_rows=[error[:3] + ["127.0.0.1", *error[4:]]], file_errors=[error[:3] + ["127.0.0.1", *error[4:]]]),
        ):
            with self.subTest(change=change), self.assertRaises(operator.Refused):
                operator.source_state(source | change, SYSTEM, args().server_name)

    def test_listener_baseline_checked_before_and_after_reload(self):
        source = listener_conflict()
        baseline = operator.Baseline(source, *DIGESTS, source["hba_rules"])
        role = operator.Primary(args())
        role.files = lambda *_, **__: b""
        good = source | dict(loaded="new load")
        for change in (dict(started="restarted"), dict(listen="10.20.0.99"), dict(listen_source="default"),
                       dict(file_errors=[]), dict(restart_pending=[]),
                       dict(lc_messages=["ko_KR.utf8", "configuration file"]), dict(lc_messages=["en_US.utf8", "user"]),
                       dict(listen_rows=[[source["config"], 43, *source["listen_rows"][0][2:]]])):
            with self.subTest(change=change):
                role.state = lambda: source | change
                role.sql = lambda *_: self.fail("reload requested after baseline drift")
                with self.assertRaises(operator.Refused):
                    role.reload(baseline, source, baseline.hba)
                observed = iter((source, good | change))
                role.state = lambda: next(observed)
                role.sql = lambda *_: True
                with self.assertRaises(operator.Refused):
                    role.reload(baseline, source, baseline.hba)
        observed = iter((source, good))
        role.state = lambda: next(observed)
        self.assertEqual(role.reload(baseline, source, baseline.hba), good)

    def test_reload_uses_json_boolean_on_the_psql_wire(self):
        source = state()
        baseline = operator.Baseline(source, *DIGESTS, source["hba_rules"])
        loaded = source | dict(loaded="new load")

        def run(label, argv, sql):
            # psql prints bare SQL booleans as t/f, unlike JSON booleans.
            if sql.endswith(b"SELECT pg_reload_conf();"):
                return b"t\n"
            self.assertTrue(sql.endswith(b"SELECT to_json(pg_reload_conf());"))
            return b"true\n"

        primary = operator.Primary(args(), run)
        primary.container, primary.port = info()["id"], 5432
        primary.files = lambda *_, **__: b""
        states = iter((source, loaded))
        primary.state = lambda: next(states)
        self.assertEqual(primary.reload(baseline, source, baseline.hba), loaded)
        with self.assertRaisesRegex(operator.Refused, "returned invalid data"):
            primary.sql("raw boolean", "SELECT pg_reload_conf();")
        primary.run = lambda *_: b"false\n"
        primary.state = lambda: source
        with self.assertRaisesRegex(operator.Refused, "PostgreSQL refused reload"):
            primary.reload(baseline, source, baseline.hba)

    def test_conflicting_hba_rules_and_exact_candidate(self):
        source = state()
        self.assertEqual(operator.source_rules(source, "postgres"), source["hba_rules"])
        for change in ({2: "hostssl"}, {2: "hostnossl"}, {5: "all", 6: None},
                       {4: ["/^lumen_ha_"], 5: "all", 6: None}, {1: "/other/hba.conf"}, {8: True}):
            changed = copy.deepcopy(source)
            for index, value in change.items():
                changed["hba_rules"][1][index] = value
            with self.subTest(change=change), self.assertRaises(operator.Refused):
                operator.source_rules(changed, "postgres")
        added = [[2 * i + offset, HBA, kind, ["replication"], [operator.ROLE], peer.removesuffix("/32"),
                  "255.255.255.255", method, False]
                 for i, peer in enumerate(PEERS)
                 for offset, (kind, method) in enumerate((("hostnossl", "reject"), ("hostssl", "scram-sha-256")), 1)]
        added += [
            [5, HBA, "local", ["all", "replication"], [operator.ROLE], None, None, "reject", False],
            [6, HBA, "host", ["all", "replication"], [operator.ROLE], "0.0.0.0", "0.0.0.0", "reject", False],
            [7, HBA, "host", ["all", "replication"], [operator.ROLE], "::", "::", "reject", False],
        ]
        actual = added + source["hba_rules"]
        self.assertTrue(operator.exact_candidate_rules(actual, source["hba_rules"], PEERS, HBA))
        self.assertFalse(operator.exact_candidate_rules(actual[:-1], source["hba_rules"], PEERS, HBA))
        self.assertFalse(operator.exact_candidate_rules(actual[:4] + actual[5:], source["hba_rules"], PEERS, HBA))
        self.assertIn(f"local all,replication {operator.ROLE} reject\n".encode(), operator.hba_prefix(PEERS))

    def test_physical_only_local_reject_cannot_mask_normal_database_probe(self):
        source = state()
        source["hba_rules"][0][7] = "reject"
        self.assertEqual(operator.source_rules(source, "postgres"), source["hba_rules"])
        with self.assertRaisesRegex(operator.Refused, "activation probe ambiguous"):
            operator.source_rules(source, "replication")
        source["hba_rules"][0][3] = ["all", "replication"]
        with self.assertRaisesRegex(operator.Refused, "activation probe ambiguous"):
            operator.source_rules(source, "postgres")

    def test_wal_floor_cannot_lower_runtime_or_pending_config(self):
        self.assertEqual(operator.wal_floor(state(), 1024), 1024)
        for change in (dict(wal_keep=2048), dict(wal_source="command line"),
                       dict(managed=[[f"{PGDATA}/postgresql.auto.conf", "wal_keep_size", "2GB"]])):
            with self.subTest(change=change), self.assertRaises(operator.Refused):
                operator.wal_floor(state() | change, 1024)

    def test_dry_run_only_inspects_inputs_and_source(self):
        configured = args("dry-run", "--wal-keep-size-mb", "1024")
        seen = []

        def run(label, argv, data=None):
            seen.append(label)
            self.assertEqual(argv[0] in {"docker", "openssl"}, True)
            if argv[0] == "openssl":
                return {
                    "checking certificate validity": b"notBefore=Jan  1 00:00:00 2000 GMT\nnotAfter=Jan  1 00:00:00 2099 GMT\n",
                    "reading certificate public key": PUBLIC,
                    "checking private key": PUBLIC,
                }[label]
            self.assertEqual(tuple(argv[:3]), operator.DOCKER)
            if argv[3] == "inspect":
                return wire(info())
            self.assertEqual(argv[7], info()["id"])
            if argv[8] == "sh":
                if argv[-1] == "primary-tls-help":
                    self.assertIn("openssl s_client -help", argv[-2])
                    self.assertIsNone(data)
                    return S_CLIENT_HELP
                if argv[-1] == "auth_syntax":
                    self.assertIsNone(data)
                    return b""
                self.assertEqual(argv[-2:], ["inspect", str(state()["loaded_us"])])
                self.assertIsNone(data)
                return "\n".join(DIGESTS).encode()
            prefix = b"SET search_path TO pg_catalog, pg_temp;\n"
            if label == "reading PostgreSQL configuration paths":
                self.assertEqual(data, prefix + operator.FILE_IDENTITY.encode())
                self.assertNotIn(b"pg_hba_file_rules", data)
                return wire({key: state()[key] for key in ("data", "hba", "config", "ident", "port", "loaded_us")})
            self.assertEqual(data, prefix + operator.STATE.encode())
            self.assertEqual(seen[-2], "checking that PostgreSQL authentication files use standalone rules")
            return wire(state())

        with (patch.object(operator, "private_input", side_effect=(certificate(), KEY, certificate(), PASSWORD)),
              patch.object(operator, "verify_ca") as ca_verify,
              patch.object(operator.Receipt, "checked", return_value=nullcontext(None))):
            self.assertIn("no configuration or role changes", operator.prepare(configured, run))
            ca_verify.assert_called_once_with(certificate(), certificate(), configured.server_name, run)
        self.assertEqual(seen.count("reading PostgreSQL primary state"), 2)
        self.assertEqual(len(seen), 11)

    def test_invalid_auth_syntax_stops_preflight_before_postgresql_parses_references(self):
        def run(label, argv, data=None):
            if argv[3] == "inspect":
                return wire(info())
            if label == "reading PostgreSQL configuration paths":
                self.assertNotIn(b"pg_hba_file_rules", data)
                return wire({key: state()[key] for key in ("data", "hba", "config", "ident", "port", "loaded_us")})
            if argv[8] == "sh" and argv[-2] == "inspect":
                raise operator.Refused("unsupported authentication syntax")
            self.fail("unexpected PostgreSQL parsing or write after unsupported authentication syntax")

        with self.assertRaisesRegex(operator.Refused, "unsupported authentication syntax"):
            operator.Primary(args(), run).preflight()

    def test_role_secret_sent_only_as_verifier_via_copy_stdin(self):
        def run(label, argv, data):
            self.assertNotIn(PASSWORD.decode(), " ".join(argv))
            self.assertNotIn(verifier.decode(), " ".join(argv))
            self.assertNotIn(PASSWORD, data)
            self.assertIn(b"FROM STDIN;\n" + verifier + b"\n\\.\n", data)
            self.assertNotIn(b"CREATE ROLE " + verifier, data)
            return b""
        primary = operator.Primary(args(), run)
        primary.container = info()["id"]
        primary.port = 5432
        verifier = operator.scram_verifier(PASSWORD)
        primary.create_role(verifier)

    def test_alter_system_failure_records_attempt_and_never_rewrites_auto_file(self):
        snapshot = state()
        baseline = operator.Baseline(snapshot, *DIGESTS, snapshot["hba_rules"])
        events = []
        commands = []

        def run(label, argv, sql):
            commands.append(sql)
            name, value = re.fullmatch(rb"ALTER SYSTEM SET (\w+) = '([^']+)';\n", sql).groups()
            if name == b"ssl_key_file":
                raise operator.Refused("injected ALTER SYSTEM error")
            snapshot["managed"] = [[f"{PGDATA}/postgresql.auto.conf", name.decode(), value.decode()]]
            return b""

        primary = operator.Primary(args("apply", "--wal-keep-size-mb", "1024"), run)
        primary.pgdata, primary.port, primary.container = PGDATA, 5432, info()["id"]
        primary.state = lambda: copy.deepcopy(snapshot)
        primary.files = lambda *_, **__: b""
        primary.receipt = lambda event, **fields: events.append((event, fields))
        baseline = copy.deepcopy(baseline)
        confirmed = []
        with self.assertRaisesRegex(operator.OutcomeUnknown, "injected ALTER SYSTEM error"):
            primary.native_settings(baseline, 1024, confirmed)
        self.assertEqual(confirmed, ["ssl_cert_file"])
        self.assertEqual([event for event, _ in events], ["alter_system_attempt", "alter_system_confirmed_on_disk", "alter_system_attempt"])
        self.assertEqual(len(commands), 2)

    def test_native_ssl_restore_preserves_wal_and_refuses_config_drift(self):
        source = listener_conflict()
        baseline = operator.Baseline(source, *DIGESTS, source["hba_rules"])
        auto = f"{PGDATA}/{operator.AUTO}"
        values = operator.SSL_PATHS | {"wal_keep_size": "1024MB"}
        snapshot = source | dict(ssl="on", wal_keep=1024,
                                 managed=[[auto, name, value] for name, value in values.items()])
        calls = []

        def run(label, argv, sql):
            name = re.fullmatch(rb"ALTER SYSTEM RESET (\w+);\n", sql)[1].decode()
            calls.append(name)
            snapshot["managed"] = [row for row in snapshot["managed"] if row[1] != name]
            return b""

        primary = operator.Primary(args("apply", "--wal-keep-size-mb", "1024"), run)
        primary.pgdata, primary.port, primary.container = PGDATA, 5432, info()["id"]
        primary.state = lambda: copy.deepcopy(snapshot)
        primary.files = lambda *_, **__: b""
        primary.receipt = lambda *_, **__: None
        primary.reload = lambda _, pending, digest: pending | dict(ssl="off", cert=source["cert"], key=source["key"])
        snapshot["managed"].append([auto, "ssl", "off"])
        self.assertIn("unverified", primary.restore_unverified_ssl(baseline, list(values)))
        self.assertFalse(calls)
        snapshot["managed"].pop()
        self.assertIn("reload verified", primary.restore_unverified_ssl(baseline, list(values)))
        self.assertEqual(calls, ["ssl", "ssl_key_file", "ssl_cert_file"])
        self.assertEqual(snapshot["managed"], [[auto, "wal_keep_size", "1024MB"]])

    def test_hba_restore_does_not_expose_present_or_unobservable_role(self):
        current = state()
        baseline = operator.Baseline(current, *DIGESTS, current["hba_rules"])
        primary = operator.Primary(args("apply"))
        primary.files = lambda *_, **__: self.fail("HBA changed without proof of role absence")
        primary.state = lambda: current | dict(role=True)
        self.assertIn("restrictive HBA retained", primary.restore_hba(baseline, "candidate", b"original", []))
        with patch.object(primary, "state", side_effect=operator.Refused("cannot inspect role")):
            self.assertIn("unverified", primary.restore_hba(baseline, "candidate", b"original", []))


@unittest.skipUnless(sys.platform.startswith("linux") or os.environ.get("PRIMARY_GNU_FS_TESTS") == "1",
                     "filesystem integration uses GNU coreutils")
class TestContainerFilesystem(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.data = Path(scratch.name).resolve()
        self.original = {operator.HBA: b"# retain exact bytes\r\nlocal all all trust", operator.AUTO: b"# original auto\n",
                         "postgresql.conf": b"# main\n", "pg_ident.conf": b"# unchanged identity mappings\n"}
        self.hashes = tuple(hashlib.sha256(data).hexdigest() for data in self.original.values())
        for name, data in self.original.items():
            file = self.data / name
            file.write_bytes(data)
            file.chmod(0o600)
        self.loaded = "2000000000000000"
        self.proc = self.data / "fake-pid1"
        self.proc.mkdir()
        self.env = self.proc / "environ"
        self.env.write_bytes(b"UNRELATED=redacted-fixture\0")
        postgres = self.proc / "postgres"
        postgres.touch()
        postgres.chmod(0o700)
        (self.proc / "exe").symlink_to(postgres)
        (self.data / "postmaster.pid").write_text("1\n")

    def fs(self, action, *argv, data=b""):
        env = os.environ | {"PATH": f"{self.proc}:{os.environ['PATH']}"}
        return subprocess.run(["sh", "-c", operator.FS, "primary-files", str(self.data), operator.MARK, operator.TLS,
                               str(self.proc), action, *argv], input=data, capture_output=True, env=env,
                              timeout=3, check=False)

    def test_read_only_then_refuse_marker_or_symlink(self):
        before = sorted(self.data.iterdir())
        result = self.fs("inspect", self.loaded)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(self.data.iterdir()), before)
        self.assertEqual(tuple(result.stdout.decode().splitlines()), self.hashes)
        (self.data / operator.MARK).mkdir()
        self.assertNotEqual(self.fs("inspect", self.loaded).returncode, 0)
        (self.data / operator.MARK).rmdir()
        (self.data / operator.TLS).symlink_to("missing")
        self.assertNotEqual(self.fs("inspect", self.loaded).returncode, 0)
        (self.data / operator.TLS).unlink()
        self.assertNotEqual(self.fs("inspect", "1").returncode, 0)
        main = self.data / "postgresql.conf"
        main.unlink()
        main.symlink_to(self.data / operator.HBA)
        self.assertNotEqual(self.fs("inspect", self.loaded).returncode, 0)

    def test_auth_files_refuse_indirection_without_loading_references(self):
        invalid = (
            b'include_if_exists /never-open-this\n',
            b' , , include_if_exists /never-open-this\n',
            b'  "include_if_exists" /never-open-this\n',
            b'include_\\\nif_exists /never-open-this\n',
            b'local @/never-open-this all trust\n',
            b'local "all" all trust\n',
            b"local 'all' all trust\n",
            b'# continued comment \\\r\nlocal all all trust\n',
        )
        for name in (operator.HBA, "pg_ident.conf"):
            path = self.data / name
            for row in invalid:
                with self.subTest(name=name, row=row):
                    path.write_bytes(self.original[name] + b"\n" + row)
                    for action, argv in (("inspect", (self.loaded,)), ("auth_syntax", ())):
                        result = self.fs(action, *argv)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertEqual(result.stdout + result.stderr, b"")
                    self.assertEqual(path.read_bytes(), self.original[name] + b"\n" + row)
            path.write_bytes(self.original[name])

    def test_auth_syntax_accepts_plain_rules_and_inert_comments(self):
        hba = self.data / operator.HBA
        ident = self.data / "pg_ident.conf"
        hba.write_bytes(b'# "include" @raw \\ example\nlocal all all trust # "quoted" @text\n')
        ident.write_bytes(b'# "include_dir" @raw \\ example\nmymap postgres dbadmin # @comment\n')
        self.assertEqual(self.fs("auth_syntax").returncode, 0)
        self.assertEqual(self.fs("inspect", self.loaded).returncode, 0)

    def test_hba_guard_preserves_original_and_concurrent_edits(self):
        self.assertNotEqual(self.fs("reserve", "0" * 64, *self.hashes[1:3]).returncode, 0)
        self.assertFalse((self.data / operator.MARK).exists())
        self.assertEqual(self.fs("reserve", *self.hashes[:3]).returncode, 0)
        self.assertFalse((self.data / operator.MARK).exists())
        original = self.fs("snapshot", operator.HBA, self.hashes[0])
        self.assertEqual(original.returncode, 0, original.stderr)
        self.assertEqual(original.stdout, self.original[operator.HBA])
        candidate = operator.hba_prefix(PEERS) + original.stdout
        proposed = hashlib.sha256(candidate).hexdigest()
        hba = self.data / operator.HBA
        self.assertNotEqual(self.fs("install", self.hashes[0], proposed, self.hashes[2], data=b"wrong").returncode, 0)
        self.assertEqual(hba.read_bytes(), original.stdout)
        self.assertEqual(self.fs("install", self.hashes[0], proposed, self.hashes[2], data=candidate).returncode, 0)
        self.assertEqual(hba.read_bytes(), candidate)
        self.assertEqual(self.fs("restore", self.hashes[0], proposed, data=original.stdout).returncode, 0)
        self.assertEqual(hba.read_bytes(), self.original[operator.HBA])
        hba.write_bytes(b"# another operator edited this\n")
        self.assertNotEqual(self.fs("restore", self.hashes[0], proposed, data=original.stdout).returncode, 0)
        self.assertEqual(hba.read_bytes(), b"# another operator edited this\n")
        self.assertEqual((self.data / operator.AUTO).read_bytes(), self.original[operator.AUTO])

    def test_reload_refuses_ident_replacement(self):
        hba, _, config, ident = self.hashes
        self.assertEqual(self.fs("reload_guard", config, hba, ident).returncode, 0)
        (self.data / "pg_ident.conf").write_bytes(b"# concurrent identity-map edit\n")
        self.assertNotEqual(self.fs("reload_guard", config, hba, ident).returncode, 0)

    def test_postmaster_environment_is_checked_without_disclosing_it(self):
        hba, _, config, ident = self.hashes
        for failure in (b"LANGUAGE=de\0", b"LANGUAGE=\n\0", b"LANGUAGE=\0LANGUAGE=ko\0", None):
            with self.subTest(failure=failure):
                if failure is None:
                    self.env.unlink()
                else:
                    self.env.write_bytes(b"UNRELATED=redacted-fixture\0" + failure)
                for action, arguments in (("inspect", (self.loaded,)), ("reload_guard", (config, hba, ident)),
                                          ("reserve", self.hashes[:3])):
                    result = self.fs(action, *arguments)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout + result.stderr, b"")
                self.assertFalse((self.data / operator.TLS).exists())
        self.env.write_bytes(b"LANGUAGE=\0UNRELATED=redacted-fixture\0")
        self.assertEqual(self.fs("inspect", self.loaded).returncode, 0)
        self.assertEqual(self.fs("reload_guard", config, hba, ident).returncode, 0)
        (self.data / "postmaster.pid").write_text("42\n")
        self.assertNotEqual(self.fs("inspect", self.loaded).returncode, 0)
        (self.data / "postmaster.pid").write_text("1\n")
        (self.proc / "exe").unlink()
        (self.proc / "exe").symlink_to("/bin/sh")
        self.assertNotEqual(self.fs("inspect", self.loaded).returncode, 0)


if __name__ == "__main__":
    unittest.main()
