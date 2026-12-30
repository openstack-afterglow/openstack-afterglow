"""Outages longer than the heartbeat threshold on a shared volume of Ubuntu 22.04 and 24.04 machines.

Runs only inside the container of shared_volume_outage.sh, which also starts a small Ceph cluster there. Every machine has
its own qemu-nbd process on one RBD image without exclusive lock, as Cinder makes them for multiattach. Stopping one
process stops the storage of one machine without an error and keeps its requests for later, like a hypervisor that loses
Ceph for a while. The machines run the real guest scripts of gpu_shared_volume_guest.py with the real guard, and
``Afterglow`` below uses the real decisions and Ceph calls of gpu_shared_volume_fence.py. This prints facts (RESULT
lines); it fails only when the lab itself does not work.
"""

import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from app.services import gpu_shared_volume_fence as fence
from app.services.ceph_rbd import RbdClient

LAB = Path("/lab")
CACHE = Path("/cache")
RELEASES = {"24.04": "noble", "22.04": "jammy"}
SERIAL = "3f0c7a51-9d5e-4b0a-8c67-5a1d2e3f4a5b"
UUID = "7b1d9e60-2c4f-4a7b-9e31-0f8a6c5d4e3b"
MEMBER = "11111111-1111-4111-8111-11111111111{}"
SIZE = 4
OUTAGE = int(os.environ.get("OUTAGE", "2220"))  # 37 minutes; a member restarts itself after (901 - 1) * 2 s = 30.
START = time.monotonic()

SETUP = r"""set -eu
id booker >/dev/null 2>&1 || useradd -m -s /bin/bash -u "$1" booker
install -d -m 0700 /var/lib/afterglow-resident-access
id -u booker > /var/lib/afterglow-resident-access/booker.uid
"""
# "GPU job": never touches the shared volume. Writer: its own file, one fsynced line at a time.
WORK = r"""
import os, sys, time
kind, path, log = sys.argv[1:]
out = open(log, "a", buffering=1)
number = 0
while True:
    if kind == "writer":
        with open(path, "a") as file:
            file.write(f"{number}\n")
            file.flush()
            os.fsync(file.fileno())
    out.write(f"{time.time():.1f} {number}\n")
    number += 1
    time.sleep(0.2)
"""

# Four writers that create, fsync and later delete files, so that space changes hands. A file is in the log only after
# its fsync, with its checksum: whatever the log names and nobody deleted must still have this content at the end.
CHURN = r"""
import hashlib, os, sys, threading
where, log = sys.argv[1:]
def work(lane):
    kept, number = [], 0
    while True:
        name = f"{where}-{os.getpid()}-{lane}-{number}"
        data = os.urandom(2 << 20)
        with open(name, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        with open(log, "a") as file:
            file.write(f"+ {os.path.basename(name)} {hashlib.sha256(data).hexdigest()}\n")
        kept.append(name)
        if len(kept) > 12:
            old = kept.pop(0)
            with open(log, "a") as file:
                file.write(f"- {os.path.basename(old)} x\n")
            os.unlink(old)
        number += 1
for lane in range(4):
    threading.Thread(target=work, args=(lane,)).start()
"""
# A sketch, not part of the product: restart by a precise clock before the others can recover the journal. The kernel's
# own timer for this is up to 131 s late with a threshold of 901 (HZ=250, see kernel/time/timer.c).
GUARD = r"""
import glob, time
limit = int(open("/root/guard.limit").read()) * 1000
while True:
    for path in glob.glob("/sys/kernel/debug/o2hb/*/elapsed_time_in_ms"):
        try:
            elapsed = int(open(path).read())
        except (OSError, ValueError):
            continue
        if elapsed > limit:
            open("/dev/kmsg", "w").write(f"afterglow-guard: ocfs2 is very sorry, {elapsed} ms without heartbeat\n")
            open("/proc/sysrq-trigger", "w").write("b")
    time.sleep(1)
"""
GUARD_LIMIT = os.environ.get("GUARD_LIMIT", "")
FENCING = os.environ.get("FENCING", "on") == "on"  # Afterglow is there and blocks stalled clients.
HOLD = int(os.environ.get("HOLD", str(fence.HOLD_AFTER)))  # 0 leaves the guards without effect, as before them.
IMAGE = f"volumes/volume-{SERIAL}"


def say(text):
    print(f"[{time.monotonic() - START:7.1f}s] {text}", flush=True)


