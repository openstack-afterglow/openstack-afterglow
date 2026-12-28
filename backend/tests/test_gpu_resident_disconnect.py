"""Ending the management: what is refused, every step of the way, the proof at the end, and that nothing is deleted."""

import shlex
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from pydantic import ValidationError
from sqlalchemy import func, select

from app.api.deps import require_domain_manager, require_project_write
from app.models.activity import ActivityLog
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_external_server import GpuExternalServer
from app.models.gpu_resident_package import GpuResidentPackageOperation
from app.models.gpu_resident_resize import GpuResidentResize
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan
from app.models.gpu_vpn import GpuResidentVpn
from app.services import (
    gpu_access,
    gpu_external_servers,
    gpu_management,
    gpu_resident,
    gpu_resident_capabilities,
    gpu_resident_expiry,
    gpu_resident_ssh,
    gpu_resident_volume_loans,
    gpu_shared_volumes,
)
from app.services import gpu_booking_access_window as access_window
from app.services import gpu_reservations as base
from app.services import gpu_resident_cleanup_guest as guest
from app.services import gpu_resident_disconnect as disconnect
from app.services import gpu_resident_removal as removal
from tests.gpu_management_cloud import CONTROLLER, GATEWAY, PROJECT, PUBLIC, SUBNET_CIDR
from tests.test_gpu_external_servers import (  # noqa: F401 - env and lab are fixtures
    ALICE,
    DOMAIN,
    MANAGER,
    NOW,
    OTHER_DOMAIN,
    REAL_RUN,
    add,
    book,
    booking,
    env,
    lab,
    read,
    refusal,
    tick,
)
from tests.test_gpu_external_servers import ready as external
from tests.test_gpu_management import ready as managed

KEY = "ssh-ed25519 " + "A" * 68
HOME = "/home/afterglow-kept/alice.1001"
CLEANED = [f"kept home alice {HOME}", "removed account alice", "management delete -", "login carol", "phase cleaned"]


class Guest:
    """Answers the cleanup script like a server; ``answers`` are the replies to come, the last one stays."""

    def __init__(self):
        self.calls = []
        self.inspected = ["management delete -", "default ubuntu", "login carol", "phase inspected"]
        self.answers = [["phase running"], CLEANED]
        self.finished = 0
        self.stays = False  # The login does not go away.

    def reply(self, *arguments):
        self.calls.append(arguments)
        lines = self.inspected
        if arguments[0] == "start":
            lines = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        elif arguments[0] == "finish":
            self.finished += 1
            lines = ["phase finishing"]
        return "\n".join(["disconnect 1", *lines]).encode() + b"\n"

    def starts(self):
        return [call for call in self.calls if call[0] == "start"]


@pytest_asyncio.fixture
async def metal(lab, monkeypatch):  # noqa: F811
    """An external server behind real SSH connections, which refuses the key once it was told to finish."""
    lab.guest = Guest()
    real = gpu_resident_ssh.run_output

    async def run_output(resident, address, command, **options):
        if guest.SCRIPT not in shlex.split(command):
            return await real(resident, address, command, **options)
        assert options["timeout"] == disconnect.GUEST_SECONDS
        await REAL_RUN(resident, address, "sudo -n true")
        output = lab.guest.reply(*shlex.split(command)[6:])
        if lab.guest.finished and not lab.guest.stays:
            lab.server.accepts = False
        return 0, output

    monkeypatch.setattr(gpu_resident_ssh, "run_output", run_output)
    monkeypatch.setattr(disconnect, "invalidate", AsyncMock())
    return lab


def later(minutes=0, **more):
    return NOW + timedelta(minutes=minutes, **more)


async def ask(row, **fields):
    body = disconnect.DisconnectRequest(**{"confirmation": row.name, **fields})
    return await disconnect.request(MANAGER, row.resident_id, body)


async def log(factory, action=disconnect.ACTION):
    async with factory() as session:
        rows = await session.scalars(select(ActivityLog).where(ActivityLog.action == action).order_by(ActivityLog.id))
        return list(rows)


