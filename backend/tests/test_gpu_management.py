"""Private-only residents through the real creation path, against a Neutron and Nova that keep their rules."""

import os
import shlex
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import Integer, MetaData, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import Settings, get_settings
from app.database import Base
from app.models.activity import ActivityLog
from app.models.db import (
    GpuBookingAccessWindow,
    GpuBookingQuota,
    GpuReservation,
    GpuReservationCapacityLock,
    GpuReservationDomainSettings,
    GpuResidentInstance,
    GpuResidentManagementKey,
)
from app.models.gpu_package_request import GpuPackageRepositoryAnalysis, GpuPackageRequest, GpuResidentPackageInventory
from app.models.gpu_reservations import CreateResidentReservationRequest, GpuResidentInstanceRequest, floor_to_step
from app.models.gpu_resident_package import GpuResidentPackageOperation
from app.models.gpu_resident_resize import GpuResidentResize
from app.models.gpu_resident_volume import GpuResidentVolume, GpuResidentVolumeLoan
from app.models.gpu_shared_volume import GpuSharedVolume, GpuSharedVolumeMember, GpuSharedVolumeNode
from app.models.gpu_vpn import GpuResidentVpn, GpuVpnGateway, GpuVpnProfile
from app.services import (
    domain_scope,
    flavor_eligibility,
    gpu_resident,
    gpu_resident_removal,
    gpu_resident_ssh,
    gpu_vpn,
    instance_orchestration,
    neutron,
    nova,
)
from app.services import gpu_reservations as base
from app.services import gpu_resident_resize_native as resize_native
from tests.gpu_management_cloud import (
    CONTROLLER,
    GATEWAY,
    LAB,
    LAB_USER,
    PROJECT,
    PUBLIC,
    SUBNET_CIDR,
    TENANT,
    Cloud,
    Crash,
)

DOMAIN = "domain-1"
NOW = floor_to_step(datetime.now(UTC))
MANAGER = {
    "project_id": PROJECT,
    "domain_id": DOMAIN,
    "user_id": "manager",
    "username": "manager",
    "is_domain_manager": True,
}
KEY = "ssh-ed25519 " + "A" * 68


TABLES = [
    model.__table__
    for model in (
        GpuBookingAccessWindow,
        GpuBookingQuota,
        GpuReservationCapacityLock,
        GpuReservation,
        GpuResidentInstance,
        GpuResidentVolume,
        GpuResidentVolumeLoan,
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
    )
]