class Machine:
    def __init__(self, number, release, disk):
        self.number, self.release, self.disk = number, release, disk
        self.address, self.port = f"10.9.0.{number}", 2200 + number
        self.events, self.nbd, self.qemu, self.qmp = [], None, None, None

    def start(self, shared=True):
        base = LAB / f"vm{self.number}"
        base.mkdir(exist_ok=True)
        key = (LAB / "key.pub").read_text().strip()
        (base / "meta-data").write_text(
            f"instance-id: tarsus-{self.number}-{time.time()}\nlocal-hostname: vm{self.number}\n"
        )
        (base / "user-data").write_text(
            f"#cloud-config\ndisable_root: false\nusers: [{{name: root, ssh_authorized_keys: ['{key}']}}]\n"
        )
        (base / "network-config").write_text(
            "version: 2\nethernets:\n"
            f"  manage: {{match: {{macaddress: '52:54:00:a5:01:0{self.number}'}}, dhcp4: true}}\n"
            f"  peers: {{match: {{macaddress: '52:54:00:a5:02:0{self.number}'}}, addresses: [{self.address}/24]}}\n"
        )
        files = [str(base / name) for name in ("meta-data", "user-data", "network-config")]
        seed = base / "seed.iso"
        run("genisoimage", "-quiet", "-output", str(seed), "-volid", "cidata", "-joliet", "-rock", *files)
        command = ["qemu-system-x86_64", "-name", f"tarsus-outage-{self.number}", "-enable-kvm", "-cpu", "host"]
        command += ["-smp", "2", "-m", "1536", "-display", "none", "-serial", f"file:{base}/console.log"]
        command += ["-qmp", f"unix:{base}/qmp,server=on,wait=off", "-device", "virtio-rng-pci"]
        command += ["-drive", f"file={self.disk},if=none,id=system,cache=unsafe"]
        command += ["-device", "virtio-blk-pci,drive=system,bootindex=1"]
        command += ["-drive", f"file={seed},if=virtio,format=raw,readonly=on"]
        command += ["-netdev", f"user,id=m,hostfwd=tcp:127.0.0.1:{self.port}-:22"]
        command += ["-device", f"virtio-net-pci,netdev=m,mac=52:54:00:a5:01:0{self.number}"]
        # Neither a bridge nor a tap device: the host's network, modules and firewall are not involved.
        command += ["-netdev", "socket,id=p,mcast=230.0.0.9:7700,localaddr=127.0.0.1"]
        command += ["-device", f"virtio-net-pci,netdev=p,id=peers,mac=52:54:00:a5:02:0{self.number}"]
        if shared:
            self.connect()
            drive = f"driver=raw,file.driver=nbd,file.server.type=unix,file.server.path={base}/nbd,if=none,id=s"
            # No reconnect-delay: qemu-nbd hangs up when Ceph refuses a request, and QEMU would repeat it for ever. Like this
            # the machine sees an I/O error at once, as from librbd under Nova. A stopped qemu-nbd keeps the connection.
            drive += ",cache=none"
            command += ["-drive", drive, "-device", f"virtio-blk-pci,drive=s,serial={SERIAL[:20]}"]
        self.qemu = subprocess.Popen(command)
        threading.Thread(target=self.listen, args=(base / "qmp",), daemon=True).start()
        threading.Thread(target=self.console, args=(base / "console.log",), daemon=True).start()

    def connect(self):
        """A new RADOS client, like a new attachment."""
        path = LAB / f"vm{self.number}" / "nbd"
        path.unlink(missing_ok=True)
        rbd = f"rbd:{IMAGE}:id=nova:keyring=/etc/ceph/ceph.client.nova.keyring"
        with (path.parent / "nbd.log").open("a") as log:
            self.nbd = subprocess.Popen(
                ["qemu-nbd", "--persistent", "--shared=2", "--cache=none", "-f", "raw", "-k", str(path), rbd],
                stderr=log,
            )
        wait(path.exists, 30, "qemu-nbd")

    def refused(self):
        """How many writes of this machine Ceph refused because the client is blocked."""
        with (LAB / f"vm{self.number}" / "nbd.log").open(errors="replace") as log:
            return sum("rbd request failed: cmd 1 " in line and "ret -108" in line for line in log)

    def report(self):
        """The real report script; None when the machine does not answer in time, as over a broken network."""
        path = f"/mnt/afterglow/booker/shared-{MEMBER.format(self.number)}/sets"
        text = fence.confirmed_text(self.afterglow.confirmed.items())
        result = quiet(self, f"bash /root/report.sh {MEMBER.format(self.number)} {UUID} {path} {text}", 12)
        return fence.parse_report(result.stdout.encode()) if result.returncode == 0 else None

    def console(self, path):
        """The kernel's own word on a fence. QEMU reports a reset only after its last request to the disk returned."""
        wait(path.exists, 20, "console")
        with path.open(errors="replace") as file:
            while True:
                line = file.readline()
                if not line:
                    time.sleep(1)
                elif "ocfs2 is very sorry" in line or "fencing this node" in line:
                    self.events.append((time.time(), "FENCE " + line.strip()[-150:]))
                    say(f"machine {self.number}: {line.strip()}")

    def listen(self, path):
        wait(path.exists, 20, "qmp")
        self.qmp = socket.socket(socket.AF_UNIX)
        self.qmp.connect(str(path))
        self.command("qmp_capabilities")
        for line in self.qmp.makefile():
            message = json.loads(line)
            if message.get("event") in ("RESET", "SHUTDOWN", "GUEST_PANICKED"):
                self.events.append((time.time(), message["event"]))
                say(f"machine {self.number}: {message['event']}")

    def command(self, name, /, **arguments):
        self.qmp.sendall((json.dumps({"execute": name, "arguments": arguments}) + "\n").encode())

    def ssh(self, command, *, check=True, timeout=600, stdin=None):
        options = ["-i", f"{LAB}/key", "-p", str(self.port), "-o", "StrictHostKeyChecking=no"]
        options += ["-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=5"]
        options += ["-o", "BatchMode=yes", "-o", "ServerAliveInterval=10"]
        result = subprocess.run(
            ["ssh", *options, "root@127.0.0.1", command], input=stdin, capture_output=True, text=True, timeout=timeout
        )
        if check and result.returncode:
            raise SystemExit(
                f"FAIL: machine {self.number}: {command[:160]}: {result.returncode}\n{result.stdout}{result.stderr}"
            )
        return result

    def up(self, limit=420):
        def ready():
            try:
                return self.ssh("cloud-init status --wait >/dev/null; true", check=False, timeout=200).returncode == 0
            except subprocess.TimeoutExpired:
                return False

        wait(ready, limit, f"machine {self.number}")

    def guest(self, action, table, *, expect=0):
        arguments = [
            action,
            table,
            str(self.number),
            "booker",
            MEMBER.format(self.number),
            "sets",
            SERIAL,
            UUID,
            str(SIZE),
            fence.confirmed_text(self.afterglow.confirmed.items()),
            str(HOLD or 99999),
        ]
        result = self.ssh(f'bash /root/script.sh {" ".join(arguments)} "$(cat /root/guard.py)"', check=False)
        if expect is not None and result.returncode != expect:
            log = self.ssh("dmesg | tail -n 30", check=False).stdout
            raise SystemExit(f"FAIL: machine {self.number}: {action} = {result.returncode}\n{result.stderr}\n{log}")
        return result.returncode

    def work(self):
        self.ssh("cat > /root/work.py; chmod 755 /root; chmod 644 /root/work.py", stdin=WORK)
        self.ssh("systemd-run -q --unit gpu python3 /root/work.py gpu - /var/log/gpu.log")
        path = f"/home/booker/data/sets/own-{self.number}"
        self.ssh(
            f"touch /var/log/writer.log; chown booker /var/log/writer.log; systemd-run -q --unit writer --uid booker python3 /root/work.py writer {path} /var/log/writer.log"
        )

    def guard(self):
        self.ssh("cat > /root/guard.py", stdin=GUARD)
        self.ssh(f"echo {GUARD_LIMIT} > /root/guard.limit; systemd-run -q --unit guard python3 /root/guard.py")

    def churn(self, on):
        if not on:
            self.ssh("systemctl kill -s KILL 'churn-*'; true", check=False)
            return
        self.ssh(
            "cat > /root/churn.py; chmod 644 /root/churn.py; touch /var/log/churn.log; chown booker /var/log/churn.log",
            stdin=CHURN,
        )
        path = f"/home/booker/data/sets/churn-{self.number}"
        # A new name each time: a killed process that waits for the file system keeps its unit.
        self.rounds = getattr(self, "rounds", 0) + 1
        self.ssh(
            f"systemd-run -q --unit churn-{self.rounds} --uid booker python3 /root/churn.py {path} /var/log/churn.log"
        )

    def churned(self):
        """{name: checksum} of the files that must be there. The last writes of the log may miss after a restart."""
        files = {}
        for line in self.ssh("cat /var/log/churn.log 2>/dev/null", check=False).stdout.splitlines():
            if re.fullmatch(r"\+ \S+ [0-9a-f]{64}", line):
                files[line.split()[1]] = line.split()[2]
            elif re.fullmatch(r"- \S+ x", line):
                files.pop(line.split()[1], None)
        return files

    def gap(self, name, since):
        """The longest pause between two lines of a log since that time."""
        lines = self.ssh(f"tail -n 40000 /var/log/{name}.log", check=False).stdout.splitlines()
        times = [float(line.split()[0]) for line in lines if re.fullmatch(r"\d+\.\d \d+", line)]
        times = [since, *(moment for moment in times if moment >= since)]
        return max((b - a for a, b in zip(times, times[1:], strict=False)), default=None)

    def acknowledged(self):
        lines = self.ssh("cat /var/log/writer.log").stdout.splitlines()
        return [int(line.split()[1]) for line in lines if re.fullmatch(r"\d+\.\d \d+", line)]


