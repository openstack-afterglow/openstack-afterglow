"""Servers outside of OpenStack: registration, bookings, a changed host key and removal, over real SSH connections."""

import asyncio
import itertools
import json
import shlex
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import asyncssh
import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import event, select

from app.config import get_settings
from app.models.activity import ActivityLog
from app.models.db import GpuReservation, GpuReservationDomainSettings, GpuResidentInstance
from app.models.gpu_external_server import GpuExternalServer
from app.models.gpu_reservations import CreateResidentReservationRequest
from app.services import (
    gpu_external_dcgm,
    gpu_external_guest,
    gpu_external_policy,
    gpu_external_servers,
    gpu_external_usage,
    gpu_resident,
    gpu_resident_capabilities,
    gpu_resident_packages,
    gpu_resident_removal,
    gpu_resident_resize,
    gpu_resident_ssh,
    gpu_resident_status,
    gpu_resident_volume_loans,
    gpu_resident_volumes,
    gpu_shared_volumes,
    gpu_vpn,
    reservation_guest_tools,
)
from tests.test_gpu_management import DOMAIN, KEY, MANAGER, NOW, env, read, tick  # noqa: F401 — env is a fixture

REAL_RUN = gpu_resident_ssh._run
new_key = asyncssh.generate_private_key
PACKAGES = "/var/lib/afterglow-resident-packages"
ALICE = {**MANAGER, "user_id": "alice", "username": "alice", "is_domain_manager": False}
BOB = {**ALICE, "user_id": "bob", "username": "bob"}
OTHER_DOMAIN = {**MANAGER, "domain_id": "domain-2", "project_id": "project-2", "user_id": "other-manager"}
LINES = [
    b"external 1",
    b"root 1",
    b"os Ubuntu 24.04.1 LTS",
    b"systemd 1",
    b"sshd 1",
    b"packages 1",
    b"gpu NVIDIA RTX A6000",
    b"gpu NVIDIA RTX A6000",
    b"source nvidia-smi",
]


def report(*more: bytes, without: bytes | None = None) -> bytes:
    return b"\n".join([line for line in LINES if without is None or not line.startswith(without)] + list(more)) + b"\n"


class Server:
    """A real SSH server on the loopback address that answers Afterglow's commands."""

    def __init__(self):
        self.commands: list[str] = []
        self.report = report()
        self.accounts = {}
        self.status = {"resolve": 0, "extend": 0, "grant": 0, "revoke": 0, "sync": 0, "sudo": 0}
        self.accepts = True
        self.packages = None  # Answers package commands, for the tests that use them.
        self.dcgm_reply = (0, "installed")
        self.usage = "uptime 60\ncpu 1000 900\nmemory 1000 250\ngpu 0, A, 50, 10, 100\ngpu 1, B, 0, 0, 100\n"
        self.more_keys = []
        self.listener = None
        self.port = 0

    async def start(self, key=None, port=0):
        self.key = key or new_key("ssh-ed25519")
        keys = [self.key, *self.more_keys]
        outer = self

        class Login(asyncssh.SSHServer):
            def begin_auth(self, username):
                return True

            def public_key_auth_supported(self):
                return True

            def validate_public_key(self, username, key):
                return outer.accepts and username.startswith("agm_")

        async def handle(process):
            command = process.command
            outer.commands.append(command)
            code = 0
            if command == "sudo -n true":
                code = outer.status["sudo"]
            elif command == "true":
                pass  # Only whether the login works.
            elif command == gpu_external_guest.USAGE:
                process.stdout.write(outer.usage)
            elif command == gpu_resident_ssh.root_script(gpu_external_guest.INSPECT):
                process.stdout.write(outer.report.decode())
            elif "afterglow-external-dcgm.lock" in command:
                mode = shlex.split(command)[-2]
                code, answer = (0, "removed") if mode == "remove" else self.dcgm_reply
                process.stdout.write(answer + "\n")
            elif command == reservation_guest_tools.withdraw_command():
                pass
            elif PACKAGES in command:
                await process.stdin.read()
                process.stdout.write(self.packages(command))
            else:
                (action,) = self.actions([command])
                if action in {"grant", "extend"}:
                    await process.stdin.read()
                code = outer.status[action]
                if action == "resolve" and not code:
                    preferred = shlex.split(command)[7]
                    process.stdout.write(f"account {self.accounts.get(preferred, preferred)}\n")
                if action == "revoke" and code == 0:  # The verified end report releases the allocation.
                    process.stdout.write(
                        'end {"clean":true,"found":[],"cleared":[],"remaining":[],"remaining_count":0,"issues":[]}\n'
                    )
            process.exit(code)

        self.listener = await asyncssh.create_server(
            Login, "127.0.0.1", port, server_host_keys=keys, process_factory=handle
        )
        self.port = self.listener.get_port()
        return self

    async def stop(self):
        if self.listener is not None:
            self.listener.close()
            await self.listener.wait_closed()
            self.listener = None

    def actions(self, commands=None):
        names = ("resolve", "grant", "extend", "revoke", "sync")
        found = self.commands if commands is None else commands
        return [name for command in found for name in names if f" bash {name}" in command[-300:]]


