"""One resident server that stops answering must not stop the collection of the others, nor the worker loop."""

import asyncio
import contextlib
import json
import threading
from types import SimpleNamespace

import asyncssh
import pytest
import pytest_asyncio

from app.services import (
    gpu_external_dcgm,
    gpu_external_guest,
    gpu_external_servers,
    gpu_external_usage,
    gpu_reservations,
    gpu_resident,
    gpu_resident_ssh,
    gpu_resident_status,
    work_dispatcher,
    worker_phases,
)
from tests.test_gpu_external_servers import Server, add, lab  # noqa: F401 — lab is a fixture
from tests.test_gpu_management import NOW, env, read, register  # noqa: F401 — env is a fixture


class Link:
    """A TCP path to a server. Frozen, it delivers nothing more, and nobody learns that the connection is gone."""

    def __init__(self, server):
        self.server, self.frozen, self.writers = server, asyncio.Event(), []

    async def start(self):
        self.listener = await asyncio.start_server(self._relay, "127.0.0.1", 0)
        self.port = self.listener.sockets[0].getsockname()[1]
        return self

    async def _relay(self, reader, writer):
        far_reader, far_writer = await asyncio.open_connection("127.0.0.1", self.server.port)
        self.writers += [writer, far_writer]

        async def pump(source, target):
            with contextlib.suppress(OSError):
                while data := await source.read(65536):
                    if not self.frozen.is_set():
                        target.write(data)
                if not self.frozen.is_set():
                    target.close()

        await asyncio.gather(pump(reader, far_writer), pump(far_reader, writer))

    async def stop(self):
        self.listener.close()
        for writer in self.writers:
            writer.close()
        await asyncio.sleep(0)


async def silent_server(key):
    """A server that starts every command, and from then on says nothing and acknowledges nothing but TCP."""

    class Login(asyncssh.SSHServer):
        def begin_auth(self, username):
            return False

    async def handle(process):
        asyncio.get_running_loop().call_later(0.1, link.frozen.set)
        with contextlib.suppress(asyncssh.Error):
            await process.stdin.read()
            await asyncio.Event().wait()

    listener = await asyncssh.create_server(Login, "127.0.0.1", 0, server_host_keys=[key], process_factory=handle)
    link = await Link(SimpleNamespace(port=listener.get_port())).start()

    async def stop():
        await link.stop()
        listener.close()

    return SimpleNamespace(port=link.port, frozen=link.frozen, stop=stop)


async def test_a_command_ends_at_its_limit_when_the_connection_goes_silent(lab):  # noqa: F811
    row = await read(lab.env, await add(lab))
    link = await silent_server(lab.server.key)
    row.instance_request = {**row.instance_request, "ssh_port": link.port}
    command = asyncio.create_task(
        gpu_resident_ssh.run_output(row, "127.0.0.1", gpu_external_guest.USAGE, stdin="", limit=4096, timeout=0.3)
    )
    try:
        done, _ = await asyncio.wait({command}, timeout=5)
        assert link.frozen.is_set()
        assert done, "the cleanup of the channel waits for an answer that never comes"
        assert str(command.exception()) == gpu_resident_ssh.UNREACHABLE
    finally:
        command.cancel()
        await link.stop()


@pytest_asyncio.fixture
async def fleet(lab, monkeypatch):  # noqa: F811
    """Four ready external servers that answer over real SSH, by their ID in the order of the pass."""
    monkeypatch.setattr(gpu_external_servers, "RETRY_SECONDS", 0)
    monkeypatch.setattr(gpu_external_usage, "INTERVAL", 0)
    monkeypatch.setattr(gpu_resident, "_overdue_until", {})
    first, found = lab.server, {}
    for index in range(4):
        lab.server = await Server().start()
        found[await add(lab, name=f"metal-{index}")] = lab.server
    lab.server = first
    await gpu_resident.resident_tick(now=NOW)
    lab.servers = dict(sorted(found.items()))
    for resident_id in lab.servers:
        assert (await read(lab.env, resident_id)).status == "ready"
        assert samples(lab, resident_id) == 1
    yield lab
    for server in lab.servers.values():
        await server.stop()