async def life(lab):  # noqa: F811
    """From the preview to the result, with a booking account that has a home."""
    row = await external(lab)
    created = await book(row)
    await tick()
    refused = await refusal(ask(row))
    assert refused == (409, "gpu_resident_disconnect_bookings")
    assert (await booking(lab, created["reservation_id"])).status == "active"  # Nothing was ended silently.
    await tick(start=later(hours=3))
    lab.guest.inspected = ["account alice", *lab.guest.inspected]
    shown = await disconnect.preview(MANAGER, row.resident_id)
    assert (shown["kind"], shown["reachable"], shown["blockers"], shown["can_abandon"]) == ("external", True, [], False)
    assert (shown["accounts"], shown["management"], shown["needs_key"]) == (["alice"], "delete", False)
    assert "sudo bash -s -- manual" in shown["cleanup_command"]
    accepted = await ask(row)
    assert (accepted["status"], accepted["disconnect"]["step"]) == ("disconnecting", "clean")
    state = await disconnect.status(MANAGER, row.resident_id)
    assert (state["state"], state["step"], state["report"]) == ("running", "clean", None)
    await tick(start=later(1, hours=3))
    assert (await read(lab.env, row.resident_id)).last_error_code is None
    await tick(start=later(2, hours=3))
    stored = await read(lab.env, row.resident_id)
    assert (stored.status, stored.instance_request["disconnect"]["step"]) == ("disconnecting", "finish")
    assert lab.guest.finished == 1
    await tick(start=later(3, hours=3))
    assert await read(lab.env, row.resident_id) is None
    return row


async def test_the_whole_way_ends_only_when_the_key_is_refused(metal):
    row = await life(metal)
    assert len({call[1] for call in metal.guest.starts()}) == 1  # One request, however often it was asked.
    start = metal.guest.starts()[0]
    assert start[3:6] == (row.ssh_user, "1", "0")  # Our own account; homes stay.
    assert not any(" bash revoke" in command[-200:] for command in metal.server.commands[-3:])
    done = await disconnect.status(MANAGER, row.resident_id)
    assert (done["state"], done["name"], done["abandoned"]) == ("done", "metal", False)
    assert done["guest_cleanup_unverified"] is True
    assert done["report"]["kept"] == [{"what": "home", "name": "alice", "path": HOME}]
    assert await refusal(disconnect.status(OTHER_DOMAIN, row.resident_id)) == (404, "gpu_resident_not_found")
    (entry,) = await log(metal.factory)
    assert (entry.user_id, entry.project_id, entry.extra["access_withdrawn"]) == ("manager", PROJECT, True)
    assert "127.0.0.1" not in str(entry.extra)  # Members of the project read it.
    assert [item.status for item in await log(metal.factory, disconnect.REQUEST_ACTION)] == ["started"]
    async with metal.factory() as session:
        assert (await session.scalars(select(GpuExternalServer))).all() == []
    metal.server.accepts = True
    assert await add(metal)  # The server can be added again.


@pytest.mark.db
async def test_the_whole_way_with_the_locks_of_mariadb(metal):
    await life(metal)


async def test_no_other_command_ever_reaches_an_external_server(metal):
    row = await external(metal)
    metal.server.commands.clear()
    await ask(row, delete_homes=True)
    for minute in range(1, 6):
        await tick(start=later(minute))
    assert await read(metal.env, row.resident_id) is None
    assert set(metal.server.commands) <= {"sudo -n true", "true"}
    assert {call[0] for call in metal.guest.calls} == {"inspect", "start", "finish"}
    assert metal.guest.starts()[0][5] == "1"
    assert metal.env.cloud.events == []


@pytest.mark.parametrize("wrong", ["Metal", "", "metal "])
async def test_the_name_has_to_be_typed(metal, wrong):
    row = await external(metal)
    assert await refusal(ask(row, confirmation=wrong)) == (409, "gpu_resident_disconnect_confirmation")
    assert await refusal(disconnect.request(OTHER_DOMAIN, row.resident_id, disconnect.DisconnectRequest(confirmation="metal"))) == (404, "gpu_resident_not_found")  # fmt: skip
    assert metal.guest.starts() == []


