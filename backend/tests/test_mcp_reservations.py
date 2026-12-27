from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.services.mcp_control_plane import registry, transport
from app.services.mcp_control_plane import tools_reservations as tools


def _principal(*, manage=False):
    scopes = {"mcp:read", "mcp:write"} if manage else {"mcp:read"}
    return registry.McpPrincipal("grant", "user", "project", 1, frozenset(scopes), "oauth", catalogue_version=2)


def test_catalogue_keeps_original_inventory_and_separates_scopes():
    new = _principal(manage=True)
    legacy = registry.enabled_entries(replace(new, catalogue_version=1))
    assert legacy == tuple(entry for entry in registry.enabled_entries(new) if entry not in tools.ENTRIES)
    assert len(set(registry.enabled_entries(new)) - set(legacy)) == 6
    assert len(set(registry.enabled_entries(_principal())) & set(tools.ENTRIES)) == 3


@pytest.fixture
def actor_connection(monkeypatch):
    @asynccontextmanager
    async def connection(_):
        yield SimpleNamespace(_afterglow_domain_id="domain", _afterglow_username="user", _afterglow_roles=["member"])

    monkeypatch.setattr(registry.ConsumerCloudContext, "openstack_connection", connection)


@pytest.mark.asyncio
async def test_connection_is_project_and_user_bound_and_projects_safe_fields(actor_connection, monkeypatch):
    booking = str(uuid4())
    own = AsyncMock(
        return_value={
            "reservation_id": booking,
            "status": "active",
            "vpn_required": False,
            "ends_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            "access": {"user": "user", "host": "192.0.2.1", "command": "ssh user@192.0.2.1", "unexpected": "private"},
        }
    )
    monkeypatch.setattr(tools.gpu_resident_status, "own_reservation", own)
    context = registry.ConsumerCloudContext(_principal())
    args = tools.BookingId(reservation_id=booking)
    result = await tools._connection(context, args)
    assert result.ssh_command == "ssh user@192.0.2.1"
    assert set(result.model_dump()) == {"reservation_id", "state", "account", "address", "ssh_command", "vpn_required"}
    own.assert_awaited_once_with(
        {"user_id": "user", "project_id": "project", "domain_id": "domain", "username": "user", "roles": ["member"]},
        booking,
    )
    own.side_effect = HTTPException(404, "gpu_reservation_not_found")
    with pytest.raises(ValueError, match="not_found"):
        await tools._connection(context, args)


@pytest.mark.asyncio
async def test_cancel_requires_matching_preview_and_project_consent(actor_connection, monkeypatch):
    booking = str(uuid4())
    now = datetime.now(UTC).isoformat()
    row = {
        "reservation_id": booking,
        "status": "scheduled",
        "instance_id": None,
        "starts_at": now,
        "ends_at": now,
        "gpu_count": 1,
        "gpu_profile": None,
        "revision": "initial",
    }
    monkeypatch.setattr(tools.gpu_resident_status, "own_reservation", AsyncMock(return_value=row))
    cancel = AsyncMock(return_value={**row, "status": "cancelled"})
    monkeypatch.setattr(tools.gpu_reservations, "cancel_reservation", cancel)
    bind = AsyncMock(side_effect=lambda principal, project, *, operation: principal)
    monkeypatch.setattr(registry, "resolve_principal_target", bind)
    claim = AsyncMock(return_value=SimpleNamespace(state="claimed", invocation_id="invocation"))
    monkeypatch.setattr(transport, "claim_mutation", claim)
    monkeypatch.setattr(transport, "fail_pre_dispatch", AsyncMock())
    monkeypatch.setattr(transport, "authorize_mutation_dispatch", AsyncMock(return_value=_principal(manage=True)))
    monkeypatch.setattr(transport, "complete_mutation", AsyncMock())
    monkeypatch.setattr(registry, "_refuse_held_resources", AsyncMock())
    monkeypatch.setattr(transport, "current_principal", lambda: _principal(manage=True))
    name = "afterglow_reservation_cancel"
    args = {"reservation_id": booking, "idempotency_key": "test-000001"}
    preview = await transport._call_tool(name, args)
    claim.assert_not_called()
    cancel.assert_not_called()
    assert preview["preview"]["destructive"] is True
    with pytest.raises(ValueError, match="does not match"):
        await transport._call_tool(name, {**args, "confirmation": "0" * 64})
    cancel.assert_not_called()
    assert (await transport._call_tool(name, {**args, "confirmation": preview["confirmation"]}))[
        "status"
    ] == "cancelled"
    cancel.assert_awaited_once()
    assert all(call.kwargs["operation"] == "update" for call in bind.await_args_list)


@pytest.mark.asyncio
async def test_reservation_read_service_storage_isolates_user_and_project(actor_connection, monkeypatch):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.models.db import GpuReservation
    from app.services.gpu_resident_status import GpuResidentVpn

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)
    records = {
        ("user", "project", "domain"): str(uuid4()),
        ("other-user", "project", "domain"): str(uuid4()),
        ("user", "other-project", "domain"): str(uuid4()),
        ("user", "project", "other-domain"): str(uuid4()),
    }
    try:
        async with engine.begin() as conn:
            await conn.run_sync(GpuReservation.__table__.create)
            await conn.run_sync(GpuResidentVpn.__table__.create)
        async with sessions.begin() as session:
            for (user, project, domain), booking in records.items():
                session.add(
                    GpuReservation(
                        reservation_id=booking,
                        domain_id=domain,
                        user_id=user,
                        project_id=project,
                        gpu_profile="gpu",
                        resource_class="GPU",
                        profile_fingerprint="a" * 64,
                        gpu_count=1,
                        starts_at=now - timedelta(minutes=5),
                        ends_at=now + timedelta(hours=1),
                        status="active",
                        instance_request={},
                        revision="r",
                        access_user=user,
                        floating_ip="192.0.2.1",
                    )
                )
        monkeypatch.setattr(tools.gpu_reservations, "_storage", sessions)
        context = registry.ConsumerCloudContext(_principal())
        own, *foreign = records.values()
        assert [row.reservation_id for row in (await tools._mine(context, registry.McpDomainArguments())).items] == [
            own
        ]
        assert (await tools._connection(context, tools.BookingId(reservation_id=own))).account == "user"
        for booking in foreign:
            with pytest.raises(ValueError, match="not_found"):
                await tools._connection(context, tools.BookingId(reservation_id=booking))
    finally:
        await engine.dispose()