def samples(lab, resident_id):  # noqa: F811
    return sum(
        len(json.loads(value))
        for key, value in lab.store.items()
        if key.startswith(gpu_external_usage._key(resident_id, "all", ""))
    )


def checked(lab, resident_id):  # noqa: F811
    return json.loads(lab.store[gpu_resident_status._check_key(resident_id)])["checked_at"]


async def test_a_hung_ssh_session_stops_neither_the_other_servers_nor_the_next_pass(fleet, monkeypatch):
    hung, *others = fleet.servers  # The pass begins with the hung one.
    link = await silent_server(fleet.servers[hung].key)
    target, run = gpu_resident_ssh._external_target, gpu_resident_ssh._run

    async def redirected(resident, address):
        host, port = await target(resident, address)
        return host, link.port if resident.resident_id == hung else port

    async def hurried(resident, address, command, **options):
        if resident.resident_id == hung and not options.get("capture"):
            # The path goes away after the login and the account check, while the usage is read.
            return 0 if options.get("return_status") else resident.ssh_host_key
        return await run(resident, address, command, **{**options, "limit": 0.5})

    try:
        with monkeypatch.context() as outage:
            outage.setattr(gpu_resident_ssh, "_external_target", redirected)
            outage.setattr(gpu_resident_ssh, "_run", hurried)
            async with asyncio.timeout(20):
                await gpu_resident.resident_tick(now=NOW)
        assert link.frozen.is_set()
        assert [samples(fleet, item) for item in others] == [2, 2, 2]
        assert samples(fleet, hung) == 1

        # The path is back: the next pass of the same process connects again.
        await gpu_resident.resident_tick(now=NOW)
        assert samples(fleet, hung) == 2
    finally:
        await link.stop()


async def test_a_hung_database_call_is_ended_and_the_server_returns_after_a_pause(fleet, monkeypatch, caplog):
    hung, *others = fleet.servers
    sync, ended = gpu_resident._sync_booking_accounts, []

    async def stuck(row, *args):
        if row.resident_id == hung:
            try:
                await asyncio.Event().wait()
            finally:
                ended.append(row.resident_id)
        return await sync(row, *args)

    before = checked(fleet, hung)
    monkeypatch.setattr(gpu_resident, "_EXTERNAL_CHECK_SECONDS", 2.0)
    with monkeypatch.context() as outage:
        outage.setattr(gpu_resident, "_sync_booking_accounts", stuck)
        async with asyncio.timeout(20):
            await gpu_resident.resident_tick(now=NOW)
            assert ended == [hung]  # Really ended, and its account lock is free, before the pass is over.
            assert not gpu_resident._account_lock(hung).locked()
            await gpu_resident.resident_tick(now=NOW)
        assert ended == [hung]  # Not tried again at once, so it does not slow every pass down.
    assert [samples(fleet, item) for item in others] == [3, 3, 3]
    assert checked(fleet, hung) == before  # Managers see that nobody could look at it.
    assert "GPU resident check was stopped after 2 seconds" in caplog.text  # The log filter hides the ID.

    gpu_resident._overdue_until[hung] = 0.0
    await gpu_resident.resident_tick(now=NOW)
    assert samples(fleet, hung) == 2 and checked(fleet, hung) > before


async def test_external_servers_are_checked_together_up_to_a_limit(fleet, monkeypatch):
    running, most = set(), []

    async def advance(row, _now):
        assert row.resident_id not in running
        running.add(row.resident_id)
        most.append(len(running))
        await asyncio.sleep(0.05)
        running.discard(row.resident_id)

    monkeypatch.setattr(gpu_resident, "_advance_resident", advance)
    monkeypatch.setattr(gpu_resident, "_EXTERNAL_PARALLEL", 3)
    monkeypatch.setattr(gpu_resident, "_EXTERNAL_SPREAD_SECONDS", 0)
    assert await gpu_resident.resident_tick(now=NOW) == 4
    assert max(most) == 3 and len(most) == 4


