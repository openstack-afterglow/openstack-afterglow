"""Local safety contract tests: no Docker socket, database, or network required."""

import importlib.util
import io
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
from types import SimpleNamespace
import tempfile
import unittest
from unittest import mock


MODULE = Path(__file__).parent / 'library' / 'lumen_postgres_standby.py'
loader = importlib.util.spec_from_file_location('standby', MODULE)
standby = importlib.util.module_from_spec(loader)
loader.loader.exec_module(standby)

PARAMS = {
    'primary_host': 'primary.example.test', 'primary_port': 55432,
    'primary_system_id': '7111111111111111111', 'credential_dir': '/etc/kolla/lumen-postgres-standby/credentials',
    'primary_settings': '151|11|15|32|96',
    'primary_admin_user': 'lumen', 'primary_database': 'lumen',
    'image': 'example/postgres@sha256:' + 'a' * 64, 'target': 'standby-01',
}
CONTAINER_ID = 'c' * 64
HOLDER_ID = 'e' * 64


def backup_fixture(spec, *, omit=None, change=None):
    options = {'user': 'lumen_ha_replicator', 'passfile': '/run/lumen-repl/.pgpass',
               'channel_binding': 'prefer', 'connect_timeout': '8', 'host': 'primary.example.test',
               'port': '55432', 'application_name': spec.app, 'sslmode': 'verify-full', 'sslcertmode': 'allow',
               'sslrootcert': '/run/lumen-repl/ca.crt', 'gssencmode': 'disable', 'sslcompression': '0',
               'sslsni': '1', 'ssl_min_protocol_version': 'TLSv1.2', 'krbsrvname': 'postgres',
               'target_session_attrs': 'any'}
    options.pop(omit, None)
    options.update(change or {})
    quoted = ' '.join(f"{key}=''{value}''" for key, value in options.items())
    return f"# copied config\nshared_preload_libraries = 'do_not_load'\nprimary_conninfo = '{quoted}'\n".encode()


def backup_archive():
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w') as archive:
        for name, value in (
            ('lumen-ha-tls/server.key', b'fake-secret-1'),
            ('./lumen-ha-tls/server.crt', b'fake-certificate'),
            ('./lumen-ha-tls/server.key', b'fake-secret-2'),
            ('server.key', b'fake-root-secret-1'),
            ('./server.key', b'fake-root-secret-2'),
            ('base/server.key', b'keep another nested path'),
            ('base/lumen-ha-tls/ordinary-data', b'keep nested path'),
            ('PG_VERSION', b'16\n'),
        ):
            entry = tarfile.TarInfo(name)
            entry.size = len(value)
            archive.addfile(entry, io.BytesIO(value))
    return buffer.getvalue()