@pytest_asyncio.fixture
async def env(tmp_path, monkeypatch, request):
    live = request.node.get_closest_marker("db") is not None
    url = os.environ.get("AFTERGLOW_TEST_DATABASE_URL") if live else f"sqlite+aiosqlite:///{tmp_path / 'gpu.sqlite'}"
    if not url:
        pytest.skip("AFTERGLOW_TEST_DATABASE_URL is not set")
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        if live:
            await conn.run_sync(Base.metadata.drop_all, tables=TABLES)
        await conn.run_sync(Base.metadata.create_all, tables=TABLES)
        audit = ActivityLog.__table__.to_metadata(MetaData())
        if live:
            await conn.run_sync(audit.drop, checkfirst=True)
        else:
            audit.c.id.type = Integer()  # SQLite autoincrements only an INTEGER key.
        await conn.run_sync(audit.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(base, "get_session_factory", lambda: factory)
    monkeypatch.setattr(base, "is_db_available", lambda: True)
    if not live:
        monkeypatch.setattr(base, "_lock_profiles", AsyncMock())  # Its upsert is MySQL syntax.
    monkeypatch.setattr(base, "_verify_project_writer", AsyncMock(return_value={"roles": ["member"]}))
    monkeypatch.setattr(base, "_verify_project_domain", AsyncMock())
    monkeypatch.setattr(base, "_clock", lambda value=None: value or NOW)
    monkeypatch.setattr(gpu_resident_ssh.k3s_crypto, "_get_key", lambda: bytes(32))
    monkeypatch.setattr(
        domain_scope, "principal_is_domain_manager", AsyncMock(side_effect=lambda who, **_: who["is_domain_manager"])
    )
    values = {
        "reservation_vpn_management_network_id": LAB,
        "reservation_vpn_management_source_cidrs": f"{CONTROLLER}/32",
        "monitoring_scrape_cidr": "",
    }
    for key, value in values.items():
        monkeypatch.setitem(get_settings().__dict__, key, value)

    cloud = Cloud()
    env = SimpleNamespace(cloud=cloud, factory=factory, monkeypatch=monkeypatch, booted=True, ssh=[])

    @asynccontextmanager
    async def connection(row):
        yield cloud

    @asynccontextmanager
    async def operator():
        yield object()

    @asynccontextmanager
    async def graph_lock(_operator):
        yield SimpleNamespace(assert_owned=AsyncMock())

    monkeypatch.setattr(gpu_resident, "_resident_connection", connection)
    monkeypatch.setattr(gpu_resident.compute_pools, "_operator", operator)
    monkeypatch.setattr(gpu_resident.identity_roles, "_graph_lock", graph_lock)
    monkeypatch.setattr(gpu_resident, "_create_trust", AsyncMock(return_value="trust-1"))
    monkeypatch.setattr(gpu_resident, "_delete_trust", AsyncMock())
    monkeypatch.setattr(gpu_vpn, "require_usable", AsyncMock())
    monkeypatch.setattr(gpu_vpn, "supports_policy", AsyncMock(return_value=True))
    monkeypatch.setattr(gpu_resident, "_vpn_tick", AsyncMock(return_value=0))
    profile = (None, SimpleNamespace(id="flavor-1"), {"name": "h100"}, "CUSTOM_GPU", 1, "a" * 64, 2, 2)
    monkeypatch.setattr(base, "_profile_for_flavor", AsyncMock(return_value=profile))
    # Only the admission around the creation is replaced; the creation itself runs as in production.
    monkeypatch.setattr(flavor_eligibility, "require_flavor_eligible", AsyncMock())
    monkeypatch.setattr(flavor_eligibility, "release_admission", AsyncMock())
    monkeypatch.setattr(
        flavor_eligibility, "admit_flavor", AsyncMock(return_value=SimpleNamespace(gpu_requested={"CUSTOM_GPU": 1}))
    )
    monkeypatch.setattr(instance_orchestration, "resolve_availability_zones", AsyncMock(return_value=("nova", "nova")))
    monkeypatch.setattr(nova, "find_project_flavor", lambda *_, **__: SimpleNamespace(id="flavor-1", extra_specs={}))

    async def run(resident, address, command, *, stdin="", return_status=False, limit=12, capture=0):
        if not env.booted or not cloud.listens(address, CONTROLLER):
            raise gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
        env.ssh.append((address, command))
        if capture and " bash resolve " in command[-300:]:
            return 0, f"account {shlex.split(command)[7]}\n".encode()
        if capture and " bash revoke" in command[-300:]:  # The verified end report releases the allocation.
            report = b'end {"clean":true,"found":[],"cleared":[],"remaining":[],"remaining_count":0,"issues":[]}\n'
            return 0, report
        return 0 if return_status else "ssh-ed25519 HOSTKEY"

    monkeypatch.setattr(gpu_resident_ssh, "_run", run)
    async with factory() as session:
        session.add(GpuReservationDomainSettings(domain_id=DOMAIN, mode="resident"))
        await session.commit()
    yield env
    if live:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all, tables=TABLES)
    await engine.dispose()


async def register(env, **fields):
    values = {"name": "Lane", "image_id": "image-1", "flavor_id": "flavor-1", "network_id": TENANT, "vpn_only": True}
    request = GpuResidentInstanceRequest(**{**values, **fields})
    return (await gpu_resident.add_resident(env.cloud, MANAGER, request))["resident_id"]


async def tick(times=1, *, start=NOW):
    for index in range(times):
        await gpu_resident.resident_tick(now=start + timedelta(minutes=index))
        await gpu_resident.access_tick(now=start + timedelta(minutes=index))
        await gpu_resident.resident_work_tick(now=start + timedelta(minutes=index))


async def read(env, resident_id):
    async with env.factory() as session:
        return await session.get(GpuResidentInstance, resident_id)


async def ready(env, **fields):
    resident_id = await register(env, **fields)
    await tick(2)
    row = await read(env, resident_id)
    assert (row.status, row.last_error_code) == ("ready", None)
    return row