async def test_a_pass_reports_how_long_its_parts_took(fleet, monkeypatch, caplog):
    async def advance(row, _now):
        with worker_phases.phase("ssh_connect"):
            await asyncio.sleep(0)

    monkeypatch.setattr(gpu_resident, "_advance_resident", advance)
    with caplog.at_level("INFO", logger="app.services.gpu_resident"):
        assert await gpu_resident.resident_tick(now=NOW) == 4
    assert "GPU resident pass: 4 checks" in caplog.text
    assert "check_external=4x" in caplog.text and "ssh_connect=4x" in caplog.text
    assert gpu_resident._EXTERNAL_PARALLEL <= 3


async def test_instances_of_openstack_are_still_advanced_one_by_one(env, monkeypatch):  # noqa: F811
    for index in range(3):
        await register(env, name=f"lane-{index}")
    running, seen = [], []

    async def advance(row, _now):
        assert not running
        running.append(row.resident_id)
        await asyncio.sleep(0.01)
        running.pop()
        seen.append(row.resident_id)

    monkeypatch.setattr(gpu_resident, "_advance_resident", advance)
    await gpu_resident.resident_tick(now=NOW)
    assert len(seen) == 3 and seen == sorted(seen)


# --- the limit itself ---------------------------------------------------------


class Lease:
    def __init__(self):
        self.revoked = False

    def revoke(self):
        self.revoked = True

    async def check(self):
        assert not self.revoked

    experience_context = experience_operation_id = None


@pytest.fixture
def lease(monkeypatch):
    lease = Lease()
    monkeypatch.setattr(work_dispatcher, "checkpoint_sync", lambda: None)
    token = work_dispatcher._current_lease.set(lease)
    yield lease
    work_dispatcher._current_lease.reset(token)


async def test_a_started_sdk_call_is_never_cut_off_and_no_other_one_starts(lease):
    release, calls, kept = threading.Event(), [], []

    def call(name):
        calls.append(name)
        if name == "first":
            release.wait(10)
        return name

    async def work():
        kept.append(await work_dispatcher.run_native(call, "first"))
        await work_dispatcher.run_native(call, "second")

    task = asyncio.create_task(work_dispatcher.run_within(0.05, work(), grace=0.05))
    await asyncio.sleep(0.4)
    assert not task.done() and calls == ["first"]
    release.set()
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(task, 5)
    # The result of the first call reached its owner; the role keeps the lease, so its other work goes on.
    assert (calls, kept, lease.revoked) == (["first"], ["first"], False)


async def test_a_cleanup_that_hangs_as_well_is_ended(lease):
    async def work():
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.Event().wait()

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(work_dispatcher.run_within(0.05, work(), grace=0.05), 5)


async def test_the_end_of_the_role_still_waits_for_the_work(lease):
    ended = []

    async def work():
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0.05)
            ended.append(True)

    task = asyncio.create_task(work_dispatcher.run_within(60, work()))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ended == [True]


async def test_a_step_without_an_end_is_reported_and_gives_the_role_back(monkeypatch, caplog):
    ended = []

    async def idle(*_args, **_kwargs):
        return 0

    async def stuck(*_args, **_kwargs):
        try:
            await asyncio.Event().wait()
        finally:
            ended.append(True)

    for name in ("access_loop", "vpn_loop"):
        monkeypatch.setattr(gpu_resident, name, idle)
    monkeypatch.setattr(gpu_external_dcgm, "worker_loop", idle)
    monkeypatch.setattr(gpu_reservations, "scheduler_tick", idle)
    monkeypatch.setattr(gpu_resident, "resident_tick", stuck)
    for name, seconds in (("_WATCH_SECONDS", 0.02), ("_STALL_WARNING_SECONDS", 0.05), ("_STALL_END_SECONDS", 0.2)):
        monkeypatch.setattr(gpu_reservations, name, seconds)
    metric = gpu_reservations.WORKER_STALLS.labels(stage="residents")
    before = metric._value.get()
    with pytest.raises(ExceptionGroup) as caught:
        await asyncio.wait_for(gpu_reservations.scheduler_loop(), 5)
    assert caught.group_contains(gpu_reservations.WorkerStalled) and ended == [True]
    assert metric._value.get() > before
    assert "GPU worker makes no progress (stage=residents" in caplog.text
