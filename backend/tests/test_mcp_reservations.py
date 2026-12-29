from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.models.gpu_reservations import floor_to_step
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
            "ends_at": (floor_to_step(datetime.now(UTC)) + timedelta(hours=1)).isoformat(),
            "access": {"user": "user", "host": "192.0.2.1", "command": "ssh user@192.0.2.1", "unexpected": "private"},
        }
    )
    monkeypatch.setattr(tools.gpu_resident_status, "own_reservation", own)
    context = registry.ConsumerCloudContext(_principal())
    args = tools.BookingId(reservation_id=booking)
    result = await tools._connection(context, args)
    assert result.ssh_command == "ssh user@192.0.2.1"
    assert set(result.model_dump()) == {
        "reservation_id",
        "state",
        "account",
        "address",
        "ssh_command",
        "vpn_required",
        "login_phase",
        "login_starts_at",
        "login_ends_at",
        "compute_starts_at",
        "compute_ends_at",
        "reconnect_at_compute_start",
    }
    own.return_value.update(
        status="scheduled",
        starts_at="2030-01-01T01:00:00+00:00",
        ends_at="2030-01-01T02:00:00+00:00",
        login_window={"phase": "pre", "starts_at": "2030-01-01T00:45:00+00:00", "ends_at": "2030-01-01T01:00:00+00:00"},
    )
    early = await tools._connection(context, args)
    assert early.ssh_command == result.ssh_command
    assert early.login_ends_at == early.compute_starts_at
    assert early.reconnect_at_compute_start
    own.return_value.update(
        status="completed",
        login_window={
            "phase": "post",
            "starts_at": "2030-01-01T02:00:00+00:00",
            "ends_at": "2030-01-01T02:15:00+00:00",
        },
    )
    after = await tools._connection(context, args)
    assert (after.ssh_command, after.login_phase) == (result.ssh_command, "post")
    assert after.login_ends_at > after.compute_ends_at and not after.reconnect_at_compute_start
    own.assert_awaited_with(
        {"user_id": "user", "project_id": "project", "domain_id": "domain", "username": "user", "roles": ["member"]},
        booking,
    )
    own.side_effect = HTTPException(404, "gpu_reservation_not_found")
    with pytest.raises(ValueError, match="not_found"):
        await tools._connection(context, args)


@pytest.mark.asyncio
async def test_cancel_requires_matching_preview_and_project_consent(actor_connection, monkeypatch):
    booking = str(uuid4())
    now = floor_to_step(datetime.now(UTC)).isoformat()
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

    from app.models.db import GpuReservation, GpuResidentInstance
    from app.services.gpu_resident_status import GpuResidentVpn

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    now = floor_to_step(datetime.now(UTC))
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
            await conn.run_sync(GpuResidentInstance.__table__.create)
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


def _mutation_harness(monkeypatch):
    bind = AsyncMock(side_effect=lambda principal, project, *, operation: principal)
    monkeypatch.setattr(registry, "resolve_principal_target", bind)
    claim = AsyncMock(return_value=SimpleNamespace(state="claimed", invocation_id="invocation"))
    monkeypatch.setattr(transport, "claim_mutation", claim)
    monkeypatch.setattr(transport, "fail_pre_dispatch", AsyncMock())
    monkeypatch.setattr(transport, "authorize_mutation_dispatch", AsyncMock(return_value=_principal(manage=True)))
    monkeypatch.setattr(transport, "complete_mutation", AsyncMock())
    monkeypatch.setattr(registry, "_refuse_held_resources", AsyncMock())
    monkeypatch.setattr(transport, "current_principal", lambda: _principal(manage=True))
    return bind, claim


def _row(booking, start, end, status="scheduled"):
    return {
        "reservation_id": booking,
        "status": status,
        "instance_id": None,
        "starts_at": start.isoformat(),
        "ends_at": end.isoformat(),
        "gpu_count": 1,
        "gpu_profile": None,
        "revision": "initial",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["resident", "on_demand"])