def own_groups(cloud, resident_id):
    return [item for item in cloud.groups.values() if resident_id in item.name]


def group_names(cloud):
    return sorted(item.name for item in cloud.groups.values())


def default_group(cloud):
    return next(item for item in cloud.groups.values() if item.name == "default")


def ingress(cloud, resident_id):
    (group,) = own_groups(cloud, resident_id)
    return {
        (rule["port_range_min"], rule["port_range_max"], rule["remote_ip_prefix"])
        for rule in group.security_group_rules
        if rule["direction"] == "ingress"
    }


def anyone(cloud):
    return cloud.rule(low=22, protocol="tcp", remote_ip_prefix="0.0.0.0/0")


async def test_a_private_instance_is_ready_without_a_route_and_reachable_only_through_the_gateway(env):
    row = await ready(env)
    cloud = env.cloud
    private = cloud.only_port().fixed_ips[0]["ip_address"]
    (floating,) = cloud.floating.values()
    assert (floating.floating_network_id, row.floating_ip) == (LAB, floating.floating_ip_address)
    assert ingress(cloud, row.resident_id) == {(22, 22, f"{CONTROLLER}/32"), (22, 22, SUBNET_CIDR)}

    assert cloud.listens(private, GATEWAY)
    assert cloud.listens(floating.floating_ip_address, CONTROLLER)
    for source in (LAB_USER, "8.8.8.8"):
        assert not cloud.listens(floating.floating_ip_address, source)

    # Nothing people see offers the management address.
    settings = await gpu_resident.get_settings(MANAGER)
    overview = await gpu_vpn.overview(MANAGER)
    assert settings["resident_instances"][0]["floating_ip"] == private
    assert settings["resident_instances"][0]["private_only"] is True
    assert overview["residents"][0]["address"] == private
    assert overview["private_only_available"] is True
    assert floating.floating_ip_address not in f"{settings}{overview}"
    (listed,) = neutron.list_floating_ips(cloud, PROJECT)
    assert listed.management_only is True


async def test_instance_views_leave_out_the_management_address_only(env):
    row = await ready(env)
    env.cloud.live[row.instance_id].addresses = {
        "default": [
            {"addr": "192.168.0.20", "OS-EXT-IPS:type": "fixed"},
            {"addr": row.floating_ip, "OS-EXT-IPS:type": "floating"},
            {"addr": "117.16.137.77", "OS-EXT-IPS:type": "floating"},
        ]
    }
    instance = nova.get_server(env.cloud, row.instance_id)
    # An address that someone assigned on purpose stays visible.
    assert [item.addr for item in instance.ip_addresses] == ["192.168.0.20", "117.16.137.77"]
    assert row.floating_ip not in str(instance.model_dump())


async def test_a_booking_shows_the_private_address_while_afterglow_uses_its_own(env):
    row = await ready(env)
    private = env.cloud.only_port().fixed_ips[0]["ip_address"]
    booking = await gpu_resident.create_resident_reservation(
        env.cloud,
        {**MANAGER, "user_id": "alice", "username": "alice"},
        CreateResidentReservationRequest(
            resident_id=row.resident_id, starts_at=NOW, ends_at=NOW + timedelta(hours=2), ssh_public_key=KEY
        ),
    )
    assert (booking["access"]["user"], booking["access"]["command"]) == (None, None)
    assert booking["access"]["host"] == private
    await tick()
    async with env.factory() as session:
        stored = await session.scalar(select(GpuReservation))
    assert (stored.status, stored.floating_ip, stored.fixed_ip) == ("active", private, private)
    assert gpu_resident.base._access_dto(stored)["command"] == f"ssh alice@{private}"
    assert {address for address, _ in env.ssh} == {row.floating_ip}
    await tick(start=NOW + timedelta(hours=3))
    async with env.factory() as session:
        stored = await session.scalar(select(GpuReservation))
    assert stored.resource_released_at is not None
    assert env.ssh[-1][0] == row.floating_ip and "revoke" in env.ssh[-1][1]