class FakeDaemon(standby.Docker):
    def __init__(self, spec):
        self.spec = spec
        self.volume = self.container = self.holder = None
        self.calls = []
        self.fail_setup = False
        self.fail_auth = False
        self.fail_backup = False
        self.backup_output = backup_fixture(spec)
        self.identity = (f'160014\n{spec.system_id}|1|0/2000018|\noff\n\n'
                         + '\n'.join(spec.settings) + '\n').encode()
        self.docker_versions = b'1.50 1.50\n'
        self.mounted_credential = b'42:101\n'
        self.runtime = ['t', spec.system_id, 'off', '127.0.0.1', spec.conninfo,
                        'streaming', spec.host, str(spec.port), 't', '16', 't']
        self.image = {'Id': 'sha256:image', 'Os': 'linux', 'Config': {'Env': ['PATH=/usr/bin', 'PG_MAJOR=16']}}

    def object(self, kind, selector, error):
        if kind == 'container' and selector == HOLDER_ID:
            return self.holder
        return {'image': self.image, 'volume': self.volume, 'container': self.container}[kind]

    def call(self, *args, error, env=None, data=None, timeout=20):
        self.calls.append((args, env or {}, data))
        if args[0] == 'version':
            return self.docker_versions
        if args[:2] == ('volume', 'ls'):
            return b'lumen_postgres_standby_data\n' if self.volume is not None else b''
        if args[:2] == ('ps', '-a'):
            return b'lumen_postgres_standby\n' if self.container is not None else b''
        if args[:2] == ('ps', '-aq'):
            return ''.join(obj['Id'] + '\n' for obj in (self.holder, self.container) if obj is not None).encode()
        if args[:2] == ('volume', 'create'):
            self.volume = {'Labels': dict(label.split('=', 1) for flag, label in zip(args, args[1:]) if flag == '--label'),
                           'Scope': 'local', 'Driver': 'local', 'Options': None}
            return b'lumen_postgres_standby_data\n'
        if args[0] == 'run':
            if '--entrypoint=psql' in args:
                if self.fail_auth:
                    raise standby.Refusal('Primary identity probe failed.')
                return self.identity
            if 'standby-backup' in args and self.fail_backup:
                raise standby.Refusal('Base backup failed.')
            if self.fail_setup and '--cap-add=CHOWN' in args:
                raise standby.Refusal('New standby volume is not empty.')
            return self.backup_output if 'standby-read' in args else b''
        if args[0] == 'create':
            if '--entrypoint=/bin/false' in args:
                self.holder = {'Id': HOLDER_ID, 'State': {'Status': 'created'},
                               'Config': {'Labels': self.volume['Labels'].copy()},
                               'Mounts': [{'Destination': '/var/lib/postgresql/data', 'Type': 'volume',
                                           'Name': 'lumen_postgres_standby_data', 'RW': True}]}
                return (HOLDER_ID + '\n').encode()
            flags = dict(arg[2:].split('=', 1) for arg in args if arg.startswith('--') and '=' in arg)
            log_opts = dict(arg.removeprefix('--log-opt=').split('=', 1)
                            for arg in args if arg.startswith('--log-opt='))
            health = {'Test': ['CMD-SHELL', flags['health-cmd']], 'Retries': int(flags['health-retries'])}
            for flag, key in {'interval': 'Interval', 'timeout': 'Timeout', 'start-period': 'StartPeriod'}.items():
                health[key] = int(flags['health-' + flag].removesuffix('s')) * 10**9
            self.container = {
                'Id': CONTAINER_ID, 'Name': '/lumen_postgres_standby', 'Image': self.image['Id'],
                'Config': {'Image': self.spec.image, 'Labels': self.volume['Labels'].copy(), 'User': '999:999',
                           'Entrypoint': [flags['entrypoint']], 'Cmd': list(args[args.index(self.spec.image) + 1:]),
                           'Env': self.image['Config']['Env'], 'Healthcheck': health},
                'HostConfig': {'NetworkMode': flags['network'], 'CapDrop': ['ALL'], 'SecurityOpt': ['no-new-privileges'],
                               'ReadonlyRootfs': True, 'Tmpfs': {'/tmp': 'rw,noexec,nosuid,nodev,mode=1777'},
                               'RestartPolicy': {'Name': 'unless-stopped'},
                               'Mounts': [{'Type': 'bind', 'Target': '/run/lumen-repl',
                                           'BindOptions': {'NonRecursive': True}}],
                               'LogConfig': {'Type': flags['log-driver'], 'Config': log_opts}},
                'NetworkSettings': {'Networks': {flags['network']: {}}}, 'State': {'Status': 'created'},
                'Mounts': [{'Destination': '/var/lib/postgresql/data', 'Type': 'volume',
                            'Name': 'lumen_postgres_standby_data', 'RW': True},
                           {'Destination': '/run/lumen-repl', 'Type': 'bind',
                            'Source': '/etc/kolla/lumen-postgres-standby/credentials', 'RW': False}],
            }
            return (CONTAINER_ID + '\n').encode()
        if args == ('container', 'rm', HOLDER_ID):
            if not self.holder or not self.container:
                raise AssertionError('Must pin the volume with the final container before removing its holder')
            self.holder = None
            return b''
        if args[0] == 'start':
            self.container['State']['Status'] = 'running'
            return (CONTAINER_ID + '\n').encode()
        if args[0] == 'exec':
            if args[4:] == ('stat', '-c', '%d:%i', '--', '/run/lumen-repl'):
                return self.mounted_credential
            return ('|'.join(self.runtime) + '\n').encode()
        raise AssertionError(args)


