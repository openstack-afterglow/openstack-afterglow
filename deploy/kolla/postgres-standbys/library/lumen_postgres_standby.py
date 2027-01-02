"""Provision an isolated PostgreSQL 16 physical standby on one Linux Docker host."""

import fcntl
import hashlib
import ipaddress
import json
import os
import re
import socket
import stat
from pathlib import Path
import subprocess
import time
import uuid


NAME = 'lumen_postgres_standby'
VOLUME = NAME + '_data'
OWNER = 'io.afterglow.lumen-standby'
PGUSER = '999:999'
MOUNT = '/var/lib/postgresql/data'
DATA = MOUNT + '/standby'
SECRETS = '/run/lumen-repl'
CA = SECRETS + '/ca.crt'
PASSFILE = SECRETS + '/.pgpass'
REPLICATION_ROLE = 'lumen_ha_replicator'

LOOPBACK = '127.0.0.1'
LOCAL_PORT = 5432
POSTGRES_BASE_CONF = (
    f"ssl = off\nlisten_addresses = '{LOOPBACK}'\nport = {LOCAL_PORT}\n"
    "unix_socket_directories = '/tmp'\nunix_socket_permissions = 0700\n"
    "hot_standby = on\nlogging_collector = off\n"
)
RECOVERY_SETTINGS = ('max_connections', 'max_worker_processes', 'max_wal_senders',
                     'max_prepared_transactions', 'max_locks_per_transaction')

LOCKDOWN = ('--cap-drop=ALL', '--security-opt=no-new-privileges',
            '--read-only', '--tmpfs=/tmp:rw,noexec,nosuid,nodev,mode=1777')
LOG_OPTIONS = {'max-size': '10m', 'max-file': '3'}
HEALTH_INTERVAL = 30
HEALTH_TIMEOUT = 5
HEALTH_RETRIES = 3
HEALTH_START_PERIOD = 90
SETUP = f'''entries=$(find {MOUNT} -mindepth 1 -maxdepth 1 -exec printf x ';')
[ -z "$entries" ]
mkdir -m 0700 {DATA}
chown {PGUSER} {DATA}
'''
# The stream excludes the primary tool's only supported TLS key and certificate path.
# GNU tar never materializes the directory, even if either side of the pipeline fails.
BACKUP = '''umask 077
pg_basebackup -w -R -Ft -X fetch -D - |
    tar --extract --file=- --directory="$1" --no-same-owner --no-same-permissions \\
        --anchored --exclude='lumen-ha-tls' --exclude='./lumen-ha-tls' \\
        --exclude='lumen-ha-tls/*' --exclude='./lumen-ha-tls/*' \\
        --exclude='server.key' --exclude='./server.key'
'''
# No inherited startup/restore commands or credentials survive. Replace, never follow, copied configs.
SANITIZE = f'''[ -d {DATA} ] && [ ! -L {DATA} ] || exit 1
cd {DATA}
[ -f standby.signal ] && [ ! -L standby.signal ] || exit 1
[ -d pg_tblspc ] && [ ! -L pg_tblspc ] || exit 1
tablespaces=$(find pg_tblspc -mindepth 1 -maxdepth 1 -exec printf x ';')
[ -z "$tablespaces" ]
[ ! -e lumen-ha-tls ] && [ ! -L lumen-ha-tls ] || exit 1
[ ! -e server.key ] && [ ! -L server.key ] || exit 1
rm -f -- postgresql.conf postgresql.auto.conf pg_hba.conf pg_ident.conf
umask 077
printf '%s' "$1" > postgresql.conf
cat > postgresql.auto.conf
printf '%s' "$2" > pg_hba.conf
printf '%s' "$3" > pg_ident.conf
sync -f .
'''
# Run before every postmaster start, including Docker's automatic restart. Never generate standby.signal.
GUARD = f'''[ -d {DATA} ] && [ ! -L {DATA} ] || exit 1
cd {DATA}
[ -f standby.signal ] && [ ! -L standby.signal ] && [ ! -s standby.signal ] || exit 1
[ ! -e recovery.signal ] && [ ! -L recovery.signal ] || exit 1
[ ! -e lumen-ha-tls ] && [ ! -L lumen-ha-tls ] || exit 1
[ ! -e server.key ] && [ ! -L server.key ] || exit 1
[ -f PG_VERSION ] && [ ! -L PG_VERSION ] && [ "$(cat PG_VERSION)" = 16 ] || exit 1
[ -d pg_tblspc ] && [ ! -L pg_tblspc ] || exit 1
tablespaces=$(find pg_tblspc -mindepth 1 -maxdepth 1 -exec printf x ';')
[ -z "$tablespaces" ]
[ -f global/pg_control ] && [ ! -L global ] && [ ! -L global/pg_control ] || exit 1
control=$(LC_ALL=C pg_controldata {DATA})
[ "$(printf '%s\\n' "$control" | awk -F ': *' '$1 == "Database system identifier" {{print $2}}')" = "$1" ]
shift
for file in postgresql.conf postgresql.auto.conf pg_hba.conf pg_ident.conf; do
    [ -f "$file" ] && [ ! -L "$file" ] || exit 1
    sum=$(sha256sum < "$file")
    [ "${{sum%% *}}" = "$1" ]
    shift
done
'''
STARTUP = GUARD + f'exec postgres -D {DATA}\n'