@pytest.mark.db
async def test_the_whole_life_of_a_private_instance_with_the_locks_of_mariadb(env):
    row = await ready(env)
    private = env.cloud.only_port().fixed_ips[0]["ip_address"]
    booking = CreateResidentReservationRequest(
        resident_id=row.resident_id, starts_at=NOW, ends_at=NOW + timedelta(hours=2), ssh_public_key=KEY
    )
    alice = {**MANAGER, "user_id": "alice", "username": "alice"}
    created = await gpu_resident.create_resident_reservation(env.cloud, alice, booking)
    assert created["access"]["host"] == private
    await tick()
    async with env.factory() as session:
        stored = await session.scalar(select(GpuReservation))
    assert (stored.status, stored.floating_ip) == ("active", private)
    await tick(start=NOW + timedelta(hours=3))
    await gpu_resident.remove_resident(MANAGER, row.resident_id)
    await tick(2, start=NOW + timedelta(hours=3))
    assert await read(env, row.resident_id) is None
    assert (env.cloud.live, env.cloud.floating, group_names(env.cloud)) == ({}, {}, ["default"])


async def test_the_managers_ports_open_for_the_gateway_only(env):
    row = await ready(env)
    private = env.cloud.only_port().fixed_ips[0]["ip_address"]
    await gpu_vpn.update_resident(MANAGER, row.resident_id, False, [8888])
    await tick()
    assert env.cloud.listens(private, GATEWAY, 8888)
    assert not env.cloud.listens(row.floating_ip, CONTROLLER, 8888)
    await gpu_vpn.update_resident(MANAGER, row.resident_id, False, [])
    env.monkeypatch.setitem(get_settings().__dict__, "reservation_vpn_management_source_cidrs", "172.30.0.12/32")
    await tick()
    assert ingress(env.cloud, row.resident_id) == {(22, 22, "172.30.0.12/32"), (22, 22, SUBNET_CIDR)}


async def test_a_steady_instance_causes_no_writes(env):
    await ready(env)
    env.cloud.events.clear()
    await tick(3)
    assert env.cloud.events == []


# --- refusals -----------------------------------------------------------------


@pytest.mark.parametrize(
    "missing", ["reservation_vpn_management_network_id", "reservation_vpn_management_source_cidrs"]
)
async def test_registration_needs_an_explicit_management_network_and_sources(env, missing):
    env.monkeypatch.setitem(get_settings().__dict__, missing, "")
    with pytest.raises(HTTPException, match="gpu_vpn_management_unconfigured") as caught:
        await register(env)
    assert caught.value.status_code == 409
    assert (await gpu_vpn.overview(MANAGER))["private_only_available"] is False
    assert env.cloud.events == []


@pytest.mark.parametrize(
    ("fault", "status", "code"),
    [
        ("router", 409, "gpu_vpn_management_network_unrouted"),
        ("external", 422, "gpu_vpn_private_network_required"),
        ("lab", 422, "gpu_vpn_security_group_open"),
        ("any-protocol", 422, "gpu_vpn_security_group_open"),
        ("ipv6", 422, "gpu_vpn_security_group_open"),
        ("address-group", 422, "gpu_vpn_security_group_open"),
    ],
)
async def test_registration_refuses_what_could_not_work_or_would_bypass_the_vpn(env, fault, status, code):
    cloud, fields = env.cloud, {}
    if fault == "router":
        cloud.router_gateway = PUBLIC
    elif fault == "external":
        fields["network_id"] = LAB
    else:
        rule = {
            "lab": cloud.rule(low=1, high=1024, protocol="tcp", remote_ip_prefix="172.30.0.0/16"),
            "any-protocol": cloud.rule(),
            "ipv6": cloud.rule(low=22, protocol="tcp", ethertype="IPv6", remote_ip_prefix="::/0"),
            "address-group": cloud.rule(low=22, protocol="tcp", remote_address_group_id="everyone"),
        }[fault]
        fields["security_groups"] = [cloud.add_group("mine", ingress=[rule]).id]
    with pytest.raises(HTTPException, match=code) as caught:
        await register(env, **fields)
    assert caught.value.status_code == status
    assert cloud.events == []