async def test_create_previews_then_dispatches_to_the_matching_service(actor_connection, monkeypatch, mode):
    bind, claim = _mutation_harness(monkeypatch)
    booking, resident = str(uuid4()), str(uuid4())
    start = floor_to_step(datetime.now(UTC)) + timedelta(days=1)
    end = start + timedelta(hours=1)
    request = {"reservation_id": booking, "starts_at": start.isoformat(), "ends_at": end.isoformat()}
    if mode == "resident":
        request.update(resident_id=resident, key_name="key")
    else:
        request["instance"] = {"image_id": "image", "flavor_id": "flavor", "key_name": "key"}
    settings = {"mode": mode, "resident_instances": [{"resident_id": resident, "status": "ready"}]}
    monkeypatch.setattr(tools.gpu_resident, "get_settings", AsyncMock(return_value=settings))
    on_resident = AsyncMock(return_value=_row(booking, start, end))
    on_demand = AsyncMock(return_value=_row(booking, start, end))
    monkeypatch.setattr(tools.gpu_resident, "create_resident_reservation", on_resident)
    monkeypatch.setattr(tools.gpu_reservations, "create_reservation", on_demand)
    name = "afterglow_reservation_create"
    args = {"booking": request, "idempotency_key": "test-create-1"}

    preview = await transport._call_tool(name, args)
    assert preview["preview"]["destructive"] is False
    claim.assert_not_called()
    on_resident.assert_not_called()
    on_demand.assert_not_called()

    result = await transport._call_tool(name, {**args, "confirmation": preview["confirmation"]})
    assert result["reservation_id"] == booking
    used, unused = (on_resident, on_demand) if mode == "resident" else (on_demand, on_resident)
    used.assert_awaited_once()
    unused.assert_not_called()
    assert all(call.kwargs["operation"] == "create" for call in bind.await_args_list)


@pytest.mark.asyncio
async def test_extend_previews_own_booking_and_rejects_changed_arguments(actor_connection, monkeypatch):
    bind, claim = _mutation_harness(monkeypatch)
    booking = str(uuid4())
    start = floor_to_step(datetime.now(UTC)) - timedelta(minutes=15)
    end = start + timedelta(hours=1)
    later = end + timedelta(hours=1)
    own = AsyncMock(return_value=_row(booking, start, end, "active"))
    monkeypatch.setattr(tools.gpu_resident_status, "own_reservation", own)
    options = AsyncMock(return_value={"extendable": True, "latest_ends_at": later.isoformat()})
    monkeypatch.setattr(tools.gpu_reservation_extension, "options", options)
    extend = AsyncMock(return_value=_row(booking, start, later, "active"))
    monkeypatch.setattr(tools.gpu_reservation_extension, "extend", extend)
    name = "afterglow_reservation_extend"
    args = {
        "reservation_id": booking,
        "extension": {"ends_at": later.isoformat()},
        "idempotency_key": "test-extend-1",
    }

    preview = await transport._call_tool(name, args)
    claim.assert_not_called()
    extend.assert_not_called()
    shorter = {"ends_at": (later - timedelta(minutes=15)).isoformat()}
    with pytest.raises(ValueError, match="does not match"):
        await transport._call_tool(name, {**args, "extension": shorter, "confirmation": preview["confirmation"]})
    extend.assert_not_called()
    result = await transport._call_tool(name, {**args, "confirmation": preview["confirmation"]})
    assert result["ends_at"] == later.isoformat()
    extend.assert_awaited_once()
    assert all(call.kwargs["operation"] == "update" for call in bind.await_args_list)

    own.side_effect = HTTPException(404, "gpu_reservation_not_found")
    with pytest.raises(ValueError, match="not_found"):
        await transport._call_tool(name, args)
    extend.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "minutes", "transition"),
    [("scheduled", 30, "unstarted"), ("active", -30, "running"), ("active", 30, None), ("completed", -30, None)],
)
async def test_the_cancel_preview_says_whether_the_booking_runs(
    actor_connection, monkeypatch, status, minutes, transition
):
    start = datetime.now(UTC) + timedelta(minutes=minutes)
    row = {"reservation_id": "id", "status": status, "starts_at": start.isoformat(), "revision": "r"}
    monkeypatch.setattr(tools.gpu_resident_status, "own_reservation", AsyncMock(return_value=row))
    context = registry.ConsumerCloudContext(_principal(manage=True))
    call = tools._cancel_preview(context, tools.BookingId(reservation_id=str(uuid4())))
    if transition is None:
        with pytest.raises(ValueError, match="gpu_reservation_not_active"):
            await call
    else:
        assert transition in (await call).intended_transition