RUNTIME_QUERY = """SELECT pg_is_in_recovery(), system_identifier,
current_setting('ssl'), current_setting('listen_addresses'),
current_setting('primary_conninfo'), r.status, r.sender_host, r.sender_port,
r.slot_name IS NULL, current_setting('server_version_num')::int / 10000,
CASE WHEN pg_is_in_recovery() THEN NOT pg_is_wal_replay_paused() ELSE false END
FROM pg_control_system() LEFT JOIN pg_stat_wal_receiver r ON true"""
HEALTH_QUERY = """SELECT 1 WHERE pg_is_in_recovery()
AND EXISTS (SELECT 1 FROM pg_stat_wal_receiver WHERE status = 'streaming')"""


class Refusal(Exception):
    """Only fixed, redacted operator-facing errors cross the module boundary."""


def require(condition, message):
    if not condition:
        raise Refusal(message)


def sha(value):
    return hashlib.sha256(value).hexdigest()


def validate_host(host):
    try:
        ipaddress.ip_address(host)
    except ValueError:
        require(len(host) <= 253 and all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
                                         for label in host.split('.')), 'Use one exact primary IP or DNS name.')
    else:
        require('%' not in host, 'IPv6 scope suffixes are not supported.')


class Spec:
    def __init__(self, params):
        self.host = params['primary_host']
        self.port = params['primary_port']
        self.system_id = params['primary_system_id']
        self.image = params['image']
        self.target = params['target']
        self.credential_dir = Path(params['credential_dir'])
        self.admin_user = params['primary_admin_user']
        self.database = params['primary_database']
        settings = params['primary_settings'].split('|')
        require(len(settings) == len(RECOVERY_SETTINGS)
                and all(re.fullmatch(r'(?:0|[1-9][0-9]{0,9})', value)
                        and int(value) <= 2147483647 for value in settings),
                'Invalid recovery settings returned by the primary guard.')
        self.settings = settings
        self.postgres_conf = (POSTGRES_BASE_CONF + ''.join(
            f'{name} = {value}\n' for name, value in zip(RECOVERY_SETTINGS, settings))).encode()
        validate_host(self.host)
        require(1 <= self.port <= 65535, 'Invalid primary port.')
        require(re.fullmatch(r'[1-9][0-9]{0,19}', self.system_id) and int(self.system_id) < 2 ** 64,
                'Supply the exact primary system identifier as a decimal string.')
        require(re.fullmatch(r'[a-z0-9][a-z0-9./_:-]*@sha256:[a-f0-9]{64}', self.image),
                'Supply an immutable repository@sha256 image reference.')
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,252}', self.target), 'Invalid inventory hostname.')
        require(all(re.fullmatch(r'[a-z][a-z0-9_]{0,62}', name) for name in (self.admin_user, self.database))
                and self.admin_user != REPLICATION_ROLE, 'Use explicit existing local probe role and database names.')
        require(re.fullmatch(r'(?:/[A-Za-z0-9_.-]+)+', params['credential_dir'])
                and str(self.credential_dir) == params['credential_dir'] and '..' not in self.credential_dir.parts
                and not any(self.credential_dir.is_relative_to(prefix) for prefix in ('/run', '/tmp', '/dev', '/var/run')),
                'Supply a durable, absolute credential directory outside runtime and temporary trees.')
        self.secret_mount = f'type=bind,src={self.credential_dir},dst={SECRETS},readonly,bind-recursive=disabled'
        self.app = 'lumen-standby-' + sha(self.target.encode())[:24]
        self.options = {
            'host': self.host, 'port': str(self.port), 'user': REPLICATION_ROLE, 'application_name': self.app,
            'sslmode': 'verify-full', 'sslrootcert': CA, 'passfile': PASSFILE, 'gssencmode': 'disable',
            'connect_timeout': '8',
        }
        self.conninfo = ' '.join(f'{key}={value}' for key, value in self.options.items())
        self.auto_conf = f"primary_conninfo = '{self.conninfo}'\n".encode()
        self.hba_conf = f'local {self.database} {self.admin_user} peer map=standby_probe\nhost all all 127.0.0.1/32 reject\n'.encode()
        self.ident_conf = f'standby_probe postgres {self.admin_user}\n'.encode()
        self.guard_args = [self.system_id, *(sha(value) for value in
                           (self.postgres_conf, self.auto_conf, self.hba_conf, self.ident_conf))]
        self.labels = {OWNER: 'v1', OWNER + '.spec': sha('\n'.join([
            self.target, self.image, str(self.credential_dir), *self.guard_args]).encode())}

    def pg_env(self):
        return {
            'PGHOST': self.host, 'PGPORT': str(self.port), 'PGUSER': REPLICATION_ROLE, 'PGAPPNAME': self.app,
            'PGSSLMODE': 'verify-full', 'PGSSLROOTCERT': CA, 'PGPASSFILE': PASSFILE,
            'PGGSSENCMODE': 'disable', 'PGCONNECT_TIMEOUT': '8',
        }