async def test_other_groups_are_kept_and_an_opened_default_group_is_not_applied(env):
    cloud = env.cloud
    web = cloud.add_group("web", ingress=[cloud.rule(low=443, protocol="tcp", remote_ip_prefix="0.0.0.0/0")])
    default_group(cloud).security_group_rules.append(anyone(cloud))
    # With monitoring on, the creation adds the default group by itself.
    env.monkeypatch.setitem(get_settings().__dict__, "monitoring_auto_sg_enabled", True)
    env.monkeypatch.setitem(get_settings().__dict__, "monitoring_scrape_cidr", "10.9.0.0/24")
    row = await ready(env, security_groups=["web"])
    applied = cloud.only_port().security_group_ids
    assert web.id in applied and default_group(cloud).id not in applied and len(applied) == 4
    assert not cloud.listens(row.floating_ip, LAB_USER)


async def test_a_group_opened_later_is_named_and_left_to_the_manager(env):
    cloud = env.cloud
    mine = cloud.add_group("mine")
    row = await ready(env, security_groups=["mine"])
    mine.security_group_rules.append(anyone(cloud))
    await tick()
    stored = await read(env, row.resident_id)
    assert (stored.status, stored.last_error_code) == ("starting", "gpu_vpn_security_group_open")
    # Ended bookings are still withdrawn through the address.
    assert mine.id in cloud.only_port().security_group_ids and stored.floating_ip == row.floating_ip
    mine.security_group_rules.pop()
    await tick()
    assert (await read(env, row.resident_id)).status == "ready"


async def test_a_group_opened_before_the_creation_stops_it_without_a_server(env):
    mine = env.cloud.add_group("mine")
    resident_id = await register(env, security_groups=["mine"])
    mine.security_group_rules.append(anyone(env.cloud))
    await tick()
    row = await read(env, resident_id)
    assert (row.status, row.last_error_code) == ("pending", "gpu_vpn_security_group_open")
    assert env.cloud.events == []


async def test_a_network_that_loses_its_route_is_named(env):
    resident_id = await register(env)
    env.cloud.router_gateway = PUBLIC
    await tick(3)
    row = await read(env, resident_id)
    assert (row.status, row.last_error_code) == ("starting", "gpu_vpn_management_network_unrouted")
    assert env.cloud.floating == {}
    env.cloud.router_gateway = LAB
    await tick()
    assert (await read(env, resident_id)).status == "ready"


async def test_an_unreachable_management_address_is_named(env):
    env.booted = False
    resident_id = await register(env)
    await tick(2)
    assert (await read(env, resident_id)).last_error_code == "gpu_resident_management_address_unreachable"


# --- crash and retry ----------------------------------------------------------


async def settle(env, resident_id):
    """Run until ready; a creation is repeated only after its outcome has had time to appear."""
    for index in range(1, 40):
        await gpu_resident.resident_tick(now=NOW + timedelta(minutes=index))
        await gpu_resident.access_tick(now=NOW + timedelta(minutes=index))
        await gpu_resident.resident_work_tick(now=NOW + timedelta(minutes=index))
        if (await read(env, resident_id)).status == "ready":
            return
    raise AssertionError((await read(env, resident_id)).last_error_code)


def assert_single(env, resident_id):
    cloud = env.cloud
    assert len(cloud.live) == len(cloud.floating) == len(own_groups(cloud, resident_id)) == 1
    (floating,) = cloud.floating.values()
    assert floating.port_id == cloud.only_port().id


CREATION = ["group:create", "rule:create", "server:create", "rule:create", "fip:create", "server:label"]


@pytest.mark.parametrize("before", [True, False])
@pytest.mark.parametrize("index", range(len(CREATION)))
async def test_a_crash_at_any_write_leaves_one_address_and_one_group(env, index, before):
    resident_id = await register(env)
    env.cloud.crash_at, env.cloud.crash_before = index, before
    with pytest.raises(Crash):
        await tick(2)
    assert env.cloud.events == CREATION[: index + 1]
    env.cloud.crash_at = None
    await settle(env, resident_id)
    assert_single(env, resident_id)


@pytest.mark.parametrize("write", sorted(set(CREATION)))
async def test_a_lost_answer_leaves_one_address_and_one_group(env, write):
    resident_id = await register(env)
    env.cloud.lose_reply = write
    await settle(env, resident_id)
    assert env.cloud.lose_reply is None
    assert_single(env, resident_id)