@pytest.mark.parametrize(
    "wrong", [{"delete_homes": 1}, {"ssh_public_key": "ssh-ed25519 broken"}, {"ssh_public_key": "a\nb"}, {"more": True}]
)
def test_the_request_is_strict(wrong):
    with pytest.raises(ValidationError):
        disconnect.DisconnectRequest(confirmation="metal", **wrong)


async def test_each_thing_that_stands_in_the_way_has_its_own_reason(metal):
    row = await external(metal)
    stamp = base._db_time(NOW)
    ids = {"resident_id": row.resident_id, "domain_id": DOMAIN, "project_id": PROJECT}
    volume = {
        **ids, "user_id": "alice", "access_user": "alice", "name": "data", "size_gb": 1, "mount_path": "/mnt/x",
        "created_at": stamp, "step_at": stamp, "step": "mounted",
    }  # fmt: skip
    cases = {
        "volumes": GpuResidentVolume(
            **volume, id=str(uuid4()), fs_uuid=str(uuid4()), operation="create", status="ready", updated_at=stamp
        ),
        "borrowed_volumes": GpuResidentVolumeLoan(
            **volume, id=str(uuid4()), reservation_id=str(uuid4()), source_project_id="p", volume_id=str(uuid4()),
            active_volume_id=str(uuid4()), next_at=stamp,
        ),
        "resizing": GpuResidentResize(
            resident_id=row.resident_id, id=str(uuid4()), actor_id="manager", step="recover", result="attention",
            revision=1, facts={}, step_at=stamp, due_at=stamp,
        ),
        "package_running": GpuResidentPackageOperation(
            id=str(uuid4()), resident_id=row.resident_id, active_resident_id=row.resident_id, domain_id=DOMAIN,
            actor_id="manager", kind="run", step="running", request={}, affected=[], created_at=stamp, due_at=stamp,
        ),
    }  # fmt: skip
    for code, item in cases.items():
        async with metal.factory() as session:
            session.add(item)
            await session.commit()
        assert (await disconnect.preview(MANAGER, row.resident_id))["blockers"] == [code]
        assert await refusal(ask(row)) == (409, f"gpu_resident_disconnect_{code}")
        async with metal.factory() as session:
            await session.delete(await session.merge(item))
            await session.commit()
    # What only the server itself knows.
    metal.guest.inspected = ["busy data_attached", *metal.guest.inspected]
    assert await refusal(ask(row)) == (409, "gpu_resident_disconnect_data_attached")
    assert (await disconnect.preview(MANAGER, row.resident_id))["blockers"] == ["data_attached"]
    assert metal.guest.starts() == [] and (await read(metal.env, row.resident_id)).status == "ready"


async def test_a_failure_on_the_server_is_shown_and_tried_again_as_a_new_attempt(metal):
    row = await external(metal)
    metal.guest.answers = [["removed account alice", "code sshd_broken", "phase failed"], CLEANED]
    await ask(row)
    await tick(start=later(1))
    stored = await read(metal.env, row.resident_id)
    assert (stored.status, stored.last_error_code) == ("disconnecting", "gpu_resident_disconnect_sshd_broken")
    assert (await disconnect.status(MANAGER, row.resident_id))["error_code"] == stored.last_error_code
    await tick(start=later(1, seconds=20))  # Not at once.
    assert len(metal.guest.starts()) == 1
    # The manager may change the choice about the homes as long as the first stage has not ended.
    await ask(row, delete_homes=True)
    await tick(start=later(3))
    assert [call[5] for call in metal.guest.starts()] == ["0", "1"]
    assert metal.guest.starts()[0][1] != metal.guest.starts()[1][1]
    assert await refusal(ask(row)) in [(409, "gpu_resident_disconnect_finishing"), (409, "gpu_external_login_failed")]