@pytest_asyncio.fixture
async def lab(env, monkeypatch):  # noqa: F811
    """The resident environment, a server, and a policy that stands in for the networks of an administrator."""
    async with env.factory() as session:
        engine = session.bind
    tables = [ActivityLog.__table__, GpuExternalServer.__table__]
    async with engine.begin() as conn:
        for table in tables:
            await conn.run_sync(table.drop, checkfirst=True)
            await conn.run_sync(table.create)
    numbers = itertools.count(1)

    def number(_mapper, _connection, row):
        row.id = next(numbers)  # SQLite counts only an INTEGER key by itself.

    if engine.dialect.name == "sqlite":
        event.listen(ActivityLog, "before_insert", number)
    monkeypatch.setattr(gpu_resident_ssh, "_run", REAL_RUN)
    monkeypatch.setenv("LOGNAME", "afterglow")  # asyncssh asks for it even when the account is named.
    monkeypatch.setitem(get_settings().__dict__, "gpu_resident_external_networks", "127.0.0.0/8")
    policy = SimpleNamespace(refusal=None, asked=[])

    async def require(address, *, registering=False):
        policy.asked.append((address, registering))
        if policy.refusal:
            raise gpu_external_policy.Refused(policy.refusal)
        return str(gpu_external_policy.canonical(address))

    monkeypatch.setattr(gpu_external_policy, "require", require)
    store: dict[str, str] = {}
    backend = SimpleNamespace(
        get=AsyncMock(side_effect=lambda key: store.get(key)),
        set=AsyncMock(side_effect=lambda key, value, _ttl: store.__setitem__(key, value)),
    )
    monkeypatch.setattr(gpu_external_usage.cache, "get_backend", lambda: backend)
    monkeypatch.setattr(gpu_external_servers, "CHECK_LIMITS", ((timedelta(minutes=1), 100),))
    gpu_external_servers._retry_at.clear()
    gpu_external_usage._sampled.clear()
    async with env.factory() as session:
        session.add(GpuReservationDomainSettings(domain_id="domain-2", mode="resident"))
        await session.commit()
    server = await Server().start()
    yield SimpleNamespace(env=env, server=server, policy=policy, factory=env.factory, store=store)
    await server.stop()
    if engine.dialect.name == "sqlite":
        event.remove(ActivityLog, "before_insert", number)
    async with engine.begin() as conn:
        for table in reversed(tables):
            await conn.run_sync(table.drop, checkfirst=True)


def key_request(lab, address="127.0.0.1", port=None):
    return gpu_external_servers.HostKeyRequest(address=address, ssh_port=port or lab.server.port)


async def confirmed(lab, who=MANAGER, **fields):
    seen = await gpu_external_servers.read_host_key(who, key_request(lab))
    values = {
        "address": "127.0.0.1",
        "ssh_port": lab.server.port,
        "host_key_fingerprint": seen["fingerprint"],
        "name": "metal",
        "accept_root": True,
    }
    return gpu_external_servers.AddRequest(**{**values, **fields})


async def add(lab, who=MANAGER, **fields):
    return (await gpu_external_servers.add(who, await confirmed(lab, who, **fields)))["resident_id"]


async def ready(lab, **fields):
    resident_id = await add(lab, **fields)
    await tick()
    row = await read(lab.env, resident_id)
    assert (row.status, row.last_error_code) == ("ready", None)
    return row


async def book(row, who=ALICE, *, start=NOW, hours=2, **fields):
    request = CreateResidentReservationRequest(
        resident_id=row.resident_id,
        starts_at=start,
        ends_at=start + timedelta(hours=hours),
        ssh_public_key=KEY,
        **fields,
    )
    return await gpu_resident.create_resident_reservation(None, who, request)


async def booking(lab, reservation_id):
    async with lab.factory() as session:
        return await session.get(GpuReservation, reservation_id)


async def refusal(awaitable):
    with pytest.raises(HTTPException) as caught:
        await awaitable
    return caught.value.status_code, caught.value.detail


# --- adding -------------------------------------------------------------------


async def test_the_check_shows_the_key_and_the_facts_and_stores_nothing(lab):
    request = await confirmed(lab)
    assert request.host_key_fingerprint == lab.server.key.get_fingerprint()
    assert lab.server.commands == []  # The key is read without logging in.
    fields = set(gpu_external_servers.CheckRequest.model_fields)
    check = gpu_external_servers.CheckRequest(**request.model_dump(include=fields))
    facts = await gpu_external_servers.check(MANAGER, check)
    assert facts["gpus"] == [{"model": "NVIDIA RTX A6000", "count": 2}]
    assert (facts["os"], facts["problems"], facts["warnings"]) == ("Ubuntu 24.04.1 LTS", [], [])
    assert facts["ssh_user"] == gpu_resident_ssh.management_account(DOMAIN)
    async with lab.factory() as session:
        assert (await session.scalars(select(GpuResidentInstance))).all() == []