async def test_duplicates_from_a_late_request_are_removed(env):
    row = await ready(env)
    cloud = env.cloud
    (kept,) = cloud.floating.values()
    cloud.add_floating(LAB, description=kept.description)
    (group,) = own_groups(cloud, row.resident_id)
    cloud.add_group(group.name, description=group.description)
    await tick()
    assert_single(env, row.resident_id)
    assert (await read(env, row.resident_id)).floating_ip == kept.floating_ip_address


async def test_a_released_address_is_replaced(env):
    row = await ready(env)
    env.cloud.floating.clear()
    await tick()
    assert_single(env, row.resident_id)
    assert (await read(env, row.resident_id)).status == "ready"


# --- removal ------------------------------------------------------------------


async def test_removal_deletes_only_what_afterglow_created(env):
    cloud = env.cloud
    cloud.add_group("web")
    row = await ready(env, security_groups=["web"])
    (disk,) = cloud.disks
    other = cloud.add_floating(PUBLIC)
    cloud.slow_delete = True
    await gpu_resident.remove_resident(MANAGER, row.resident_id)
    await tick(2)
    # Neutron refuses to delete a group while the server's port still uses it, so the row waits for Nova.
    assert (await read(env, row.resident_id)).status == "removing"
    assert set(cloud.floating) == {other.id}
    cloud.finish_delete(row.instance_id)
    await tick()
    assert await read(env, row.resident_id) is None
    assert group_names(cloud) == ["default", "web"]
    assert set(cloud.disks) == {disk} and "-boot-removed-" in cloud.disks[disk].name
    assert cloud.labels[disk]["afterglow_former_resident_id"] == row.resident_id


async def test_a_private_instance_can_be_removed_together_with_its_disk(env):
    row = await ready(env)
    (disk,) = env.cloud.disks
    request = gpu_resident_removal.RemoveResidentRequest(
        delete_boot_disk=True, confirmation=row.name, boot_volume_id=disk
    )
    await gpu_resident.remove_resident(MANAGER, row.resident_id, request)
    await tick(2)
    assert await read(env, row.resident_id) is None
    assert (env.cloud.disks, env.cloud.floating, group_names(env.cloud)) == ({}, {}, ["default"])


async def test_removal_survives_a_crash_at_any_write(env):
    row = await ready(env)
    env.cloud.events.clear()
    await gpu_resident.remove_resident(MANAGER, row.resident_id)
    for before in (False, True, False):
        env.cloud.crash_at, env.cloud.crash_before = len(env.cloud.events), before
        with pytest.raises(Crash):
            await tick(2)
    env.cloud.crash_at = None
    await tick(2)
    assert await read(env, row.resident_id) is None
    assert (env.cloud.live, env.cloud.floating, group_names(env.cloud)) == ({}, {}, ["default"])
    assert len(env.cloud.disks) == 1


async def test_removal_finds_a_server_whose_creation_was_never_confirmed(env):
    resident_id = await register(env)
    env.cloud.crash_at = CREATION.index("server:create")
    with pytest.raises(Crash):
        await tick()
    env.cloud.crash_at = None
    assert (await read(env, resident_id)).instance_id is None and env.cloud.live
    (disk,) = env.cloud.disks
    env.cloud.goes_with_server.add(disk)  # Its disk is protected although nothing was recorded about it.
    env.monkeypatch.setattr(
        nova, "update_volume_attachment_delete_flag", lambda conn, server, volume, flag: conn.goes_with_server.clear()
    )
    await gpu_resident.remove_resident(MANAGER, resident_id)
    await tick(2)
    assert await read(env, resident_id) is None
    assert (env.cloud.live, group_names(env.cloud)) == ({}, ["default"])
    assert "-boot-removed-" in env.cloud.disks[disk].name


async def test_a_group_that_another_instance_uses_is_named_and_left(env):
    row = await ready(env)
    (group,) = own_groups(env.cloud, row.resident_id)
    other = SimpleNamespace(id="port-other", device_id="other", fixed_ips=[], security_group_ids=[group.id])
    env.cloud.port_rows[other.id] = other
    await gpu_resident.remove_resident(MANAGER, row.resident_id)
    await tick(2)
    stored = await read(env, row.resident_id)
    assert (stored.status, stored.last_error_code) == ("removing", "gpu_resident_security_group_in_use")
    other.security_group_ids = []
    await tick()
    assert await read(env, row.resident_id) is None