async def test_bookings_and_other_work_are_refused_during_it(metal):
    row = await external(metal)
    await ask(row)
    assert (await refusal(book(row)))[0] == 404
    assert await refusal(gpu_external_servers.recheck(MANAGER, row.resident_id)) == (404, "gpu_resident_not_found")
    refused = await refusal(gpu_resident.remove_resident(MANAGER, row.resident_id))
    assert refused == (409, "gpu_resident_disconnect_running")
    # No volume, borrowed or new, can be attached either.
    async with metal.factory() as session:
        admit = gpu_resident_volume_loans._admit(session, row.resident_id, PROJECT, DOMAIN, "alice", 1, False)
        assert await refusal(admit) == (404, "gpu_resident_not_found")


async def test_a_connection_lost_in_the_last_stage_ends_clearly(metal):
    row = await external(metal)
    metal.guest.answers = [CLEANED]
    await ask(row)
    port, key = metal.server.port, metal.server.key
    metal.guest.stays = True
    await tick(start=later(1))
    await metal.server.stop()
    gpu_external_servers._retry_at.clear()
    await tick(start=later(2))
    stored = await read(metal.env, row.resident_id)
    # No answer is no proof.
    assert (stored.status, stored.last_error_code) == ("disconnecting", "gpu_external_unreachable")
    await metal.server.start(key, port)
    gpu_external_servers._retry_at.clear()
    await tick(start=later(3))
    assert await read(metal.env, row.resident_id) is not None and metal.guest.finished == 2
    await tick(start=later(20))
    assert (await read(metal.env, row.resident_id)).last_error_code == "gpu_resident_disconnect_login_remains"
    metal.server.accepts = False
    await tick(start=later(21))
    assert await read(metal.env, row.resident_id) is None


async def test_another_server_at_the_address_proves_nothing(metal):
    row = await external(metal)
    metal.guest.answers = [CLEANED]
    await ask(row)
    await tick(start=later(1))
    port = metal.server.port
    await metal.server.stop()
    await metal.server.start(port=port)
    metal.server.accepts = False
    await tick(start=later(2))
    stored = await read(metal.env, row.resident_id)
    assert (stored.status, stored.last_error_code) == ("disconnecting", gpu_resident_ssh.HOST_KEY_MISMATCH)
    shown = await disconnect.preview(MANAGER, row.resident_id)
    assert (shown["reachable"], shown["can_abandon"], shown["disconnecting"]) == (False, True, True)


async def test_a_server_that_forgot_the_first_stage_does_it_again(metal):
    row = await external(metal)
    metal.guest.answers = [CLEANED]
    real = metal.guest.reply

    def reply(*arguments):
        if arguments[0] == "finish" and not getattr(metal.guest, "forgot", False):
            metal.guest.forgot = True
            return b"disconnect 1\nphase unprepared\n"
        return real(*arguments)

    metal.guest.reply = reply
    await ask(row)
    await tick(start=later(1))
    assert (await read(metal.env, row.resident_id)).instance_request["disconnect"]["step"] == "clean"
    for minute in (3, 4, 5):
        await tick(start=later(minute))
    assert await read(metal.env, row.resident_id) is None
    assert [call[2] for call in metal.guest.starts()] == ["1", "2"]


async def test_abandoning_lists_what_stays_and_ends_the_bookings_that_were_shown(metal):
    row = await external(metal)
    created = await book(row)
    await tick()
    ids = {created["reservation_id"]}
    body = disconnect.AbandonRequest(confirmation="metal", booking_ids=ids)
    refused = await refusal(disconnect.abandon(MANAGER, row.resident_id, body))
    assert refused == (409, "gpu_external_still_reachable")
    await metal.server.stop()
    shown = await disconnect.preview(MANAGER, row.resident_id)
    assert (shown["reachable"], shown["error_code"], shown["can_abandon"]) == (False, "gpu_external_unreachable", True)
    assert shown["accounts"] == ["alice"] and [item["access_open"] for item in shown["bookings"]] == [True]
    changed = disconnect.AbandonRequest(confirmation="metal")
    assert await refusal(disconnect.abandon(MANAGER, row.resident_id, changed)) == (409, "gpu_external_removal_changed")
    assert (await disconnect.abandon(MANAGER, row.resident_id, body))["accounts"] == ["alice"]
    assert await read(metal.env, row.resident_id) is None
    ended = await booking(metal, created["reservation_id"])
    assert (ended.status, ended.last_error_code) == ("completed", "gpu_external_server_removed")
    done = await disconnect.status(MANAGER, row.resident_id)
    assert (done["state"], done["abandoned"]) == ("done", True)