async def test_gb10_hardware_is_persisted_and_booking_does_not_need_vram(lab):
    lab.server.report = report(
        b"architecture aarch64", b"memory_kib 125829120", b"gpu_spec NVIDIA GB10, [N/A]", without=b"gpu "
    )
    row = await ready(lab)
    dto = gpu_resident._resident_dto(row, manager=False)
    assert dto["architecture"] == "arm64" and dto["cpu_model"] == "NVIDIA Grace (GB10)"
    assert dto["memory_kind"] == "unified" and dto["system_memory_bytes"] == 120 * 1024**3
    assert dto["dedicated_vram_bytes"] is None and dto["gpu_count"] == 1
    assert dto["capabilities"]["gpu_selection"] is False
    assert gpu_resident._lane(row, {}, {})["memory_kind"] == "unified"
    created = await book(row)
    await tick()
    assert (await booking(lab, created["reservation_id"])).status == "active"


async def test_a_new_server_is_confirmed_by_its_ed25519_key(lab):
    port, rsa = lab.server.port, new_key("ssh-rsa", key_size=2048)
    await lab.server.stop()
    lab.server.more_keys = [rsa]
    await lab.server.start(port=port)
    seen = await gpu_external_servers.read_host_key(MANAGER, key_request(lab))
    assert (seen["key_type"], seen["fingerprint"]) == ("ssh-ed25519", lab.server.key.get_fingerprint())
    # A server without one still shows what it has.
    await lab.server.stop()
    lab.server.more_keys = []
    await lab.server.start(key=rsa, port=port)
    seen = await gpu_external_servers.read_host_key(MANAGER, key_request(lab))
    assert (seen["key_type"], seen["fingerprint"]) == ("ssh-rsa", rsa.get_fingerprint())


async def test_a_server_pinned_to_its_rsa_key_keeps_working_and_is_not_added_twice(lab):
    port, both = lab.server.port, new_key("ssh-ed25519")
    await lab.server.stop()
    rsa = new_key("ssh-rsa", key_size=2048)
    await lab.server.start(key=rsa, port=port)
    row = await ready(lab)
    assert row.ssh_host_key.startswith("ssh-rsa ")
    await lab.server.stop()
    lab.server.more_keys = [both]
    await lab.server.start(key=rsa, port=port)
    await tick()
    row = await read(lab.env, row.resident_id)
    assert (row.status, row.last_error_code, row.ssh_host_key.split()[0]) == ("ready", None, "ssh-rsa")
    # Under another address only the keys tell that it is the same server, and it now shows the other one.
    async with lab.factory() as session:
        stored = await session.get(GpuExternalServer, row.resident_id)
        stored.address = "127.0.0.9"
        await session.commit()
    request = await confirmed(lab, name="again")
    assert request.host_key_fingerprint == both.get_fingerprint()
    assert await refusal(gpu_external_servers.add(MANAGER, request)) == (409, "gpu_external_already_registered")


async def test_an_added_server_is_outside_of_openstack(lab):
    row = await ready(lab)
    assert (row.management, row.gpu_profile, row.resource_class, row.trust_id) == ("external", "", "", None)
    shown = (await gpu_resident.get_settings(MANAGER))["resident_instances"][0]
    assert shown["instance_id"] is None
    assert shown["external"]["address"] == "127.0.0.1"
    assert shown["external"]["host_key_fingerprint"] == lab.server.key.get_fingerprint()
    # Bookers see what it is, but not where.
    listed = (await gpu_resident.get_settings(ALICE))["resident_instances"][0]
    assert listed["gpus"] == [{"model": "NVIDIA RTX A6000", "count": 2}]
    assert "127.0.0.1" not in json.dumps(listed) and "external" not in listed
    assert lab.env.cloud.events == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"accepts": False}, "gpu_external_login_failed"),
        ({"status": {"sudo": 1}}, "gpu_external_sudo"),
        ({"report": report(without=b"systemd")}, "gpu_external_systemd"),
        ({"report": report(without=b"sshd")}, "gpu_external_sshd_layout"),
        ({"report": report(b"allow_list 1")}, "gpu_external_sshd_allow_list"),
        ({"report": report(b"missing setpriv")}, "gpu_external_tools"),
        ({"report": b"Welcome\n"}, "gpu_external_reply_invalid"),
    ],
)
async def test_a_server_that_cannot_be_managed_is_not_added(lab, change, expected):
    for key, value in change.items():
        setattr(lab.server, key, value)
    assert await refusal(add(lab)) == (409, expected)
    async with lab.factory() as session:
        assert (await session.scalars(select(GpuResidentInstance))).all() == []


async def test_another_host_key_than_the_confirmed_one_is_refused_before_any_login(lab):
    request, port = await confirmed(lab), lab.server.port
    await lab.server.stop()
    await lab.server.start(port=port)
    assert await refusal(gpu_external_servers.add(MANAGER, request)) == (409, gpu_resident_ssh.HOST_KEY_MISMATCH)
    assert lab.server.commands == []