# --- instances registered by an earlier release ----------------------------------


async def stuck(env, network_id=LAB):
    """What 1.58.8 left behind: a floating IP nobody recorded, the default group and no way in."""
    cloud = env.cloud
    resident_id = str(uuid4())
    body = {"name": "lane", "flavorRef": "flavor-1", "networks": [{"uuid": TENANT}]}
    body["metadata"] = {"afterglow_gpu_resident_id": resident_id}
    server = cloud.create_server(**body)
    port = cloud.only_port()
    cloud.router_gateway = network_id
    floating = cloud.add_floating(network_id, port_id=port.id, after=2)
    private = port.fixed_ips[0]["ip_address"]
    async with env.factory() as session:
        row = GpuResidentInstance(
            resident_id=resident_id,
            domain_id=DOMAIN,
            project_id=PROJECT,
            created_by="manager",
            name="Lane",
            gpu_profile="h100",
            resource_class="CUSTOM_GPU",
            gpu_count=1,
            profile_fingerprint="a" * 64,
            instance_request={"flavor_id": "flavor-1", "name": "Lane", "network_id": TENANT},
            status="starting",
            last_error_code="gpu_resident_private_address_unreachable",
            instance_id=server.id,
            management="managed",
            ssh_user=gpu_resident_ssh.management_account(DOMAIN),
            floating_ip=private,
            fixed_ip=private,
            trust_id="trust-1",
        )
        session.add(row)
        await session.flush()
        session.add(gpu_vpn.new_settings(row, NOW, private_only=True, network_id=TENANT, address=private))
        await session.commit()
    cloud.events.clear()
    return resident_id, floating


async def test_a_stuck_instance_recovers_with_the_address_it_already_has(env):
    resident_id, floating = await stuck(env)
    await tick()
    row = await read(env, resident_id)
    assert (row.status, row.floating_ip) == ("ready", floating.floating_ip_address)
    assert_single(env, resident_id)
    assert "fip:create" not in env.cloud.events
    await gpu_resident.remove_resident(MANAGER, resident_id)
    await tick(2)
    assert await read(env, resident_id) is None and env.cloud.floating == {}


@pytest.mark.parametrize("network_id", [LAB, PUBLIC])
async def test_a_stuck_instance_can_be_removed_without_a_leftover_address(env, network_id):
    resident_id, _ = await stuck(env, network_id)
    kept = env.cloud.add_floating(PUBLIC)
    await gpu_resident.remove_resident(MANAGER, resident_id)
    await tick(2)
    assert await read(env, resident_id) is None
    assert (env.cloud.live, set(env.cloud.floating)) == ({}, {kept.id})


async def test_a_leftover_on_the_other_external_network_is_released(env):
    resident_id, _ = await stuck(env, PUBLIC)
    await tick()
    assert (await read(env, resident_id)).last_error_code == "gpu_vpn_management_network_unrouted"
    assert env.cloud.floating == {}


async def test_an_address_someone_assigned_is_used_but_never_deleted(env):
    resident_id, _ = await stuck(env)
    env.cloud.floating.clear()
    chosen = env.cloud.add_floating(LAB, port_id=env.cloud.only_port().id, after=3600)
    await tick()
    row = await read(env, resident_id)
    assert (row.status, row.floating_ip) == ("ready", chosen.floating_ip_address)
    await gpu_resident.remove_resident(MANAGER, resident_id)
    await tick(2)
    assert await read(env, resident_id) is None
    assert set(env.cloud.floating) == {chosen.id}


async def test_without_a_management_network_an_existing_instance_says_so(env):
    resident_id, _ = await stuck(env)
    env.monkeypatch.setitem(get_settings().__dict__, "reservation_vpn_management_network_id", "")
    await tick()
    row = await read(env, resident_id)
    assert (row.status, row.last_error_code) == ("starting", "gpu_vpn_management_unconfigured")
    assert env.cloud.events == []