@pytest.mark.asyncio
async def test_a_key_is_previewed_by_its_fingerprint_and_the_result_says_whether_it_works(
    actor_connection, monkeypatch
):
    booking = str(uuid4())
    key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEB"
    print_ = tools.ssh_key_identity(key)[2]
    row = {"reservation_id": booking, "mode": "resident", "status": "active", "revision": "r"}
    own = AsyncMock(return_value=row)
    monkeypatch.setattr(tools.gpu_resident_status, "own_reservation", own)
    access = {"keys": [{"fingerprint": print_}], "update": {"state": "pending", "error_code": None}}
    add = AsyncMock(return_value={**row, "ssh_access": access})
    monkeypatch.setattr(tools.gpu_booking_keys, "add", add)
    context = registry.ConsumerCloudContext(_principal(manage=True))
    args = tools.AddKey(reservation_id=booking, key={"ssh_public_key": key})
    preview = await tools._add_key_preview(context, args)
    assert print_ in preview.intended_transition and key not in str(preview)
    add.assert_not_awaited()
    result = await tools._add_key(context, args)
    assert (result.state, result.error_code, result.fingerprints) == ("pending", None, [print_])
    assert add.await_args.args[2:] == (booking, args.key)
    for changes, code in (({"mode": "on_demand"}, "resident_only"), ({"status": "completed"}, "ended")):
        own.return_value = {**row, **changes}
        with pytest.raises(ValueError, match=f"gpu_booking_keys_{code}"):
            await tools._add_key_preview(context, args)


def test_finish_is_only_in_catalogue_5_and_needs_write_update_consent():
    name = "afterglow_reservation_finish"
    entry = registry.entry_by_name(name)
    assert (entry.operation, entry.minimum_scope, entry.destructive) == ("update", "mcp:write", True)
    writer = _principal(manage=True)
    for version in (1, 2, 3, 4):
        assert entry not in registry.enabled_entries(replace(writer, catalogue_version=version))
    assert entry in registry.enabled_entries(replace(writer, catalogue_version=5))
    assert entry not in registry.enabled_entries(replace(_principal(), catalogue_version=5))
    # A connection approved on 1.58.40 (catalogue 4) keeps exactly its tool list: key_add, not finish.
    released = registry.enabled_entries(replace(writer, catalogue_version=4))
    assert registry.entry_by_name("afterglow_reservation_key_add") in released
    assert set(registry.enabled_entries(replace(writer, catalogue_version=5))) - set(released) == {entry}


def _finish_row(**changes):
    now = floor_to_step(datetime.now(UTC))
    return {
        "reservation_id": str(uuid4()),
        "mode": "on_demand",
        "status": "active",
        "instance_id": "server",
        "starts_at": (now - timedelta(hours=1)).isoformat(),
        "ends_at": (now + timedelta(hours=1)).isoformat(),
        "gpu_count": 1,
        "gpu_profile": None,
        "revision": "initial",
        **changes,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "changes,refusal",
    [
        ({}, None),
        ({"status": "starting"}, None),
        # The service accepts these; a resident instance ID may be hidden from the preview.
        ({"mode": "resident", "instance_id": None}, None),
        ({"mode": "resident", "status": "scheduled", "instance_id": None}, None),
        ({"status": "completed"}, "already_ended"),
        ({"status": "cancelled"}, "already_ended"),
        ({"status": "failed"}, "already_ended"),
        ({"status": "scheduled", "starts_at": "2099-01-01T00:00:00+00:00"}, "not_started"),
        ({"status": "scheduled", "instance_id": None}, "not_active"),
        ({"instance_id": None}, "not_active"),
        ({"status": "provisioning"}, "not_active"),
    ],
)
async def test_finish_preview_explains_what_cannot_be_ended(actor_connection, monkeypatch, changes, refusal):
    row = _finish_row(**changes)
    monkeypatch.setattr(tools.gpu_resident_status, "own_reservation", AsyncMock(return_value=row))
    context = registry.ConsumerCloudContext(_principal(manage=True))
    args = tools.BookingId(reservation_id=row["reservation_id"])
    if refusal:
        with pytest.raises(ValueError, match=f"gpu_reservation_{refusal}"):
            await tools._finish_preview(context, args)
    else:
        preview = await tools._finish_preview(context, args)
        assert (preview.destructive, preview.fingerprint) == (True, "initial")


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["personal", "account"])
async def test_finish_is_refused_in_a_personal_space(actor_connection, monkeypatch, kind):
    monkeypatch.setattr(tools.space_policy.account_spaces, "configured_domain_kind", lambda _: kind)
    finish = AsyncMock()
    monkeypatch.setattr(tools.gpu_reservations, "finish_reservation", finish)
    context = registry.ConsumerCloudContext(_principal())
    args = tools.BookingId(reservation_id=str(uuid4()))
    for call in (tools._finish_preview, tools._finish):
        with pytest.raises(ValueError, match="Reservation request refused"):
            await call(context, args)
    finish.assert_not_awaited()