class Afterglow:
    """What gpu_shared_volume_worker does about stalled members, without its journal."""

    def __init__(self):
        client = RbdClient(
            conf_path="/etc/ceph/ceph.conf",
            keyring_path="/etc/ceph/ceph.client.afterglow-fence.keyring",
            client_name="client.afterglow-fence",
            timeout_seconds=30,
        )
        self.fence = fence.Fence(client, "volumes")
        self.clients, self.generations, self.confirmed, self.blocked = {}, {}, {}, {}
        self.present = FENCING

    def attached(self, machine):
        wait(lambda: fence.identify(self.fence.clients(SERIAL), self.clients.values()), 60, "a new Ceph client")
        self.clients[machine.number] = fence.identify(self.fence.clients(SERIAL), self.clients.values())
        say(f"machine {machine.number} is Ceph client {self.clients[machine.number]}")

    def watch(self, machines, began):
        while True:
            reports = {machine.number: machine.report() for machine in machines}
            for number, report in reports.items():
                if report and report.well(number) and number not in self.blocked:
                    self.generations[number] = report.slot(number)[0]
            for machine in machines if self.present else ():
                report = reports[machine.number]
                if report and not report.mounted and machine.number not in self.confirmed:
                    # It answers after a restart, so its QEMU has finished every earlier request.
                    if machine.number in self.generations and machine.events:
                        self.confirmed[machine.number] = self.generations[machine.number]
                        say(f"RESULT Afterglow confirmed that machine {machine.number} has restarted")
                    continue
                number, others = machine.number, [r for n, r in reports.items() if n != machine.number and r]
                if number in self.confirmed or number not in self.generations:
                    continue
                since = time.time() - began
                if number in self.blocked:
                    ready = time.time() - self.blocked[number] >= fence.SETTLE
                    if ready and self.fence.blocked(SERIAL, self.clients[number]):
                        self.confirmed[number] = self.generations[number]
                        say(
                            f"RESULT Afterglow confirmed that machine {number} is cut off, {since:.0f} s after the start"
                        )
                elif fence.stalled(number, self.generations[number], reports[number], others):
                    self.fence.block(self.clients[number])
                    self.blocked[number] = time.time()
                    say(f"RESULT Afterglow blocked machine {number}, {since:.0f} s after the start")
            time.sleep(20)