def verify_backup_conninfo(data, spec):
    """Verify pg_basebackup -R's final assignment, then discard all copied settings."""
    def fail():
        return Refusal('Backup recovery configuration did not match the required TLS/passfile settings.')

    try:
        lines = data.decode().rstrip().splitlines()
        match = re.fullmatch(r"primary_conninfo\s*=\s*'((?:[^'\\]|''|\\.)*)'", lines[-1]) if lines else None
        if match is None:
            raise fail()
        conninfo = re.sub(r"''|\\(.)", lambda m: m.group(1) or "'", match[1])
        pattern = re.compile(r"\s*([a-z_]+)\s*=\s*(?:'((?:[^'\\]|\\.)*)'|([^\s'\\]+))(?=\s|$)")
        options = {}
        position = 0
        while position < len(conninfo):
            item = pattern.match(conninfo, position)
            if not item or item[1] in options:
                raise fail()
            options[item[1]] = re.sub(r'\\(.)', r'\1', item[2]) if item[2] is not None else item[3]
            position = item.end()
        if any(key not in options or options[key] != val for key, val in spec.options.items()):
            raise fail()
        # Known libpq defaults may be emitted by -R. Never accept credentials, aliases, or overrides.
        defaults = {'channel_binding': 'prefer', 'sslcompression': '0', 'sslsni': '1',
                    'ssl_min_protocol_version': 'TLSv1.2', 'krbsrvname': 'postgres',
                    'target_session_attrs': 'any', 'sslnegotiation': 'postgres', 'sslcertmode': 'allow',
                    'gssdelegation': '0', 'load_balance_hosts': 'disable'}
        if any(key not in spec.options and defaults.get(key) != val for key, val in options.items()):
            raise fail()
    except UnicodeError:
        raise fail() from None