@pytest.mark.asyncio
async def test_finish_refuses_other_bookings_and_project_readers(monkeypatch):
    roles = ["member"]

    @asynccontextmanager
    async def connection(_):
        yield SimpleNamespace(_afterglow_domain_id="domain", _afterglow_username="user", _afterglow_roles=roles)

    monkeypatch.setattr(registry.ConsumerCloudContext, "openstack_connection", connection)
    own = AsyncMock(side_effect=HTTPException(404, "gpu_reservation_not_found"))
    monkeypatch.setattr(tools.gpu_resident_status, "own_reservation", own)
    finish = AsyncMock(side_effect=HTTPException(404, "gpu_reservation_not_found"))
    monkeypatch.setattr(tools.gpu_reservations, "finish_reservation", finish)
    context = registry.ConsumerCloudContext(_principal(manage=True))
    args = tools.BookingId(reservation_id=str(uuid4()))
    for call in (tools._finish_preview, tools._finish):
        with pytest.raises(ValueError, match="gpu_reservation_not_found"):
            await call(context, args)
    own.reset_mock()
    finish.reset_mock()
    roles[:] = ["reader"]
    for call in (tools._finish_preview, tools._finish):
        with pytest.raises(ValueError, match="request_denied"):
            await call(context, args)
    own.assert_not_awaited()
    finish.assert_not_awaited()


@pytest.mark.asyncio
async def test_finish_confirms_then_calls_the_web_service_once(actor_connection, monkeypatch):
    row = _finish_row()
    principal = replace(_principal(manage=True), catalogue_version=5)
    monkeypatch.setattr(tools.gpu_resident_status, "own_reservation", AsyncMock(return_value=row))
    finish = AsyncMock(return_value={**row, "status": "completed"})
    monkeypatch.setattr(tools.gpu_reservations, "finish_reservation", finish)
    bind = AsyncMock(side_effect=lambda principal, project, *, operation: principal)
    monkeypatch.setattr(registry, "resolve_principal_target", bind)
    claim = AsyncMock(return_value=SimpleNamespace(state="claimed", invocation_id="invocation"))
    monkeypatch.setattr(transport, "claim_mutation", claim)
    monkeypatch.setattr(transport, "fail_pre_dispatch", AsyncMock())
    monkeypatch.setattr(transport, "authorize_mutation_dispatch", AsyncMock(return_value=principal))
    complete = AsyncMock()
    monkeypatch.setattr(transport, "complete_mutation", complete)
    monkeypatch.setattr(registry, "_refuse_held_resources", AsyncMock())
    monkeypatch.setattr(transport, "current_principal", lambda: principal)
    name = "afterglow_reservation_finish"
    args = {"reservation_id": row["reservation_id"], "idempotency_key": "test-000001"}
    preview = await transport._call_tool(name, args)
    claim.assert_not_called()
    finish.assert_not_called()
    result = await transport._call_tool(name, {**args, "confirmation": preview["confirmation"]})
    assert result["status"] == "completed"
    finish.assert_awaited_once()
    assert finish.await_args.args[2] == row["reservation_id"]
    claim.assert_awaited_once()
    assert complete.await_args.kwargs["result"] == result
    assert all(call.kwargs["operation"] == "update" for call in bind.await_args_list)