class StandbySafetyTests(unittest.TestCase):
    def setUp(self):
        self.spec = standby.Spec(PARAMS)
        self.docker = FakeDaemon(self.spec)
        self.target = standby.Standby(self.spec, self.docker)
        patch = mock.patch.object(standby.socket, 'socket')
        self.addCleanup(patch.stop)
        self.socket = patch.start().return_value.__enter__.return_value
        directory = mock.patch.object(Path, 'lstat')
        self.addCleanup(directory.stop)
        self.host_credential = directory.start()
        self.host_credential.return_value = SimpleNamespace(st_mode=0o40750, st_dev=42, st_ino=101)

    def test_foreign_and_orphan_volumes_are_never_mounted(self):
        for labels in ({'owner': 'someone-else'}, {**self.spec.labels, standby.OWNER + '.creation': '1' * 32}):
            with self.subTest(labels=labels):
                self.docker.volume = {'Labels': labels, 'Scope': 'local', 'Driver': 'local', 'Options': None}
                with self.assertRaises(standby.Refusal):
                    self.target.inspect()
        self.assertTrue(all(args[0] in ('version', 'volume', 'ps') and 'create' not in args
                            for args, _, _ in self.docker.calls))

    def test_foreign_container_and_mount_changes_refuse_reapply(self):
        self.target.start(*self.target.seed())
        self.docker.container['Mounts'][1]['RW'] = True
        self.docker.calls.clear()
        with self.assertRaisesRegex(standby.Refusal, 'mounts'):
            self.target.inspect()
        self.assertFalse(any(args[0] in ('exec', 'run', 'start', 'create') for args, _, _ in self.docker.calls))

    def test_generated_conninfo_validates_quoted_values_and_rejects_credentials(self):
        standby.verify_backup_conninfo(backup_fixture(self.spec), self.spec)
        for key, val in [('sslmode', 'require'), ('sslrootcert', '/wrong'), ('gssencmode', 'prefer'),
                         ('password', 'sentinel_secret'), ('hostaddr', '192.0.2.1'), ('application_name', 'other')]:
            with self.subTest(key=key), self.assertRaises(standby.Refusal) as raised:
                standby.verify_backup_conninfo(backup_fixture(self.spec, change={key: val}), self.spec)
            self.assertNotIn('sentinel_secret', str(raised.exception))
        with self.assertRaises(standby.Refusal):
            standby.verify_backup_conninfo(backup_fixture(self.spec, omit='passfile'), self.spec)

    def test_receiver_names_are_distinct_and_credentials_are_durable(self):
        for value in ('/run/lumen-repl', '/etc/../tmp/credentials', 'relative'):
            with self.subTest(value=value), self.assertRaises(standby.Refusal):
                standby.Spec({**PARAMS, 'credential_dir': value})
        self.assertNotEqual(self.spec.app, standby.Spec({**PARAMS, 'target': 'standby-02'}).app)

    def test_primary_identity_or_auth_failure_does_not_write(self):
        for identity in (b'150014\n7111111111111111111|1|0/2000018|\noff\n\n',
                         b'160014\n7111111111111111112|1|0/2000018|\noff\n\n',
                         b'160014\n7111111111111111111|1|0/2000018|\non\n\n',
                         b'160014\n7111111111111111111|1|0/2000018|\noff\n*\n'):
            with self.subTest(identity=identity):
                self.docker.identity = identity + '\n'.join(self.spec.settings).encode() + b'\n'
                with self.assertRaises(standby.Refusal):
                    self.target.inspect()
        self.docker.fail_auth = True
        with self.assertRaises(standby.Refusal):
            self.target.inspect()
        self.assertIsNone(self.docker.volume)
        self.assertIsNone(self.docker.container)

    def test_partial_clone_is_quarantined_and_never_reused(self):
        self.docker.fail_backup = True
        with self.assertRaisesRegex(standby.Refusal, 'Base backup'):
            self.target.seed()
        self.assertIsNone(self.docker.container)
        self.assertEqual(self.docker.holder['State']['Status'], 'created')
        saved_volume = self.docker.volume
        with self.assertRaisesRegex(standby.Refusal, 'unexpected container'):
            self.target.inspect()
        self.assertIs(saved_volume, self.docker.volume)
        self.assertFalse(any(args[0] in ('rm', 'start') or args[:2] in (('volume', 'rm'), ('container', 'rm'))
                             for args, _, _ in self.docker.calls))

    def test_volume_race_stops_before_backup(self):
        self.docker.fail_setup = True
        with self.assertRaisesRegex(standby.Refusal, 'not empty'):
            self.target.seed()
        self.assertFalse(any('standby-backup' in args for args, _, _ in self.docker.calls))

    def test_volume_replaced_during_container_create_never_mounts_a_writer(self):
        def replace_volume(*args, **kwargs):
            result = FakeDaemon.call(self.docker, *args, **kwargs)
            if args[0] == 'create':
                self.docker.volume['Labels'][standby.OWNER + '.creation'] = 'd' * 32
            return result

        with mock.patch.object(self.docker, 'call', side_effect=replace_volume):
            with self.assertRaisesRegex(standby.Refusal, 'identity changed'):
                self.target.seed()
        self.assertFalse(any(args[0] in ('run', 'start', 'rm') for args, _, _ in self.docker.calls))

    def test_holder_with_unexpected_credential_bind_refuses_before_any_helper(self):
        def attach_unexpected_mount(*args, **kwargs):
            result = FakeDaemon.call(self.docker, *args, **kwargs)
            if args[0] == 'create':
                self.docker.holder['Mounts'].append({'Type': 'bind', 'Destination': '/run/lumen-repl'})
            return result

        with mock.patch.object(self.docker, 'call', side_effect=attach_unexpected_mount):
            with self.assertRaisesRegex(standby.Refusal, 'unexpected identity or mounts'):
                self.target.seed()
        self.assertFalse(any(args[0] in ('run', 'start') or args[:2] == ('container', 'rm')
                             for args, _, _ in self.docker.calls))

    def test_existing_standby_cannot_create_credential_mountpoint(self):
        self.target.start(*self.target.seed())
        options = self.docker.container['HostConfig']['Mounts'][0]['BindOptions']
        options['CreateMountpoint'] = True
        self.docker.calls.clear()
        with self.assertRaisesRegex(standby.Refusal, 'mounts do not match'):
            self.target.inspect()
        self.assertFalse(any(args[0] in ('exec', 'run', 'start') for args, _, _ in self.docker.calls))

    def test_reapply_refuses_replaced_credential_directory_without_restarting(self):
        self.target.start(*self.target.seed())
        self.host_credential.return_value = SimpleNamespace(st_mode=0o40750, st_dev=42, st_ino=102)
        self.docker.calls.clear()
        with self.assertRaisesRegex(standby.Refusal, 'no longer matches the host directory'):
            self.target.inspect()
        probes = [args for args, _, _ in self.docker.calls if args[0] not in ('volume', 'ps')]
        self.assertEqual(probes, [('exec', '--user', '999:999', CONTAINER_ID, 'stat', '-c', '%d:%i', '--', '/run/lumen-repl')])

    def test_new_start_cannot_report_success_with_a_different_credential_device(self):
        token, container_id = self.target.seed()
        self.docker.mounted_credential = b'43:101\n'
        with self.assertRaisesRegex(standby.Refusal, 'no longer matches the host directory'):
            self.target.start(token, container_id)
        self.assertFalse(any(args[0] in ('stop', 'rm') for args, _, _ in self.docker.calls))

    def test_occupied_loopback_refuses_before_seed_and_rechecks_before_start(self):
        self.socket.bind.side_effect = OSError('occupied')
        with self.assertRaisesRegex(standby.Refusal, '127.0.0.1:5432'):
            self.target.inspect()
        self.socket.bind.assert_called_once_with(('127.0.0.1', 5432))
        self.assertIsNone(self.docker.volume)
        self.socket.bind.side_effect = None
        self.assertFalse(self.target.inspect())
        token, container_id = self.target.seed()
        self.socket.bind.side_effect = OSError('occupied after seed')
        with self.assertRaisesRegex(standby.Refusal, '127.0.0.1:5432'):
            self.target.start(token, container_id)
        self.assertEqual(self.docker.container['State']['Status'], 'created')
        self.assertFalse(any(args[0] in ('start', 'stop', 'rm') for args, _, _ in self.docker.calls))

    def test_reapply_refuses_bridge_unbounded_logging_and_wrong_healthcheck(self):
        self.target.start(*self.target.seed())
        host = self.docker.container['HostConfig']
        conf = self.docker.container['Config']
        for mapping, key, value in ((host, 'NetworkMode', 'bridge'), (host, 'LogConfig', {'Type': 'json-file'}),
                                    (conf, 'Healthcheck', {'Test': ['NONE']})):
            with self.subTest(key=key):
                original, mapping[key] = mapping[key], value
                self.docker.calls.clear()
                with self.assertRaises(standby.Refusal):
                    self.target.inspect()
                self.assertFalse(any(args[0] in ('start', 'stop', 'create', 'rm') for args, _, _ in self.docker.calls))
                mapping[key] = original

    def test_create_wires_security_and_reapply_does_not_change_any_resource(self):
        self.assertFalse(self.target.inspect())
        token, container_id = self.target.seed()
        self.assertEqual(self.docker.container['State']['Status'], 'created')
        with self.assertRaises(standby.Refusal):
            self.target.start('wrong-token', container_id)
        self.docker.container['Id'] = 'd' * 64
        with self.assertRaisesRegex(standby.Refusal, 'not seeded'):
            self.target.start(token, container_id)
        self.docker.container['Id'] = container_id
        self.assertFalse(any(args[0] == 'start' for args, _, _ in self.docker.calls))
        self.target.start(token, container_id)
        commands = [args for args, _, _ in self.docker.calls]
        backup_args, env, _ = next(call for call in self.docker.calls if 'standby-backup' in call[0])
        holder = next(args for args in commands if '--entrypoint=/bin/false' in args)
        self.assertLess(commands.index(holder), commands.index(backup_args))
        self.assertNotIn(self.spec.secret_mount, holder)
        self.assertEqual(backup_args[-7:-3], ('bash', '-o', 'pipefail', '-ec'))
        self.assertIn('pg_basebackup -w -R -Ft -X fetch -D -', backup_args[-3])
        self.assertIn('--network=host', backup_args)
        probe = next(args for args in commands if '--entrypoint=psql' in args)
        self.assertIn('--network=host', probe)
        self.assertIn('--entrypoint=timeout', backup_args)
        self.assertFalse({'-S', '--slot', '--create-slot'} & set(backup_args))
        self.assertIn(f'--volumes-from={HOLDER_ID}:rw', backup_args)
        self.assertIn(self.spec.secret_mount, backup_args)
        self.assertTrue(all(self.spec.secret_mount not in args for args in commands
                            if args[0] == 'run' and args not in (backup_args, probe) and '--entrypoint=psql' not in args))
        self.assertNotIn('lumen_ha_replicator', ' '.join(backup_args))
        self.assertEqual(env['PGPORT'], '55432')
        primary_guard = (MODULE.parent.parent / 'primary-guard.yml').read_text()
        port_args = [line.strip() for line in primary_guard.splitlines() if '--port=' in line]
        self.assertEqual(port_args, ['- "--port={{ lumen_standby_primary_port }}"'])
        self.assertEqual(env['PGSSLMODE'], 'verify-full')
        self.assertEqual(env['PGSSLROOTCERT'], '/run/lumen-repl/ca.crt')
        self.assertEqual(env['PGPASSFILE'], '/run/lumen-repl/.pgpass')
        self.assertEqual(env['PGGSSENCMODE'], 'disable')
        self.assertNotIn('PGPASSWORD', env)
        sanitize = next(call for call in self.docker.calls if 'standby-sanitize' in call[0])
        self.assertNotIn(b'do_not_load', sanitize[2])
        self.assertIn(b'sslmode=verify-full', sanitize[2])
        self.assertIn(b'passfile=/run/lumen-repl/.pgpass', sanitize[2])
        self.assertIn(f'application_name={env["PGAPPNAME"]}'.encode(), sanitize[2])
        self.assertNotIn(b'password=', sanitize[2])
        self.assertLess(commands.index(sanitize[0]), next(i for i, args in enumerate(commands) if args[0] == 'start'))
        create = next(args for args in commands if args[:1] == ('create',) and '--name' in args)
        self.assertLess(commands.index(backup_args), commands.index(create))
        self.assertLess(commands.index(create), commands.index(('container', 'rm', HOLDER_ID)))
        self.assertIsNone(self.docker.holder)
        self.assertIn('type=bind,src=/etc/kolla/lumen-postgres-standby/credentials,'
                      'dst=/run/lumen-repl,readonly,bind-recursive=disabled', create)
        self.assertIn('type=volume,src=lumen_postgres_standby_data,dst=/var/lib/postgresql/data,volume-nocopy', create)
        self.assertIn('--restart=unless-stopped', create)
        for option in ('--network=host', '--log-driver=json-file', '--log-opt=max-size=10m', '--log-opt=max-file=3'):
            self.assertIn(option, create)
        health_cmd = next(arg for arg in create if arg.startswith('--health-cmd='))
        self.assertIn("pg_is_in_recovery()", health_cmd)
        self.assertIn("status = 'streaming'", health_cmd)
        self.assertNotIn('--publish', create)
        before = self.docker.container, self.docker.volume
        self.socket.bind.reset_mock()
        self.docker.calls.clear()
        self.assertTrue(self.target.inspect())
        self.assertEqual(before, (self.docker.container, self.docker.volume))
        self.socket.bind.assert_not_called()
        self.assertTrue(all(args[0] in ('ps', 'volume', 'exec', 'run') for args, _, _ in self.docker.calls))
        self.assertFalse(any('--entrypoint=psql' in args for args, _, _ in self.docker.calls))
        guard_args = next(args for args, _, _ in self.docker.calls if 'standby-guard' in args)
        self.assertEqual(guard_args[:4], ('exec', '--user', '999:999', container_id))
        self.assertFalse(any(arg.startswith('--volumes-from') for arg in guard_args))

    def test_primary_promoted_divergent_or_paused_server_never_reconciles(self):
        self.target.start(*self.target.seed())
        good = self.docker.runtime.copy()
        for index, value in ((0, 'f'), (1, '123'), (5, 'stopped'), (6, 'other'), (8, 'f'), (10, 'f')):
            with self.subTest(index=index):
                self.docker.runtime = good.copy()
                self.docker.runtime[index] = value
                self.docker.calls.clear()
                with self.assertRaises(standby.Refusal):
                    self.target.inspect()
                self.assertFalse(any(args[0] in ('start', 'stop', 'create', 'rm') for args, _, _ in self.docker.calls))

    def test_required_recovery_settings_match_probe_and_are_immutable(self):
        token, container_id = self.target.seed()
        settings = dict(zip(standby.RECOVERY_SETTINGS, self.spec.settings))
        for name, value in settings.items():
            self.assertIn(f'{name} = {value}\n'.encode(), self.spec.postgres_conf)
        self.docker.identity = self.docker.identity.replace(b'\n151\n', b'\n152\n')
        with self.assertRaisesRegex(standby.Refusal, 'recovery settings changed'):
            self.target.start(token, container_id)
        self.assertEqual(self.docker.container['State']['Status'], 'created')
        with self.assertRaises(standby.Refusal):
            standby.Spec({**PARAMS, 'primary_settings': '151|11|15|32|96\nssl=on'})

    def test_old_docker_rejected_before_resource_discovery(self):
        for version in (b'1.43 1.50\n', b'1.50 1.43\n'):
            self.docker.docker_versions = version
            with self.assertRaisesRegex(standby.Refusal, 'API 1.45 or later'):
                standby.Standby(self.spec, self.docker)


class StartupShellTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.volume = self.root / 'volume'
        self.volume.mkdir()
        self.data = self.volume / 'standby'
        self.spec = standby.Spec(PARAMS)
        self.env = {'PATH': f'{self.root}:/usr/bin:/bin'}
        self.write_tool('postgres', 'printf postgres-started')
        self.write_tool('pg_controldata', f'printf "Database system identifier: {self.spec.system_id}\\n"')
        self.write_tool('sync', 'test "$1" = -f && test "$2" = .')
        if not shutil.which('sha256sum', path=self.env['PATH']):
            self.write_tool('sha256sum', 'exec /usr/bin/shasum -a 256')

    def write_tool(self, name, script):
        tool = self.root / name
        tool.write_text(f'#!/bin/sh\n{script}\n')
        tool.chmod(0o700)

    def run_script(self, script, *args, **kwargs):
        script = script.replace(standby.DATA, str(self.data)).replace(standby.MOUNT, str(self.volume))
        return subprocess.run(['/bin/sh', '-ec', script, 'test', *args], env=self.env, capture_output=True,
                              timeout=2, check=False, **kwargs)

    def test_setup_rejects_nonempty_volume_even_with_only_a_newline_as_filename(self):
        sentinel = self.volume / '\n'
        sentinel.write_text('unrelated data')
        self.assertNotEqual(self.run_script(standby.SETUP).returncode, 0)
        self.assertFalse(self.data.exists())
        self.assertEqual(sentinel.read_text(), 'unrelated data')

    def test_success_and_late_backup_failure_never_extract_primary_tls(self):
        tar = shutil.which('gtar') or shutil.which('tar')
        if not tar or b'GNU tar' not in subprocess.check_output([tar, '--version'], timeout=2):
            self.skipTest('Production requires GNU tar')
        self.write_tool('tar', f'exec "{tar}" "$@"')
        for status in (0, 41):
            with self.subTest(producer_status=status):
                destination = self.volume / f'backup-{status}'
                destination.mkdir()
                self.write_tool('pg_basebackup', f'cat; exit {status}')
                result = subprocess.run(['/bin/bash', '-o', 'pipefail', '-ec', standby.BACKUP, 'test', str(destination)],
                                        env=self.env, input=backup_archive(), capture_output=True, timeout=2)
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertFalse((destination / 'lumen-ha-tls').exists())
                self.assertFalse((destination / 'server.key').exists())
                self.assertEqual((destination / 'base/lumen-ha-tls/ordinary-data').read_bytes(), b'keep nested path')
                self.assertEqual((destination / 'base/server.key').read_bytes(), b'keep another nested path')
                self.assertEqual((destination / 'PG_VERSION').read_bytes(), b'16\n')

    def test_startup_and_sanitization_protect_recovery_and_sysid(self):
        for folder in ('pg_tblspc', 'global', 'lumen-ha-tls'):
            (self.data / folder).mkdir(parents=True)
        for file, content in {'PG_VERSION': '16\n', 'global/pg_control': '', 'standby.signal': '',
                              'lumen-ha-tls/server.key': 'fake TLS key', 'lumen-ha-tls/server.crt': 'fake cert',
                              'postgresql.conf': "include = 'unsafe'\n", 'postgresql.auto.conf': 'copied settings',
                              'pg_hba.conf': 'unsafe', 'pg_ident.conf': 'unsafe'}.items():
            (self.data / file).write_text(content)
        args = self.spec.postgres_conf.decode(), self.spec.hba_conf.decode(), self.spec.ident_conf.decode()
        marker = self.data / 'lumen-ha-tls' / '.unknown-marker'
        marker.write_text('leave alone')
        rejected = self.run_script(standby.SANITIZE, *args, input=self.spec.auto_conf)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertEqual(marker.read_text(), 'leave alone')
        self.assertTrue((self.data / 'lumen-ha-tls/server.key').is_file())
        (self.data / 'lumen-ha-tls/server.key').unlink()
        (self.data / 'lumen-ha-tls/server.crt').unlink()
        marker.unlink()
        marker.parent.rmdir()
        unexpected_tablespace = self.data / 'pg_tblspc/16384'
        unexpected_tablespace.symlink_to('/foreign/tablespace')
        rejected = self.run_script(standby.SANITIZE, *args, input=self.spec.auto_conf)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertTrue(unexpected_tablespace.is_symlink())
        unexpected_tablespace.unlink()
        result = self.run_script(standby.SANITIZE, *args, input=self.spec.auto_conf)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.data / 'lumen-ha-tls').exists())
        self.assertFalse((self.data / 'server.key').exists())
        self.assertIn(b"listen_addresses = '127.0.0.1'", (self.data / 'postgresql.conf').read_bytes())
        self.assertIn(b'port = 5432\n', (self.data / 'postgresql.conf').read_bytes())
        self.assertIn(b"unix_socket_directories = '/tmp'\n", (self.data / 'postgresql.conf').read_bytes())
        self.assertIn(b'unix_socket_permissions = 0700\n', (self.data / 'postgresql.conf').read_bytes())
        self.assertEqual((self.data / 'postgresql.auto.conf').read_bytes(), self.spec.auto_conf)
        result = self.run_script(standby.STARTUP, *self.spec.guard_args)
        self.assertEqual(result.stdout, b'postgres-started', result.stderr)
        for changed in ('standby.signal', 'recovery.signal', 'postgresql.auto.conf', 'sysid'):
            with self.subTest(changed=changed):
                (self.data / 'standby.signal').touch()
                (self.data / 'recovery.signal').unlink(missing_ok=True)
                (self.data / 'postgresql.auto.conf').write_bytes(self.spec.auto_conf)
                args = self.spec.guard_args.copy()
                if changed == 'standby.signal':
                    (self.data / changed).unlink()
                elif changed == 'recovery.signal':
                    (self.data / changed).touch()
                elif changed == 'postgresql.auto.conf':
                    (self.data / changed).write_text('restore_command = unsafe')
                else:
                    args[0] = '1'
                result = self.run_script(standby.STARTUP, *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(b'postgres-started', result.stdout)


if __name__ == '__main__':
    unittest.main()
