"""The observed state of resident instances, the SSH preflight and one own booking."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.models.db import GpuResidentInstance
from app.models.gpu_resident_resize import GpuResidentResize
from app.models.gpu_vpn import GpuResidentVpn, GpuVpnGateway
from app.services import cache, gpu_resident, gpu_resident_preflight, gpu_resident_ssh, gpu_resident_status
from tests.test_gpu_resident import (  # noqa: F401 - fixtures are found by name
    DOMAIN,
    NOW,
    PROJECT,
    TOKEN,
    USER,
    _api,
    _call,
    _naive,
    _reservation_row,
    _seed_mode,
    _seed_resident,
    store,
    vm,
)

SSH = gpu_resident_ssh.UNAVAILABLE


class MemoryCache:
    def __init__(self):
        self.values = {}
        self.broken = False

    async def get(self, key):
        if self.broken:
            raise OSError
        return self.values.get(key)

    async def set(self, key, value, ttl):
        if self.broken:
            raise OSError
        self.values[key] = value


@pytest.fixture
def notes():
    backend = MemoryCache()
    cache.set_backend(backend)
    yield backend
    cache.set_backend(None)


def _checked(notes, resident, age):
    stamp = (datetime.now(UTC) - age).isoformat()
    notes.values[gpu_resident_status._check_key(resident.resident_id)] = json.dumps(
        {"checked_at": stamp, "attempted_at": stamp}
    )


async def _change(factory, resident, **values):
    async with factory() as session:
        row = await session.get(GpuResidentInstance, resident.resident_id)
        for key, value in values.items():
            setattr(row, key, value)
        await session.commit()


async def _one(resident):
    found = await gpu_resident_status.manager_status(TOKEN)
    return next(row for row in found["residents"] if row["resident_id"] == resident.resident_id)


async def test_ready_is_only_shown_as_reachable_after_a_recent_check(store, notes):  # noqa: F811
    resident = await _seed_resident(store)
    state = await _one(resident)
    assert state["check"] == {"checked_at": None, "state": "unknown"} and state["ssh"] == "unknown"

    _checked(notes, resident, timedelta(seconds=30))
    state = await _one(resident)
    assert state["check"]["state"] == "current" and state["ssh"] == "ok" and state["phase"] == "ready"

    _checked(notes, resident, timedelta(minutes=20))
    state = await _one(resident)
    assert state["check"]["state"] == "stale" and state["ssh"] == "unknown"

    notes.broken = True
    assert (await _one(resident))["check"]["state"] == "unknown"


@pytest.mark.parametrize(
    ("status", "instance_id", "code", "phase", "ssh"),
    [
        ("pending", None, None, "queued", "waiting"),
        ("pending", None, "gpu_resident_waiting_for_capacity", "queued", "waiting"),
        ("provisioning", None, None, "creating", "waiting"),
        ("unknown", None, "gpu_resident_creation_outcome_unknown", "creating", "unknown"),
        ("starting", "srv", None, "booting", "waiting"),
        ("starting", "srv", "gpu_resident_floating_ip_unavailable", "address", "waiting"),
        ("starting", "srv", SSH, "ssh", "failed"),
        ("error", "srv", "gpu_resident_instance_build_failed", "booting", "unknown"),
        ("removing", "srv", None, "removing", "unknown"),
        ("starting", "srv", "gpu_resident_ssh_port_closed", "ssh", "failed"),
        ("starting", "srv", "gpu_resident_ssh_config_unsupported", "ssh", "failed"),
        ("starting", "srv", "gpu_resident_ssh_config_invalid", "ssh", "failed"),
        ("starting", "srv", "gpu_resident_management_address_unreachable", "ssh", "failed"),
        ("starting", "srv", "gpu_vpn_security_group_open", "address", "waiting"),
        ("pending", None, "gpu_vpn_management_unconfigured", "queued", "waiting"),
    ],
)
async def test_the_step_comes_from_the_stored_state(store, notes, status, instance_id, code, phase, ssh):  # noqa: F811
    resident = await _seed_resident(store, status=status, instance_id=instance_id)
    await _change(store, resident, last_error_code=code)
    _checked(notes, resident, timedelta(seconds=5))
    state = await _one(resident)
    assert (state["phase"], state["ssh"]) == (phase, ssh)
    # The worker does not look at an instance in error, so its last check is never the current state.
    assert state["check"]["state"] == ("stopped" if status == "error" else "current")


async def test_the_worker_notes_each_look_and_only_successful_ones_count(store, notes, vm, monkeypatch):  # noqa: F811
    await _seed_mode(store)
    resident = await _seed_resident(store)
    advance = AsyncMock()
    monkeypatch.setattr(gpu_resident, "_advance_resident", advance)
    await gpu_resident.resident_tick()
    first = json.loads(notes.values[gpu_resident_status._check_key(resident.resident_id)])
    assert first["checked_at"] == first["attempted_at"]

    advance.side_effect = OSError("Nova is away")
    await gpu_resident.resident_tick()
    second = json.loads(notes.values[gpu_resident_status._check_key(resident.resident_id)])
    assert second["checked_at"] == first["checked_at"] and second["attempted_at"] > first["attempted_at"]

    notes.broken = True
    assert await gpu_resident.resident_tick() >= 1


async def test_bookings_resize_and_vpn_belong_to_their_instance(store, notes):  # noqa: F811
    resident = await _seed_resident(store)
    other = await _seed_resident(store, name="lane-b", instance_id="srv-b")
    hour = timedelta(hours=1)
    running = await _reservation_row(store, resident, status="active", start=NOW - hour, end=NOW + hour)
    later = await _reservation_row(store, resident, status="scheduled", start=NOW + hour, end=NOW + 2 * hour)
    await _reservation_row(store, resident, status="scheduled", start=NOW + 3 * hour, end=NOW + 4 * hour)
    await _reservation_row(store, resident, status="cancelled", start=NOW - hour, end=NOW + hour)
    async with store() as session:
        stamp = _naive(NOW)
        session.add(
            GpuResidentResize(
                resident_id=resident.resident_id,
                id=str(uuid4()),
                actor_id=USER,
                step="build",
                result=None,
                error_code=None,
                revision=1,
                facts={},
                step_at=stamp,
                due_at=stamp,
            )
        )
        session.add(
            GpuResidentVpn(
                resident_id=resident.resident_id,
                domain_id=DOMAIN,
                project_id=PROJECT,
                private_only=True,
                network_id="net-1",
                address="10.0.0.7",
                updated_at=stamp,
            )
        )
        session.add(
            GpuVpnGateway(
                id=str(uuid4()),
                domain_id=DOMAIN,
                project_id=PROJECT,
                network_id="net-1",
                step="failed",
                last_error_code="gpu_vpn_gateway_failed",
                created_by=USER,
                created_at=stamp,
                updated_at=stamp,
                step_at=stamp,
            )
        )
        await session.commit()

    state = await _one(resident)
    assert [row["reservation_id"] for row in state["bookings"]["current"]] == [running.reservation_id]
    assert state["bookings"]["next"]["reservation_id"] == later.reservation_id
    assert state["bookings"]["count"] == 3
    assert state["resize"]["step"] == "build" and state["access_mode"] == "private"
    assert state["vpn"] == {"enabled": True, "gateway": "failed", "last_error_code": "gpu_vpn_gateway_failed"}

    state = await _one(other)
    assert state["bookings"] == {"current": [], "next": None, "count": 0}
    assert state["resize"] is None and state["access_mode"] == "public"
    assert state["vpn"] == {"enabled": False, "gateway": None, "last_error_code": None}


async def test_another_domain_is_never_listed(store, notes):  # noqa: F811
    await _seed_resident(store, domain_id="domain-2")
    assert (await gpu_resident_status.manager_status(TOKEN))["residents"] == []


async def test_a_booking_is_readable_only_by_its_owner(store):  # noqa: F811
    resident = await _seed_resident(store)
    row = await _reservation_row(store, resident, status="scheduled", start=NOW, end=NOW + timedelta(hours=1))
    mine = await gpu_resident_status.own_reservation(TOKEN, row.reservation_id)
    assert mine["status"] == "scheduled" and mine["can_manage"] is True and mine["vpn_required"] is False
    assert await gpu_resident_status.own_reservation({**TOKEN, "project_id": "project-2"}, row.reservation_id) == mine
    for stranger in ({"user_id": "user-2"}, {"domain_id": "domain-2"}):
        with pytest.raises(HTTPException) as refused:
            await gpu_resident_status.own_reservation({**TOKEN, **stranger}, row.reservation_id)
        assert refused.value.status_code == 404


def _rule(**values):
    return {
        "direction": "ingress",
        "protocol": "tcp",
        "port_range_min": 22,
        "port_range_max": 22,
        "remote_ip_prefix": None,
        "ethertype": "IPv4",
        "remote_group_id": None,
        **values,
    }


@pytest.mark.parametrize(
    ("rules", "expected"),
    [
        ([], "closed"),
        ([_rule()], "open"),
        ([_rule(remote_ip_prefix="0.0.0.0/0", port_range_min=1, port_range_max=65535)], "open"),
        ([_rule(protocol=None, port_range_min=None, port_range_max=None)], "open"),
        ([_rule(protocol="6")], "open"),
        ([_rule(remote_ip_prefix="10.0.0.0/8")], "limited"),
        ([_rule(remote_ip_prefix="10.0.0.0/8"), _rule()], "open"),
        ([_rule(remote_group_id="default")], "closed"),
        ([_rule(direction="egress")], "closed"),
        ([_rule(ethertype="IPv6")], "closed"),
        ([_rule(protocol="udp")], "closed"),
        ([_rule(port_range_min=80, port_range_max=443)], "closed"),
    ],
)
def test_ssh_access_of_a_security_group(rules, expected):
    assert gpu_resident_preflight.ssh_access(rules) == expected


@pytest.fixture
def network(monkeypatch):
    state = SimpleNamespace(
        groups=[
            {"id": "sg-1", "name": "default", "waygate_managed": False, "rules": [_rule(remote_group_id="sg-1")]},
            {"id": "sg-2", "name": "ssh", "waygate_managed": False, "rules": [_rule()]},
            {"id": "sg-3", "name": "waygate", "waygate_managed": True, "rules": [_rule()]},
        ],
        ports=[{"security_group_ids": ["sg-1"]}],
        project=PROJECT,
        error=None,
    )

    def groups(conn, project_id):
        if state.error:
            raise state.error
        return state.groups

    async def native(fn, *args):
        return fn(*args)

    monkeypatch.setattr(gpu_resident_preflight, "run_native", native)
    monkeypatch.setattr(gpu_resident_preflight.neutron, "list_security_groups", groups)
    monkeypatch.setattr(gpu_resident_preflight.neutron, "list_instance_ports", lambda conn, server: state.ports)
    monkeypatch.setattr(
        gpu_resident_preflight.nova, "get_server", lambda conn, server: SimpleNamespace(project_id=state.project)
    )
    return state


async def test_preflight_reports_who_lets_management_ssh_in(store, network, monkeypatch):  # noqa: F811
    result = await gpu_resident_preflight.check(None, TOKEN)
    assert [(row["name"], row["ssh"]) for row in result["security_groups"]] == [("default", "closed"), ("ssh", "open")]
    assert result["limit_reached"] is False and result["instance_ssh"] is None

    assert (await gpu_resident_preflight.check(None, TOKEN, "srv"))["instance_ssh"] == "closed"
    network.ports = [{"security_group_ids": ["sg-1", "sg-2"]}]
    assert (await gpu_resident_preflight.check(None, TOKEN, "srv"))["instance_ssh"] == "open"
    for unknown in ([{"security_group_ids": []}], [{"security_group_ids": ["shared"]}], []):
        network.ports = unknown
        assert (await gpu_resident_preflight.check(None, TOKEN, "srv"))["instance_ssh"] == "unknown"

    network.project = "project-2"
    with pytest.raises(HTTPException) as refused:
        await gpu_resident_preflight.check(None, TOKEN, "srv")
    assert refused.value.status_code == 422

    network.error = OSError("Neutron is away")
    assert (await gpu_resident_preflight.check(None, TOKEN))["security_groups"] is None

    monkeypatch.setattr(gpu_resident, "MAX_RESIDENT_INSTANCES", 0)
    assert (await gpu_resident_preflight.check(None, TOKEN))["limit_reached"] is True


async def test_preflight_tells_why_a_private_only_instance_would_be_refused(monkeypatch):
    seen = []

    async def answer(conn, project_id, network_id, names):
        seen.append((project_id, network_id, names))
        if error:
            raise error

    monkeypatch.setattr(gpu_resident_preflight.gpu_management, "check_request", answer)
    for error, expected in (
        (None, {"checked": True, "refusal": None}),
        (
            HTTPException(422, "gpu_vpn_security_group_open"),
            {"checked": True, "refusal": "gpu_vpn_security_group_open"},
        ),
        (HTTPException(503, "busy"), {"checked": False, "refusal": None}),
        (OSError("Neutron is away"), {"checked": False, "refusal": None}),
    ):
        assert await gpu_resident_preflight.private_only(None, TOKEN, "net-1", ["ssh"]) == expected
    assert seen[0] == (PROJECT, "net-1", ["ssh"])


async def test_only_managers_reach_the_state_and_the_preflight(store, notes, network, monkeypatch):  # noqa: F811
    from app.api.deps import get_os_conn

    paths = [
        f"/api/v1/gpu-reservations/resident-instances/{name}"
        for name in ("status", "preflight", "preflight/private-only")
    ]
    for manager, expected in ((False, 403), (True, 200)):
        app = _api(monkeypatch, manager=manager)
        app.dependency_overrides[get_os_conn] = lambda: object()
        for path in paths:
            response = await _call(app, "GET", path)
            assert response.status_code == expected, path
    assert response.headers["cache-control"] == "no-store"
    assert (await _call(app, "GET", f"/api/v1/gpu-reservations/{uuid4()}")).status_code == 404
