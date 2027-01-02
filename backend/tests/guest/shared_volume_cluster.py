"""Two and three real kernels that share one volume, each behind a floating IP like a resident instance.

The requests, the worker, its journal and the guest scripts are the real ones of the tree in PYTHONPATH; only OpenStack
is played by this file: a volume is a raw file that QEMU plugs into the machines, and the security group becomes rules
on the bridge. shared_volume_loop.sh cannot replace this test, because one machine never compares its list with another.

Runs inside the disposable container that shared_volume_cluster.sh starts. Arguments: scenario names, in order.
"""

import asyncio
import json
import os
import shlex
import socket
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4, uuid5

from fastapi import HTTPException
from openstack.exceptions import ResourceNotFound
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_resident_package import GpuResidentPackageOperation
from app.models.gpu_resident_resize import GpuResidentResize
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan
from app.models.gpu_shared_volume import GpuSharedVolume, GpuSharedVolumeMember, GpuSharedVolumeNode
from app.services import domain_scope, gpu_resident, gpu_resident_ssh, nova
from app.services import gpu_reservations as base
from app.services import gpu_resident_volumes as owned
from app.services import gpu_shared_volume_worker as worker
from app.services import gpu_shared_volumes as api

LAB = os.environ.get("LAB", "/lab")
ENFORCE = os.environ.get("ENFORCE_RULES", "1") == "1"
SPACE = UUID("00000000-0000-0000-0000-00000000a55e")
MACHINES = (1, 2, 3)
RID = {number: str(uuid5(SPACE, f"resident-{number}")) for number in MACHINES}
SERVER = {number: str(uuid5(SPACE, f"server-{number}")) for number in MACHINES}
FIXED = {number: f"192.168.0.{10 + number}" for number in MACHINES}
FLOATING = {number: f"172.30.0.{10 + number}" for number in MACHINES}
USER = dict(domain_id="d", project_id="booking-project", user_id="owner")
CAUSES = r"o2net|o2dlm|dlm_|ocfs2|o2cb|\(mount"


class Failed(Exception):
    pass


def log(text):
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)