def run(*command, **options):
    return subprocess.run(command, check=True, **options)


def wait(condition, limit, what):
    end = time.monotonic() + limit
    while not condition():
        if time.monotonic() > end:
            raise SystemExit(f"FAIL: {what} is not ready after {limit} s")
        time.sleep(1)


def prepare(release):
    """One prepared image per release, made by the real PREPARE script, with the restart that a manager would allow."""
    done = CACHE / f"outage-{release}.qcow2"
    if done.exists():
        return
    name = RELEASES[release]
    cloud = CACHE / f"{name}.img"
    if not cloud.exists():
        url = f"https://cloud-images.ubuntu.com/{name}/current/{name}-server-cloudimg-amd64.img"
        run("curl", "-sSfL", "--retry", "3", "-o", f"{cloud}.part", url)
        os.replace(f"{cloud}.part", cloud)
    disk = LAB / f"prepare-{release}.qcow2"
    run("qemu-img", "create", "-q", "-f", "qcow2", "-b", str(cloud), "-F", "qcow2", str(disk), "12G")
    machine = Machine(9, release, disk)
    machine.start(shared=False)
    machine.up()
    say(f"RESULT prepare {release}: starts with kernel {machine.ssh('uname -r').stdout.strip()}")
    machine.ssh("cat > /root/prepare.sh", stdin=(LAB / "prepare.sh").read_text())
    code = machine.ssh("bash /root/prepare.sh keep", check=False, timeout=900).returncode
    say(f"RESULT prepare {release}: keep = {code}")
    if code == 83:
        code = machine.ssh("bash /root/prepare.sh replace", check=False, timeout=900).returncode
        say(f"RESULT prepare {release}: replace = {code}")
        machine.ssh("systemctl reboot", check=False)
        time.sleep(20)
        machine.up()
        code = machine.ssh("bash /root/prepare.sh keep", check=False, timeout=900).returncode
        say(f"RESULT prepare {release}: after the restart = {code}")
    if code:
        raise SystemExit(f"FAIL: prepare {release} = {code}")
    say(f"RESULT prepare {release}: {machine.ssh('uname -r; mkfs.ocfs2 --version 2>&1').stdout.split()}")
    # A clone is a new machine: other host keys, other machine-id, and no names of the network cards of this one.
    # One command: without its host keys the server accepts no further connection.
    clean = "cloud-init clean --logs --machine-id; rm -f /etc/netplan/50-cloud-init.yaml /etc/ssh/ssh_host_*; sync"
    machine.ssh(f"{clean}; systemctl poweroff", check=False)
    machine.qemu.wait(120)
    run("qemu-img", "convert", "-O", "qcow2", str(disk), f"{done}.part")
    os.replace(f"{done}.part", done)