async def test_a_closed_port_and_a_port_without_ssh_look_the_same(lab):
    def silent(_reader, writer):
        writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
        writer.close()

    other = await asyncio.start_server(silent, "127.0.0.1", 0)
    open_port, closed_port = other.sockets[0].getsockname()[1], lab.server.port
    await lab.server.stop()
    answers = {
        await refusal(gpu_external_servers.read_host_key(MANAGER, key_request(lab, port=port)))
        for port in (open_port, closed_port)
    }
    other.close()
    assert answers == {(409, "gpu_external_unreachable")}


@pytest.mark.parametrize(
    ("code", "status"),
    [
        (gpu_external_policy.REFUSED, 422),
        (gpu_external_policy.OPENSTACK, 422),
        (gpu_external_policy.UNVERIFIED, 503),
    ],
)
async def test_the_policy_is_asked_before_the_first_packet(lab, monkeypatch, code, status):
    lab.policy.refusal = code
    monkeypatch.setattr(asyncssh, "get_server_host_key", lambda *_, **__: pytest.fail("the address was contacted"))
    assert await refusal(gpu_external_servers.read_host_key(MANAGER, key_request(lab))) == (status, code)
    assert lab.policy.asked == [("127.0.0.1", True)]


async def test_a_switched_off_feature_says_so(lab, monkeypatch):
    monkeypatch.setitem(get_settings().__dict__, "gpu_resident_external_networks", "")
    refused = await refusal(gpu_external_servers.read_host_key(MANAGER, key_request(lab)))
    assert refused == (409, "gpu_external_disabled")
    assert (await gpu_resident.get_settings(MANAGER))["external_servers_enabled"] is False
    assert lab.policy.asked == []


async def test_checks_are_limited_and_logged_outside_of_the_project(lab, monkeypatch):
    monkeypatch.setattr(gpu_external_servers, "CHECK_LIMITS", ((timedelta(minutes=1), 2),))
    await confirmed(lab)
    lab.policy.refusal = gpu_external_policy.REFUSED
    request = key_request(lab, "127.0.0.9", 22)
    assert (await refusal(gpu_external_servers.read_host_key(MANAGER, request)))[0] == 422
    asked = len(lab.policy.asked)
    limited = await refusal(gpu_external_servers.read_host_key(MANAGER, request))
    assert limited == (429, "gpu_external_too_many_checks")
    assert len(lab.policy.asked) == asked
    async with lab.factory() as session:
        rows = (await session.scalars(select(ActivityLog).order_by(ActivityLog.id))).all()
    states = [(row.status, row.error_message) for row in rows]
    assert states == [("success", None), ("failed", gpu_external_policy.REFUSED)]
    assert rows[1].extra["address"] == "127.0.0.9"
    # Members of a project read its activity; the address is not for them.
    assert {row.project_id for row in rows} == {""}


async def test_one_server_has_one_manager_across_domains(lab):
    await add(lab)
    answers = {await refusal(add(lab, OTHER_DOMAIN, name="stolen")), await refusal(add(lab, name="twice"))}
    assert answers == {(409, "gpu_external_already_registered")}


async def test_the_unique_keys_decide_a_race(lab, monkeypatch):
    first = await add(lab)
    monkeypatch.setattr(gpu_external_servers, "_registered", AsyncMock(return_value=False))
    assert await refusal(add(lab, OTHER_DOMAIN, name="race")) == (409, "gpu_external_already_registered")
    async with lab.factory() as session:
        assert (await session.scalars(select(GpuResidentInstance.resident_id))).all() == [first]


async def test_a_repeated_request_adds_one_server(lab):
    request = await confirmed(lab)
    first = await gpu_external_servers.add(MANAGER, request)
    assert await gpu_external_servers.add(MANAGER, request) == first
    changed = request.model_copy(update={"name": "other"})
    assert await refusal(gpu_external_servers.add(MANAGER, changed)) == (409, "gpu_resident_idempotency_conflict")


@pytest.mark.parametrize("fields", [{"accept_root": False}, {"ssh_user": "root"}, {"ssh_port": 0}, {"extra": 1}])
def test_requests_that_are_never_accepted(fields):
    values = {"address": "10.0.0.1", "host_key_fingerprint": "SHA256:" + "A" * 43, "name": "x", "accept_root": True}
    gpu_external_servers.AddRequest(**values)
    with pytest.raises(ValueError):
        gpu_external_servers.AddRequest(**{**values, **fields})


# --- bookings -----------------------------------------------------------------