async def test_older_clients_do_what_they_did(metal):
    """Without the new action, a removal of an external server closes the accounts and nothing more."""
    row = await external(metal)
    metal.guest.calls.clear()
    await gpu_resident.remove_resident(MANAGER, row.resident_id)
    await tick(start=later(1))
    assert await read(metal.env, row.resident_id) is None and metal.guest.calls == []


@pytest.mark.parametrize("answers", [True, False])
async def test_a_removal_of_an_older_client_that_hangs_can_be_finished_here(metal, answers):
    row = await external(metal)
    port, key = metal.server.port, metal.server.key
    await gpu_resident.remove_resident(MANAGER, row.resident_id)
    await metal.server.stop()
    await tick(start=later(1))
    assert (await read(metal.env, row.resident_id)).status == "removing"
    if answers:
        await metal.server.start(key, port)
        metal.guest.answers = [CLEANED]
        assert (await ask(row))["status"] == "disconnecting"
        await tick(start=later(2))
        await tick(start=later(3))
        assert metal.guest.finished == 1
    else:
        body = disconnect.AbandonRequest(confirmation="metal", booking_ids=set())
        await disconnect.abandon(MANAGER, row.resident_id, body)
    assert await read(metal.env, row.resident_id) is None
    assert (await disconnect.status(MANAGER, row.resident_id))["state"] == "done"


# --- instances of this cloud ----------------------------------------------------


@pytest_asyncio.fixture
async def cloud(lab, monkeypatch):  # noqa: F811
    """A managed instance next to everything Neutron has. Only the guest and the schedule are replaced."""
    env, state = lab.env, Guest()  # noqa: F811
    state.answers = [CLEANED]
    provider = env.cloud

    async def run(resident, address, command, *, stdin="", return_status=False, limit=12, capture=0, before=None):
        if not provider.listens(address, CONTROLLER):
            raise gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
        if state.finished:
            error = gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
            error.denied = True
            raise error
        if before is not None:
            await before()
        if capture:
            return 0, b""
        return 0 if return_status else "ssh-ed25519 HOSTKEY"

    async def ask_guest(row, address, *arguments):
        await run(row, address, "")
        return guest.parse(state.reply(*arguments))

    def update_security_group(group_id, *, description):
        provider.write("group:update", lambda: setattr(provider.groups[group_id], "description", description))

    def unlabel(server_id, keys):
        labels = getattr(provider.live[server_id], LABELS)
        provider.write("server:unlabel", lambda: [labels.pop(key) for key in keys])

    monkeypatch.setattr(gpu_resident_ssh, "_run", run)
    monkeypatch.setattr(disconnect, "_ask", ask_guest)
    monkeypatch.setattr(disconnect, "invalidate", AsyncMock())
    monkeypatch.setattr(provider, "update_security_group", update_security_group, raising=False)
    monkeypatch.setattr(provider, "delete_server_" + LABELS, unlabel, raising=False)
    monkeypatch.setattr(gpu_resident_expiry, "remove_default", AsyncMock())
    monkeypatch.setattr(gpu_resident_expiry, "is_default", lambda server: False)
    stopped = AsyncMock()
    monkeypatch.setattr(removal, "stop_schedule", stopped)
    return SimpleNamespace(env=env, factory=env.factory, guest=state, provider=provider, stopped=stopped)


LABELS = "meta" + "data"


