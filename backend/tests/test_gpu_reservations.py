"""GPU reservation scope, capacity overlap, and credential boundaries."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from httpx import ASGITransport, AsyncClient

from app.api.compute.gpu_reservations import router
from app.api.deps import get_os_conn, get_os_conn_write, get_token_info, require_project_write
from app.main import creation_validation_exception_handler
from app.models.gpu_reservations import CreateGpuReservationRequest, GpuReservationInstanceRequest
from app.services import gpu_access, gpu_reservations, reservation_compute

PROJECT = "project-1"
DOMAIN = "domain-1"
USER = "user-1"
NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)


def _reservation(*, project_id=PROJECT, user_id=USER, status="scheduled", starts_at=None, ends_at=None, count=1):
    return SimpleNamespace(
        reservation_id=str(uuid4()),
        domain_id=DOMAIN,
        project_id=project_id,
        user_id=user_id,
        gpu_profile="h100",
        resource_class="CUSTOM_PCI_10DE_2330",
        profile_fingerprint="a" * 64,
        gpu_count=count,
        gpu_indices=None,
        starts_at=starts_at or NOW.replace(tzinfo=None),
        ends_at=ends_at or (NOW + timedelta(hours=2)).replace(tzinfo=None),
        status=status,
        instance_id="instance-private" if status in {"active", "completed"} else None,
        instance_request={"name": "private-name"},
        last_error_code="private-error",
        resource_released_at=None,
        revision="b" * 32,
        mode="on_demand",
        resident_id=None,
        access_user="research-user",
        ssh_public_key="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPrivateKeyMaterialForTestsOnly00",
        floating_ip="203.0.113.10",
        fixed_ip=None,
        note=None,
    )


def _instance_payload(**overrides):
    value = {
        "image_id": "image-1",
        "flavor_id": "flavor-1",
        "key_name": "research-key",
    }
    return {**value, **overrides}


def test_reservation_manifest_rejects_credentials_and_user_data():
    with pytest.raises(ValueError):
        GpuReservationInstanceRequest.model_validate(
            _instance_payload(admin_pass="not-stored", userdata="#cloud-config")
        )


def test_reservation_window_requires_aware_times_and_caps_duration():
    with pytest.raises(ValueError):
        CreateGpuReservationRequest.model_validate(
            {
                "starts_at": "2026-01-01T12:00:00",
                "ends_at": "2026-01-01T13:00:00Z",
                "instance": _instance_payload(),
            }
        )
    with pytest.raises(ValueError):
        CreateGpuReservationRequest.model_validate(
            {
                "starts_at": NOW.isoformat(),
                "ends_at": (NOW + timedelta(hours=49)).isoformat(),
                "instance": _instance_payload(),
            }
        )


def _shortage(rows, *, domain, project, wanted, end, start=NOW, project_id=PROJECT):
    gpu = rows[0].resource_class
    limit = reservation_compute.Limits({gpu: domain}, {gpu: project})
    taken = {row.reservation_id: {gpu: row.gpu_count} for row in rows}
    window = (start.replace(tzinfo=None), end.replace(tzinfo=None))
    found = reservation_compute.first_shortage(rows, taken, limit, {gpu: wanted}, project_id, *window)
    return found and found[1]


def test_domain_and_project_overlap_limits_use_peak_concurrency():
    existing = _reservation(starts_at=(NOW + timedelta(minutes=30)).replace(tzinfo=None))
    end = NOW + timedelta(hours=1)
    assert _shortage([existing], domain=2, project=4, wanted=2, end=end, project_id="project-2") == "domain_capacity"
    assert _shortage([existing], domain=4, project=1, wanted=1, end=end) == "project_capacity"


def test_adjacent_reservations_do_not_overlap_at_boundary():
    existing = _reservation(ends_at=(NOW + timedelta(hours=1)).replace(tzinfo=None))
    start, end = NOW + timedelta(hours=1), NOW + timedelta(hours=2)
    assert _shortage([existing], domain=1, project=1, wanted=1, start=start, end=end) is None


def test_domain_calendar_hides_other_project_instance_identity():
    row = _reservation(project_id="project-secret", user_id="user-secret", status="active")
    view = gpu_reservations._dto(row, project_id=PROJECT, domain_id=DOMAIN, user_id=USER, now=NOW + timedelta(hours=3))
    assert view["status"] == "reserved"
    assert view["instance_id"] is None
    assert view["instance_request"] is None
    assert view["last_error_code"] is None
    assert view["revision"] is None
    assert view["running_after_end"] is False
    assert view["can_manage"] is False


def _api_app():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_os_conn] = lambda: object()
    app.dependency_overrides[get_os_conn_write] = lambda: object()
    app.dependency_overrides[get_token_info] = lambda: {
        "project_id": PROJECT,
        "domain_id": DOMAIN,
        "user_id": USER,
        "roles": ["member"],
    }
    app.dependency_overrides[require_project_write] = lambda: {
        "project_id": PROJECT,
        "domain_id": DOMAIN,
        "user_id": USER,
        "roles": ["member"],
    }
    app.add_exception_handler(RequestValidationError, creation_validation_exception_handler)
    return app


@pytest.mark.asyncio
async def test_capacity_endpoint_is_private_and_project_scoped(monkeypatch):
    expected = {
        "domain_id": DOMAIN,
        "control_scope": "afterglow",
        "state": "active",
        "policy_ready": True,
        "profiles": [],
    }
    fetch = AsyncMock(return_value=expected)
    monkeypatch.setattr(gpu_reservations, "capacity_snapshot", fetch)
    async with AsyncClient(transport=ASGITransport(app=_api_app()), base_url="http://test") as client:
        response = await client.get("/api/v1/gpu-reservations/capacity")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == expected
    assert fetch.await_args.args[1]["project_id"] == PROJECT


@pytest.mark.asyncio
async def test_create_endpoint_rejects_secret_fields_without_forwarding_them(monkeypatch):
    create = AsyncMock()
    monkeypatch.setattr(gpu_reservations, "create_reservation", create)
    body = {
        "starts_at": NOW.isoformat(),
        "ends_at": (NOW + timedelta(hours=1)).isoformat(),
        "instance": _instance_payload(admin_pass="never-echo-this"),
    }
    async with AsyncClient(transport=ASGITransport(app=_api_app()), base_url="http://test") as client:
        response = await client.post("/api/v1/gpu-reservations", json=body)
    assert response.status_code == 422
    assert "never-echo-this" not in response.text
    assert response.headers["cache-control"] == "no-store"
    create.assert_not_awaited()


@pytest.mark.asyncio
async def test_cancel_endpoint_returns_private_owner_scoped_result(monkeypatch):
    reservation_id = str(uuid4())
    result = {"reservation_id": reservation_id, "status": "cancelled", "can_manage": True}
    cancel = AsyncMock(return_value=result)
    monkeypatch.setattr(gpu_reservations, "cancel_reservation", cancel)

    async with AsyncClient(transport=ASGITransport(app=_api_app()), base_url="http://test") as client:
        response = await client.post(f"/api/v1/gpu-reservations/{reservation_id}/cancel", json={})

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == result
    cancel.assert_awaited_once()
    assert cancel.await_args.args[1]["user_id"] == USER
    assert cancel.await_args.args[2] == reservation_id


@pytest.mark.asyncio
async def test_unlaunched_reservations_reserve_domain_and_project_capacity(monkeypatch):
    resource = "CUSTOM_GPU_A100"
    rows = [
        SimpleNamespace(resource_class=resource, project_id=PROJECT, gpu_count=1),
        SimpleNamespace(resource_class=resource, project_id="other-project", gpu_count=1),
    ]

    class Result:
        def scalars(self):
            return self

        def all(self):
            return rows

    class Session:
        async def execute(self, _statement):
            return Result()

    class Storage:
        async def __aenter__(self):
            return Session()

        async def __aexit__(self, *_):
            return None

    monkeypatch.setattr(gpu_reservations, "_storage", lambda: Storage())
    monkeypatch.setattr(gpu_reservations, "is_db_configured", lambda: True)
    monkeypatch.setattr(gpu_reservations, "is_db_available", lambda: True)
    snapshot = {
        "domain_id": DOMAIN,
        "project_id": PROJECT,
        "_resource_kinds": {resource: "gpu"},
        "available": {resource: 4},
        "project_available": {resource: 3},
    }

    adjusted = await gpu_reservations.reserve_unlaunched_gpu_capacity(snapshot, {resource: 1}, now=NOW)

    assert adjusted["available"][resource] == 2
    assert adjusted["project_available"][resource] == 2
    assert snapshot["available"][resource] == 4
    assert snapshot["project_available"][resource] == 3


@pytest.mark.asyncio
async def test_scheduler_launch_check_begins_at_ten_minute_boundary(monkeypatch):
    launches = AsyncMock()
    transitions = []

    async def transition(reservation_id, expected, status, *, now, error_code=None, **_):
        transitions.append((reservation_id, expected, status, error_code))
        return SimpleNamespace(reservation_id=reservation_id, status=status)

    monkeypatch.setattr(gpu_reservations, "_transition", transition)
    monkeypatch.setattr(gpu_reservations, "_launch_or_wait", launches)
    for lead, expected_launches in (
        (timedelta(minutes=10), 1),
        (timedelta(0), 1),
        (timedelta(minutes=10, seconds=1), 0),
    ):
        row = SimpleNamespace(
            domain_id="domain-a",
            reservation_id=str(uuid4()),
            status="scheduled",
            starts_at=(NOW + lead).replace(tzinfo=None),
            ends_at=(NOW + lead + timedelta(hours=1)).replace(tzinfo=None),
        )
        transitions.clear()
        launches.reset_mock()
        await gpu_reservations._advance_reservation(row, NOW)
        assert launches.await_count == expected_launches
        assert bool(transitions) is bool(expected_launches)


@pytest.mark.asyncio
async def test_unknown_instance_create_outcome_is_recorded_without_replay(monkeypatch):
    from app.api.compute import instances

    reservation_id = str(uuid4())
    create = AsyncMock(side_effect=RuntimeError("native reply lost"))
    transition = AsyncMock()
    monkeypatch.setattr(instances, "create_instance_for_gpu_reservation", create)
    monkeypatch.setattr(gpu_reservations, "_transition", transition)
    row = SimpleNamespace(
        reservation_id=reservation_id,
        instance_request=_instance_payload(),
        ends_at=(NOW + timedelta(hours=1)).replace(tzinfo=None),
        access_user="research-user",
        ssh_public_key="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPrivateKeyMaterialForTestsOnly00",
    )

    with pytest.raises(RuntimeError, match="native reply lost"):
        await gpu_reservations._create_reserved_instance(row, object(), {}, NOW)

    create.assert_awaited_once()
    submitted = create.await_args.args[0]
    assert submitted.usage_schedule.expiry_action == "warn"
    assert '"name": "research-user"' in submitted.userdata
    assert "ssh_authorized_keys" in submitted.userdata
    transition.assert_awaited_once()
    assert transition.await_args.args == (reservation_id, {"provisioning"}, "unknown")
    assert transition.await_args.kwargs["error_code"] == "gpu_reservation_creation_outcome_unknown"


@pytest.mark.asyncio
@pytest.mark.parametrize("fixed_ip", ["10.0.0.5", None])
async def test_on_demand_reservation_activates_even_if_fixed_ip_lookup_fails(monkeypatch, fixed_ip):
    row = _reservation(status="starting")
    row.instance_id = "instance-private"
    row.floating_ip = None
    ports = Mock(return_value=[SimpleNamespace(fixed_ips=[{"ip_address": fixed_ip}])])
    if fixed_ip is None:
        ports.side_effect = ConnectionError("Neutron unavailable")

    @asynccontextmanager
    async def connection(project_id):
        yield SimpleNamespace(network=SimpleNamespace(ports=ports), _afterglow_project_id=project_id)

    server = SimpleNamespace(
        status="ACTIVE", project_id=PROJECT, metadata={"afterglow_gpu_reservation_id": row.reservation_id}
    )
    monkeypatch.setattr(gpu_reservations, "_reservation_connection", connection)
    monkeypatch.setattr(gpu_reservations.nova, "get_server", lambda *_: server)
    monkeypatch.setattr(gpu_access, "ensure_floating_ip", AsyncMock(return_value="203.0.113.10"))
    transition = AsyncMock()
    monkeypatch.setattr(gpu_reservations, "_transition", transition)

    await gpu_reservations._reconcile_instance(row, NOW)

    ports.assert_called_once_with(device_id=row.instance_id)
    transition.assert_awaited_once_with(
        row.reservation_id, {"starting"}, "active", now=NOW, floating_ip="203.0.113.10", fixed_ip=fixed_ip
    )


@pytest.mark.asyncio
async def test_server_clock_is_utc_and_not_cached():
    before = datetime.now(UTC)
    async with AsyncClient(transport=ASGITransport(app=_api_app()), base_url="http://test") as client:
        response = await client.get("/api/v1/gpu-reservations/server-time")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["timezone"] == "UTC"
    stamp = datetime.fromisoformat(response.json()["server_time"])
    assert stamp.utcoffset() == timedelta(0)
    assert before <= stamp <= datetime.now(UTC)
