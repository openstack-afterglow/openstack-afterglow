"""Reservation VPN against a stateful fake Waygate that enforces the real ownership and trust rules."""

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api import deps, space_deps
from app.api.compute import gpu_vpn as routes
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_vpn import GpuResidentVpn, GpuVpnGateway, GpuVpnProfile
from app.services import domain_scope, gpu_resident, gpu_vpn, gpu_vpn_waygate
from app.services import gpu_reservations as base
from app.services import gpu_vpn_reconcile as worker

NOW = datetime.now(UTC).replace(microsecond=0)
LATER = timedelta(minutes=3)
PRIVATE_KEY = "PRIVATE-KEY-MATERIAL"
PSK = "PRESHARED-KEY-MATERIAL"
VM_PROJECT = "vm-project"
MEMBERS = {"manager", "alice", "bob"}  # project members in Keystone; "guest" is not one
RealClient = httpx.AsyncClient


def person(user, project="booking-project"):
    return {"domain_id": "d", "project_id": project, "user_id": user, "token": f"{user}@{project}"}


MANAGER, ALICE, BOB, GUEST = person("manager", VM_PROJECT), person("alice"), person("bob"), person("guest")


class Crash(BaseException):
    pass


class FakeWaygate:
    """Tokens are ``user@project``; the resident delegation is ``trust:manager@project``."""

    def __init__(self):
        self.servers, self.networks, self.clients = {}, {}, {}
        self.calls, self.fail = [], {}
        self.policy = True
        self.schema = True  # Whether the API publishes destination policies; None means it does not answer.
        self.boot_status = "ACTIVE"
        self.agent_alive = True  # Whether the gateway VM polls and applies the stored state.
        self.agent_ok = True  # Whether its last attempt to apply that state succeeded.
        self.slow_delete = False  # Whether a deleted server stays listed until ``finish_deletes``.
        self.counter = 0

    def add_server(self, name, **values):
        self.counter += 1
        server = {
            "id": f"server-{self.counter}",
            "project_id": VM_PROJECT,
            "name": name,
            "status": self.boot_status,
            "tunnel_cidr": "10.8.0.0/24",
            **values,
        }
        self.servers[server["id"]] = server
        return server

    def add_client(self, server_id, name, owner, destinations=None):
        self.counter += 1
        client = {
            "id": f"client-{self.counter}",
            "server_id": server_id,
            "project_id": VM_PROJECT,
            "name": name,
            "owner_user_id": owner,
            "enabled": True,
            "allowed_destinations": destinations,
            "updated_at": NOW.isoformat(),
        }
        self.clients[client["id"]] = client
        return client

    def finish_deletes(self):
        for server_id in [key for key, item in self.servers.items() if item["status"] == "DELETING"]:
            del self.servers[server_id]
            self.networks.pop(server_id, None)
            self.clients = {k: v for k, v in self.clients.items() if v["server_id"] != server_id}

    def diagnostics(self):
        seen = NOW + (timedelta(days=1) if self.agent_alive else -timedelta(minutes=1))
        return {
            "verdict": "ok" if self.agent_alive else "not_polling",
            "last_desired_state_at": seen.isoformat(),
            "last_status_at": (seen + timedelta(seconds=1)).isoformat(),
            "last_status": {"diagnostics": {"reconcile_ok": self.agent_ok}},
        }

    def view(self, server):
        return {**server, "supports_destination_policy": self.policy}

    def apply(self, op, trust, user, parts, body):
        if op in {"POST server", "DELETE server", "POST network", "DELETE network"} and trust:
            return 403, {"detail": "Waygate action is not authorized"}
        server = self.servers.get(parts[0]) if parts else None
        if parts and server is None:
            return 404, {"detail": "missing"}
        if op == "GET server":
            return 200, self.view(server) if server else [self.view(item) for item in self.servers.values()]
        if op == "POST server":
            return 201, self.view(self.add_server(body["name"]))
        if op == "DELETE server":
            server["status"] = "DELETING"
            if not self.slow_delete:
                self.finish_deletes()
            return 202, {"ok": True}
        if op == "GET diagnostics":
            return 200, self.diagnostics()
        if op == "GET network":
            return 200, self.networks.get(server["id"], [])
        if op == "POST network":
            rows = self.networks.setdefault(server["id"], [])
            if any(item["network_id"] == body["network_id"] for item in rows):
                return 409, {"detail": "duplicate"}
            rows.append({"id": 1, "project_id": VM_PROJECT, "network_id": body["network_id"], "status": "ACTIVE"})
            return 201, rows[-1]
        if op == "GET client" and len(parts) == 4:
            client = self.clients[parts[2]]
            if trust or client["owner_user_id"] != user or not client["enabled"]:
                return 403, {"detail": "Only your assigned enabled client profile may be downloaded"}
            allowed = [item["cidr"] for item in client["allowed_destinations"]] + ["10.8.0.1/32"]
            return 200, (
                f"[Interface]\nPrivateKey = {PRIVATE_KEY}\nAddress = 10.8.0.9/32\n\n[Peer]\nPresharedKey = {PSK}\n"
                f"AllowedIPs = {', '.join(allowed)}\nEndpoint = 203.0.113.1:51820\n"
            )
        if op == "GET client":
            return 200, [item for item in self.clients.values() if item["server_id"] == server["id"]]
        if op == "POST client":
            if self.policy is not True and "allowed_destinations" in body:
                return 409, {"detail": "destination_policy_unsupported"}
            if body["owner_user_id"] not in MEMBERS:
                return 422, {"detail": "Client owner must be an enabled project member or system admin"}
            if any(c["name"] == body["name"] for c in self.clients.values()):
                return 409, {"detail": "duplicate"}
            client = self.add_client(server["id"], body["name"], body["owner_user_id"], body["allowed_destinations"])
            return 201, {**client, "tunnel_conf": None}
        client = self.clients.get(parts[2])
        if client is None:
            return 404, {"detail": "missing"}
        if op == "PATCH client":
            if self.policy is not True and "allowed_destinations" in body:
                return 409, {"detail": "destination_policy_unsupported"}
            if any(item["cidr"].startswith("10.8.0.") for item in body.get("allowed_destinations") or []):
                return 422, {"detail": "destination CIDRs must not overlap the tunnel subnet"}
            client.update(body)
            return 200, client
        assert op == "DELETE client"
        del self.clients[client["id"]]
        return 204, None

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/openapi.json":
            if self.schema is None:
                raise httpx.ConnectError("down")
            fields = {"id": {}} | ({"supports_destination_policy": {}} if self.schema else {})
            info = {"WaygateServerInfo": {"properties": fields}}
            return httpx.Response(200, json={"components": {"schemas": info}})
        parts = [part for part in request.url.path.split("/") if part][2:]
        kind = (
            {"networks": "network", "clients": "client", "diagnostics": "diagnostics"}.get(parts[1])
            if len(parts) > 1
            else "server"
        )
        op = f"{request.method} {kind}"
        token = request.headers["x-auth-token"]
        trust, (user, project) = token.startswith("trust:"), token.removeprefix("trust:").split("@")
        assert project == VM_PROJECT == request.headers["x-project-id"]
        self.calls.append((op, "trust" if trust else user))
        mode = self.fail.get(op)
        if mode == "crash-before":
            raise Crash
        if mode == "lost-before":
            raise httpx.ConnectError(f"{PRIVATE_KEY} in a transport error")
        status, body = self.apply(op, trust, user, parts, json.loads(request.content or b"null"))
        if mode == "crash-after":
            raise Crash
        if mode == "lost-after":
            raise httpx.ReadTimeout(f"{PRIVATE_KEY} in a transport error")
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body) if body is not None else httpx.Response(status)

    def writes(self, op):
        return sum(call[0] == op for call in self.calls)