async def public(cloud):
    """With a floating IP that people use, as most managed instances have."""
    provider = cloud.provider
    provider.router_gateway = PUBLIC
    (default,) = [item for item in provider.groups.values() if item.name == "default"]
    default.security_group_rules.append(provider.rule(low=22, protocol="tcp", remote_ip_prefix="0.0.0.0/0"))
    return await managed(cloud.env, vpn_only=False)


def nothing_deleted(cloud, server_id, disks):
    assert set(cloud.provider.live) == {server_id} and set(cloud.provider.disks) == disks
    assert not {"server:delete", "volume:label"} & set(cloud.provider.events)


async def test_a_managed_instance_becomes_an_ordinary_one(cloud):
    row = await public(cloud)
    provider = cloud.provider
    before = {item.id: item.floating_ip_address for item in provider.floating.values()}
    groups, disks = list(provider.only_port().security_group_ids), set(provider.disks)
    server = provider.live[row.instance_id]
    provider.events.clear()
    await ask(row)
    for minute in range(1, 4):
        await tick(start=later(minute))
    assert await read(cloud.env, row.resident_id) is None
    nothing_deleted(cloud, row.instance_id, disks)
    assert {item.id: item.floating_ip_address for item in provider.floating.values()} == before
    assert provider.only_port().security_group_ids == groups
    assert gpu_management.RESIDENT_KEY not in getattr(server, LABELS)
    # Its other labels stay, among them the schedule that never ends it.
    assert getattr(server, LABELS)["afterglow_usage_expires_at"].startswith("9999")
    assert cloud.stopped.await_args.args[0] == PROJECT and cloud.stopped.await_args.args[1] in disks
    gpu_resident._delete_trust.assert_awaited_with("trust-1")
    async with cloud.factory() as session:
        assert await session.scalar(select(func.count()).select_from(GpuResidentInstance)) == 0
    # No later pass finds anything to do.
    provider.events.clear()
    await tick(3, start=later(10))
    assert provider.events == []


async def test_a_private_instance_loses_only_afterglows_own_way_in(cloud):
    row = await managed(cloud.env)
    provider = cloud.provider
    private = provider.only_port().fixed_ips[0]["ip_address"]
    assert (await disconnect.preview(MANAGER, row.resident_id))["private_only"] is True
    await ask(row)
    for minute in range(1, 4):
        await tick(start=later(minute))
    assert await read(cloud.env, row.resident_id) is None
    nothing_deleted(cloud, row.instance_id, set(provider.disks))
    assert provider.floating == {}
    assert provider.listens(private, GATEWAY)  # Its network still reaches it.
    (group,) = [item for item in provider.groups.values() if row.resident_id in item.name]
    assert {rule["remote_ip_prefix"] for rule in group.security_group_rules if rule["direction"] == "ingress"} == {
        SUBNET_CIDR
    }
    assert not group.description.endswith("[afterglow-managed]")  # Or the page for orphans would offer to delete it.
    async with cloud.factory() as session:
        assert await session.get(GpuResidentVpn, row.resident_id) is None


async def test_the_cloud_part_can_be_interrupted_anywhere(cloud, monkeypatch):
    from tests.gpu_management_cloud import Crash

    row = await managed(cloud.env)
    provider = cloud.provider
    await ask(row)
    await tick(2, start=later(1))
    provider.events.clear()
    stored = await read(cloud.env, row.resident_id)
    assert stored is None or stored.status == "disconnecting"
    crashes = 0
    for before in (True, False):
        provider.crash_before = before
        for _ in range(12):
            if (stored := await read(cloud.env, row.resident_id)) is None:
                break
            provider.crash_at = len(provider.events)
            try:
                await disconnect.advance(stored, later(5))
            except Crash:
                crashes += 1
        provider.crash_at = None
        if await read(cloud.env, row.resident_id) is not None:
            await disconnect.advance(await read(cloud.env, row.resident_id), later(6))
    assert await read(cloud.env, row.resident_id) is None
    nothing_deleted(cloud, row.instance_id, set(provider.disks))