# --- resize -------------------------------------------------------------------


async def test_a_resize_keeps_the_management_address_and_the_group(env):
    row = await ready(env)
    cloud = env.cloud
    port, server = cloud.only_port(), cloud.live[row.instance_id]
    facts = {"old_server": server.id, "ports": [resize_native._port_facts(cloud, row, port)]}
    labels = resize_native._labels(server)
    before = (dict(cloud.groups), dict(cloud.floating), list(port.security_group_ids))
    # A resize moves this port to a new server that gets the recorded labels.
    cloud.update_port(port.id, device_id="", device_owner="")
    del cloud.live[server.id]
    resize_native.ports(cloud, row, facts, "")
    server.id, server.metadata = "server-new", labels
    cloud.live[server.id] = server
    cloud.update_port(port.id, device_id=server.id, device_owner="compute:nova")
    resize_native.ports(cloud, row, facts, server.id)
    async with env.factory() as session:
        stored = await session.get(GpuResidentInstance, row.resident_id)
        stored.instance_id, stored.status = server.id, "starting"
        await session.commit()
    cloud.events.clear()
    await tick()
    after = await read(env, row.resident_id)
    assert (after.status, after.floating_ip) == ("ready", row.floating_ip)
    assert (cloud.groups, cloud.floating, port.security_group_ids) == before
    assert cloud.events == []


# --- ordinary residents -----------------------------------------------------------


async def test_an_ordinary_managed_instance_is_created_and_removed_as_before(env):
    cloud = env.cloud
    cloud.router_gateway = PUBLIC
    default_group(cloud).security_group_rules.append(anyone(cloud))
    row = await ready(env, vpn_only=False)
    (floating,) = cloud.floating.values()
    assert (row.floating_ip, floating.floating_network_id, floating.description) == (
        floating.floating_ip_address,
        PUBLIC,
        "",
    )
    assert cloud.events == ["server:create", "fip:create", "fip:update"]
    assert group_names(cloud) == ["default"]
    assert cloud.only_port().security_group_ids == [default_group(cloud).id]
    assert (await gpu_resident.get_settings(MANAGER))["resident_instances"][0]["floating_ip"] == row.floating_ip
    await gpu_resident.remove_resident(MANAGER, row.resident_id)
    await tick()
    assert await read(env, row.resident_id) is None
    assert cloud.events[3:] == ["fip:delete", "server:delete", "volume:label"]


async def test_a_closed_ssh_port_is_named_and_not_opened(env):
    cloud = env.cloud
    cloud.router_gateway = PUBLIC
    resident_id = await register(env, vpn_only=False)
    await tick(2)
    row = await read(env, resident_id)
    assert (row.status, row.last_error_code) == ("starting", "gpu_resident_ssh_port_closed")
    assert not {"group:create", "rule:create", "port:update"} & set(cloud.events)
    # An open port with a guest that is still booting is a different matter.
    default_group(cloud).security_group_rules.append(anyone(cloud))
    env.booted = False
    await tick()
    assert (await read(env, resident_id)).last_error_code == gpu_resident_ssh.UNAVAILABLE
    env.booted = True
    await tick()
    assert (await read(env, resident_id)).status == "ready"


# --- configuration --------------------------------------------------------------


def test_management_sources_are_explicit_canonical_ipv4_networks():
    def settings(network, sources):
        return Settings(reservation_vpn_management_network_id=network, reservation_vpn_management_source_cidrs=sources)

    assert settings("", "").reservation_vpn_management_sources == ()
    assert settings(" net-1 ", "172.30.0.12, 172.30.0.11/32").reservation_vpn_management_sources == (
        "172.30.0.11/32",
        "172.30.0.12/32",
    )
    for network, sources in (("net 1", ""), ("a,b", ""), ("", "0.0.0.0/0"), ("", "::1"), ("", "172.30.0.1/16")):
        with pytest.raises(ValueError):
            settings(network, sources)


@pytest.fixture(autouse=True)
def _any_minute(monkeypatch):
    """These bookings start "now"; the quarter-hour grid is tested in test_gpu_reservation_quarter_hour."""
    from app.services import gpu_reservations

    monkeypatch.setattr(gpu_reservations, "require_step", lambda *_: None)
