"""Embedded Ubuntu guest audit. The root helper never reads cmdline or environ."""

END_AUDIT = r"""end_audit() { # phase, booking, GPU indices (or all), account shutdown status
    timeout -s KILL "$([ "$1" = release ] && echo 32 || echo 23)" python3 -I - "$state" "$user" "${uid-}" "$@" 9>&- <<'PY'
import ctypes
import fcntl
import json
import os
import pwd
import re
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

state, user, uid, phase, booking, indices, status = sys.argv[1:]
root = Path(state)
limit = 64
issues = set()


def command(args):
    return subprocess.run(args, capture_output=True, text=True, timeout=4, check=False,
                          env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C', 'HOME': '/root'})


def started_by_booking(p):
    # sudo and subordinate UIDs change the UID, but not what the kernel records: the session cgroup, the
    # login that started the process and the owner of its user namespace (rootless containers).
    if not uid:
        return False
    slice_path = f'/user.slice/user-{uid}.slice'
    for line in (p / 'cgroup').read_text(errors='replace').splitlines():
        hierarchy, controllers, path = line.split(':', 2)
        if (hierarchy == '0' or controllers == 'name=systemd') and (
            path == slice_path or path.startswith(slice_path + '/')
        ):
            return True
    try:
        if (p / 'loginuid').read_text().strip() == uid:
            return True
    except FileNotFoundError:  # A kernel without audit support.
        pass
    namespace = os.open(p / 'ns' / 'user', os.O_RDONLY)
    try:
        while True:
            owner = fcntl.ioctl(namespace, 0xb704, bytes(4))  # NS_GET_OWNER_UID
            if int.from_bytes(owner, sys.byteorder) == int(uid):
                return True
            try:
                parent = fcntl.ioctl(namespace, 0xb702)  # NS_GET_PARENT; refused at the initial namespace.
            except PermissionError:
                return False
            os.close(namespace)
            namespace = parent
    finally:
        os.close(namespace)


def examine(p, devices, computing):
    text = (p / 'status').read_text(errors='replace')
    fields = dict(line.split(':', 1) for line in text.splitlines() if ':' in line)
    if fields['State'].split()[0] in ('X', 'Z') and int(fields['Threads']) == 1:
        return None
    ids = fields['Uid'].split()
    owned = ids[0] == uid or (ids[0] != '0' and uid in ids[1:3]) or started_by_booking(p)
    # Read stat only for the incarnation, not for the user-controlled command name.
    start = (p / 'stat').read_text(errors='replace').rsplit(')', 1)[1].split()[19]
    name = re.sub(r'[^a-zA-Z0-9_ .:+@-]', '?', fields['Name'].strip())[:15] or '?'
    gpu = False
    # System daemons (nvidia-persistenced, DCGM, ...) keep devices open for good. They count only when the
    # driver lists them as computing on a booked device; every holder that is a login account counts.
    if devices and int(ids[0]) < 1000:
        gpu = int(p.name) in computing
    elif devices:
        for fd in (p / 'fd').iterdir():
            try:
                opened = fd.stat()
                if stat.S_ISCHR(opened.st_mode) and opened.st_rdev in devices:
                    gpu = True
                    break
            except FileNotFoundError:
                continue
        if start != (p / 'stat').read_text(errors='replace').rsplit(')', 1)[1].split()[19]:
            return None
    return (int(p.name), start), {'pid': int(p.name), 'name': name}, owned, gpu


def snapshot(devices=(), computing=()):
    own, gpu = {}, {}
    for p in Path('/proc').iterdir():
        if not p.name.isdecimal():
            continue
        try:
            result = examine(p, devices, computing)
        except (FileNotFoundError, ProcessLookupError):
            continue
        except (PermissionError, KeyError, IndexError, ValueError):
            issues.add('process_scan_incomplete')
            continue
        if result:
            key, entry, owned, holds_gpu = result
            if owned:
                own[key] = entry
            if holds_gpu:
                gpu[key] = entry
    return own, gpu


def gpu_devices():
    # Without a single NVIDIA device node nothing can hold one; a missing driver must not block for good.
    if not indices or not any(Path('/dev').glob('nvidia[0-9]*')):
        return set(), set()
    try:
        # Not every driver can answer --query-gpu=minor_number; the driver always states it under /proc.
        rows = command(['nvidia-smi', '--query-gpu=index,pci.bus_id', '--format=csv,noheader,nounits'])
        if rows.returncode:
            raise ValueError
        minors = {}
        for information in Path('/proc/driver/nvidia/gpus').glob('*/information'):
            found = re.search(r'^Device Minor:\s*(\d+)\s*$', information.read_text(), re.M)
            if found:
                minors[information.parent.name.lower()[-12:]] = int(found[1])
        mapped, buses = {}, {}
        for row in rows.stdout.splitlines():
            index, pci = (part.strip().lower() for part in row.split(','))
            pci = pci[-12:]
            minor = minors[pci]
            nodes = [Path('/dev') / f'nvidia{int(minor)}']
            nodes += [Path('/dev/dri') / path.name for path in Path('/sys/class/drm').glob('*')
                      if re.fullmatch(r'(card|renderD)\d+', path.name) and (path / 'device').resolve().name == pci]
            mapped[index] = {node.stat().st_rdev for node in nodes}
            buses[index] = pci
        chosen = mapped if indices == 'all' else indices.split(',')
        if not chosen:
            raise ValueError
        booked = {buses[index] for index in chosen}
        apps = command(['nvidia-smi', '--query-compute-apps=pid,gpu_bus_id', '--format=csv,noheader,nounits'])
        if apps.returncode:
            raise ValueError
        computing = set()
        for row in apps.stdout.splitlines():
            pid, pci = (part.strip().lower() for part in row.split(','))
            if pci[-12:] in booked:
                computing.add(int(pid))
        return set().union(*(mapped[index] for index in chosen)), computing
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        issues.add('gpu_scan_incomplete')
        return set(), set()


def restarting_units():
    # UID signaling handles workloads in system units too. Never stop a system service:
    # its other processes and ExecStop hooks can be privileged and belong to the administrator.
    try:
        units = command(['systemctl', 'list-units', '--type=service', '--state=activating,active,reloading',
                         '--no-pager', '--no-legend', '--plain'])
        if units.returncode:
            raise ValueError
        names = [line.split()[0] for line in units.stdout.splitlines() if line.split()]
        if names:
            units = command(['systemctl', 'show', '-p', 'User', '-p', 'ActiveState', '-p', 'SubState', '--', *names])
            if units.returncode:
                raise ValueError
            for block in units.stdout.split('\n\n'):
                fields = dict(line.split('=', 1) for line in block.splitlines() if '=' in line)
                if fields.get('User') in (user, uid) and fields.get('SubState') != 'exited':
                    issues.add('system_unit_active')
    except (OSError, ValueError, subprocess.TimeoutExpired):
        issues.add('system_unit_scan_incomplete')


def rootful_engines():
    # Shared engines do not expose an authenticated creator UID. Labels, names, timestamps,
    # rootful container UIDs and .Config.User are not ownership evidence. Never stop these.
    engines = []
    docker = Path('/run/docker.sock')
    if docker.exists():
        engines.append(['docker', '--host', 'unix:///run/docker.sock'])
    if any(Path(path).is_file() for path in ('/usr/bin/podman', '/usr/local/bin/podman')):
        engines.append(['podman', '--remote=false'])
    if not engines:
        return
    try:
        sudo = command(['sudo', '-n', '-l', '-U', user])
        groups = set(command(['id', '-G', '--', user]).stdout.split())
        sockets = [path for path in (docker, Path('/run/podman/podman.sock')) if path.exists()]
        socket_access = any((str(mode.st_uid) == uid and mode.st_mode & 0o200)
                            or (str(mode.st_gid) in groups and mode.st_mode & 0o020)
                            or mode.st_mode & 0o002 for mode in (path.stat() for path in sockets))
        # getfacl output isn't used as attribution. Probe filesystem write access as the exact account,
        # including supplemental groups and ACLs, before asking the local daemon for opaque IDs.
        socket_access |= any(command(['runuser', '-u', user, '--', '/usr/bin/test', '-w', str(path)]).returncode == 0
                             for path in sockets)
        # `sudo -l -U` also succeeds for an account without any right, so read what it says.
        if sudo.returncode != 0:
            raise OSError
        if 'may run the following commands' not in sudo.stdout and not socket_access:
            return
        for engine in engines:
            listed = command([*engine, 'ps', '-q', '--no-trunc'])
            if listed.returncode:
                issues.add('container_scan_incomplete')
            elif listed.stdout.strip():
                issues.add('rootful_container_unattributed')
    except (OSError, subprocess.TimeoutExpired):
        issues.add('container_scan_incomplete')


def read(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None


def write(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, separators=(',', ':'), ensure_ascii=True) + '\n')
    temporary.replace(path)


report_path = root / (booking + '.end.json')
before_path = root / (booking + '.before.json')
previous = read(report_path)
if phase == 'absent':
    report = {'clean': True, 'found': [], 'cleared': [], 'remaining': [], 'remaining_count': 0, 'issues': []}
    print('end ' + json.dumps(report, separators=(',', ':')))
    sys.exit(0)
if phase == 'replay':
    if not previous or not (previous['clean'] or previous['issues'] == ['booked_gpu_busy']):
        sys.exit(75)
    print('end ' + json.dumps(previous, separators=(',', ':')))
    sys.exit(0)
if phase == 'before':
    own, _ = snapshot()
    old = read(before_path) or {}
    sample = {f'{key[0]}:{key[1]}': entry for key, entry in own.items()}
    old.update(sample)
    write(before_path, dict(list(old.items())[:limit]))
    sys.exit(1 if issues else 0)

# --- the GPUs of an ended booking, while its account stays open for file transfer ---

libc = ctypes.CDLL(None, use_errno=True)


def device_of(path):
    # AT_STATX_DONT_SYNC: never wait for the server of a FUSE or network mount, which may be one of the paused programs.
    buffer = ctypes.create_string_buffer(256)
    if libc.statx(-100, os.fsencode(path), 0x4000, 0x1, buffer):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    if not stat.S_ISCHR(int.from_bytes(buffer.raw[28:30], sys.byteorder)):
        return None
    return tuple(int.from_bytes(buffer.raw[at:at + 4], sys.byteorder) for at in (128, 132))


def gpu_numbers():
    majors, nodes = {195}, set()
    for line in Path('/proc/devices').read_text().split('Block devices:')[0].splitlines():
        number, _, name = line.strip().partition(' ')
        if number.isdecimal() and (name.startswith('nvidia') or name in ('drm', 'kfd')):
            majors.add(int(number))
    for pattern in ('nvidia*', 'nvidia-caps/*', 'nvidia-caps-imex-channels/*', 'dri/*', 'kfd', 'vfio/*'):
        nodes.update(filter(None, (device_of(node) for node in Path('/dev').glob(pattern))))
    return majors, nodes


def is_gpu(path, gpus):
    number = device_of(path)
    return number is not None and (number[0] in gpus[0] or number in gpus[1])


# A buffer that was exported from a GPU, a device that VFIO opened, and files registered with a ring.
INDIRECT = ('/dmabuf:', 'anon_inode:[vfio', 'anon_inode:[io_uring]')


def descriptor_holds(task, fd, gpus):
    target = os.readlink(task / 'fd' / fd)
    if target.startswith('socket:') or target.startswith('anon_inode:[io_uring]'):
        # Files that were sent but not received yet, or registered, belong to no descriptor table.
        fields = dict(line.split(':', 1) for line in (task / 'fdinfo' / fd).read_text().splitlines() if ':' in line)
        if target.startswith('socket:'):
            return int(fields.get('scm_fds', '0')) > 0
        return fields.get('UserFiles', '').strip() != '0'
    return target.startswith(INDIRECT) or is_gpu(task / 'fd' / fd, gpus)


def holds_gpu(p, gpus):
    fields = dict(line.split(':', 1) for line in (p / 'status').read_text(errors='replace').splitlines() if ':' in line)
    if fields['State'].split()[0] in ('X', 'Z'):
        return True  # Only threads are left; what they map cannot be read any more.
    for task in (p / 'task').iterdir():  # Threads may have tables of their own.
        try:
            for fd in os.listdir(task / 'fd'):
                try:
                    if descriptor_holds(task, fd, gpus):
                        return True
                except FileNotFoundError:
                    continue
        except (FileNotFoundError, ProcessLookupError):
            continue
    seen = set()
    for line in (p / 'maps').read_text(errors='replace').splitlines():
        span, _, _, device, inode, *name = line.split(None, 5)
        if inode == '0' or (device, inode) in seen:
            continue
        seen.add((device, inode))
        # The name is chosen by whoever mounted the node, so ask for the device number of the mapped file itself.
        if name and name[0].startswith(INDIRECT):
            return True
        start, end = (int(part, 16) for part in span.split('-'))
        try:
            if is_gpu(p / 'map_files' / f'{start:x}-{end:x}', gpus):
                return True
        except FileNotFoundError:
            continue
    return False


def in_slice(p):
    slice_path = f'/user.slice/user-{uid}.slice'
    for line in (p / 'cgroup').read_text(errors='replace').splitlines():
        if line.startswith('0::'):
            return line[3:] == slice_path or line.startswith(f'0::{slice_path}/')
    return False


def was_given_gpu(p, gpus):
    # Whether a container has a GPU node bound into it, under any name, even when nothing opened it.
    device = os.stat('/dev').st_dev
    device = f'{os.major(device)}:{os.minor(device)}'
    for line in (p / 'mountinfo').read_text(errors='replace').splitlines():
        fields = line.split()
        if fields[2] == device and fields[3] != '/':
            try:
                if is_gpu('/dev' + fields[3].removesuffix('//deleted'), gpus):
                    return True
            except FileNotFoundError:
                continue
    return False


def survey(gpus):
    # What the account holds: (holders, everything to end, whether something of it runs outside of its slice).
    host = os.readlink('/proc/self/ns/pid')
    spaces, mounts, holders, chosen, outside = {}, {}, set(), set(), False
    for p in Path('/proc').iterdir():
        if not p.name.isdecimal():
            continue
        try:
            result = examine(p, (), ())
            if not result or not result[2]:
                continue
            key = result[0]
            holds = holds_gpu(p, gpus)
            if not in_slice(p):
                outside = True
            try:
                space = os.readlink(p / 'ns' / 'pid')
                mount = os.readlink(p / 'ns' / 'mnt')
            except (FileNotFoundError, PermissionError):
                space = mount = None  # It is ending, and is looked at again.
        except (FileNotFoundError, ProcessLookupError):
            continue
        if holds:
            holders.add(key)
        if space and space != host:
            spaces.setdefault(space, set()).add(key)
            if mount not in mounts:
                try:
                    mounts[mount] = was_given_gpu(p, gpus)
                except (FileNotFoundError, ProcessLookupError):
                    continue
            if holds or mounts[mount]:
                chosen.add(space)
    return holders, holders.union(*(spaces[space] for space in chosen)), outside


def end_process(key, number):
    # The descriptor pins the process, so that the number cannot come to mean another one in between.
    pid, start = key
    try:
        descriptor = os.pidfd_open(pid)
    except ProcessLookupError:
        return
    try:
        result = examine(Path(f'/proc/{pid}'), (), ())
        if result and result[0] == key and result[2]:
            signal.pidfd_send_signal(descriptor, number)
    except (FileNotFoundError, ProcessLookupError):
        pass
    finally:
        os.close(descriptor)


def stop_containers(keys):
    # Ask the daemon of the account, as the account, so that a restart policy does not bring them back.
    socket = f'/run/user/{uid}/afterglow-docker/docker.sock'
    pids = {pid for pid, _ in keys}
    if not pids or not Path(socket).exists():
        return
    docker = ['setpriv', f'--reuid={uid}', f'--regid={pwd.getpwnam(user).pw_gid}', '--clear-groups', '--inh-caps=-all',
              'env', '-i', 'PATH=/usr/bin:/bin', 'HOME=/nonexistent', 'DOCKER_CONFIG=/nonexistent',
              'docker', '--host', 'unix://' + socket]
    try:
        names = re.findall(r'^[0-9a-f]{64}$', command([*docker, 'ps', '-q', '--no-trunc']).stdout, re.M)
        if not names:
            return
        rows = command([*docker, 'inspect', '--format', '{{.State.Pid}} {{.Id}}', *names]).stdout
        chosen = [name for pid, name in re.findall(r'^(\d+) ([0-9a-f]{64})$', rows, re.M) if int(pid) in pids]
        if chosen:
            command([*docker, 'stop', '-t', '2', *chosen])
    except (OSError, subprocess.TimeoutExpired):
        pass  # They are ended below in any case.


def pause(directory, value):
    if not directory.exists():
        return True  # Nothing of the account runs.
    (directory / 'cgroup.freeze').write_text(value)
    until = time.monotonic() + 3
    while time.monotonic() < until:
        if f'frozen {value}' in (directory / 'cgroup.events').read_text().splitlines():
            return True
        time.sleep(0.02)
    return False


def release_gpus():
    # End what holds a GPU. New opens are refused already, so a clean look at the paused account stays true.
    gpus = gpu_numbers()
    directory = Path(f'/sys/fs/cgroup/user.slice/user-{uid}.slice')
    deadline = time.monotonic() + 22
    _, chosen, _ = survey(gpus)
    stop_containers(chosen)
    for key in chosen:
        end_process(key, signal.SIGTERM)
    polite = time.monotonic() + 3
    while chosen and time.monotonic() < polite:
        time.sleep(0.2)
        chosen = survey(gpus)[1]
    while True:
        try:
            # Paused programs can neither fork nor pass a file on while they are looked at. SIGKILL works on them.
            paused = pause(directory, '1')
            holders, chosen, outside = survey(gpus)
            for key in chosen:
                end_process(key, signal.SIGKILL)
        finally:
            try:
                pause(directory, '0')
            except FileNotFoundError:
                pass  # The last process ended, and the slice with it.
        if paused and not holders and not outside:
            break
        if time.monotonic() > deadline:
            return False
        time.sleep(0.2)
    # The same question as after a full cleanup: does anything else still use the GPUs that are handed on?
    for _ in range(3):
        if not snapshot(*gpu_devices())[1]:
            return not issues
        time.sleep(0.5)
    return False


if phase == 'release':
    try:
        sys.exit(0 if release_gpus() else 75)
    except (OSError, ValueError, KeyError, IndexError):
        sys.exit(75)

restarting_units()
rootful_engines()
own, gpu = snapshot(*gpu_devices())
if status != '0':
    issues.add('account_cleanup_incomplete')
if own:
    issues.add('booking_uid_active')
if gpu:
    issues.add('booked_gpu_busy')
rootless = None
if uid and Path('/etc/systemd/user/afterglow-docker.service').is_file():
    try:
        socket = f'/run/user/{uid}/afterglow-docker/docker.sock'
        sockets = Path('/proc/net/unix').read_text(errors='replace').splitlines()
        marker = Path(f'/etc/afterglow-rootless/accounts/{user}-{uid}')
        lingering = Path(f'/var/lib/systemd/linger/{user}')
        if own or marker.exists() or lingering.exists() or any(line.endswith(' ' + socket) for line in sockets):
            issues.add('rootless_cleanup_incomplete')
        elif 'process_scan_incomplete' not in issues:
            rootless = 'stopped'
    except OSError:
        issues.add('rootless_cleanup_incomplete')

found = read(before_path) or {}
present = {f'{pid}:{start}' for pid, start in own}
remaining = {**gpu, **own}
report = {'clean': not issues, 'found': list(found.values()),
          'cleared': [entry for key, entry in found.items() if key not in present],
          'remaining': list(remaining.values())[:limit], 'remaining_count': len(remaining),
          'issues': sorted(issues)}
if rootless:
    report['rootless'] = rootless
write(report_path, report)
print('end ' + json.dumps(report, separators=(',', ':')))
# Foreign GPU users are reported, but are neither killed nor owned by this booking.
sys.exit(0 if report['clean'] or report['issues'] == ['booked_gpu_busy'] else 75)
PY
}
"""