async def test_nobody_is_locked_out_of_an_instance(cloud):
    row = await public(cloud)
    cloud.guest.inspected = ["management delete -", "default ubuntu", "phase inspected"]
    shown = await disconnect.preview(MANAGER, row.resident_id)
    assert (shown["needs_key"], shown["login_user"]) == (True, "ubuntu")
    assert await refusal(ask(row)) == (409, "gpu_resident_disconnect_no_login")
    # The key is not enough by itself: the server has to say that somebody can log in, or it does not go on.
    cloud.guest.answers = [["management delete -", "phase cleaned"], CLEANED]
    await ask(row, ssh_public_key=KEY + " me@home")
    await tick(start=later(1))
    assert cloud.guest.starts()[0][-1] == KEY
    stored = await read(cloud.env, row.resident_id)
    assert stored.last_error_code == "gpu_resident_disconnect_no_login" and cloud.guest.finished == 0
    await tick(start=later(3))
    assert cloud.guest.finished == 1
    cloud.guest.inspected = ["management delete -", "phase inspected"]
    cloud.guest.finished = 0


async def test_an_instance_without_an_account_for_the_key_is_refused(cloud):
    row = await public(cloud)
    cloud.guest.inspected = ["management delete -", "phase inspected"]
    assert await refusal(ask(row, ssh_public_key=KEY)) == (409, "gpu_resident_disconnect_no_login_account")


async def test_an_instance_that_is_not_there_yet_cannot_be_disconnected(cloud):
    from tests.test_gpu_management import register

    resident_id = await register(cloud.env)
    row = await read(cloud.env, resident_id)
    assert (await disconnect.preview(MANAGER, resident_id))["blockers"] == ["not_created"]
    assert await refusal(ask(row)) == (409, "gpu_resident_disconnect_not_created")


async def test_an_instance_deleted_meanwhile_ends_the_management(cloud):
    row = await public(cloud)
    await ask(row)
    cloud.provider.finish_delete(row.instance_id)
    await tick(start=later(1))
    assert await read(cloud.env, row.resident_id) is None
    assert (await disconnect.status(MANAGER, row.resident_id))["server_missing"] is True


async def test_an_unreachable_instance_can_be_let_go_and_is_not_deleted(cloud):
    row = await public(cloud)
    port = cloud.provider.only_port()
    groups, port.security_group_ids = port.security_group_ids, []
    shown = await disconnect.preview(MANAGER, row.resident_id)
    assert (shown["reachable"], shown["can_abandon"], shown["needs_key"]) == (False, True, False)
    await disconnect.abandon(MANAGER, row.resident_id, disconnect.AbandonRequest(confirmation=row.name))
    port.security_group_ids = groups
    await tick(start=later(1))
    assert await read(cloud.env, row.resident_id) is None
    nothing_deleted(cloud, row.instance_id, set(cloud.provider.disks))
    assert cloud.guest.starts() == []


async def test_the_shared_volume_group_and_number_are_given_back(cloud, monkeypatch):
    from app.services import gpu_shared_volume_network as network

    row = await public(cloud)
    group = cloud.provider.add_group(network.NAME, description=network.DESCRIPTION)
    port = cloud.provider.only_port()
    kept = list(port.security_group_ids)
    port.security_group_ids = [*kept, group.id]
    await ask(row)
    for minute in range(1, 4):
        await tick(start=later(minute))
    assert await read(cloud.env, row.resident_id) is None
    assert port.security_group_ids == kept and group.id in cloud.provider.groups
    async with cloud.factory() as session:
        assert not await gpu_shared_volumes.busy(session, row.resident_id)