async def test_a_booking_opens_and_closes_over_the_port_of_the_server(lab):
    row = await ready(lab)
    created = await book(row)
    assert (created["access"]["user"], created["access"]["command"]) == (None, None)
    assert created["access"]["host"] == "127.0.0.1"
    resolved = "alice_2bd806c9"
    lab.server.accounts["alice"] = resolved
    assert created["gpu_profile"] == "" and created["instance_id"] is None
    await tick()
    stored = await booking(lab, created["reservation_id"])
    assert (stored.status, stored.last_error_code) == ("active", None)
    assert (stored.mode, stored.resource_class) == ("resident", "")  # Not counted against any GPU quota.
    assert stored.access_user == resolved
    assert gpu_resident.base._access_dto(stored)["command"] == f"ssh -p {lab.server.port} {resolved}@127.0.0.1"
    assert await gpu_resident_ssh.extend(
        row, row.floating_ip, stored.reservation_id, stored.access_user, stored.ssh_public_key, stored.ends_at
    )
    await tick(start=NOW + timedelta(hours=3))
    stored = await booking(lab, created["reservation_id"])
    assert stored.status == "completed" and stored.resource_released_at is not None
    assert [name for name in lab.server.actions() if name != "sync"] == ["resolve", "grant", "extend", "revoke"]
    for action in ("grant", "extend", "revoke"):
        assert any(shlex.split(cmd)[7] == resolved for cmd in lab.server.commands if f" bash {action} " in cmd[-300:])
    assert lab.env.cloud.events == []


@pytest.mark.parametrize("enable_limit", [False, True])
async def test_two_people_share_a_server_by_gpu(lab, enable_limit):
    row = await ready(lab)
    if enable_limit:
        await gpu_resident.set_gpu_device_limit(MANAGER, row.resident_id, True)
    await book(row, gpu_indices=[0])
    await book(row, BOB, gpu_indices=[1])
    await tick()
    grants = [command for command in lab.server.commands if " bash grant" in command]
    assert sorted(command.rsplit(" ", 1)[1] for command in grants) == (["0", "1"] if enable_limit else ["off", "off"])


async def test_without_a_driver_only_the_whole_server_is_offered(lab):
    lab.server.report = report(b"source lspci", without=b"source")
    row = await ready(lab)
    assert (row.gpu_count, gpu_resident_capabilities.capabilities(row)["gpu_selection"]) == (2, False)
    assert await refusal(book(row, gpu_indices=[0])) == (409, gpu_resident_capabilities.UNSUPPORTED)
    await book(row)


async def test_a_server_without_a_gpu_can_be_booked_as_a_whole(lab):
    lab.server.report = report(without=b"gpu")
    row = await ready(lab)
    assert (row.gpu_count, row.instance_request["gpus"], row.gpu_profile) == (0, [], "")
    created = await book(row)
    assert await refusal(book(row, BOB)) == (409, "gpu_resident_window_taken")
    await tick()
    assert (await booking(lab, created["reservation_id"])).status == "active"


async def test_both_server_accounts_being_unavailable_stops_only_that_booking(lab):
    row = await ready(lab)
    lab.server.status["resolve"] = 67
    created = await book(row)
    await tick()
    stored = await booking(lab, created["reservation_id"])
    assert (stored.status, stored.last_error_code) == ("waiting_capacity", gpu_resident_ssh.ACCOUNT_REFUSED)
    assert (await read(lab.env, row.resident_id)).status == "ready"


async def test_usage_is_read_over_ssh(lab):
    row = await ready(lab)
    gpu_external_usage._sampled[row.resident_id] = (0.0, {"uptime": 0.0, "cpu_total": 800.0, "cpu_idle": 800.0})
    await tick()
    now = datetime.now(UTC)
    answer = await gpu_resident.resident_metrics(ALICE, now - timedelta(hours=1), now + timedelta(minutes=1))
    (lane,) = answer["lanes"]
    metrics = {key: item["series"][-1]["value"] for key, item in lane["metrics"].items()}
    assert metrics == {"gpu_util": 25.0, "gpu_mem": 5.0, "memory": 75.0, "cpu": 50.0}
    assert lane["gpu_metrics"][0]["gpu_util"]["series"][-1]["value"] == 50.0