def table(generation, machines):
    return f"{generation}:" + ",".join(f"{machine.number}={machine.address}" for machine in machines)


def appended(machines, locked):
    """300 lines from every machine at once into one file; returns the lines that are left."""
    name = "locked" if locked else "plain"
    machines[0].ssh(f"runuser -u booker -- touch /home/booker/data/sets/{name} /home/booker/data/sets/{name}.lock")
    line = f'echo "$(hostname) $i" >> {name}'
    if locked:
        line = f"flock {name}.lock sh -c 'echo x >> {name}'"
    script = f"cd /home/booker/data/sets; for i in $(seq 300); do {line}; done"
    threads = [
        threading.Thread(target=machine.ssh, args=("runuser -u booker -- bash -s",), kwargs={"stdin": script})
        for machine in machines
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return int(machines[0].ssh(f"wc -l < /home/booker/data/sets/{name}").stdout)


def cluster(releases):
    """Join one after the other while the earlier members write, as gpu_shared_volume_worker orders it."""
    run("rbd", "create", IMAGE, "--size", f"{SIZE}G", "--image-feature", "layering")
    machines, afterglow = [], Afterglow()
    for number, release in enumerate(releases, 1):
        disk = LAB / f"vm{number}.qcow2"
        run(
            "qemu-img", "create", "-q", "-f", "qcow2", "-b", f"{CACHE}/outage-{release}.qcow2", "-F", "qcow2", str(disk)
        )
        machines.append(Machine(number, release, disk))
        machines[-1].afterglow = afterglow
        machines[-1].start()
        afterglow.attached(machines[-1])
    for machine in machines:
        machine.up()
        for name in ("script.sh", "report.sh", "guard.py"):
            machine.ssh(f"cat > /root/{name}", stdin=(LAB / name).read_text())
        machine.ssh(f"bash -s {1600 + machine.number}", stdin=SETUP)
    for count in range(1, len(machines) + 1):
        nodes = table(count, machines[:count])
        for machine in machines[: count - 1]:
            machine.guest("nodes", nodes)
        if count == 1:
            machines[0].guest("format", nodes)
        machines[count - 1].guest("mount", nodes)
        machines[count - 1].work()
        say(
            f"RESULT machine {count} ({releases[count - 1]}, {machines[count - 1].ssh('uname -r').stdout.strip()}) mounted"
        )
    if sys.argv[1] in ("window", "late", "alone"):
        # Little free space: what the stalled machine was about to write to is soon used by the other one.
        machines[0].ssh(
            "cd /home/booker/data/sets && free=$(df --output=avail -B1M . | tail -n 1) && "
            "runuser -u booker -- fallocate -l $((free - 500))M filler && df -h . | tail -n 1"
        )
        return machines  # The next question takes ten minutes and is not about outages.
    say(
        f"RESULT one file, 300 lines from each of {len(machines)}: with flock {appended(machines, True)}, without {appended(machines, False)}"
    )
    return machines


def check_volume():
    run("rbd", "export", "--no-progress", IMAGE, str(LAB / "shared.raw"))
    return subprocess.run(["fsck.ocfs2", "-fn", str(LAB / "shared.raw")], capture_output=True, text=True)


FILL = r"""cd /home/booker/data/sets && mkdir -p after-{0} && cd after-{0} && for i in $(seq 40); do head -c 4M /dev/urandom > f$i; done; sync; sha256sum f* > ../after-{0}.sums"""


def outage(kind, machines):
    victims = {"storage": machines[1:2], "network": machines[-1:], "all-storage": machines}[kind]
    began = time.time()
    say(f"outage: {kind}, machines {[machine.number for machine in victims]}, {OUTAGE} s")
    for machine in victims:
        if kind == "network":
            machine.command("set_link", name="peers", up=False)
        else:
            machine.nbd.send_signal(signal.SIGSTOP)
    filled = False
    while time.time() - began < OUTAGE:
        time.sleep(10)
        if kind == "storage" and not filled and time.time() - began > 1920:
            # The others have replayed the journal of the victim by now and use the space again. Whatever the victim
            # still had on its way to the disk arrives only when its storage returns.
            for machine in machines:
                if machine not in victims:
                    machine.ssh(f"runuser -u booker -- bash -c '{FILL.format(machine.number)}'", timeout=300)
            filled = True
            say("the others wrote 160 MiB each after the recovery")
    for machine in machines:
        for moment, event in machine.events:
            say(
                f"RESULT {kind}: machine {machine.number} ({machine.release}) {event} {moment - began:.0f} s after the start"
            )
        if not machine.events:
            say(f"RESULT {kind}: machine {machine.number} ({machine.release}) did not restart")
    for machine in victims:
        if kind == "network":
            machine.command("set_link", name="peers", up=True)
        else:
            machine.nbd.send_signal(signal.SIGCONT)
    say("the outage ended")
    time.sleep(90)
    return began, filled


def after(kind, machines, began, filled):
    for machine in machines:
        for moment, event in machine.events:
            say(f"RESULT {kind}, whole run: machine {machine.number} {event} {moment - began:.0f} s after the start")
    nodes = table(len(machines), machines)
    restarted = []
    for machine in machines:
        machine.up()
        if machine.events:
            restarted.append(machine)
        else:
            gpu, writer = machine.gap("gpu", began), machine.gap("writer", began)
            say(
                f"RESULT {kind}: machine {machine.number} longest pause: GPU job {gpu:.0f} s, shared volume {writer:.0f} s"
            )
    for machine in restarted:
        # The generation lives in /run, so a restarted machine takes the list again. Nothing mounts it by itself.
        mounted = machine.ssh("findmnt -rn -t ocfs2", check=False).stdout.strip()
        say(f"RESULT {kind}: machine {machine.number} after its restart: mounted by itself = {bool(mounted)}")
        code = machine.guest("mount", nodes, expect=None)
        say(f"RESULT {kind}: machine {machine.number} joins again = {code}")
    for machine in machines:
        machine.ssh("systemctl stop writer gpu 2>/dev/null; true", check=False)
    reader = next(machine for machine in machines if machine.ssh("findmnt -rn -t ocfs2", check=False).stdout.strip())
    for machine in machines:
        wanted = machine.acknowledged()
        found = reader.ssh(f"cat /mnt/afterglow/booker/shared-*/sets/own-{machine.number}").stdout.splitlines()
        missing = set(map(str, wanted)) - set(found)
        say(f"RESULT {kind}: machine {machine.number}: {len(wanted)} fsynced lines, {len(missing)} missing")
        if filled and machine is not machines[1]:
            path = "/mnt/afterglow/booker/shared-*/sets"
            check = reader.ssh(
                f"cd {path}/after-{machine.number} && sha256sum --quiet -c ../after-{machine.number}.sums", check=False
            )
            say(
                f"RESULT {kind}: files written after the recovery by {machine.number}: {'intact' if check.returncode == 0 else check.stdout}"
            )
    for machine in machines:
        code = machine.guest("unmount", nodes, expect=None)
        say(f"RESULT {kind}: machine {machine.number} unmount = {code}")
        for line in machine.ssh(
            "journalctl -k --no-pager -o cat | grep -E 'o2|ocfs2|dlm' | tail -n 25", check=False
        ).stdout.splitlines():
            print(f"    kernel {machine.number}: {line}")
    for machine in machines:
        machine.qemu.terminate()
        machine.qemu.wait(60)
        machine.nbd.terminate()
        machine.nbd.wait(60)
    result = check_volume()
    say(f"RESULT {kind}: fsck.ocfs2 -fn = {result.returncode}\n{result.stdout[-1500:]}{result.stderr[-500:]}")


def quiet(machine, command, timeout=60):
    """Like ssh, for machines whose file system may hang."""
    try:
        return machine.ssh(command, check=False, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(command, 124, "", "timeout")


def window(kind, machines):
    """The storage of machine 2 stops while everybody creates files, and returns
    - window: as soon as another machine has replayed its journal, whether or not it has restarted itself by then;
    - late:   60 s after its own restart;
    - alone:  after 1,860 s without Afterglow. The guards must have kept everybody from the journal until then."""
    victim, others = machines[1], [machine for machine in machines if machine is not machines[1]]
    if GUARD_LIMIT:
        for machine in machines:
            machine.guard()
    hz = int(victim.ssh("sed -n 's/^CONFIG_HZ=//p' /boot/config-$(uname -r)").stdout)
    grain = 32768 / hz  # Level 5 of the timer wheel, from 17 minutes (HZ=250) or 4 minutes (HZ=1000).
    # The kernel rounds the end of the 30 minutes up to a multiple of this. Start where that is latest: just after one.
    uptime = float(victim.ssh("cut -d' ' -f1 /proc/uptime").stdout)
    ready = uptime + 30
    phase = (ready + 1800 - 300) % grain
    time.sleep(30 - 22 + (grain - phase + 3) % grain)
    for machine in machines:
        machine.churn(True)
    time.sleep(20)
    victim.nbd.send_signal(signal.SIGSTOP)
    began = time.time()
    say(f"{kind}: storage of machine 2 (HZ={hz}) stopped, fencing {FENCING}, guards hold after {HOLD or 'never'}")
    threading.Thread(target=victim.afterglow.watch, args=(machines, began), daemon=True).start()
    time.sleep(15)
    for machine in others:
        machine.churn(False)
    replayed = None
    while not replayed and not (kind == "alone" and time.time() - began > 1860):
        time.sleep(1)
        if time.time() - began > 2400:
            raise SystemExit("FAIL: nobody replayed the journal")
        for machine in others if time.time() - began > 1650 else ():
            if "End replay journal" in quiet(machine, "dmesg", 20).stdout:
                replayed = time.time()
                say(
                    f"RESULT {kind}: machine {machine.number} replayed the journal {replayed - began:.0f} s after the start"
                )
                break
    fenced = [event for event in victim.events if event[1].startswith("FENCE")]
    say(f"RESULT {kind}: machine 2 had {'already' if fenced else 'NOT'} restarted itself at that time")
    if kind == "alone":
        say(f"RESULT alone: somebody replayed the journal: {bool(replayed)}")
    for machine in others if replayed else ():
        machine.churn(True)
    time.sleep(45)  # Time to use the space that the stalled machine had begun to write to.
    for machine in others:
        for line in quiet(machine, "dmesg | grep afterglow-shared-guard", 20).stdout.splitlines():
            say(f"RESULT {kind}: machine {machine.number}: {line}")
    if kind == "late":
        wait(lambda: any(event[1].startswith("FENCE") for event in victim.events), 300, "the restart of machine 2")
        time.sleep(60)
    victim.nbd.send_signal(signal.SIGCONT)
    say(f"{kind}: the storage of machine 2 is back")
    time.sleep(10)
    for machine in others if replayed else ():
        machine.churn(False)  # Its files stay, so that a late write into one of them is found.
    if kind == "alone":
        # Afterglow is back too. Only now may the other machine recover the journal and go on.
        victim.afterglow.present = True

        def settled():
            if any("End replay journal" in quiet(machine, "dmesg", 20).stdout for machine in others):
                return "the journal was replayed after the confirmation"
            # Its storage came back before it restarted itself: the heartbeat goes on and there is nothing to recover.
            reports = [machine.report() for machine in machines]
            alive = [r and r.well(m.number) for m, r in zip(machines, reports, strict=True)]
            if not victim.events and all(alive):
                return "machine 2 went on by itself, nobody had to replay its journal"
            return None

        wait(settled, 600, "the recovery after Afterglow is back")
        say(f"RESULT alone: {settled()}")
        for machine in others:
            machine.churn(True)
    time.sleep(90)
    if any(event[1].startswith("FENCE") for event in victim.events):
        wait(lambda: any(event[1] == "RESET" for event in victim.events), 300, "the restart of machine 2")
        victim.up()  # Its own log names the files that it had saved before the outage.
    elif victim.number in victim.afterglow.blocked:
        # Cut off but still running. Its owner restarts it; the page asks for that.
        victim.command("system_reset")
        wait(lambda: any(event[1] == "RESET" for event in victim.events), 60, "the reset of machine 2")
        victim.up()
    say(f"RESULT {kind}: Ceph refused {victim.refused()} late writes of machine 2")
    for machine in machines:
        for moment, event in machine.events:
            say(f"RESULT {kind}: machine {machine.number} {event} {moment - began:.0f} s after the start")
        quiet(machine, "systemctl kill -s KILL 'churn-*' writer")
    time.sleep(10)
    for machine in machines:
        lines = quiet(
            machine, "journalctl -k --no-pager -o short-unix | grep -E 'o2|ocfs2|OCFS2|dlm|JBD2|rror' | tail -n 40"
        ).stdout
        for line in lines.splitlines():
            print(f"    kernel {machine.number}: {line}")
    if not victim.events:
        say(f"RESULT {kind}: machine 2 still runs with the volume mounted")
    # Read from the disk, not from a cache, on a machine that never lost its storage.
    quiet(others[0], "sync; echo 3 > /proc/sys/vm/drop_caches", 120)
    for machine in machines:
        files = machine.churned() if quiet(machine, "true").returncode == 0 else {}
        script = "".join(f"{digest}  {name}\n" for name, digest in files.items())
        try:
            found = others[0].ssh(
                "cd /mnt/afterglow/booker/shared-*/sets && sha256sum -c - 2>&1", check=False, timeout=300, stdin=script
            )
            bad = [line for line in found.stdout.splitlines() if not line.endswith(": OK")]
        except subprocess.TimeoutExpired:
            bad = ["timeout"]
        say(
            f"RESULT {kind}: machine {machine.number}: {len(files)} fsynced files, {len([b for b in bad if ': FAILED' in b or b == 'timeout'])} wrong or missing"
        )
        print("\n".join(f"      {line}" for line in bad[:12]))
    if victim.number in victim.afterglow.confirmed:
        rejoin(kind, machines, victim)
    for machine in machines:
        code = quiet(machine, "timeout 60 umount /mnt/afterglow/booker/shared-*/sets", 90).returncode
        say(f"RESULT {kind}: machine {machine.number} unmount = {code}")
    for machine in machines:
        machine.qemu.kill()
        machine.qemu.wait(60)
        machine.nbd.terminate()
        machine.nbd.wait(60)
    result = check_volume()
    errors = [line for line in result.stdout.splitlines() if line.startswith("[")]
    say(f"RESULT {kind}: fsck.ocfs2 -fn = {result.returncode}, {len(errors)} errors")
    print("\n".join(f"      {line}" for line in errors[:15]))


def rejoin(kind, machines, victim):
    """The blocked machine after its restart: still refused with the old client, welcome with a new attachment."""
    report, nodes = victim.report(), table(len(machines), machines)
    if victim.number not in victim.afterglow.blocked:
        say(f"RESULT {kind}: machine 2 joins again = {victim.guest('mount', nodes, expect=None)}")
        return
    say(f"RESULT {kind}: machine 2 after its restart: mounted = {report.mounted if report else 'no answer'}")
    code = victim.guest("mount", nodes, expect=None)
    say(f"RESULT {kind}: machine 2 mounts with the blocked client = {code} (must not be 0)")
    victim.nbd.kill()
    victim.nbd.wait(60)
    victim.connect()
    time.sleep(10)
    code = victim.guest("mount", nodes, expect=None)
    if code:
        victim.ssh("systemctl reboot", check=False)  # The kernel keeps a disk that failed as it is.
        time.sleep(20)
        victim.up()
        code = victim.guest("mount", nodes, expect=None)
    say(f"RESULT {kind}: machine 2 joins again with a new client = {code}")


def main():
    run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(LAB / "key"))
    if sys.argv[1] == "prepare":
        for release in RELEASES:
            prepare(release)
        return
    kind, *releases = sys.argv[1:]
    machines = cluster(releases)
    time.sleep(20)
    if kind in ("window", "late", "alone"):
        window(kind, machines)
    else:
        after(kind, machines, *outage(kind, machines))
    say("DONE")


main()