async def test_a_linked_instance_is_not_changed_in_the_cloud(cloud, monkeypatch):
    row = await public(cloud)
    async with cloud.factory() as session:
        stored = await session.get(GpuResidentInstance, row.resident_id)
        stored.management = "linked"
        await session.commit()
    monkeypatch.setattr(gpu_access, "linked_ssh_address", AsyncMock(return_value=row.floating_ip))
    cloud.provider.events.clear()
    labels = dict(getattr(cloud.provider.live[row.instance_id], LABELS))
    getattr(cloud.provider.live[row.instance_id], LABELS).pop(gpu_management.RESIDENT_KEY)
    await ask(row)
    for minute in range(1, 4):
        await tick(start=later(minute))
    assert await read(cloud.env, row.resident_id) is None
    assert cloud.provider.events == [] and cloud.stopped.await_count == 0
    labels.pop(gpu_management.RESIDENT_KEY)
    assert getattr(cloud.provider.live[row.instance_id], LABELS) == labels


# --- interface ------------------------------------------------------------------


def test_every_endpoint_asks_for_a_domain_manager():
    from app.api.compute.gpu_resident_leave import router

    calls = {
        route.path.rsplit("/", 1)[1]: {item.call for item in route.dependant.dependencies} for route in router.routes
    }
    assert set(calls) == {"disconnect", "status", "abandon", "delete"}
    assert all(require_domain_manager in found for found in calls.values())
    assert require_project_write in calls["delete"]


def test_what_the_server_prints_is_never_trusted():
    for hostile in (
        b"",
        b"disconnect 2\nphase cleaned\n",
        b"disconnect 1\n",
        b"disconnect 1\nphase cleaned\nremoved everything -\n",
        b"disconnect 1\nphase cleaned\nlogin <script>\n",
        b"disconnect 1\nphase cleaned\nkept home alice /home/a b\n",
        b"disconnect 1\nphase failed\n",
        b"disconnect 1\nphase cleaned\ncode failed\n",
        b"disconnect 1\nphase cleaned\n\xff\n",
        b"disconnect 1\nphase cleaned\n" + b"login a\n" * 600,
    ):
        with pytest.raises(guest.ReplyInvalid):
            guest.parse(hostile)


def test_an_external_server_can_never_be_deleted():
    kinds = {
        kind: gpu_resident_capabilities.capabilities(
            SimpleNamespace(management=kind, gpu_count=1, instance_request={"packages": True, "reboot_allowed": True})
        )["delete_instance"]
        for kind in ("managed", "linked", "external")
    }
    assert kinds == {"managed": True, "linked": False, "external": False}


async def test_the_delete_action_refuses_an_external_server(metal):
    row = await external(metal)
    body = removal.DeleteInstanceRequest(confirmation=row.name, delete_boot_disk=True, accept_local_disk=True)
    refused = await refusal(removal.delete(None, MANAGER, row.resident_id, body))
    assert refused == (409, gpu_resident_capabilities.UNSUPPORTED)
    assert (await read(metal.env, row.resident_id)).status == "ready"
    assert ALICE["is_domain_manager"] is False


@pytest.mark.parametrize("minutes", [-10, 65])
async def test_an_open_login_window_stands_in_the_way(metal, minutes):
    """Before and after the booked time the account is open although no GPU time is running."""
    row = await external(metal)
    await book(row)
    await tick(start=later(minutes) if minutes > 0 else NOW)
    async with metal.factory() as session:
        item = (
            await session.scalars(select(GpuReservation).where(GpuReservation.resident_id == row.resident_id))
        ).one()
        item.instance_id = row.instance_id or str(uuid4())
        item.resource_released_at = None
        if minutes > 0:
            item.status, code = "completed", "access_open"
            phase = {"phase": "post", "post_until": base._db_time(later(minutes + 10)).isoformat()}
        else:
            item.status, code = "scheduled", "bookings"
            phase = {"phase": "pre", "opened_at": base._db_time(NOW).isoformat()}
        item.instance_request = access_window.with_state(item, **phase)
        await session.commit()
    assert (await disconnect.preview(MANAGER, row.resident_id))["blockers"] == [code]
    assert await refusal(ask(row)) == (409, f"gpu_resident_disconnect_{code}")
    assert metal.guest.starts() == [] and (await read(metal.env, row.resident_id)).status == "ready"