def verify_secret_paths(spec):
    for parent in reversed(spec.credential_dir.parents):
        meta = parent.lstat()
        require(stat.S_ISDIR(meta.st_mode) and meta.st_uid == 0 and not meta.st_mode & 0o022,
                'Credential directory ancestors must be root-owned real directories without group/world write.')
    directory = spec.credential_dir.lstat()
    require(stat.S_ISDIR(directory.st_mode) and (directory.st_uid, directory.st_gid) == (0, 999)
            and stat.S_IMODE(directory.st_mode) == 0o750, 'Credential directory must be root:999 mode 0750.')
    require(set(os.listdir(spec.credential_dir)) == {'ca.crt', '.pgpass'},
            'Credential directory must contain only ca.crt and .pgpass.')
    passfile = spec.credential_dir / '.pgpass'
    ca, password = (spec.credential_dir / 'ca.crt').lstat(), passfile.lstat()
    require(stat.S_ISREG(ca.st_mode) and ca.st_nlink == 1 and (ca.st_uid, ca.st_gid) == (0, 999)
            and stat.S_IMODE(ca.st_mode) == 0o640, 'CA must be a regular ca.crt owned by root:999 with mode 0640.')
    require(stat.S_ISREG(password.st_mode) and password.st_nlink == 1 and password.st_uid == 999
            and stat.S_IMODE(password.st_mode) == 0o600, 'Passfile must be a regular .pgpass owned by UID 999 with mode 0600.')
    escaped_host = spec.host.replace(':', r'\:')
    prefix = f'{escaped_host}:{spec.port}:replication:{REPLICATION_ROLE}:'.encode()
    fd = os.open(passfile, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        current = os.fstat(stream.fileno())
        require(current == password, 'Passfile changed during validation.')
        entry = stream.read(4097).removesuffix(b'\n')
    require(len(entry) <= 4096 and entry.startswith(prefix) and len(entry) > len(prefix)
            and not any(char in entry for char in (b'\r', b'\n', b'\0')),
            'Passfile must contain one exact primary host:port:replication:lumen_ha_replicator entry.')


class Docker:
    def call(self, *args, error, env=None, data=None, timeout=20):
        # Never inherit Docker context, libpq overrides, shell variables or credentials.
        try:
            result = subprocess.run(
                ['docker', '--host=unix:///var/run/docker.sock', *args],
                input=data if data is not None else b'', stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env={'PATH': '/usr/local/bin:/usr/bin:/bin', 'DOCKER_CONFIG': '/dev/null', **(env or {})},
                timeout=timeout, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise Refusal(error) from None
        require(result.returncode == 0, error)
        return result.stdout

    def object(self, kind, selector, error):
        return json.loads(self.call(kind, 'inspect', selector, error=error))[0]

    def helper(self, spec, entry, args, *, network='none', secrets=False, donor=None, writable=False,
               root=False, extra_env=None, data=None, timeout=20, error):
        options = ['run', '--rm', '--pull=never', *LOCKDOWN, '--log-driver=none', '--network=' + network,
                   '--user=' + ('0:0' if root else PGUSER), '--entrypoint=' + entry]
        if root:
            options.append('--cap-add=CHOWN')
        if data is not None:
            options.append('-i')
        if donor:
            options.append(f'--volumes-from={donor}:' + ('rw' if writable else 'ro'))
        else:
            options.append(f'--tmpfs={MOUNT}:ro,noexec,nosuid,nodev')
        if secrets:
            options.extend(('--mount', spec.secret_mount))
        for name in extra_env or ():
            options.extend(('--env', name))
        return self.call(*options, spec.image, *args, error=error, env=extra_env, data=data, timeout=timeout)


def label_args(labels):
    return [arg for key, value in labels.items() for arg in ('--label', f'{key}={value}')]


def verify_loopback_available():
    # Probe without connecting to, stopping, or changing an existing listener.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind((LOOPBACK, LOCAL_PORT))
    except OSError:
        raise Refusal('Cannot bind 127.0.0.1:5432 on the standby host; leaving existing services untouched.') from None


class Standby:
    def __init__(self, spec, docker):
        self.spec = spec
        self.docker = docker
        versions = docker.call('version', '--format', '{{.Client.APIVersion}} {{.Server.APIVersion}}',
                               error='Could not verify Docker bind-recursive compatibility.').decode().split()
        require(len(versions) == 2 and all(re.fullmatch(r'[0-9]+\.[0-9]+', version)
                and tuple(map(int, version.split('.'))) >= (1, 45) for version in versions),
                'Both Docker client and server must support API 1.45 or later for protected recursive-bind behavior.')
        self.image = docker.object('image', spec.image, 'Preload the exact standby image on each target.')
        require(set(self.image['Config'].get('Volumes') or ()) <= {MOUNT}, 'Unexpected volumes declared by the standby image.')
        require(self.image['Os'] == 'linux', 'The standby image must be a Linux image.')
        image_env = (item.split('=', 1)[0] for item in self.image['Config'].get('Env') or ())
        require(all(not key.startswith(('PG', 'POSTGRES_')) or
                    key in {'PGDATA', 'PG_MAJOR', 'PG_VERSION', 'PG_SHA256', 'PGVECTOR_VERSION'}
                    for key in image_env), 'Unexpected PostgreSQL environment in the standby image.')
        self.entrypoint = ['/bin/sh']
        self.command = ['-ec', STARTUP, 'standby-start', *spec.guard_args]
        self.health_command = (
            f'''test "$(psql -XAtw -h /tmp -p {LOCAL_PORT} -U {spec.admin_user} -d {spec.database} -c "{HEALTH_QUERY}")" = 1'''
        )
        self.health_config = {
            'Test': ['CMD-SHELL', self.health_command],
            'Interval': HEALTH_INTERVAL * 10**9, 'Timeout': HEALTH_TIMEOUT * 10**9,
            'Retries': HEALTH_RETRIES, 'StartPeriod': HEALTH_START_PERIOD * 10**9,
        }

    def volume(self):
        names = self.docker.call('volume', 'ls', '-q', '--filter', f'name={VOLUME}',
                                 error='Could not list standby volumes.').decode().splitlines()
        if VOLUME not in names:
            return None
        meta = self.docker.object('volume', VOLUME, 'Could not inspect the standby volume.')
        labels = meta.get('Labels') or {}
        require(meta['Driver'] == 'local' and not meta.get('Options') and meta['Scope'] == 'local'
                and all(labels.get(k) == v for k, v in self.spec.labels.items())
                and re.fullmatch(r'[a-f0-9]{32}', labels.get(OWNER + '.creation', '')),
                'Foreign or incompatible standby volume; refusing to modify it.')
        return meta

    def containers(self, holder_id=None):
        names = self.docker.call('ps', '-a', '--format', '{{.Names}}', '--filter', f'name={NAME}',
                                 error='Could not list standby containers.').decode().splitlines()
        users = self.docker.call('ps', '-aq', '--no-trunc', '--filter', f'volume={VOLUME}',
                                 error='Could not inspect standby volume attachments.').decode().splitlines()
        if holder_id is not None:
            require(users.count(holder_id) == 1, 'The seed holder no longer pins the standby volume.')
            users.remove(holder_id)
        if NAME not in names:
            require(not users, 'Standby volume is attached to an unexpected container.')
            return None
        meta = self.docker.object('container', NAME, 'Could not inspect the standby container.')
        require(users == [meta['Id']], 'Standby data volume has unexpected container attachments.')
        return meta

    def verify_container(self, meta, volume, status):
        conf, host, net = meta['Config'], meta['HostConfig'], meta['NetworkSettings']
        labels = volume['Labels']
        allowed_networks = ({'host'}, set()) if status == 'created' else ({'host'},)
        health = conf.get('Healthcheck') or {}
        require(meta['Name'] == '/' + NAME and meta['Image'] == self.image['Id'] and conf['Image'] == self.spec.image
                and all((conf.get('Labels') or {}).get(k) == v for k, v in labels.items())
                and conf['User'] == PGUSER and conf['Entrypoint'] == self.entrypoint and conf['Cmd'] == self.command
                and conf.get('Env') == self.image['Config'].get('Env')
                and host['NetworkMode'] == 'host'
                and set(net['Networks']) in allowed_networks
                and not host.get('PortBindings') and not host.get('PublishAllPorts')
                and not host.get('Privileged') and not host.get('Devices') and not host.get('DeviceRequests')
                and not host.get('Binds') and not host.get('VolumesFrom') and not host.get('CapAdd')
                and host.get('CapDrop') == ['ALL'] and host.get('SecurityOpt') == ['no-new-privileges']
                and host.get('ReadonlyRootfs') and host.get('Tmpfs') == {'/tmp': 'rw,noexec,nosuid,nodev,mode=1777'}
                and host['RestartPolicy']['Name'] == 'unless-stopped'
                and host['LogConfig'] == {'Type': 'json-file', 'Config': LOG_OPTIONS}
                and all(health.get(key) == value for key, value in self.health_config.items()),
                'Foreign or incompatible standby container configuration; refusing to modify it.')
        require(meta['State']['Status'] == status, 'Unexpected standby container state; refusing to modify it.')
        mounts = {item['Destination']: item for item in meta['Mounts']}
        bind_options = next((item.get('BindOptions') or {} for item in host.get('Mounts') or ()
                             if item['Target'] == SECRETS and item['Type'] == 'bind'), {})
        require(len(meta['Mounts']) == 2 and set(mounts) == {MOUNT, SECRETS}
                and mounts[MOUNT]['Type'] == 'volume' and mounts[MOUNT].get('Name') == VOLUME and mounts[MOUNT]['RW']
                and mounts[SECRETS]['Type'] == 'bind' and mounts[SECRETS]['Source'] == str(self.spec.credential_dir)
                and not mounts[SECRETS]['RW'] and bind_options.get('NonRecursive') is True
                and not bind_options.get('CreateMountpoint'),
                'Standby container mounts do not match; refusing to modify it.')

    def verify_live_credential_mount(self, container_id):
        path = self.spec.credential_dir
        before = path.lstat()
        mounted = self.docker.call('exec', '--user', PGUSER, container_id, 'stat', '-c', '%d:%i', '--', SECRETS,
                                  error='Could not verify the running standby credential directory.', timeout=5)
        after = path.lstat()
        require(stat.S_ISDIR(before.st_mode) and stat.S_ISDIR(after.st_mode)
                and (before.st_dev, before.st_ino) == (after.st_dev, after.st_ino)
                and mounted == f'{after.st_dev}:{after.st_ino}\n'.encode(),
                'The standby credential bind no longer matches the host directory; refusing to proceed.')

    def verify_data(self, container_id, *, stopped_holder=False):
        args = ['/bin/sh', '-ec', GUARD, 'standby-guard', *self.spec.guard_args]
        error = 'Standby data failed recovery, system identifier, or configuration checks.'
        if stopped_holder:
            self.docker.helper(self.spec, args[0], args[1:], donor=container_id, error=error)
        else:
            self.docker.call('exec', '--user', PGUSER, container_id, *args, error=error)

    def verify_primary(self):
        env = self.spec.pg_env()
        result = self.docker.helper(self.spec, 'psql',
                                    ['-XAtw', '--set=ON_ERROR_STOP=1', '--dbname=replication=true dbname=replication',
                                     '-c', r'\echo :SERVER_VERSION_NUM', '-c', 'IDENTIFY_SYSTEM',
                                     '-c', 'SHOW in_hot_standby', '-c', 'SHOW synchronous_standby_names',
                                     *(item for name in RECOVERY_SETTINGS for item in ('-c', 'SHOW ' + name))],
                                    network='host', secrets=True, extra_env=env,
                                    error='Primary identity probe failed; check TLS, credentials, HBA, and connectivity.')
        lines = result.decode().splitlines()
        require(len(lines) == 4 + len(RECOVERY_SETTINGS) and re.fullmatch(r'16[0-9]{4}', lines[0]),
                'The exact primary endpoint must run PostgreSQL 16.')
        require(len(lines[1].split('|')) == 4 and lines[1].split('|', 1)[0] == self.spec.system_id,
                'Unexpected primary system identifier.')
        require(lines[2:4] == ['off', ''], 'The exact replication endpoint must be a primary with empty synchronous_standby_names.')
        require(lines[4:] == self.spec.settings, 'Primary recovery settings changed; no standby will be seeded or started.')

    def verify_runtime(self, container, timeout):
        deadline = time.monotonic() + timeout
        while True:
            try:
                result = self.docker.call('exec', '--user', PGUSER, container['Id'], 'psql', '-XAtw', '-F', '|',
                                          '-h', '/tmp', '-p', str(LOCAL_PORT), '-U', self.spec.admin_user,
                                          '-d', self.spec.database,
                                          '-c', RUNTIME_QUERY,
                                          error='Standby PostgreSQL is not ready.', timeout=5)
            except Refusal:
                result = b''
            if result:
                fields = result.decode().strip().split('|')
                require(len(fields) == 11 and fields[:5] == ['t', self.spec.system_id, 'off', LOOPBACK, self.spec.conninfo]
                        and fields[9:] == ['16', 't'], 'Running server failed the recovery, identity, replay, or configuration guard.')
                if fields[5:9] == ['streaming', self.spec.host, str(self.spec.port), 't']:
                    return
            if time.monotonic() >= deadline:
                raise Refusal('Standby did not stream from the exact primary without a permanent slot.')
            time.sleep(1)

    def inspect(self):
        volume = self.volume()
        container = self.containers()
        require((volume is None) == (container is None),
                'Found incomplete standby state. No existing volume or container will be reused, removed, or repaired.')
        if volume is not None:
            self.verify_container(container, volume, 'running')
            self.verify_live_credential_mount(container['Id'])
            self.verify_data(container['Id'])
            self.verify_runtime(container, timeout=0)
        else:
            verify_loopback_available()
            self.verify_primary()
        return volume is not None

    def seed(self):
        spec = self.spec
        token = uuid.uuid4().hex
        labels = {**spec.labels, OWNER + '.creation': token}
        self.docker.call('volume', 'create', '--driver=local', *label_args(labels), VOLUME,
                         error='Could not create the dedicated standby volume.')
        volume = self.volume()
        require(volume is not None and volume['Labels'] == labels and self.containers() is None,
                'The Docker daemon did not create a new unclaimed standby volume.')
        # A stopped data-only holder pins the volume. Docker must never inherit the credentials bind.
        data_mount = f'type=volume,src={VOLUME},dst={MOUNT},volume-nocopy'
        holder_id = self.docker.call('create', '--pull=never', *LOCKDOWN, '--network=none', '--log-driver=none',
                                    '--user=' + PGUSER, *label_args(labels), '--mount', data_mount,
                                    '--entrypoint=/bin/false', spec.image,
                                    error='Could not create the stopped standby seed holder.').decode().strip()
        require(re.fullmatch(r'[a-f0-9]{64}', holder_id), 'Docker did not return a complete seed holder ID.')
        holder = self.docker.object('container', holder_id, 'Could not inspect the standby seed holder.')
        mounts = holder['Mounts']
        require(holder['Id'] == holder_id and holder['State']['Status'] == 'created'
                and all((holder['Config'].get('Labels') or {}).get(k) == v for k, v in labels.items())
                and len(mounts) == 1 and mounts[0]['Type'] == 'volume' and mounts[0]['Destination'] == MOUNT
                and mounts[0].get('Name') == VOLUME and mounts[0]['RW'],
                'Seed holder has unexpected identity or mounts.')
        volume = self.volume()
        require(volume is not None and volume['Labels'] == labels and self.containers(holder_id) is None,
                'Standby volume or container identity changed before seeding.')
        self.docker.helper(spec, '/bin/sh', ['-ec', SETUP], donor=holder_id, writable=True, root=True,
                           error='New standby volume is not empty or could not be initialized.')
        self.docker.helper(spec, 'timeout', ['--kill-after=10s', '6h', 'bash', '-o', 'pipefail',
                                           '-ec', BACKUP, 'standby-backup', DATA],
                           network='host', secrets=True, donor=holder_id, writable=True, extra_env=spec.pg_env(),
                           timeout=21630, error='Base backup failed; the partial volume is quarantined in place.')
        generated = self.docker.helper(spec, '/bin/sh', ['-ec', 'test -f "$1" && test ! -L "$1" && tail -c 65536 "$1"',
                                                       'standby-read', DATA + '/postgresql.auto.conf'], donor=holder_id,
                                       error='Base backup did not create a readable recovery configuration.')
        verify_backup_conninfo(generated, spec)
        self.docker.helper(spec, '/bin/sh', ['-ec', SANITIZE, 'standby-sanitize', spec.postgres_conf.decode(),
                                           spec.hba_conf.decode(), spec.ident_conf.decode()], donor=holder_id, writable=True,
                           data=spec.auto_conf, error='Could not sanitize the cloned standby configuration.')
        self.verify_data(holder_id, stopped_holder=True)
        volume = self.volume()
        require(volume is not None and volume['Labels'] == labels and self.containers(holder_id) is None,
                'Standby volume or container identity changed during seeding.')
        container_id = self.docker.call('create', '--pull=never', '--name', NAME, *LOCKDOWN, '--network=host',
                         '--log-driver=json-file', *(f'--log-opt={k}={v}' for k, v in LOG_OPTIONS.items()),
                         '--health-cmd=' + self.health_command, f'--health-interval={HEALTH_INTERVAL}s',
                         f'--health-timeout={HEALTH_TIMEOUT}s', f'--health-retries={HEALTH_RETRIES}',
                         f'--health-start-period={HEALTH_START_PERIOD}s',
                         '--restart=unless-stopped', '--user=' + PGUSER, *label_args(labels),
                         '--mount', data_mount, '--mount', spec.secret_mount,
                         '--entrypoint=' + self.entrypoint[0], spec.image, *self.command,
                         error='Could not create the standby container.').decode().strip()
        require(re.fullmatch(r'[a-f0-9]{64}', container_id), 'Docker did not return a complete standby container ID.')
        volume, container = self.volume(), self.containers(holder_id)
        require(volume is not None and volume['Labels'] == labels
                and container is not None and container['Id'] == container_id,
                'Standby volume or container identity changed before seed handoff.')
        self.verify_container(container, volume, 'created')
        self.docker.call('container', 'rm', holder_id,
                         error='Could not remove the stopped standby seed holder created by this execution.')
        final = self.containers()
        require(final is not None and final['Id'] == container_id, 'Standby container identity changed after seed handoff.')
        return token, container_id

    def start(self, token, container_id):
        volume = self.volume()
        container = self.containers()
        require(token and container_id and volume is not None and container is not None
                and volume['Labels'][OWNER + '.creation'] == token and container['Id'] == container_id,
                'Refusing to start any container not seeded by this execution.')
        self.verify_container(container, volume, 'created')
        self.verify_primary()
        verify_loopback_available()
        self.docker.call('start', container['Id'], error='Could not start the standby container.')
        self.verify_runtime(container, timeout=90)
        self.verify_live_credential_mount(container_id)


def main():
    from ansible.module_utils.basic import AnsibleModule

    inputs = AnsibleModule(argument_spec={
        'phase': {'choices': ['preflight', 'seed', 'start'], 'required': True},
        'primary_host': {'type': 'str', 'required': True},
        'primary_port': {'type': 'int', 'required': True},
        'primary_system_id': {'type': 'str', 'required': True},
        'primary_settings': {'type': 'str', 'required': True},
        'primary_admin_user': {'type': 'str', 'required': True},
        'primary_database': {'type': 'str', 'required': True},
        'credential_dir': {'type': 'str', 'required': True},
        'creation_token': {'type': 'str'},
        'container_id': {'type': 'str'},
        'image': {'type': 'str', 'required': True},
        'target': {'type': 'str', 'required': True},
    })
    try:
        spec = Spec(inputs.params)
        verify_secret_paths(spec)
        # Cooperating plays cannot inspect, initialize, or start the same volume concurrently.
        # Flock a root-owned directory instead of introducing a mutable lock path.
        fd = os.open(spec.credential_dir, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            standby = Standby(spec, Docker())
            phase = inputs.params['phase']
            token = container_id = None
            if phase == 'start':
                standby.start(inputs.params['creation_token'], inputs.params['container_id'])
                changed = True
            else:
                exists = standby.inspect()
                changed = phase == 'seed' and not exists
                if changed:
                    token, container_id = standby.seed()
        finally:
            os.close(fd)
    except Refusal as exc:
        inputs.fail_json(msg=str(exc))
    except BlockingIOError:
        inputs.fail_json(msg='Another standby operation holds the target lock.')
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        inputs.fail_json(msg='Could not safely verify target prerequisites or Docker state.')
    inputs.exit_json(changed=changed, creation_token=token, container_id=container_id)


if __name__ == '__main__':
    main()