async def test_dcgm_scrape_over_ssh_keeps_optional_fields_missing(lab):
    row = await ready(lab)
    start = (int(datetime.now(UTC).timestamp()) // 60 + 1) * 60
    lab.server.usage = (
        "dcgm_begin 1\n"
        'dcgm DCGM_FI_DEV_GPU_UTIL{gpu="0",modelName="A"} 34\n'
        'dcgm DCGM_FI_DEV_GPU_UTIL{gpu="1",modelName="B"} 0\n'
        'dcgm DCGM_FI_DEV_MEMORY_TEMP{gpu="0"} 9223372036854775807\n'
    )
    lab.server.commands.clear()
    await gpu_external_usage.sample(row, start + 60)
    await gpu_external_usage.sample(row, start + 90)
    assert lab.server.commands == [gpu_external_guest.USAGE]
    from app.services.resident_telemetry import Grid

    grid = Grid(start + 60, start + 120, 60, start + 120)
    found = await gpu_external_usage.history(row, ["gpu_util", "gpu_mem_temp"], grid)
    assert found.devices["gpu_util"] == {0: [34.0], 1: [0.0]}
    assert found.missing("gpu_mem_temp") == "not_provided"


# --- a changed server, a changed policy ---------------------------------------


async def test_a_changed_host_key_stops_management_until_the_right_key_is_back(lab):
    row = await ready(lab)
    created = await book(row)
    await tick()
    key, port = lab.server.key, lab.server.port
    await lab.server.stop()
    await lab.server.start(port=port)
    lab.server.commands.clear()
    await tick()
    row = await read(lab.env, row.resident_id)
    assert (row.status, row.last_error_code) == ("error", gpu_resident_ssh.HOST_KEY_MISMATCH)
    gpu_external_servers._retry_at.clear()
    asked = len(lab.policy.asked)
    await tick(3, start=NOW + timedelta(hours=3))
    assert lab.server.commands == [] and len(lab.policy.asked) == asked  # Not even contacted again.
    stored = await booking(lab, created["reservation_id"])
    assert (stored.status, stored.resource_released_at) == ("completed", None)
    refused = await refusal(gpu_external_servers.recheck(MANAGER, row.resident_id))
    assert refused == (409, gpu_resident_ssh.HOST_KEY_MISMATCH)

    await lab.server.stop()
    await lab.server.start(key, port)
    await gpu_external_servers.recheck(MANAGER, row.resident_id)
    await tick(2, start=NOW + timedelta(hours=3))
    assert (await read(lab.env, row.resident_id)).status == "ready"
    assert (await booking(lab, created["reservation_id"])).resource_released_at is not None


async def test_another_key_type_is_a_changed_key(lab):
    row, port = await ready(lab), lab.server.port
    await lab.server.stop()
    await lab.server.start(new_key("ecdsa-sha2-nistp256"), port)
    await tick()
    row = await read(lab.env, row.resident_id)
    assert (row.status, row.last_error_code) == ("error", gpu_resident_ssh.HOST_KEY_MISMATCH)


async def test_a_changed_policy_applies_to_a_registered_server_and_is_shown(lab):
    row = await ready(lab)
    lab.server.commands.clear()
    lab.policy.refusal = gpu_external_policy.REFUSED
    await tick()
    assert lab.server.commands == []
    (shown,) = (await gpu_resident_status.manager_status(MANAGER))["residents"]
    state = (shown["status"], shown["last_error_code"], shown["ssh"])
    assert state == ("starting", gpu_external_policy.REFUSED, "failed")
    lab.policy.refusal = None
    gpu_external_servers._retry_at.clear()
    await tick()
    assert (await read(lab.env, row.resident_id)).status == "ready"


async def test_a_silent_server_is_not_tried_on_every_pass(lab):
    row = await ready(lab)
    await lab.server.stop()
    asked = len(lab.policy.asked)
    await tick(4)
    assert len(lab.policy.asked) == asked + 1
    assert (await read(lab.env, row.resident_id)).last_error_code == "gpu_external_unreachable"


async def test_a_lost_sudo_rule_is_named_as_such(lab):
    row = await ready(lab)
    lab.server.status["sudo"] = 1
    await tick()
    row = await read(lab.env, row.resident_id)
    assert (row.status, row.last_error_code) == ("starting", "gpu_external_sudo")


async def test_a_row_that_an_earlier_release_gave_up_on_is_managed_again(lab):
    row = await ready(lab)
    async with lab.factory() as session:
        stored = await session.get(GpuResidentInstance, row.resident_id)
        stored.status, stored.last_error_code = "error", "gpu_resident_delegation_missing"
        await session.commit()
    await tick()
    assert (await read(lab.env, row.resident_id)).status == "ready"


# --- what needs OpenStack -----------------------------------------------------


async def test_everything_that_needs_openstack_is_refused_with_one_reason(lab):
    row = await ready(lab)
    await book(row)
    await tick()
    resident_id = row.resident_id
    disk = gpu_resident_removal.RemoveResidentRequest(delete_boot_disk=True, confirmation=row.name)
    refused = [
        gpu_vpn.update_resident(MANAGER, resident_id, True, []),
        gpu_resident_volumes.request(ALICE, resident_id, "create", name="data", size=1),
        gpu_resident_volume_loans.borrow(ALICE, resident_id, str(uuid4())),
        gpu_resident_resize.options(MANAGER, resident_id),
        gpu_resident.remove_resident(MANAGER, resident_id, disk),
    ]
    assert {await refusal(item) for item in refused} == {(409, gpu_resident_capabilities.UNSUPPORTED)}
    async with lab.factory() as session:
        shared = await refusal(gpu_shared_volumes._open(session, DOMAIN, resident_id, "alice"))
    assert shared == (409, gpu_resident_capabilities.UNSUPPORTED)
    assert (await gpu_vpn.overview(MANAGER))["residents"] == []
    assert lab.env.cloud.events == []


def test_the_capabilities_of_every_kind():
    def of(management):
        row = SimpleNamespace(management=management, gpu_count=2, instance_request={})
        return {key for key, value in gpu_resident_capabilities.capabilities(row).items() if value}

    everywhere = {"gpu_selection", "packages", "reboot"}
    attached = {"volumes", "shared_volumes", "vpn"}
    assert of("managed") == everywhere | attached | {
        "resize",
        "disk_protection",
        "delete_disk",
        "power",
        "delete_instance",
    }
    assert of("linked") == everywhere | attached
    assert of("external") == set()
    server = SimpleNamespace(management="external", gpu_count=2, instance_request={"packages": True})
    assert {key for key, value in gpu_resident_capabilities.capabilities(server).items() if value} == {"packages"}


async def test_packages_depend_on_the_system(lab):
    row = await ready(lab)
    assert gpu_resident_packages.resident_blocker(row) is None
    row.instance_request = {**row.instance_request, "packages": False}
    assert gpu_resident_packages.resident_blocker(row) == "unsupported"


# --- removal ------------------------------------------------------------------


async def test_removal_closes_the_accounts_and_touches_nothing_else(lab):
    row = await ready(lab)
    created = await book(row)
    await tick()
    refused = await refusal(gpu_resident.remove_resident(MANAGER, row.resident_id))
    assert refused == (409, "gpu_resident_has_open_reservations")
    await tick(start=NOW + timedelta(hours=3))
    assert (await booking(lab, created["reservation_id"])).resource_released_at is not None
    await gpu_resident.remove_resident(MANAGER, row.resident_id)
    lab.server.commands.clear()
    await tick(start=NOW + timedelta(hours=3))
    assert await read(lab.env, row.resident_id) is None
    assert lab.server.commands[:2] == [
        gpu_resident_ssh.root_script(gpu_resident_ssh.ACCESS_SCRIPT, "sync"),
        reservation_guest_tools.withdraw_command(),
    ]
    assert len(lab.server.commands) == 3
    assert shlex.split(lab.server.commands[2])[-2] == "remove"
    async with lab.factory() as session:
        assert (await session.scalars(select(GpuExternalServer))).all() == []
    assert await add(lab)  # The address and key are free again.


async def test_a_server_that_is_gone_is_removed_only_after_the_manager_saw_what_remains(lab):
    row = await ready(lab)
    active = await book(row)
    later = await book(row, BOB, start=NOW + timedelta(hours=5))
    await tick()
    assert (await gpu_external_servers.removal_preview(MANAGER, row.resident_id))["reachable"] is True
    ids = {active["reservation_id"], later["reservation_id"]}
    request = gpu_external_servers.AbandonRequest(confirmation=row.name, booking_ids=ids)
    refused = await refusal(gpu_external_servers.abandon(MANAGER, row.resident_id, request))
    assert refused == (409, "gpu_external_still_reachable")
    await lab.server.stop()
    shown = await gpu_external_servers.removal_preview(MANAGER, row.resident_id)
    assert (shown["reachable"], shown["error_code"]) == (False, "gpu_external_unreachable")
    assert (shown["accounts"], shown["management_account"]) == (["alice"], row.ssh_user)
    opened = {item["id"]: item["access_open"] for item in shown["bookings"]}
    assert opened == {active["reservation_id"]: True, later["reservation_id"]: False}
    for changed, code in (
        ({"confirmation": "wrong"}, "gpu_external_removal_confirmation"),
        ({"booking_ids": set()}, "gpu_external_removal_changed"),
    ):
        wrong = gpu_external_servers.abandon(MANAGER, row.resident_id, request.model_copy(update=changed))
        assert await refusal(wrong) == (409, code)
    done = await gpu_external_servers.abandon(MANAGER, row.resident_id, request)
    assert done["accounts"] == ["alice"]
    assert await read(lab.env, row.resident_id) is None
    states = [await booking(lab, item["reservation_id"]) for item in (active, later)]
    assert [item.status for item in states] == ["completed", "cancelled"]
    assert all(item.resource_released_at and item.last_error_code == "gpu_external_server_removed" for item in states)


async def test_another_domain_cannot_reach_the_management(lab):
    row = await ready(lab)
    asked = len(lab.policy.asked)
    empty = gpu_external_servers.AbandonRequest(confirmation=row.name)
    for awaitable in (
        gpu_external_servers.recheck(OTHER_DOMAIN, row.resident_id),
        gpu_external_servers.removal_preview(OTHER_DOMAIN, row.resident_id),
        gpu_external_servers.abandon(OTHER_DOMAIN, row.resident_id, empty),
        gpu_resident.remove_resident(OTHER_DOMAIN, row.resident_id),
    ):
        assert await refusal(awaitable) == (404, "gpu_resident_not_found")
    assert len(lab.policy.asked) == asked


def test_every_endpoint_asks_for_a_domain_manager():
    from app.api.compute.gpu_external_servers import router
    from app.api.deps import require_domain_manager

    assert len(router.routes) == 8
    for route in router.routes:
        assert require_domain_manager in {item.call for item in route.dependant.dependencies}, route.path


# --- MariaDB ------------------------------------------------------------------


@pytest.mark.db
async def test_the_whole_life_with_the_locks_of_mariadb(lab):
    row = await ready(lab)
    assert (await refusal(add(lab, OTHER_DOMAIN, name="again")))[1] == "gpu_external_already_registered"
    created = await book(row)
    await tick()
    assert (await booking(lab, created["reservation_id"])).status == "active"
    await tick(start=NOW + timedelta(hours=3))
    await gpu_resident.remove_resident(MANAGER, row.resident_id)
    await tick(start=NOW + timedelta(hours=3))
    assert await read(lab.env, row.resident_id) is None


# --- parsing ------------------------------------------------------------------


def test_what_a_server_prints_is_never_trusted():
    hostile = report(b"os <script>", b"gpu <img src=x>", b"source something", b"problems none", b"\xff\xfe")
    facts = gpu_external_guest.parse_inspection(hostile)
    assert facts["gpus"][1] == {"model": "img srcx", "count": 1}
    with pytest.raises(gpu_external_guest.ReplyInvalid):
        gpu_external_guest.parse_inspection(b"external 1\n" + b"gpu A\n" * 65)
    usage = gpu_external_guest.parse_usage(
        b"cpu -1 5\nmemory a b\nenergy x\ncpu_temp 9999999\ngpu 99, A, 1\ngpu 0, <b>, 500, 5, 0\ngpu\n"
    )
    assert (usage["gauges"], usage["counters"], usage["models"]) == ({}, {}, {0: "b"})
    assert {key: value for key, value in usage["gpus"].pop(0).items() if value is not None} == {
        "gpu_util": 100.0,
        "gpu_mem_used": 5 * 1024**2,
        "gpu_mem_total": 0.0,
    }
    assert usage["gpus"] == {}


def test_external_inspection_reports_real_hardware_without_inventing_missing_vram():
    facts = gpu_external_guest.parse_inspection(
        b"external 1\nvcpus 16\nram_mib 98304\nsource nvidia-smi\ngpu RTX 4070 Ti\ngpu RTX 4070 Ti\nvram 12282\nvram N/A\n"
    )
    assert facts["hardware"] == {"vcpus": 16, "ram_mb": 98304, "gpu_vram_mib": [12282, None]}
    assert gpu_external_guest.parse_inspection(b"external 1\nvcpus 0\n")["hardware"] == {
        "vcpus": None,
        "ram_mb": None,
        "gpu_vram_mib": None,
    }


async def test_monitoring_fills_in_the_sizes_of_servers_that_were_registered_without_them(lab, monkeypatch):
    usage = gpu_external_guest.parse_usage(
        b"vcpus 32\nram_mib 64000\n"
        b"gpu 0, RTX 4070 Ti, 3, 100, 12282, [N/A], [N/A], [N/A], [N/A], [N/A], [N/A], [N/A], [N/A]\n"
    )
    assert usage["hardware"] == {"vcpus": 32, "ram_mb": 64000, "gpu_vram_mib": [12282]}
    assert gpu_external_guest.parse_usage(b"vcpus -1\nram_mib x\n")["hardware"] == {
        "vcpus": None,
        "ram_mb": None,
        "gpu_vram_mib": None,
    }
    assert await gpu_external_usage.hardware("unknown", None) is None
    await gpu_external_usage._store(gpu_external_usage._key("r1", "hardware", 0), {"vcpus": 32, "ram_mb": None})
    assert await gpu_external_usage.hardware("r1", {"vcpus": 8, "ram_mb": 1024}) == {"vcpus": 32, "ram_mb": 1024}


async def test_dcgm_install_retries_and_removes_over_pinned_ssh(lab):
    row = await ready(lab)
    resident_id = row.resident_id
    assert gpu_external_dcgm.dto(row) == {"state": "queued", "reason": None}
    lab.server.dcgm_reply = (1, "package_conflict")
    await gpu_external_dcgm.tick()
    assert gpu_external_dcgm.dto(await gpu_resident._read_resident(resident_id)) == {
        "state": "blocked",
        "reason": "package_conflict",
    }
    assert await refusal(gpu_external_servers.install_monitoring(OTHER_DOMAIN, resident_id)) == (
        404,
        "gpu_resident_not_found",
    )
    assert await gpu_external_servers.install_monitoring(MANAGER, resident_id) == {"state": "queued", "reason": None}
    lab.server.dcgm_reply = (0, "installed")
    await gpu_external_dcgm.tick()
    assert gpu_external_dcgm.dto(await gpu_resident._read_resident(resident_id)) == {
        "state": "installed",
        "reason": None,
    }
    await gpu_resident.remove_resident(MANAGER, resident_id)
    await tick()
    assert await gpu_resident._read_resident(resident_id) is None
    modes = [shlex.split(cmd)[-2] for cmd in lab.server.commands if "afterglow-external-dcgm.lock" in cmd]
    assert modes == ["install", "install", "remove"]


@pytest.fixture(autouse=True)
def _any_minute(monkeypatch):
    """These bookings start "now"; the quarter-hour grid is tested in test_gpu_reservation_quarter_hour."""
    from app.services import gpu_reservations

    monkeypatch.setattr(gpu_reservations, "require_step", lambda *_: None)