def ssh(number, command, *, check=True, timeout=180):
    options = ["-i", f"{LAB}/key", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null"]
    options += ["-o", "LogLevel=ERROR", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes"]
    target = ["ssh", *options, f"ubuntu@{FIXED[number]}", command]
    result = subprocess.run(target, capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        raise Failed(f"FAIL: machine {number}: {command[:200]}\n{result.stdout}{result.stderr}")
    return result.returncode if check is None else result.stdout


def root(number, script, **options):
    return ssh(number, f"sudo -n bash -c {shlex.quote(script)}", **options)


def user(number, script, **options):
    """As the person who has the booking."""
    return ssh(number, f"sudo -n -H -u resident_owner bash -c {shlex.quote('cd; ' + script)}", **options)


def qmp(number, *commands):
    with socket.socket(socket.AF_UNIX) as connection:
        connection.connect(f"{LAB}/vm{number}.qmp")
        stream = connection.makefile("rw")
        stream.readline()
        for command, arguments in [("qmp_capabilities", {}), *commands]:
            stream.write(json.dumps({"execute": command, "arguments": arguments}) + "\n")
            stream.flush()
            while True:
                answer = json.loads(stream.readline())
                if "error" in answer:
                    raise RuntimeError(f"{command}: {answer['error']}")
                if "return" in answer:
                    break


class Cloud:
    """Cinder, Nova and Neutron for one project. The state survives this process, so another release can continue."""

    def __init__(self):
        self.block_storage = self.network = self
        self.path = f"{LAB}/cloud.json"
        self.state = {"volume": None, "attached": [], "groups": [], "rules": [], "ports": {}}
        if os.path.exists(self.path):
            with open(self.path) as file:
                self.state = json.load(file)
        self.blocked = False

    def save(self):
        with open(self.path, "w") as file:
            json.dump(self.state, file)

    # Cinder
    def _volume(self):
        row = self.state["volume"]
        attachments = [{"server_id": server, "volume_id": row["id"]} for server in self.state["attached"]]
        status = "in-use" if attachments else "available"
        return SimpleNamespace(**row, attachments=attachments, status=status, is_multiattach=True)

    def get_volume(self, identifier):
        if not self.state["volume"] or self.state["volume"]["id"] != identifier:
            raise ResourceNotFound
        return self._volume()

    def volumes(self, *, name, all_projects):
        return [self._volume()] if self.state["volume"] else []

    def create_volume(self, *, name, size, volume_type, **extra):
        with open(f"{LAB}/shared.raw", "wb") as file:
            file.truncate(size * 1024**3)
        self.state["volume"] = dict(id=str(uuid4()), project_id="vm-project", name=name, size=size, **extra)
        self.save()

    def delete_volume(self, identifier, **_):
        self.state["volume"] = None
        self.save()

    # Nova
    def server(self, _conn, identifier):
        return SimpleNamespace(id=identifier, project_id="vm-project", status="ACTIVE")

    def list_attachments(self, _conn, identifier):
        attached = identifier in self.state["attached"]
        return [{"volume_id": self.state["volume"]["id"], "server_id": identifier}] if attached else []

    def attach(self, _conn, server, volume):
        number = next(key for key, value in SERVER.items() if value == server)
        file = dict(driver="file", filename=f"{LAB}/shared.raw", locking="off")
        file["cache"] = {"direct": True}
        disk = {"driver": "virtio-blk-pci", "drive": "shared", "id": "shared-disk", "serial": volume[:20]}
        qmp(
            number,
            ("blockdev-add", {"driver": "raw", "node-name": "shared", "file": file, "cache": {"direct": True}}),
            ("device_add", {**disk, "share-rw": True}),
        )
        self.state["attached"].append(server)
        self.save()

    def detach(self, _conn, server, volume):
        number = next(key for key, value in SERVER.items() if value == server)
        qmp(number, ("device_del", {"id": "shared-disk"}))
        for _ in range(60):
            time.sleep(0.5)
            try:
                qmp(number, ("blockdev-del", {"node-name": "shared"}))
                break
            except RuntimeError:
                continue
        else:
            raise Failed(f"FAIL: machine {number} does not release the disk")
        self.state["attached"].remove(server)
        self.save()

    # Neutron
    def ports(self, *, device_id):
        number = next(key for key, value in SERVER.items() if value == device_id)
        return [
            SimpleNamespace(
                id=f"port-{number}",
                device_id=device_id,
                project_id="vm-project",
                fixed_ips=[{"ip_address": FIXED[number], "subnet_id": "tenant-subnet"}],
                security_group_ids=self.state["ports"].get(str(number), ["default"]),
                is_port_security_enabled=True,
            )
        ]

    def update_port(self, identifier, *, security_groups):
        self.state["ports"][identifier.removeprefix("port-")] = security_groups
        self.enforce()

    def ips(self, *, floating_ip_address):
        return []

    def security_groups(self, *, name, project_id):
        return [SimpleNamespace(**group) for group in self.state["groups"]]

    def create_security_group(self, **values):
        self.state["groups"].append(dict(id=str(uuid4()), project_id="vm-project", **values))
        return SimpleNamespace(**self.state["groups"][-1])

    def security_group_rules(self, *, security_group_id, direction):
        return [SimpleNamespace(**rule) for rule in self.state["rules"]]

    def create_security_group_rule(self, **values):
        self.state["rules"].append(dict(id=str(uuid4()), **values))
        self.enforce()

    def delete_security_group_rule(self, identifier, **_):
        self.state["rules"] = [rule for rule in self.state["rules"] if rule["id"] != identifier]
        self.enforce()

    def enforce(self):
        """New connections to TCP 7777 of a machine pass only from the sources in the group of its port."""
        self.save()
        allowed = ", ".join(sorted(rule["remote_ip_prefix"] for rule in self.state["rules"]))
        rules = []
        for number in MACHINES if ENFORCE or self.blocked else ():
            new = f"oifname tap{number} tcp dport 7777 tcp flags & (syn|ack) == syn"
            if allowed and len(self.state["ports"].get(str(number), [])) > 1 and not self.blocked:
                rules.append(f"{new} ip saddr {{ {allowed} }} accept")
            rules.append(f"{new} drop")
        chains = "\n".join(
            f"chain {hook} {{ type filter hook {hook} priority 0; policy accept;\n" + "\n".join(rules) + "\n}"
            for hook in ("forward", "output")
        )
        text = f"table bridge group\ndelete table bridge group\ntable bridge group {{\n{chains}\n}}\n"
        subprocess.run(["nft", "-f", "-"], input=text, text=True, check=True)


class Lab:
    def __init__(self):
        self.cloud = Cloud()
        self.cloud.enforce()

    async def open(self):
        engine = create_async_engine(f"sqlite+aiosqlite:///{LAB}/journal.sqlite")
        models = (GpuReservation, GpuResidentInstance, GpuResidentResize, GpuResidentVolume, GpuResidentVolumeLoan)
        models += (GpuSharedVolumeNode, GpuSharedVolume, GpuSharedVolumeMember, GpuResidentPackageOperation)
        async with engine.begin() as conn:
            for model in models:
                await conn.run_sync(lambda sync, table=model.__table__: table.create(sync, checkfirst=True))
        self.factory = async_sessionmaker(engine, expire_on_commit=False)
        cloud = self.cloud

        @asynccontextmanager
        async def storage():
            async with self.factory() as session:
                yield session

        async def profiles(*_):
            pass

        @asynccontextmanager
        async def connection(_resident):
            yield cloud

        async def native(call, *args, **kwargs):
            return call(*args, **kwargs)

        async def manager(_principal):
            return True

        async def run_status(resident, _address, command):
            number = next(key for key, value in RID.items() if value == resident.resident_id)
            return await asyncio.to_thread(ssh, number, command, check=None)

        settings = SimpleNamespace(
            gpu_resident_shared_volumes_enabled=True,
            gpu_resident_shared_volume_type="multiattach",
            gpu_resident_volume_user_gb_limit=100,
        )
        base._storage, base._lock_profiles = storage, profiles
        domain_scope.principal_is_domain_manager = manager
        gpu_resident._resident_connection = connection
        gpu_resident_ssh.run_status = run_status
        nova.get_server, nova.list_volume_attachments = cloud.server, cloud.list_attachments
        nova.attach_volume, nova.detach_volume = cloud.attach, cloud.detach
        quota = {key: {"limit": -1, "in_use": 0} for key in ("volumes", "gigabytes")}
        owned.cinder.get_volume_quota = lambda *_, **__: quota
        for module in (worker, api, owned):
            module.run_native, module.get_settings = native, lambda: settings
        # The order of the steps matters here, not how long they wait.
        worker.CHECK_EVERY, worker.RETRY_EVERY = timedelta(seconds=10), timedelta(seconds=5)
        worker.SETTLE, worker.JOIN_PATIENCE = timedelta(seconds=30), timedelta(seconds=90)
        async with self.factory() as session:
            if await session.get(GpuResidentInstance, RID[1]) is None:
                for number in MACHINES:
                    self.register(session, number)
                await session.commit()
        for number in MACHINES:
            # The same person has another UID on every instance.
            root(
                number,
                f"id resident_owner >/dev/null 2>&1 || useradd -m -s /bin/bash -u {1600 + number} resident_owner; "
                "install -d -m 0700 /var/lib/afterglow-resident-access; "
                "id -u resident_owner > /var/lib/afterglow-resident-access/resident_owner.uid",
            )

    def register(self, session, number):
        now = datetime.now(UTC)
        common = dict(domain_id="d", gpu_profile="gpu", gpu_count=1, resource_class="gpu", instance_request={})
        common["profile_fingerprint"] = "f" * 64
        session.add(
            GpuResidentInstance(
                resident_id=RID[number],
                project_id="vm-project",
                instance_id=SERVER[number],
                created_by="manager",
                name=f"vm-{number}",
                status="ready",
                management="linked",
                ssh_host_key="pinned",
                trust_id="trust",
                floating_ip=FLOATING[number],  # A public instance; fixed_ip may be NULL and is.
                **common,
            )
        )
        session.add(
            GpuReservation(
                reservation_id=str(uuid4()),
                user_id="owner",
                project_id="booking-project",
                resident_id=RID[number],
                access_user="resident_owner",
                revision="a" * 32,
                status="active",
                mode="resident",
                starts_at=base._db_time(now - timedelta(minutes=5)),
                ends_at=base._db_time(now + timedelta(hours=20)),
                **common,
            )
        )

    async def until(self, reached, what, seconds=240):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            await worker.tick()
            result = await reached()
            if result:
                return result
            await asyncio.sleep(1)
        self.fail(f"timeout: {what}")

    async def view(self, number):
        return await api.list_shared(USER, RID[number])

    async def member(self, number):
        rows = [row for volume in (await self.view(number))["volumes"] for row in volume["members"] if row["here"]]
        return rows[0] if rows else None

    async def prepare(self, *numbers):
        for number in numbers:
            affected = {row["id"] for row in (await self.view(number))["affected"]}
            await api.prepare(USER, RID[number], api.PrepareRequest(affected_ids=affected))
        await self.settled(*numbers)

    async def settled(self, *numbers):
        async def current():
            async with self.factory() as session:
                nodes = list(await session.scalars(select(GpuSharedVolumeNode)))
            generation = sum(node.changes for node in nodes)
            mine = [node for node in nodes if node.resident_id in {RID[number] for number in numbers}]
            return len(mine) == len(numbers) and all(
                node.status == "ready" and node.table_ack == generation for node in mine
            )

        await self.until(current, f"instances {numbers} prepared")

    async def joined(self, number, volume=None):
        """Join and wait. Returns the reason if it did not work."""
        if volume:
            await api.join(USER, RID[number], volume)

        async def done():
            row = await self.member(number)
            return row if row and row["step"] in {"mounted", "left"} else None

        row = await self.until(done, f"instance {number} joins", 420)
        return None if row["step"] == "mounted" else row["last_error_code"]

    async def leave(self, volume, *numbers):
        for number in numbers:
            await api.leave(USER, RID[number], volume)

        async def gone():
            rows = [await self.member(number) for number in numbers]
            return all(row is None or row["step"] == "left" for row in rows)

        await self.until(gone, f"instances {numbers} leave")

    async def volume(self):
        return (await self.view(1))["volumes"][0]["id"]

    # What the kernels know and say
    def table(self, number):
        script = "for n in /sys/kernel/config/cluster/afterglow/node/*; do "
        script += 'echo "$(<$n/num)=$(<$n/ipv4_address):$(<$n/ipv4_port)"; done | sort'
        return root(number, script).split()

    def kernel(self, number):
        return root(number, f"dmesg | grep -E '{CAUSES}' | tail -n 12", check=False).rstrip()

    def fail(self, text):
        log(f"FAIL: {text}")
        for number in MACHINES:
            log(f"machine {number}: {' '.join(self.table(number))}\n{self.kernel(number)}")
        rules = [rule["remote_ip_prefix"] for rule in self.cloud.state["rules"]]
        log(f"security group: {rules}")
        raise Failed

    def same_tables(self, *numbers):
        tables = {number: self.table(number) for number in numbers}
        if len({tuple(table) for table in tables.values()}) != 1 or not tables[numbers[0]]:
            self.fail(f"different lists: {tables}")
        log(f"ok identical list on {numbers}: {' '.join(tables[numbers[0]])}")

    async def write_everywhere(self, *numbers):
        """Different files at the same time, and one file under flock; every line must be there on every instance."""
        run, lines = uuid4().hex[:8], 200
        # Of two instances that create the same file at once, one gets EEXIST from the kernel, also with flock.
        user(numbers[0], f"touch data/sets/{run}.lock")
        script = f"""set -e; cd data/sets
for i in $(seq {lines}); do echo "$(hostname) $i" >> own-{run}-$(hostname); done &
for i in $(seq {lines}); do flock {run}.lock sh -c "echo $(hostname) $i >> one-{run}"; done
wait; sync"""
        await asyncio.gather(*(asyncio.to_thread(user, number, script, timeout=900) for number in numbers))
        for number in numbers:
            script = (
                f"cd data/sets; cat own-{run}-* | sort -u | wc -l; sort -u one-{run} | wc -l; ls own-{run}-* | wc -l"
            )
            counts = user(number, script).split()
            if counts != [str(lines * len(numbers))] * 2 + [str(len(numbers))]:
                self.fail(f"lines lost on instance {number}: {counts}")
        log(f"ok {lines} lines per instance in different files and under flock in one file, on {numbers}")

    async def translated(self):
        """The machines really see each other through floating addresses: a connection from the fixed address of one to
        the floating address of another arrives with the floating address of the first."""
        code = "import socket; s = socket.create_server(('0.0.0.0', 7070)); print(s.accept()[1][0])"
        listen = f"timeout 20 python3 -c {shlex.quote(code)}"
        server = asyncio.create_task(asyncio.to_thread(ssh, 2, listen))
        await asyncio.sleep(3)
        ssh(1, f"timeout 5 bash -c ': < /dev/tcp/{FLOATING[2]}/7070'")
        source = (await server).strip()
        if source != FLOATING[1]:
            self.fail(f"the network does not translate: {source}")
        log(f"ok {FIXED[1]} reaches {FLOATING[2]} and arrives there as {source}")

    # Scenarios
    async def cluster(self):
        """Two members, then three; writes; leave and join again; a cut connection and its end."""
        await self.translated()
        await self.prepare(1, 2)
        volume = (await api.create(USER, RID[1], "sets", 2))["id"]
        if reason := await self.joined(1):
            self.fail(f"the first member: {reason}")
        log("ok the first member formats and mounts")
        if reason := await self.joined(2, volume):
            self.fail(f"the second member: {reason}")
        self.same_tables(1, 2)
        await self.write_everywhere(1, 2)
        await self.prepare(3)
        if reason := await self.joined(3, volume):
            self.fail(f"the third member: {reason}")
        self.same_tables(1, 2, 3)
        await self.write_everywhere(1, 2, 3)

        # The lowest number leaves and comes back, so that the others have to connect to it.
        await self.leave(volume, 1)
        await self.write_everywhere(2, 3)
        self.cloud.blocked = True
        self.cloud.enforce()
        reason = await self.joined(1, volume)
        if reason != "gpu_shared_volume_no_connection":
            self.fail(f"a cut connection: {reason}")
        await self.write_everywhere(2, 3)
        self.cloud.blocked = False
        self.cloud.enforce()
        log("ok a cut connection is named and does not disturb the others")
        if reason := await self.joined(1, volume):
            self.fail(f"after the connection is back: {reason}")
        await self.write_everywhere(1, 2, 3)
        await self.leave(volume, 1, 2, 3)
        log("ok leave, join again")

    async def one_way(self):
        """The new member reaches the others, but they do not reach it. Only the kernel notices that."""
        volume = await self.volume()
        if reason := await self.joined(2, volume):
            self.fail(f"the first member: {reason}")
        text = "table inet cut { chain input { type filter hook input priority -20; tcp dport 7777 drop; }; }"
        root(1, f'nft "{text}"')
        reason = await self.joined(1, volume)
        root(1, "nft delete table inet cut")
        if reason != "gpu_shared_volume_no_connection":
            self.fail(f"a connection cut in one direction: {reason}")
        if reason := await self.joined(1, volume):
            self.fail(f"after the connection is back: {reason}")
        await self.write_everywhere(1, 2)
        await self.leave(volume, 1, 2)
        log("ok a connection cut in one direction is named, and joining again works")

    async def different_list(self):
        """Somebody changed the list of a mounted member by hand: the kernel message becomes the reason."""
        volume = await self.volume()
        if reason := await self.joined(1, volume):
            self.fail(f"the first member: {reason}")
        node = "/sys/kernel/config/cluster/afterglow/node/n9"
        script = (
            f"mkdir {node}; echo 7777 > {node}/ipv4_port; echo 192.168.0.99 > {node}/ipv4_address; echo 9 > {node}/num"
        )
        root(1, script)
        reason = await self.joined(2, volume)
        root(1, f"rmdir {node}")
        if reason != "gpu_shared_volume_address_table":
            self.fail(f"a different list: {reason}")
        if reason := await self.joined(2, volume):
            self.fail(f"after the lists agree: {reason}")
        await self.leave(volume, 1, 2)
        log("ok a different list is named, and joining again works")

    async def check(self):
        """Every member has left; nothing in the file system is damaged."""
        result = subprocess.run(["fsck.ocfs2", "-fn", f"{LAB}/shared.raw"], capture_output=True, text=True)
        if result.returncode:
            self.fail(f"fsck: {result.stdout}{result.stderr}")
        log("ok fsck.ocfs2 finds nothing")

    async def earlier(self):
        """Run with 1.58.17: the state it leaves is the first member mounted and the second one refused."""
        await self.prepare(1, 2)
        volume = (await api.create(USER, RID[1], "sets", 2))["id"]
        if reason := await self.joined(1):
            self.fail(f"the first member: {reason}")
        reason = await self.joined(2, volume)
        log(f"the earlier release refuses the second member: {reason}")
        log(f"machine 1: {' '.join(self.table(1))}; machine 2: {' '.join(self.table(2))}")
        log(self.kernel(2))
        if not reason:
            self.fail("this tree is not the earlier release")

    async def upgrade(self):
        """Run with the new tree after ``earlier``."""
        volume, before = await self.volume(), self.table(1)

        async def outdated():
            return (await self.view(1))["node"]["last_error_code"] == "gpu_shared_volume_address_pending"

        await self.until(outdated, "the mounted instance says that it has an older list")
        await self.settled(2)
        try:
            await api.join(USER, RID[2], volume)
        except HTTPException as exc:
            if not str(exc.detail).endswith("peer_address_pending"):
                raise
        else:
            self.fail("joined next to an older list")
        if self.table(1) != before or (await self.member(1))["step"] != "mounted":
            self.fail("the list changed below a mounted volume")
        user(1, "echo kept > data/sets/kept; sync")
        log(f"ok the mounted instance keeps {' '.join(before)} and says so")
        await self.leave(volume, 1)
        await self.settled(1, 2)
        self.same_tables(1, 2)
        for number in (2, 1):
            if reason := await self.joined(number, volume):
                self.fail(f"instance {number} after the move: {reason}")
        if user(1, "cat data/sets/kept").strip() != "kept":
            self.fail("data lost")
        await self.write_everywhere(1, 2)
        await self.leave(volume, 1, 2)
        log("ok moved to the new list, both members mounted")


async def main():
    lab = Lab()
    await lab.open()
    for name in sys.argv[1:]:
        log(f"== {name}: {getattr(Lab, name).__doc__.strip().splitlines()[0]}")
        await getattr(lab, name)()
    log("ALL-OK")


try:
    asyncio.run(main())
except Failed as exc:
    sys.exit(str(exc) or "FAIL")