@pytest_asyncio.fixture
async def env(monkeypatch, tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'vpn.sqlite'}")
    async with engine.begin() as conn:
        for model in (GpuReservation, GpuResidentInstance, GpuResidentVpn, GpuVpnGateway, GpuVpnProfile):
            await conn.run_sync(model.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    waygate = FakeWaygate()
    settings = SimpleNamespace(service_waygate_enabled=True, ssl_verify=True)

    async def native(call, *args, **kwargs):
        return call(*args, **kwargs)

    @asynccontextmanager
    async def connection(resident):
        yield SimpleNamespace(session=SimpleNamespace(get_token=lambda: f"trust:manager@{resident.project_id}"))

    def rescope(token, project, **_):
        user = token.split("@")[0]
        if user not in MEMBERS:
            raise HTTPException(403, "Native project access was rejected")
        return {"token": f"{user}@{project}"}

    monkeypatch.setattr(base, "get_session_factory", lambda: factory)
    monkeypatch.setattr(base, "is_db_available", lambda: True)
    monkeypatch.setattr(base, "_lock_profiles", AsyncMock())
    monkeypatch.setattr(base, "_clock", lambda now=None: (now or NOW).astimezone(UTC))
    monkeypatch.setattr(gpu_vpn, "run_native", native)
    monkeypatch.setattr(worker, "run_native", native)
    monkeypatch.setattr(gpu_resident, "_resident_connection", connection)
    monkeypatch.setattr("app.services.keystone.validate_session", rescope)
    monkeypatch.setattr(
        domain_scope, "principal_is_domain_manager", AsyncMock(side_effect=lambda p, **_: p["user_id"] == "manager")
    )
    for module in (gpu_vpn, worker, gpu_vpn_waygate):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    monkeypatch.setattr(gpu_vpn_waygate, "_probe", None)
    monkeypatch.setattr(gpu_vpn_waygate, "_base_url", AsyncMock(return_value="http://waygate.test/v1"))
    monkeypatch.setattr(
        gpu_vpn_waygate.httpx,
        "AsyncClient",
        lambda **_: RealClient(transport=httpx.MockTransport(waygate.handle)),
    )
    yield SimpleNamespace(db=factory, waygate=waygate, settings=settings)
    await engine.dispose()


async def add_resident(env, name="vm-a", address="10.0.0.11", *, network="net", private=True, enabled=False, ports=()):
    resident_id = str(uuid4())
    async with env.db() as session:
        session.add(
            GpuResidentInstance(
                resident_id=resident_id,
                domain_id="d",
                project_id=VM_PROJECT,
                created_by="manager",
                name=name,
                gpu_profile="gpu",
                resource_class="gpu",
                gpu_count=1,
                profile_fingerprint="f" * 64,
                instance_request={},
                status="ready",
                trust_id="trust",
                floating_ip=address,
            )
        )
        session.add(
            GpuResidentVpn(
                resident_id=resident_id,
                domain_id="d",
                project_id=VM_PROJECT,
                private_only=private,
                manager_enabled=enabled,
                ports=list(ports),
                network_id=network,
                subnet_id="subnet",
                address=address,
                updated_at=NOW.replace(tzinfo=None),
            )
        )
        await session.commit()
    return resident_id


async def book(env, resident_id, user="alice", status="active", start=-1, end=2):
    reservation_id = str(uuid4())
    async with env.db() as session:
        session.add(
            GpuReservation(
                reservation_id=reservation_id,
                domain_id="d",
                project_id="booking-project",
                user_id=user,
                gpu_profile="gpu",
                resource_class="gpu",
                gpu_count=1,
                profile_fingerprint="f" * 64,
                instance_request={},
                revision="a" * 32,
                mode="resident",
                resident_id=resident_id,
                access_user=user,
                status=status,
                starts_at=(NOW + timedelta(hours=start)).replace(tzinfo=None),
                ends_at=(NOW + timedelta(hours=end)).replace(tzinfo=None),
            )
        )
        await session.commit()
    return reservation_id


async def change(env, model, key, **values):
    async with env.db() as session:
        row = await session.get(model, key)
        for name, value in values.items():
            setattr(row, name, value)
        await session.commit()


async def rows(env, model):
    from sqlalchemy import select

    async with env.db() as session:
        return list(await session.scalars(select(model)))


async def gateway(env, resident_id):
    view = await gpu_vpn.ensure_gateway(MANAGER, resident_id)
    return view["gateways"][0]["gateway_id"]


async def ready_profile(env, resident_id, principal=ALICE):
    gateway_id = await gateway(env, resident_id)
    await gpu_vpn.choose(principal, gateway_id, [resident_id])
    await worker.tick(now=NOW)
    return gateway_id


def cidrs(client):
    return [item["cidr"] for item in client["allowed_destinations"]]


# Gateway ----------------------------------------------------------------------------------------------------------


async def test_manager_request_creates_one_shared_gateway_with_their_own_token(env):
    first, second = await add_resident(env), await add_resident(env, "vm-b", "10.0.0.12")
    users_own = env.waygate.add_server("my-own-gateway")
    gateway_id = await gateway(env, first)
    assert await gateway(env, second) == gateway_id
    assert env.waygate.writes("POST server") == env.waygate.writes("POST network") == 1
    assert ("POST server", "manager") in env.waygate.calls
    assert env.waygate.servers[users_own["id"]] == users_own  # Someone else's gateway is neither reused nor changed.
    view = await gpu_vpn.overview(MANAGER)
    assert view["gateways"][0]["state"] == "ready"


async def test_gateways_are_separate_per_network(env):
    assert await gateway(env, await add_resident(env)) is not None
    await gateway(env, await add_resident(env, "vm-b", "10.1.0.5", network="other"))
    assert env.waygate.writes("POST server") == 2


async def test_the_worker_observes_but_never_writes_gateways(env):
    env.waygate.boot_status = "PROVISIONING"
    gateway_id = await gateway(env, await add_resident(env))
    env.waygate.servers["server-1"]["status"] = "ACTIVE"
    await worker.tick(now=NOW)
    (row,) = await rows(env, GpuVpnGateway)
    assert (row.id, row.step) == (gateway_id, "attach")
    assert (await gpu_vpn.overview(MANAGER))["gateways"][0]["state"] == "action"
    assert not [call for call in env.waygate.calls if call[1] == "trust" and not call[0].startswith("GET")]
    await gateway(env, (await rows(env, GpuResidentInstance))[0].resident_id)
    assert (await rows(env, GpuVpnGateway))[0].step == "ready"


@pytest.mark.parametrize("mode", ["crash-before", "crash-after", "lost-before", "lost-after"])
@pytest.mark.parametrize("op", ["POST server", "POST network", "GET server", "GET network"])
async def test_gateway_survives_a_crash_or_lost_reply_at_every_call(env, op, mode):
    resident_id = await add_resident(env)
    env.waygate.fail = {op: mode}
    try:
        await gpu_vpn.ensure_gateway(MANAGER, resident_id)
    except Crash:
        pass
    env.waygate.fail = {}
    # An immediate second click must not repeat a create whose result is still unknown.
    await gpu_vpn.ensure_gateway(MANAGER, resident_id)
    if op.startswith("POST"):
        assert env.waygate.writes(op) == 1
    row = (await rows(env, GpuVpnGateway))[0]
    await worker.advance_gateway(
        gpu_vpn_waygate.Waygate(f"manager@{VM_PROJECT}", VM_PROJECT), row, NOW + LATER, own_token=True
    )
    assert (await rows(env, GpuVpnGateway))[0].step == "ready"
    assert len(env.waygate.servers) == 1 and len(env.waygate.networks["server-1"]) == 1


async def test_failed_gateway_shows_a_reason_and_retry_replaces_only_our_server(env):
    resident_id = await add_resident(env)
    env.waygate.boot_status = "ERROR"
    await gateway(env, resident_id)
    failed = (await gpu_vpn.overview(MANAGER))["gateways"][0]
    assert (failed["state"], failed["last_error_code"]) == ("failed", "gpu_vpn_gateway_failed")
    env.waygate.boot_status = "ACTIVE"
    await gateway(env, resident_id)
    assert (await gpu_vpn.overview(MANAGER))["gateways"][0]["state"] == "ready"
    assert list(env.waygate.servers) == ["server-2"]


async def test_gateway_replacement_invalidates_issued_files(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await ready_profile(env, resident_id)
    await gpu_vpn.configuration(ALICE, gateway_id)
    env.waygate.servers.clear()
    env.waygate.clients.clear()
    await worker.tick(now=NOW)
    assert (await rows(env, GpuVpnProfile))[0].applied == []
    await gateway(env, resident_id)
    await worker.tick(now=NOW)
    (row,) = await rows(env, GpuVpnProfile)
    assert (row.generation, row.step, row.issued_addresses) == (2, "ready", None)


async def test_only_an_unused_gateway_can_be_removed(env):
    resident_id = await add_resident(env)
    gateway_id = await gateway(env, resident_id)
    with pytest.raises(HTTPException, match="gpu_vpn_gateway_in_use"):
        await gpu_vpn.remove_gateway(MANAGER, gateway_id)
    async with env.db() as session:
        await session.delete(await session.get(GpuResidentVpn, resident_id))
        await session.commit()
    others = env.waygate.add_server("someone-elses")
    assert (await gpu_vpn.overview(MANAGER))["gateways"][0]["unused"] is True
    await worker.tick(now=NOW)
    assert env.waygate.writes("DELETE server") == 0  # Nothing deletes it automatically.
    env.waygate.fail = {"DELETE server": "lost-after"}
    await gpu_vpn.remove_gateway(MANAGER, gateway_id)
    env.waygate.fail = {}
    await gpu_vpn.remove_gateway(MANAGER, gateway_id)
    assert await rows(env, GpuVpnGateway) == []
    assert list(env.waygate.servers) == [others["id"]]


# Reservation to destinations ---------------------------------------------------------------------------------------


async def test_destinations_are_only_selected_instances_with_an_own_active_booking(env):
    active = await add_resident(env, "a", "10.0.0.11", ports=[8888])
    scheduled = await add_resident(env, "b", "10.0.0.12")
    not_chosen = await add_resident(env, "c", "10.0.0.13")
    someone_elses = await add_resident(env, "d", "10.0.0.14")
    await book(env, active)
    await book(env, scheduled, status="scheduled", start=1, end=3)
    await book(env, not_chosen)
    await book(env, someone_elses, user="bob")
    gateway_id = await gateway(env, active)
    with pytest.raises(HTTPException, match="gpu_vpn_reservation_required"):
        await gpu_vpn.choose(ALICE, gateway_id, [someone_elses])
    await gpu_vpn.choose(ALICE, gateway_id, [active, scheduled])
    await worker.tick(now=NOW)
    client = next(item for item in env.waygate.clients.values() if item["owner_user_id"] == "alice")
    assert client["enabled"]
    assert client["allowed_destinations"] == [{"cidr": "10.0.0.11/32", "protocol": "tcp", "ports": [22, 8888]}]


@pytest.mark.parametrize("ending", ["time", "completed", "cancelled", "failed"])
async def test_ending_a_booking_closes_access_and_the_same_file_works_next_time(env, ending):
    resident_id = await add_resident(env)
    reservation_id = await book(env, resident_id)
    await ready_profile(env, resident_id)
    (client,) = env.waygate.clients.values()
    assert cidrs(client) == ["10.0.0.11/32"]
    now = NOW + timedelta(hours=2) if ending == "time" else NOW
    if ending != "time":
        await change(env, GpuReservation, reservation_id, status=ending)
    await worker.tick(now=now)
    assert client["allowed_destinations"] == [] and client["enabled"] is False
    assert (await rows(env, GpuVpnProfile))[0].applied == []
    # The next booking reopens the same key; no new choice or file is needed.
    await book(env, resident_id, start=2, end=5)
    await worker.tick(now=NOW + timedelta(hours=3))
    assert client["enabled"] and cidrs(client) == ["10.0.0.11/32"]
    assert env.waygate.writes("POST client") == 1


async def test_one_profile_for_many_bookings(env):
    first, second = await add_resident(env), await add_resident(env, "vm-b", "10.0.0.12")
    for resident_id in (first, second):
        await book(env, resident_id)
        await book(env, resident_id, status="scheduled", start=5, end=6)
    gateway_id = await gateway(env, first)
    await gpu_vpn.choose(ALICE, gateway_id, [first])
    await worker.tick(now=NOW)
    await gpu_vpn.choose(ALICE, gateway_id, [first, second])
    await worker.tick(now=NOW)
    (client,) = env.waygate.clients.values()
    assert sorted(cidrs(client)) == ["10.0.0.11/32", "10.0.0.12/32"]


async def test_drift_made_in_waygate_is_corrected(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    await ready_profile(env, resident_id)
    (client,) = env.waygate.clients.values()
    client["allowed_destinations"] = None
    await worker.tick(now=NOW)
    assert cidrs(client) == ["10.0.0.11/32"]


async def test_disabling_vpn_closes_access_and_removal_waits_for_it(env):
    resident_id = await add_resident(env, private=False, enabled=True)
    await book(env, resident_id)
    await ready_profile(env, resident_id)
    (resident,) = await rows(env, GpuResidentInstance)
    await change(env, GpuResidentInstance, resident_id, status="removing")
    assert await gpu_vpn.withdrawn(resident) is False
    await gpu_resident._remove_resident_resources(resident, NOW)
    (resident,) = await rows(env, GpuResidentInstance)
    assert resident.last_error_code == "gpu_resident_vpn_release_pending"
    await worker.tick(now=NOW)
    assert await gpu_vpn.withdrawn(resident) is True
    (client,) = env.waygate.clients.values()
    assert client["allowed_destinations"] == []


# Profile crash safety ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["crash-before", "crash-after", "lost-before", "lost-after"])
@pytest.mark.parametrize("op", ["GET client", "POST client", "PATCH client"])
async def test_profile_survives_a_crash_or_lost_reply_at_every_call(env, op, mode):
    resident_id = await add_resident(env)
    reservation_id = await book(env, resident_id)
    gateway_id = await gateway(env, resident_id)
    await gpu_vpn.choose(ALICE, gateway_id, [resident_id])
    env.waygate.fail = {op: mode}
    await worker.tick(now=NOW)
    # Whatever Waygate has open now, our row must already admit it.
    possible = [item["cidr"] for item in (await rows(env, GpuVpnProfile))[0].applied]
    assert all(set(cidrs(client)) <= set(possible) for client in env.waygate.clients.values())
    env.waygate.fail = {}
    await worker.tick(now=NOW)
    if op == "POST client":
        assert env.waygate.writes(op) == 1  # Not repeated while the first result is unknown.
    await worker.tick(now=NOW + LATER)
    (client,) = env.waygate.clients.values()
    assert cidrs(client) == ["10.0.0.11/32"]
    # Withdrawal through the same failure.
    await change(env, GpuReservation, reservation_id, status="completed")
    env.waygate.fail = {op: mode}
    await worker.tick(now=NOW + LATER)
    env.waygate.fail = {}
    await worker.tick(now=NOW + LATER)
    assert client["allowed_destinations"] == [] and not client["enabled"]


@pytest.mark.parametrize("mode", ["crash-before", "crash-after", "lost-before", "lost-after", None])
async def test_issue_again_replaces_the_key(env, mode):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await ready_profile(env, resident_id)
    (old,) = env.waygate.clients
    await gpu_vpn.reissue(ALICE, gateway_id)
    with pytest.raises(HTTPException, match="gpu_vpn_profile_not_ready"):
        await gpu_vpn.configuration(ALICE, gateway_id)
    env.waygate.fail = {"DELETE client": mode} if mode else {}
    await worker.tick(now=NOW)
    env.waygate.fail = {}
    await worker.tick(now=NOW + LATER)
    (new,) = env.waygate.clients
    assert new != old
    assert PRIVATE_KEY in (await gpu_vpn.configuration(ALICE, gateway_id))["config"]


async def test_a_profile_deleted_in_waygate_is_not_silently_recreated(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await ready_profile(env, resident_id)
    env.waygate.clients.clear()
    await worker.tick(now=NOW)
    profile = (await gpu_vpn.overview(ALICE))["gateways"][0]["profile"]
    assert (profile["state"], profile["last_error_code"]) == ("blocked", "gpu_vpn_profile_missing")
    await gpu_vpn.reissue(ALICE, gateway_id)
    await worker.tick(now=NOW)
    assert (await gpu_vpn.overview(ALICE))["gateways"][0]["profile"]["state"] == "ready"


async def test_a_client_of_another_owner_is_never_adopted_or_changed(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await gateway(env, resident_id)
    await gpu_vpn.choose(ALICE, gateway_id, [resident_id])
    (row,) = await rows(env, GpuVpnProfile)
    foreign = env.waygate.add_client("server-1", f"{worker.profile_prefix(row)}1", "bob")
    before = dict(foreign)
    await worker.tick(now=NOW)
    assert foreign == before
    assert (await rows(env, GpuVpnProfile))[0].last_error_code == "gpu_vpn_profile_identity_unverified"


# Policy support, membership and isolation --------------------------------------------------------------------------


@pytest.mark.parametrize("policy", [False, None])
async def test_no_profile_without_gateway_enforcement(env, policy):
    env.waygate.policy = policy
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await ready_profile(env, resident_id)
    assert env.waygate.clients == {} and env.waygate.writes("POST client") == 0
    assert (await gpu_vpn.overview(ALICE))["gateways"][0]["state"] == ("unsupported" if policy is False else "working")
    with pytest.raises(HTTPException) as caught:
        await gpu_vpn.configuration(ALICE, gateway_id)
    assert caught.value.status_code == 409


async def test_losing_enforcement_disables_existing_profiles(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await ready_profile(env, resident_id)
    env.waygate.policy = False
    # The stored state is still "ready", so the download must check Waygate itself.
    with pytest.raises(HTTPException, match="gpu_vpn_destination_policy_unsupported"):
        await gpu_vpn.configuration(ALICE, gateway_id)
    await worker.tick(now=NOW)
    (client,) = env.waygate.clients.values()
    assert client["enabled"] is False


async def test_a_member_booking_from_another_project_uses_their_own_token(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await ready_profile(env, resident_id)
    await gpu_vpn.configuration(ALICE, gateway_id)
    assert ("GET client", "alice") in env.waygate.calls


async def test_a_user_outside_the_project_is_refused_clearly_and_nothing_is_opened(env):
    resident_id = await add_resident(env)
    await book(env, resident_id, user="guest")
    gateway_id = await ready_profile(env, resident_id, GUEST)
    profile = (await gpu_vpn.overview(GUEST))["gateways"][0]["profile"]
    assert (profile["state"], profile["last_error_code"]) == ("blocked", "gpu_vpn_owner_not_eligible")
    assert env.waygate.clients == {}  # In particular no profile owned by the manager as a workaround.
    # After Waygate or the membership changes, saving the choice again retries.
    MEMBERS.add("guest")
    try:
        await gpu_vpn.choose(GUEST, gateway_id, [resident_id])
        await worker.tick(now=NOW)
        assert (await gpu_vpn.overview(GUEST))["gateways"][0]["profile"]["state"] == "ready"
    finally:
        MEMBERS.discard("guest")


async def test_users_cannot_see_or_download_each_others_profiles(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await ready_profile(env, resident_id)
    bob = await gpu_vpn.overview(BOB)
    assert bob["gateways"] == [] and bob["residents"][0]["address"] is None
    for principal in (BOB, MANAGER):
        for call in (gpu_vpn.configuration, gpu_vpn.reissue):
            with pytest.raises(HTTPException, match="gpu_vpn_profile_not_found"):
                await call(principal, gateway_id)
    assert (await gpu_vpn.overview(MANAGER))["gateways"][0]["profile"] is None
    stranger = {**BOB, "domain_id": "other"}
    with pytest.raises(HTTPException, match="gpu_vpn_gateway_not_found"):
        await gpu_vpn.choose(stranger, gateway_id, [resident_id])


# File --------------------------------------------------------------------------------------------------------------


async def test_file_is_ready_before_the_start_and_routes_every_chosen_instance(env):
    first, second = await add_resident(env), await add_resident(env, "vm-b", "10.0.0.12")
    await book(env, first, status="scheduled", start=1, end=2)
    await book(env, second, status="scheduled", start=3, end=4)
    gateway_id = await gateway(env, first)
    await gpu_vpn.choose(ALICE, gateway_id, [first])
    await worker.tick(now=NOW)
    (client,) = env.waygate.clients.values()
    assert client["enabled"] and client["allowed_destinations"] == []  # Downloadable, but nothing is reachable yet.
    file = await gpu_vpn.configuration(ALICE, gateway_id)
    assert "AllowedIPs = 10.8.0.1/32, 10.0.0.11/32\n" in file["config"]
    assert len(file["filename"].removesuffix(".conf")) <= 15
    profile = (await gpu_vpn.overview(ALICE))["gateways"][0]["profile"]
    assert profile["downloaded"] and not profile["file_outdated"] and not profile["active"]
    view = await gpu_vpn.choose(ALICE, gateway_id, [first, second])
    assert view["gateways"][0]["profile"]["file_outdated"]
    # The first file was the only copy of that key, so a wider file means a new key.
    with pytest.raises(HTTPException, match="gpu_vpn_already_issued"):
        await gpu_vpn.configuration(ALICE, gateway_id)
    await gpu_vpn.reissue(ALICE, gateway_id)
    await worker.tick(now=NOW)
    file = await gpu_vpn.configuration(ALICE, gateway_id)
    assert "10.0.0.11/32, 10.0.0.12/32" in file["config"]
    view = await gpu_vpn.choose(ALICE, gateway_id, [second])
    assert not view["gateways"][0]["profile"]["file_outdated"]  # Removing an instance keeps the file valid.


async def test_keys_are_only_in_the_no_store_answer(env, caplog):
    caplog.set_level(logging.DEBUG)
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await ready_profile(env, resident_id)
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[deps.get_token_info] = lambda: ALICE
    app.dependency_overrides[deps.require_project_write] = lambda: ALICE
    url = f"/api/v1/gpu-reservations/vpn/gateways/{gateway_id}/profile"
    async with RealClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        env.waygate.fail = {"GET client": "lost-after"}
        failed = await client.post(f"{url}/configuration")
        env.waygate.fail = {}
        file = await client.post(f"{url}/configuration")  # A failed attempt does not use up the only copy.
        overview = await client.get("/api/v1/gpu-reservations/vpn")
        again = await client.post(f"{url}/configuration")
        assert (await client.get(f"{url}/configuration")).status_code == 405
    assert file.status_code == 200 and PRIVATE_KEY in file.json()["config"]
    assert file.headers["cache-control"] == overview.headers["cache-control"] == "no-store"
    assert failed.status_code == 503
    assert again.status_code == 409 and again.json() == {"detail": "gpu_vpn_already_issued"}
    stored = [
        str({column.name: getattr(row, column.name) for column in model.__table__.columns})
        for model in (GpuVpnGateway, GpuVpnProfile, GpuResidentVpn)
        for row in await rows(env, model)
    ]
    for text in (overview.text, failed.text, caplog.text, *stored):
        assert PRIVATE_KEY not in text and PSK not in text


async def test_a_directly_reachable_instance_needs_no_vpn_unless_a_manager_enables_it(env):
    resident_id = await add_resident(env, private=False)
    assert (await gpu_vpn.overview(ALICE))["residents"] == []
    await book(env, resident_id)
    (item,) = (await gpu_vpn.overview(ALICE))["residents"]
    assert not item["enabled"] and not item["required"] and item["address"] is None
    with pytest.raises(HTTPException, match="gpu_vpn_not_enabled"):
        await gpu_vpn.ensure_gateway(ALICE, resident_id)
    assert env.waygate.writes("POST server") == 0
    await gpu_vpn.update_resident(MANAGER, resident_id, True, [22, 8080])
    (item,) = (await gpu_vpn.overview(ALICE))["residents"]
    assert item["ports"] == [22, 8080] and not item["required"]
    assert item["ssh_command"] == "ssh alice@10.0.0.11"


async def test_disabled_waygate_service_refuses_and_does_not_call_it(env):
    env.settings.service_waygate_enabled = False
    resident_id = await add_resident(env)
    with pytest.raises(HTTPException, match="gpu_vpn_waygate_disabled"):
        await gpu_vpn.ensure_gateway(MANAGER, resident_id)
    assert await worker.tick(now=NOW) == 0
    assert env.waygate.calls == []


# Automatic preparation, hiding and withdrawal ------------------------------------------------------------------------


async def test_a_booking_prepares_the_gateway_and_client_without_a_manager(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    await gpu_vpn.prepare(ALICE, resident_id)
    assert ("POST server", "alice") in env.waygate.calls  # Her own token, never a service account.
    await worker.tick(now=NOW)
    (client,) = env.waygate.clients.values()
    assert client["owner_user_id"] == "alice" and cidrs(client) == ["10.0.0.11/32"]
    # The next person reuses the gateway and gets a separate client.
    second = await add_resident(env, "vm-b", "10.0.0.12")
    await book(env, second, user="bob")
    await gpu_vpn.prepare(BOB, second)
    await worker.tick(now=NOW)
    assert env.waygate.writes("POST server") == 1
    assert {c["owner_user_id"]: cidrs(c) for c in env.waygate.clients.values()} == {
        "alice": ["10.0.0.11/32"],
        "bob": ["10.0.0.12/32"],
    }


async def _prepared(env, monkeypatch, principal, resident_id, on_sleep):
    """Run a booking's preparation to its end; ``on_sleep`` changes the world between two passes."""
    passes = []

    async def sleep(_):
        passes.append(None)
        assert len(passes) < 20, "the preparation never stops"
        on_sleep(len(passes))

    monkeypatch.setattr(gpu_vpn, "asyncio", SimpleNamespace(create_task=asyncio.create_task, sleep=sleep))
    await gpu_vpn.prepare(principal, resident_id)
    while gpu_vpn._preparing:
        await asyncio.gather(*gpu_vpn._preparing.values())
        await asyncio.sleep(0)
    return len(passes)


async def test_a_booking_connects_a_gateway_that_boots_slowly_without_another_request(env, monkeypatch):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    env.waygate.boot_status = "PROVISIONING"

    def boot(count):
        if count == 3:
            for server in env.waygate.servers.values():
                server["status"] = "ACTIVE"

    assert await _prepared(env, monkeypatch, ALICE, resident_id, boot) == 3
    (row,) = await rows(env, GpuVpnGateway)
    assert row.step == "ready"
    assert env.waygate.writes("POST server") == 1


async def test_preparation_stops_when_the_gateway_fails_and_does_not_replace_it(env, monkeypatch):
    resident_id = await add_resident(env)
    await book(env, resident_id, user="manager")
    env.waygate.boot_status = "PROVISIONING"

    def fail(count):
        for server in env.waygate.servers.values():
            server["status"] = "ERROR"

    assert await _prepared(env, monkeypatch, MANAGER, resident_id, fail) == 1
    (row,) = await rows(env, GpuVpnGateway)
    assert row.step == "failed" and env.waygate.writes("POST server") == 1


async def test_preparation_stops_when_the_booking_ends(env, monkeypatch):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    env.waygate.boot_status = "PROVISIONING"
    ended = AsyncMock(return_value={})
    assert (
        await _prepared(
            env, monkeypatch, ALICE, resident_id, lambda _: monkeypatch.setattr(gpu_vpn, "_bookings", ended)
        )
        == 1
    )


async def test_only_someone_with_a_booking_or_a_manager_may_start_a_gateway(env):
    resident_id = await add_resident(env)
    with pytest.raises(HTTPException, match="gpu_vpn_reservation_required"):
        await gpu_vpn.ensure_gateway(ALICE, resident_id)
    await book(env, resident_id, user="guest")
    with pytest.raises(HTTPException, match="gpu_vpn_project_membership_required"):
        await gpu_vpn.ensure_gateway(GUEST, resident_id)
    await gpu_vpn.prepare(GUEST, resident_id)  # The booking itself never fails because of it.
    assert env.waygate.servers == {} and await rows(env, GpuVpnGateway) == []


async def test_one_user_cannot_replace_a_failed_gateway_shared_with_others(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    env.waygate.boot_status = "ERROR"
    await gateway(env, resident_id)
    with pytest.raises(HTTPException, match="gpu_vpn_gateway_failed"):
        await gpu_vpn.ensure_gateway(ALICE, resident_id)
    assert env.waygate.writes("DELETE server") == 0 and env.waygate.writes("POST server") == 1


async def test_a_later_booking_joins_the_profile_but_a_deselected_instance_stays_out(env):
    first, second = await add_resident(env), await add_resident(env, "vm-b", "10.0.0.12")
    await book(env, first)
    gateway_id = await ready_profile(env, first)
    await gpu_vpn.choose(ALICE, gateway_id, [])
    await worker.tick(now=NOW)
    (client,) = env.waygate.clients.values()
    assert client["allowed_destinations"] == []  # The worker does not undo her choice.
    booking_id = await book(env, second)
    async with env.db() as session:
        await gpu_vpn.include_booking(session, await session.get(GpuReservation, booking_id), NOW)
        await session.commit()
    await worker.tick(now=NOW)
    assert cidrs(client) == ["10.0.0.12/32"]


async def test_moving_and_extending_a_booking_moves_access(env):
    resident_id = await add_resident(env)
    booking_id = await book(env, resident_id, end=1)
    await ready_profile(env, resident_id)
    (client,) = env.waygate.clients.values()
    await change(env, GpuReservation, booking_id, ends_at=(NOW + timedelta(hours=3)).replace(tzinfo=None))
    await worker.tick(now=NOW + timedelta(hours=2))
    assert client["enabled"] and cidrs(client) == ["10.0.0.11/32"]
    await change(
        env,
        GpuReservation,
        booking_id,
        status="scheduled",
        starts_at=(NOW + timedelta(hours=5)).replace(tzinfo=None),
        ends_at=(NOW + timedelta(hours=6)).replace(tzinfo=None),
    )
    await worker.tick(now=NOW + timedelta(hours=2))
    assert client["allowed_destinations"] == []


async def test_expiry_is_retried_until_waygate_confirms_it(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    await ready_profile(env, resident_id)
    (client,) = env.waygate.clients.values()
    env.waygate.fail = {"PATCH client": "lost-before"}
    for _ in range(3):
        await worker.tick(now=NOW + timedelta(hours=2))
        assert client["enabled"] and (await rows(env, GpuVpnProfile))[0].applied != []
    env.waygate.fail = {}
    await worker.tick(now=NOW + timedelta(hours=2))
    assert not client["enabled"] and (await rows(env, GpuVpnProfile))[0].applied == []


async def test_access_that_cannot_be_withdrawn_is_reported(env, monkeypatch):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    await ready_profile(env, resident_id)
    monkeypatch.setattr(worker, "_delegated", AsyncMock(return_value=None))
    await worker.tick(now=NOW + timedelta(hours=2))
    assert (await gpu_vpn.overview(MANAGER))["gateways"][0]["last_error_code"] == "gpu_vpn_delegation_unavailable"
    assert (await rows(env, GpuVpnProfile))[0].applied != []


async def test_switching_waygate_off_hides_the_feature_and_still_closes_open_access(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    await ready_profile(env, resident_id)
    (resident,) = await rows(env, GpuResidentInstance)
    env.settings.service_waygate_enabled = False
    assert (await gpu_vpn.overview(ALICE))["available"] is False
    assert await gpu_vpn.withdrawn(resident) is False
    assert await worker.tick(now=NOW) == 1
    (client,) = env.waygate.clients.values()
    assert not client["enabled"] and client["allowed_destinations"] == []
    assert await gpu_vpn.withdrawn(resident) is True
    assert await worker.tick(now=NOW) == 0  # Nothing is left to close.


@pytest.mark.parametrize(("schema", "reason"), [(False, "waygate_too_old"), (None, "waygate_unavailable")])
async def test_an_old_or_silent_waygate_hides_the_feature_and_creates_nothing(env, schema, reason):
    env.waygate.schema = schema
    resident_id = await add_resident(env)
    await book(env, resident_id)
    assert (await gpu_vpn.overview(ALICE))["available"] is False
    with pytest.raises(HTTPException, match=f"gpu_vpn_{reason}"):
        await gpu_vpn.ensure_gateway(ALICE, resident_id)
    await gpu_vpn.prepare(ALICE, resident_id)
    assert env.waygate.servers == {}


async def test_two_downloads_at_once_hand_out_one_copy(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await ready_profile(env, resident_id)
    results = await asyncio.gather(
        *(gpu_vpn.configuration(ALICE, gateway_id) for _ in range(3)), return_exceptions=True
    )
    assert sum(isinstance(item, dict) for item in results) == 1
    assert all(item.status_code == 409 for item in results if isinstance(item, HTTPException))


async def test_booking_route_starts_the_gateway_after_answering(env, monkeypatch):
    from app.api.compute import gpu_reservations as booking_routes

    resident_id = await add_resident(env)

    async def reserve(_conn, principal, request):
        await book(env, str(request.resident_id), user=principal["user_id"])
        return {"reservation_id": str(request.reservation_id)}

    monkeypatch.setattr(gpu_resident, "create_resident_reservation", reserve)
    app = FastAPI()
    app.include_router(booking_routes.router, prefix="/api/v1")
    app.dependency_overrides[space_deps.require_reservation_space] = lambda: None
    app.dependency_overrides[deps.require_project_write] = lambda: ALICE
    app.dependency_overrides[deps.get_os_conn_write] = lambda: object()
    body = {
        "reservation_id": str(uuid4()),
        "resident_id": resident_id,
        "starts_at": NOW.isoformat(),
        "ends_at": (NOW + timedelta(hours=1)).isoformat(),
        "key_name": "key",
    }
    async with RealClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        answer = await client.post("/api/v1/gpu-reservations/resident", json=body)
        assert answer.status_code == 201, answer.text
    assert [row.step for row in await rows(env, GpuVpnGateway)] == ["ready"]


# Confirmation by the gateway itself ---------------------------------------------------------------------------------


async def test_closing_counts_only_after_the_gateway_vm_applied_it(env):
    """Waygate answering 200 is not enough: a stopped agent keeps the old rules on the VM."""
    resident_id = await add_resident(env)
    await book(env, resident_id)
    await ready_profile(env, resident_id)
    (resident,) = await rows(env, GpuResidentInstance)
    env.waygate.agent_alive = False
    ended = NOW + timedelta(hours=3)
    await worker.tick(now=ended)
    (client,) = env.waygate.clients.values()
    assert not client["enabled"] and client["allowed_destinations"] == []
    (row,) = await rows(env, GpuVpnProfile)
    assert row.applied and row.last_error_code == "gpu_vpn_withdrawal_unconfirmed"
    assert await gpu_vpn.withdrawn(resident) is False
    seen = (await gpu_vpn.overview(MANAGER))["gateways"][0]["last_error_code"]
    assert seen == "gpu_vpn_withdrawal_unconfirmed"
    patches = env.waygate.writes("PATCH client")
    env.waygate.fail = {"GET diagnostics": "lost-before"}
    await worker.tick(now=ended)
    assert await gpu_vpn.withdrawn(resident) is False  # Not knowing is not a confirmation either.
    env.waygate.fail, env.waygate.agent_alive = {}, True
    await worker.tick(now=ended)
    assert await gpu_vpn.withdrawn(resident) is True
    assert env.waygate.writes("PATCH client") == patches
    assert (await rows(env, GpuVpnProfile))[0].last_error_code is None


@pytest.mark.parametrize(
    ("fetched", "reported", "ok", "confirmed"),
    [
        (30, 31, True, True),
        (30, 31, False, False),  # The agent could not apply it.
        (30, 29, True, False),  # The report is about an earlier poll.
        (2, 40, True, False),  # Too close to the change to know which state was fetched.
        (None, 40, True, False),
    ],
)
async def test_what_counts_as_applied_by_the_gateway(env, fetched, reported, ok, confirmed):
    def at(seconds):
        return None if seconds is None else (NOW + timedelta(seconds=seconds)).isoformat()

    env.waygate.diagnostics = lambda: {
        "last_desired_state_at": at(fetched),
        "last_status_at": at(reported),
        "last_status": {"diagnostics": {"reconcile_ok": ok}},
    }
    server = env.waygate.add_server("any")
    wg = gpu_vpn_waygate.Waygate(f"trust:manager@{VM_PROJECT}", VM_PROJECT)
    assert await worker._gateway_applied(wg, server["id"], NOW) is confirmed


async def test_an_old_address_blocks_removal_until_it_is_closed(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    await ready_profile(env, resident_id)
    (resident,) = await rows(env, GpuResidentInstance)
    await change(env, GpuResidentVpn, resident_id, address="10.0.0.99")
    assert await gpu_vpn.withdrawn(resident) is False


async def test_an_instance_in_error_loses_access_because_its_address_may_be_reused(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    await ready_profile(env, resident_id)
    await change(env, GpuResidentInstance, resident_id, status="error")
    await worker.tick(now=NOW)
    (client,) = env.waygate.clients.values()
    assert client["allowed_destinations"] == []


async def test_reissue_keeps_the_old_access_on_record_until_the_gateway_dropped_the_old_key(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await ready_profile(env, resident_id)
    env.waygate.agent_alive = False
    await gpu_vpn.reissue(ALICE, gateway_id)
    env.waygate.fail = {"POST client": "lost-before"}
    await worker.tick(now=NOW)
    assert env.waygate.clients == {}
    assert (await rows(env, GpuVpnProfile))[0].applied != []


# Gateway deletion ----------------------------------------------------------------------------------------------------


async def unused_gateway(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await ready_profile(env, resident_id)
    await change(env, GpuResidentVpn, resident_id, private_only=False)
    return resident_id, gateway_id


@pytest.mark.parametrize("mode", ["crash-before", "crash-after", "lost-before", "lost-after"])
async def test_a_requested_deletion_is_remembered_and_finished(env, mode):
    _, gateway_id = await unused_gateway(env)
    env.waygate.slow_delete = True
    env.waygate.fail = {"DELETE server": mode}
    if mode.startswith("crash"):
        with pytest.raises(Crash):
            await gpu_vpn.remove_gateway(MANAGER, gateway_id)
    else:
        await gpu_vpn.remove_gateway(MANAGER, gateway_id)
    env.waygate.fail = {}
    view = (await gpu_vpn.overview(MANAGER))["gateways"][0]
    assert view["state"] == "deleting"
    await worker.tick(now=NOW + LATER)
    (client,) = env.waygate.clients.values()
    assert client["allowed_destinations"] == []  # Access is closed although the VM still exists.
    view = (await gpu_vpn.overview(MANAGER))["gateways"][0]
    if mode.endswith("before"):
        # The worker may not delete a gateway itself, so it says that a manager has to repeat it.
        assert view["last_error_code"] == "gpu_vpn_gateway_delete_unconfirmed"
        await gpu_vpn.remove_gateway(MANAGER, gateway_id)
    assert env.waygate.writes("DELETE server") == (2 if mode.endswith("before") else 1)
    env.waygate.finish_deletes()
    await worker.tick(now=NOW + LATER)
    assert await rows(env, GpuVpnGateway) == await rows(env, GpuVpnProfile) == []


async def test_a_refused_deletion_leaves_the_gateway_working(env, monkeypatch):
    _, gateway_id = await unused_gateway(env)
    apply = env.waygate.apply
    monkeypatch.setattr(
        env.waygate, "apply", lambda op, *args: (403, {"detail": "no"}) if op == "DELETE server" else apply(op, *args)
    )
    view = await gpu_vpn.remove_gateway(MANAGER, gateway_id)
    assert view["gateways"][0]["state"] == "ready"
    assert view["gateways"][0]["last_error_code"] == "gpu_vpn_gateway_forbidden"


async def test_a_gateway_that_cannot_enforce_may_be_removed_and_set_up_again(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    env.waygate.policy = False
    gateway_id = await gateway(env, resident_id)
    assert (await gpu_vpn.overview(ALICE))["gateways"][0]["state"] == "unsupported"
    await gpu_vpn.remove_gateway(MANAGER, gateway_id)
    await worker.tick(now=NOW)
    assert await rows(env, GpuVpnGateway) == []
    env.waygate.policy = True
    assert await gateway(env, resident_id) != gateway_id
    assert (await gpu_vpn.overview(ALICE))["gateways"][0]["state"] == "ready"


async def test_a_gateway_whose_agent_never_confirms_enforcement_is_reported_and_replaceable(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    env.waygate.policy = None
    gateway_id = await gateway(env, resident_id)
    await worker.tick(now=NOW)
    assert (await gpu_vpn.overview(ALICE))["gateways"][0]["state"] == "working"
    await worker.tick(now=NOW + LATER)
    view = (await gpu_vpn.overview(ALICE))["gateways"][0]
    assert (view["state"], view["last_error_code"]) == ("unsupported", "gpu_vpn_enforcement_unconfirmed")
    with pytest.raises(HTTPException):
        await gpu_vpn.configuration(ALICE, gateway_id)
    assert env.waygate.clients == {}
    env.waygate.policy = True
    await worker.tick(now=NOW + LATER)
    view = (await gpu_vpn.overview(ALICE))["gateways"][0]
    assert (view["state"], view["last_error_code"]) == ("ready", None)


async def test_a_slow_pass_does_not_take_an_earlier_agent_poll_as_proof_of_removal(env, monkeypatch):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await ready_profile(env, resident_id)
    await gpu_vpn.configuration(ALICE, gateway_id)
    await gpu_vpn.reissue(ALICE, gateway_id)
    # The pass started at NOW, the agent polled 30 seconds later and the old key was removed a minute after the start.
    poll = (NOW + timedelta(seconds=30)).isoformat()
    monkeypatch.setattr(
        env.waygate,
        "diagnostics",
        lambda: {
            "last_desired_state_at": poll,
            "last_status_at": poll,
            "last_status": {"diagnostics": {"reconcile_ok": True}},
        },
    )
    clock = base._clock
    monkeypatch.setattr(base, "_clock", lambda now=None: clock(now or NOW + timedelta(minutes=1)))
    env.waygate.policy = False  # Nothing new is opened, so only the removal is judged.
    await worker.tick(now=NOW)
    assert (await rows(env, GpuVpnProfile))[0].applied


async def test_a_failed_gateway_is_replaced_only_after_the_old_one_is_gone(env):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    await ready_profile(env, resident_id)
    env.waygate.servers["server-1"]["status"] = "ERROR"
    await worker.tick(now=NOW)
    env.waygate.slow_delete = True
    await gateway(env, resident_id)
    (row,) = await rows(env, GpuVpnGateway)
    assert (row.step, row.server_id, row.last_error_code) == ("failed", "server-1", "gpu_vpn_gateway_removing")
    assert env.waygate.writes("POST server") == 1
    env.waygate.finish_deletes()
    env.waygate.slow_delete = False
    await gateway(env, resident_id)
    assert (await rows(env, GpuVpnGateway))[0].step == "ready" and len(env.waygate.servers) == 1


# Access rules of the routes and readiness ----------------------------------------------------------------------------


async def test_every_route_uses_only_the_callers_own_profile(env):
    """Bob, with his own booking on the same gateway, never reaches Alice's profile through HTTP."""
    first, second = await add_resident(env), await add_resident(env, "vm-b", "10.0.0.12")
    await book(env, first)
    await book(env, second, user="bob")
    gateway_id = await ready_profile(env, first)
    await worker.tick(now=NOW)
    who = {"now": BOB}
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    for dependency in (deps.get_token_info, deps.require_project_write):
        app.dependency_overrides[dependency] = lambda: who["now"]
    path = f"/api/v1/gpu-reservations/vpn/gateways/{gateway_id}/profile"
    async with RealClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        view = (await client.get("/api/v1/gpu-reservations/vpn")).json()
        assert [item["resident_id"] for item in view["residents"] if item["address"]] == [second]
        assert view["gateways"][0]["profile"]["resident_ids"] == [second]
        assert first not in json.dumps(view["gateways"])
        assert (await client.put(path, json={"resident_ids": [first]})).status_code == 409
        answer = await client.post(f"{path}/configuration")
        assert answer.status_code == 200 and "10.0.0.11" not in answer.text
        assert answer.headers["cache-control"] == "no-store"
        assert (await client.post(f"{path}/configuration")).status_code == 409  # Shown once.
        assert (await client.post(f"{path}/reissue")).status_code == 202
        await worker.tick(now=NOW)
        who["now"] = ALICE
        answer = await client.post(f"{path}/configuration")
        assert answer.status_code == 200 and "10.0.0.12" not in answer.text
    owners = {c["owner_user_id"]: cidrs(c) for c in env.waygate.clients.values()}
    assert owners == {"alice": ["10.0.0.11/32"], "bob": ["10.0.0.12/32"]}


@pytest.mark.parametrize("schema", [True, False, None])
async def test_a_private_instance_is_offered_only_when_destinations_can_be_enforced(env, schema):
    env.waygate.schema = schema
    assert await gpu_vpn.usable() is (schema is True)
    if schema is not True:
        with pytest.raises(HTTPException, match="gpu_vpn_waygate_"):
            await gpu_vpn.require_usable()


@pytest.mark.parametrize("broken", ["agent_alive", "agent_ok"])
async def test_a_gateway_that_stopped_or_cannot_apply_rules_gives_no_file_and_can_be_replaced(env, broken):
    """The support flag stays true after the agent stops, so its own reports have to agree."""
    resident_id = await add_resident(env)
    await book(env, resident_id)
    gateway_id = await ready_profile(env, resident_id)
    assert env.waygate.policy is True
    setattr(env.waygate, broken, False)
    # The stored state still says "ready": the download asks the gateway's own reports.
    with pytest.raises(HTTPException, match="gpu_vpn_enforcement_unconfirmed"):
        await gpu_vpn.configuration(ALICE, gateway_id)
    assert env.waygate.writes("GET client") == 2 and (await rows(env, GpuVpnProfile))[0].issued_addresses is None
    with pytest.raises(HTTPException, match="gpu_vpn_gateway_in_use"):
        await gpu_vpn.remove_gateway(MANAGER, gateway_id)
    await worker.tick(now=NOW + LATER)
    view = (await gpu_vpn.overview(ALICE))["gateways"][0]
    assert (view["state"], view["last_error_code"]) == ("unsupported", "gpu_vpn_enforcement_unconfirmed")
    assert not view["profile"]["can_download"] and not view["profile"]["active"]
    setattr(env.waygate, broken, True)
    await worker.tick(now=NOW + LATER)
    assert (await gpu_vpn.overview(ALICE))["gateways"][0]["state"] == "ready"
    setattr(env.waygate, broken, False)
    await worker.tick(now=NOW + LATER)
    await gpu_vpn.remove_gateway(MANAGER, gateway_id)
    await worker.tick(now=NOW + LATER)
    assert env.waygate.servers == {} and await rows(env, GpuVpnGateway) == []


async def test_a_refused_address_neither_keeps_ended_access_open_nor_closes_other_access(env):
    ended, kept = await add_resident(env, "vm-a", "10.0.0.11"), await add_resident(env, "vm-b", "10.0.0.12")
    conflict = await add_resident(env, "vm-c", "10.8.0.5")  # Inside the tunnel subnet, which Waygate refuses.
    booking = await book(env, ended)
    await book(env, kept)
    gateway_id = await gateway(env, ended)
    await gpu_vpn.choose(ALICE, gateway_id, [ended, kept])
    await worker.tick(now=NOW)
    (client,) = env.waygate.clients.values()
    assert cidrs(client) == ["10.0.0.11/32", "10.0.0.12/32"] or cidrs(client) == ["10.0.0.12/32", "10.0.0.11/32"]
    await book(env, conflict)
    await gpu_vpn.choose(ALICE, gateway_id, [ended, kept, conflict])
    await change(env, GpuReservation, booking, status="cancelled")
    for _ in range(2):
        await worker.tick(now=NOW)
        assert cidrs(client) == ["10.0.0.12/32"] and client["enabled"]
        (row,) = await rows(env, GpuVpnProfile)
        assert [item["cidr"] for item in row.applied] == ["10.0.0.12/32"]
        assert row.last_error_code == "gpu_vpn_destination_refused"
    await gpu_vpn.choose(ALICE, gateway_id, [kept])
    await worker.tick(now=NOW)
    assert (await rows(env, GpuVpnProfile))[0].last_error_code is None


async def test_an_answer_that_does_not_show_the_requested_limits_confirms_nothing(env, monkeypatch):
    resident_id = await add_resident(env)
    await book(env, resident_id)
    await ready_profile(env, resident_id)
    (resident,) = await rows(env, GpuResidentInstance)
    (client,) = env.waygate.clients.values()
    apply = env.waygate.apply
    monkeypatch.setattr(
        env.waygate, "apply", lambda op, *rest: (200, client) if op == "PATCH client" else apply(op, *rest)
    )
    ended = NOW + timedelta(hours=3)
    await worker.tick(now=ended)
    assert client["enabled"] and await gpu_vpn.withdrawn(resident) is False
    monkeypatch.setattr(env.waygate, "apply", apply)
    await worker.tick(now=ended)
    assert not client["enabled"] and await gpu_vpn.withdrawn(resident) is True
