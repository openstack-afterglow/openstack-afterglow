"""Booking a high-performance system without a GPU: what it holds, and that no CPU or memory is promised twice."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.models.compute import FlavorInfo
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_reservations import (
    CreateGpuReservationRequest,
    CreateResidentReservationRequest,
    ExtendGpuReservationRequest,
    GpuResidentInstanceRequest,
    UpdateGpuReservationRequest,
)
from app.services import (
    compute_pools,
    gpu_access,
    gpu_resident,
    gpu_resident_capabilities,
    high_performance,
    identity_roles,
    nova,
    reservation_compute,
)
from app.services import gpu_reservation_extension as extension
from app.services import gpu_reservations as base
from tests import test_gpu_resident as resident_tests
from tests.test_gpu_resident import DOMAIN, ED25519, PROJECT, TOKEN, USER, _seed_mode

pytestmark = pytest.mark.asyncio
REQUIRE_LEAD = base.require_lead
store = resident_tests.store
HOUR = timedelta(hours=1)
GPU = "CUSTOM_PCI_10DE_2330"
PROFILE = {
    "name": "h100",
    "enabled": True,
    "resource_class": GPU,
    "extra_specs": {"pci_passthrough:alias": "h100:1"},
    "resource_requirements": {GPU: 1},
    "alias_resource_classes": {"h100": GPU},
}
ALIAS = {
    "name": "h100",
    "resource_class": GPU,
    "is_gpu": True,
    "classification_verified": True,
    "profile_name": "h100",
}
OTHER = {**TOKEN, "user_id": "user-2", "username": "bob", "project_id": "project-2"}
NOT_BOOKABLE = (422, "gpu_reservation_requires_one_approved_gpu_profile")
DOMAIN_FULL = (409, "gpu_reservation_domain_window_full")
PROJECT_FULL = (409, "gpu_reservation_project_window_full")


def _flavor(fid, vcpus, ram_gib, **specs):
    return FlavorInfo(id=fid, name=fid, vcpus=vcpus, ram=ram_gib * 1024, disk=20, extra_specs=specs)


FLAVORS = [
    _flavor("cpu16", 16, 64),
    _flavor("cpu12", 12, 33),
    _flavor("edge", 12, 32),
    _flavor("gpu8", 8, 32, **{"pci_passthrough:alias": "h100:1"}),
]


def entry(limit=-1, in_use=0):
    return {"limit": limit, "in_use": in_use}


@pytest.fixture
def cloud(monkeypatch):
    """A domain with 32 vCPU, 256 GiB and two GPUs, projects without a quota, and no servers."""
    snapshot = {
        "state": "active",
        "enabled": True,
        "policy_ready": True,
        "domain_id": DOMAIN,
        "gpu_profiles": [PROFILE],
        "limits": {"CPU": 32, "MEMORY_MB": 256 * 1024, GPU: 2},
        "project_limits": {},
        "usage": {"CPU": 0, "MEMORY_MB": 0, GPU: 0},
        "project_usage": {},
        "_resource_kinds": {GPU: "gpu"},
        "_pci_aliases": [ALIAS],
        "_aliases": [ALIAS],
    }
    state = SimpleNamespace(pool=snapshot, quota={"cores": entry(), "ram": entry()}, servers=[], flavors=list(FLAVORS))
    operator = SimpleNamespace(
        compute=SimpleNamespace(
            servers=lambda **query: [item for item in state.servers if item["project_id"] == query["project_id"]],
            get_flavor=lambda flavor_id: next(item for item in state.flavors if item.id == flavor_id),
        )
    )

    @asynccontextmanager
    async def connect():
        yield operator

    @asynccontextmanager
    async def graph_lock(_):
        yield SimpleNamespace(assert_owned=AsyncMock())

    async def direct(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(compute_pools, "_operator", connect)
    monkeypatch.setattr(identity_roles, "_graph_lock", graph_lock)
    monkeypatch.setattr(
        compute_pools, "project_pool_snapshot", AsyncMock(side_effect=lambda *_: {**state.pool, "project_id": PROJECT})
    )
    monkeypatch.setattr(nova, "list_flavors", lambda *_: state.flavors)
    monkeypatch.setattr(nova, "get_project_quota", lambda *_, **__: state.quota)
    monkeypatch.setattr(base, "run_native", direct)
    monkeypatch.setattr(reservation_compute, "run_native", direct)
    monkeypatch.setattr(gpu_access, "resolve_public_key", AsyncMock(return_value=ED25519))
    monkeypatch.setattr(high_performance, "load_policy", AsyncMock(return_value=high_performance.DEFAULT))
    # These tests are about capacity and book from now on; the lead time has its own test below.
    monkeypatch.setattr(base, "require_lead", lambda *_: None)
    # They also count in hours from now; the 5-minute grid is tested in test_gpu_reservation_step.
    monkeypatch.setattr(base, "require_step", lambda *_: None)
    monkeypatch.setattr(extension, "on_step", lambda _: True)
    return state


def later(hours):
    """On whole seconds, as bookings are stored."""
    return datetime.fromtimestamp(int(datetime.now(UTC).timestamp()), UTC) + hours * HOUR


def _booking(flavor="cpu16", start=1, hours=2, **extra):
    begin = later(start)
    return CreateGpuReservationRequest(
        starts_at=begin,
        ends_at=begin + hours * HOUR,
        instance={"image_id": "image-1", "flavor_id": flavor, "key_name": "key"},
        **extra,
    )


async def _book(principal=TOKEN, **values):
    return await base.create_reservation(None, principal, _booking(**values))


async def _refused(awaitable) -> tuple[int, str]:
    with pytest.raises(HTTPException) as error:
        await awaitable
    return error.value.status_code, error.value.detail


async def _change(store, reservation_id, **values):
    async with store() as session:
        row = await session.get(GpuReservation, reservation_id)
        for name, value in values.items():
            setattr(row, name, value)
        await session.commit()


async def _active(store, booked, server_id, start=-1, end=1, **server):
    """The booking runs on a server that Placement counts."""
    await _change(
        store,
        booked["reservation_id"],
        status="active",
        instance_id=server_id,
        starts_at=base._db_time(later(start)),
        ends_at=base._db_time(later(end)),
    )
    return {
        "id": server_id,
        "project_id": PROJECT,
        "status": "ACTIVE",
        "flavor": {"vcpus": 16, "ram": 65536},
        **server,
    }


# ---------------------------------------------------------------------------
# What can be booked, and what the booking says
# ---------------------------------------------------------------------------


async def test_a_system_without_a_gpu_is_booked_by_its_size(store, cloud):
    booked = await _book()
    assert (booked["gpu_count"], booked["gpu_profile"]) == (0, "16 vCPU / 64 GiB")
    assert booked["compute"] == {"vcpus": 16, "ram_mb": 65536}
    # What was recorded is not part of the request that an edit sends back.
    assert "compute" not in booked["instance_request"]
    row = await base._read_reservation(booked["reservation_id"])
    assert row.resource_class == "CPU"


@pytest.mark.parametrize("flavor,allowed", [("edge", False), ("cpu12", True)])
async def test_only_a_high_performance_size_can_be_booked(store, cloud, flavor, allowed):
    if allowed:
        assert (await _book(flavor=flavor))["status"] == "scheduled"
    else:
        assert await _refused(_book(flavor=flavor)) == NOT_BOOKABLE


async def test_a_repeated_request_is_the_same_booking(store, cloud):
    request = _booking(reservation_id=uuid4())
    first = await base.create_reservation(None, TOKEN, request)
    assert await base.create_reservation(None, TOKEN, request) == first


async def test_a_domain_without_a_pool_books_within_the_project_quota(store, cloud):
    cloud.pool = {"state": "unmanaged", "domain_id": DOMAIN, "enabled": False}
    cloud.quota = {"cores": entry(16), "ram": entry(65536)}
    assert (await _book())["status"] == "scheduled"
    assert await _refused(_book()) == PROJECT_FULL
    assert await _refused(_book(flavor="gpu8")) == (409, "gpu_reservation_pool_inactive")


async def test_a_paused_pool_refuses_new_bookings(store, cloud):
    cloud.pool["state"] = "paused"
    assert await _refused(_book()) == (409, "gpu_reservation_pool_inactive")


# ---------------------------------------------------------------------------
# Capacity
# ---------------------------------------------------------------------------


async def test_no_more_cpu_than_the_pool_has_is_promised(store, cloud):
    await _book()
    await _book(OTHER)  # Exactly full: 32 of 32 vCPU.
    assert await _refused(_book()) == DOMAIN_FULL
    # The hours after them are free.
    assert (await _book(start=4))["status"] == "scheduled"


async def test_no_more_memory_than_the_pool_has_is_promised(store, cloud):
    cloud.pool["limits"] = {"CPU": -1, "MEMORY_MB": 127 * 1024}
    await _book()
    assert await _refused(_book(OTHER)) == DOMAIN_FULL


async def test_a_size_above_the_limit_can_never_be_booked(store, cloud):
    cloud.pool["limits"] = {"CPU": 15}
    assert await _refused(_book()) == (409, "gpu_reservation_capacity_exceeded")


@pytest.mark.parametrize("limited", ["quota_cpu", "quota_ram", "ceiling"])
async def test_the_limits_of_the_project_hold_too(store, cloud, limited):
    if limited == "ceiling":
        cloud.pool["project_limits"] = {"CPU": 20}
    else:
        name, limit = ("cores", 31) if limited == "quota_cpu" else ("ram", 100_000)
        cloud.quota = {**cloud.quota, name: entry(limit)}
    await _book()
    assert await _refused(_book()) == PROJECT_FULL
    # Bookings of another project take nothing from this one.
    assert (await _book(OTHER))["status"] == "scheduled"


async def test_ordinary_instances_count_at_any_time(store, cloud):
    cloud.pool["usage"]["CPU"] = 17
    assert await _refused(_book()) == (409, "gpu_reservation_capacity_exceeded")
    cloud.pool["usage"]["CPU"] = 16
    assert (await _book(start=300))["status"] == "scheduled"


async def test_a_gpu_booking_and_a_system_share_cpu_and_memory(store, cloud):
    cloud.pool["limits"]["CPU"] = 23
    await _book(flavor="gpu8")
    assert await _refused(_book(OTHER)) == DOMAIN_FULL
    cloud.pool["limits"]["CPU"] = 24
    assert (await _book(OTHER))["status"] == "scheduled"
    assert await _refused(_book(flavor="gpu8")) == DOMAIN_FULL


async def test_a_booking_that_creates_its_instance_starts_a_lead_time_ahead(store, cloud, monkeypatch):
    monkeypatch.setattr(base, "require_lead", REQUIRE_LEAD)
    assert await _refused(_book(start=0.4)) == (422, "gpu_reservation_start_too_soon")
    assert (await _book(start=0.6))["status"] == "scheduled"


async def test_the_server_of_a_booking_counts_only_until_its_end(store, cloud):
    """Its CPU is part of the usage now, and is free for others after the booking."""
    cloud.pool["limits"]["CPU"] = 16
    booked = await _book()
    cloud.servers = [await _active(store, booked, "srv-1")]
    cloud.pool["usage"]["CPU"] = 16
    assert (await _book(OTHER, start=2))["status"] == "scheduled"
    assert await _refused(_book(OTHER, start=0, hours=1)) == DOMAIN_FULL


@pytest.mark.parametrize("doubt", [{"status": "SHELVED_OFFLOADED"}, {"status": "RESIZE"}, {"project_id": "project-9"}])
async def test_a_server_that_may_not_be_counted_is_not_subtracted(store, cloud, doubt):
    cloud.pool["limits"]["CPU"] = 16
    booked = await _book()
    cloud.servers = [await _active(store, booked, "srv-1", **doubt)]
    cloud.pool["usage"]["CPU"] = 16
    assert (await _refused(_book(OTHER, start=2)))[0] == 409


async def test_unreadable_servers_refuse_instead_of_guessing(store, cloud, monkeypatch):
    booked = await _book()
    cloud.servers = [await _active(store, booked, "srv-1")]
    monkeypatch.setattr(reservation_compute, "_native_servers", AsyncMock(side_effect=ConnectionError))
    assert await _refused(_book(start=2)) == (503, "gpu_reservation_policy_unavailable")


async def test_a_booking_of_an_earlier_release_counts_with_its_flavor(store, cloud, monkeypatch):
    booked = await _book(flavor="gpu8")
    row = await base._read_reservation(booked["reservation_id"])
    await _change(store, row.reservation_id, instance_request=reservation_compute.without(row.instance_request))
    cloud.pool["limits"]["CPU"] = 23
    assert await _refused(_book(OTHER)) == DOMAIN_FULL
    cloud.pool["limits"]["CPU"] = 24
    # An outage is not free room.
    cloud.flavors = [item for item in FLAVORS if item.id != "gpu8"]
    assert (await _refused(_book(OTHER)))[0] == 503


async def test_an_edit_counts_the_new_size_and_not_itself(store, cloud):
    booked = await _book(flavor="cpu12")
    values = {
        "revision": booked["revision"],
        "starts_at": booked["starts_at"],
        "ends_at": booked["ends_at"],
        "instance": {**booked["instance_request"], "flavor_id": "cpu16"},
    }
    cloud.pool["limits"]["CPU"] = 16
    changed = await base.update_reservation(
        None, TOKEN, booked["reservation_id"], UpdateGpuReservationRequest(**values)
    )
    assert changed["compute"] == {"vcpus": 16, "ram_mb": 65536}


async def test_starting_bookings_keep_cpu_and_memory_from_ordinary_instances(store, cloud, monkeypatch):
    monkeypatch.setattr(base, "is_db_configured", lambda: True)
    await _book(start=0)
    await _book(OTHER, start=0)
    live = {
        **cloud.pool,
        "project_id": PROJECT,
        "available": {"CPU": 32, "MEMORY_MB": -1},
        "project_available": {"CPU": 20},
    }
    kept = await base.reserve_unlaunched_gpu_capacity(live, {"CPU": 1, "MEMORY_MB": 1})
    assert (kept["available"], kept["project_available"]) == ({"CPU": 0, "MEMORY_MB": -1}, {"CPU": 4})
    # Without the database an ordinary instance is still possible; one with a GPU is not.
    monkeypatch.setattr(base, "is_db_available", lambda: False)
    assert await base.reserve_unlaunched_gpu_capacity(live, {"CPU": 1}) == live
    with pytest.raises(compute_pools.ComputePoolUnavailable):
        await base.reserve_unlaunched_gpu_capacity(live, {"CPU": 1, GPU: 1})


async def test_a_starting_booking_does_not_give_way_to_the_one_after_it(store, cloud, monkeypatch):
    """Three bookings of five minutes in a row are all within the ten minutes in which a start is prepared."""
    monkeypatch.setattr(base, "is_db_configured", lambda: True)
    step = 5 / 60
    first, second, third = [(await _book(start=i * step, hours=step))["reservation_id"] for i in range(3)]
    live = {**cloud.pool, "project_id": PROJECT, "available": {"CPU": 16}, "project_available": {"CPU": 16}}

    async def left(booking):
        kept = await base.reserve_unlaunched_gpu_capacity(live, {"CPU": 16}, exclude_reservation_id=booking)
        return kept["available"]["CPU"]

    now = datetime.now(UTC)
    monkeypatch.setattr(base, "_clock", lambda value=None: value or now)
    assert await left(first) == 16
    # A later one waits for an earlier one, and everybody else waits for all of them.
    assert await left(second) == await left(third) == await left(None) == 0
    # A booking at the same time still counts.
    await _change(store, second, starts_at=(await base._read_reservation(first)).starts_at)
    assert await left(first) == 0


# ---------------------------------------------------------------------------
# Start, extension and end
# ---------------------------------------------------------------------------


async def test_a_promised_size_starts_after_the_limits_of_the_rule_changed(store, cloud, monkeypatch):
    from app.services import flavor_eligibility, instance_orchestration

    booked = await _book(start=0)
    strict = high_performance.Policy(min_vcpus=64)
    monkeypatch.setattr(high_performance, "load_policy", AsyncMock(return_value=strict))

    @asynccontextmanager
    async def connection(_project):
        yield object()

    create = AsyncMock()
    monkeypatch.setattr(base, "_reservation_connection", connection)
    monkeypatch.setattr(instance_orchestration, "resolve_availability_zones", AsyncMock(return_value=("nova", None)))
    monkeypatch.setattr(flavor_eligibility, "require_flavor_eligible", AsyncMock())
    monkeypatch.setattr(base, "_create_reserved_instance", create)
    await base._launch_or_wait(await base._read_reservation(booked["reservation_id"]), datetime.now(UTC))
    create.assert_awaited_once()


async def test_an_extension_needs_free_cpu(store, cloud):
    cloud.pool["limits"]["CPU"] = 16
    booked = await _book()
    cloud.servers = [await _active(store, booked, "srv-1")]
    cloud.pool["usage"]["CPU"] = 16
    await _book(OTHER, start=3)
    booking_id = booked["reservation_id"]
    options = await extension.options(None, TOKEN, booking_id)
    assert (options["limit"], options["extendable"]) == ("domain_capacity", True)
    too_far = ExtendGpuReservationRequest(ends_at=later(4))
    assert await _refused(extension.extend(None, TOKEN, booking_id, too_far)) == DOMAIN_FULL
    result = await extension.extend(None, TOKEN, booking_id, ExtendGpuReservationRequest(ends_at=later(2)))
    assert result["extension"]["state"] == "pending"


@pytest.mark.parametrize("short,taken", [("domain_pool_exhausted", True), ("project_pool_ceiling_exhausted", None)])
async def test_a_booking_short_of_memory_takes_back_an_ended_system(store, cloud, monkeypatch, short, taken):
    from app.services import instance_usage_scheduler

    ended = await _book(OTHER)
    await _active(store, ended, "srv-1", start=-3, end=-1)
    waiting = await base._read_reservation((await _book(flavor="gpu8", start=0))["reservation_id"])

    @asynccontextmanager
    async def connection(_project):
        yield object()

    reclaim = AsyncMock(return_value="SHELVED_OFFLOADED")
    monkeypatch.setattr(base, "_reservation_connection", connection)
    monkeypatch.setattr(instance_usage_scheduler, "reclaim_gpu_reservation_instance", reclaim)
    now = datetime.now(UTC)
    # A missing GPU is never freed by it.
    gpu_only = [SimpleNamespace(code=short, resource=GPU)]
    assert await base._preempt_previous_reservation(waiting, now, gpu_only) is None
    # The ended system belongs to another project, so it is not in the way of this project's own ceiling.
    memory = [SimpleNamespace(code=short, resource="MEMORY_MB")]
    assert await base._preempt_previous_reservation(waiting, now, memory) is taken
    assert reclaim.await_count == (1 if taken else 0)


# ---------------------------------------------------------------------------
# Resident instances
# ---------------------------------------------------------------------------


@pytest.fixture
def delegation(monkeypatch):
    monkeypatch.setattr(gpu_resident, "_create_trust", AsyncMock(return_value="trust-1"))
    monkeypatch.setattr(gpu_resident, "_delete_trust", AsyncMock())

    @asynccontextmanager
    async def trusted(_row):
        yield object()

    monkeypatch.setattr(gpu_resident, "_resident_connection", trusted)


def _new_resident(**values):
    return GpuResidentInstanceRequest(
        **{"name": "big", "image_id": "image-1", "flavor_id": "cpu16", "network_id": "net-1", **values}
    )


async def _seat(resident_id, principal=TOKEN, start=1, hours=2, **extra):
    begin = later(start)
    return await gpu_resident.create_resident_reservation(
        None,
        principal,
        CreateResidentReservationRequest(
            resident_id=resident_id, starts_at=begin, ends_at=begin + hours * HOUR, ssh_public_key=ED25519, **extra
        ),
    )


async def test_a_resident_without_a_gpu_is_created_and_booked_as_a_whole(store, cloud, delegation):
    await _seed_mode(store)
    request = _new_resident()
    created = await gpu_resident.add_resident(None, TOKEN, request)
    assert (created["gpu_count"], created["compute"]) == (0, {"vcpus": 16, "ram_mb": 65536})
    assert created["gpus"] is None
    assert (created["capabilities"]["gpu_selection"], created["capabilities"]["resize"]) == (False, False)
    # The recorded size does not make a repeated request another one.
    assert (await gpu_resident.add_resident(None, TOKEN, request))["resident_id"] == created["resident_id"]

    booked = await _seat(created["resident_id"])
    assert (booked["gpu_count"], booked["compute"]) == (0, {"vcpus": 16, "ram_mb": 65536})
    other = {**OTHER, "project_id": PROJECT}
    assert await _refused(_seat(created["resident_id"], other, start=2)) == (409, "gpu_resident_window_taken")
    assert (await _seat(created["resident_id"], other, start=4))["status"] == "scheduled"
    assert (await _refused(_seat(created["resident_id"], other, start=8, gpu_indices=[0])))[0] == 422


async def test_a_resident_below_the_rule_is_refused(store, cloud, delegation):
    await _seed_mode(store)
    assert await _refused(gpu_resident.add_resident(None, TOKEN, _new_resident(flavor_id="edge"))) == NOT_BOOKABLE


@pytest.mark.parametrize("vcpus,allowed", [(16, True), (8, False)])
async def test_an_existing_system_can_be_linked(store, cloud, delegation, monkeypatch, vcpus, allowed):
    await _seed_mode(store)
    size = FlavorInfo(id="snapshot", name="m", vcpus=vcpus, ram=65536, disk=20)
    server = SimpleNamespace(project_id=PROJECT, name="db", flavor_id="snapshot", _flavor_snapshot=object())
    monkeypatch.setattr(nova, "get_server", lambda *_: server)
    monkeypatch.setattr(gpu_resident.instance_resize, "current_flavor", lambda *_: size)
    request = GpuResidentInstanceRequest(name="big", management="linked", instance_id="srv-1", ssh_user="ubuntu")
    if allowed:
        linked = await gpu_resident.add_resident(None, TOKEN, request)
        assert linked["compute"] == {"vcpus": 16, "ram_mb": 65536}
    else:
        assert await _refused(gpu_resident.add_resident(None, TOKEN, request)) == (422, "gpu_resident_instance_not_gpu")


async def test_the_timeline_asks_for_no_gpu_series(store, cloud, delegation, monkeypatch):
    from app.api.compute import instance_metrics

    await _seed_mode(store)
    created = await gpu_resident.add_resident(None, TOKEN, _new_resident())
    async with store() as session:
        row = await session.get(GpuResidentInstance, created["resident_id"])
        row.instance_id, row.status = "srv-1", "ready"
        await session.commit()
    series = AsyncMock(return_value={"series": [{"ts": 1, "value": 5}], "status": "available"})
    monkeypatch.setattr(instance_metrics, "_metric_series", series)
    monkeypatch.setattr(instance_metrics, "resident_gpu_series", Mock(side_effect=AssertionError))
    lane = (await gpu_resident.resident_metrics(TOKEN, later(-2), later(0)))["lanes"][0]
    assert {call.args[0] for call in series.await_args_list} == {"cpu", "memory"}
    assert (lane["gpu_count"], lane["compute"]["vcpus"], lane["gpu_metrics"]) == (0, 16, {})
    assert lane["metrics"]["gpu_util"]["status"] == "not_collected"


async def test_the_size_of_a_resident_without_a_gpu_is_not_changed_here(store):
    from app.services import gpu_resident_resize

    resident = SimpleNamespace(management="managed", gpu_count=0, status="ready", instance_request={})
    assert gpu_resident_capabilities.capabilities(resident)["resize"] is False
    with pytest.raises(HTTPException, match="size_unsupported"):
        gpu_resident_resize._check_ready(resident)


async def test_others_see_the_size_but_not_the_request(store, cloud):
    await _book()
    row = (await base.list_reservations(None, OTHER, starts_at=later(0), ends_at=later(9)))["items"][0]
    assert row["compute"] == {"vcpus": 16, "ram_mb": 65536}
    assert (row["instance_request"], row["can_manage"], USER in str(row)) == (None, False, False)


# ---------------------------------------------------------------------------
# What clients are told
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("size,expected", [((12, 32768), False), ((12, 32769), True), ((8, 65536), False)])
async def test_clients_ask_for_the_rule_instead_of_knowing_it(store, cloud, size, expected):
    rule = await base.high_performance_rule(TOKEN, *size)
    assert rule["qualifies"] is expected
    assert (rule["min_vcpus"], rule["over_ram_gib"], rule["enforced"], rule["max_hours"]) == (12, 32, True, 48)
    assert (rule["mode"], rule["can_manage"]) == ("on_demand", TOKEN["is_domain_manager"])
    await _seed_mode(store)
    assert (await base.high_performance_rule(TOKEN, None, None))["mode"] == "resident"


async def test_the_capacity_shows_the_shared_cpu_and_memory(cloud):
    cloud.pool["available"] = {"CPU": 20, "MEMORY_MB": -1}
    shown = (await base.capacity_snapshot(None, TOKEN))["compute"]
    assert (shown["vcpus"]["domain_limit"], shown["vcpus"]["domain_available"]) == (32, 20)
    cloud.pool = {"state": "unmanaged", "domain_id": DOMAIN, "enabled": False}
    assert (await base.capacity_snapshot(None, TOKEN))["compute"] is None


async def test_the_rule_is_readable_over_http(store, cloud, monkeypatch):
    from httpx import ASGITransport, AsyncClient

    from app.services import domain_scope
    from tests.test_gpu_reservations import _api_app

    monkeypatch.setattr(domain_scope, "principal_is_domain_manager", AsyncMock(return_value=False))
    async with AsyncClient(transport=ASGITransport(app=_api_app()), base_url="http://test") as client:
        answer = await client.get("/api/v1/gpu-reservations/high-performance?vcpus=16&ram_mb=65536")
    assert (answer.status_code, answer.json().get("qualifies")) == (200, True)
