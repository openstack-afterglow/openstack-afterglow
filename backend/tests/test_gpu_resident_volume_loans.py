"""Borrowed volumes: durable hand-off, refusal, return and secrecy without OpenStack."""

import asyncio
import logging
from contextlib import asynccontextmanager, contextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from keystoneauth1.exceptions import ConnectFailure
from keystoneauth1.exceptions.http import Forbidden, NotFound, Unauthorized
from openstack.exceptions import BadRequestException, HttpException, ResourceNotFound
from sqlalchemy import func, select

from app.api.compute import gpu_resident_volumes as routes
from app.api.compute import instances
from app.api.identity import admin, admin_identity, admin_instances, admin_orphans
from app.api.storage import volumes
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_resident_volume import GpuResidentVolume as OwnedVolume
from app.models.gpu_resident_volume import GpuResidentVolumeLoan as Loan
from app.models.gpu_resident_volume import GpuVolumeLoanAccess as Access
from app.services import (
    cinder,
    domain_scope,
    gpu_resident,
    gpu_resident_volume_guest,
    identity_roles,
    instance_usage_cleanup,
    instance_usage_scheduler,
    keystone,
    nova,
    project_deletion,
    project_ownership_journal,
    project_service,
    volume_transfers,
)
from app.services import gpu_resident_volume_loan_access as source_access
from app.services import gpu_resident_volume_loan_worker as worker
from app.services import gpu_resident_volume_loans as loans
from app.services import gpu_resident_volume_worker as owned_worker
from app.services.mcp_control_plane import storage as mcp_storage
from tests.test_gpu_resident_volumes import MANAGER, NOW, OTHER, OWNER, RID, SERVER, Crash
from tests.test_gpu_resident_volumes import environment as owned_environment

SOURCE, VM = "booking-project", "vm-project"
BORROWER, SERVICE = OWNER["user_id"], "afterglow-service"
KEY = "native-one-time-key"
CIPHERED = "encrypt" + "ed"
FLAGS = {"is_bootable": False, "is_multiattach": False, "is_" + CIPHERED: False}
CALLS = ["out_create", "out_accept", "attach", "borrow_mount", "borrow_unmount", "detach", "back_create", "back_accept"]


class Identity:
    """Keystone's own rules: a token needs a role now, and a trust needs its trustor's role now."""

    CATALOG = [
        {"id": f"{name}-id", "name": name, "domain_id": None, "implied_role_ids": implied}
        for name, implied in (("admin", ["member-id"]), ("member", ["reader-id"]), ("reader", []))
    ]

    def __init__(self):
        self.roles = self.role_assignments = self.trusts = self
        self.identity = self
        # As in production: the source project was created by the user, so the service account is not in it.
        self.direct = {
            (BORROWER, SOURCE): {"member-id"},
            (OTHER["user_id"], SOURCE): {"member-id"},
            (SERVICE, "admin"): {"admin-id"},
        }
        self.live_trusts, self.log, self.down, self.fail = {}, [], False, {}

    def effective(self, user, project):
        implied = {role["id"]: role["implied_role_ids"] for role in self.CATALOG}
        found, queue = set(), list(self.direct.get((user, project), ()))
        while queue:
            role = queue.pop()
            found.add(role)
            queue += implied[role]
        return found

    def authorize(self, user, project, trust_id=None):
        if self.down:
            raise ConnectFailure("identity service is down")
        if trust_id is not None:
            trust = self.live_trusts.get(trust_id)
            if trust is None:
                raise Unauthorized("trust not found")
            if (trust["trustee"], trust["project"]) != (user, project):
                raise Unauthorized("not the trustee")
            if not trust["roles"] <= self.effective(trust["trustor"], project):
                raise Forbidden("Trustee has no delegated roles.")
        elif not self.effective(user, project):
            raise Unauthorized("The request you have made requires authentication.")

    def record(self, call):
        if self.down:
            raise ConnectFailure("identity service is down")
        if call in self.fail:
            raise self.fail[call]
        self.log.append(call)

    def create_trust(self, *, trustor_user_id, trustee_user_id, project_id, roles, impersonation, allow_redelegation):
        assert impersonation and not allow_redelegation
        names = {role["name"] + "-id" for role in roles}
        if not names <= self.effective(trustor_user_id, project_id):
            raise Forbidden("The trustor does not have these roles")
        self.record("trust")
        trust = {"trustor": trustor_user_id, "trustee": trustee_user_id, "project": project_id, "roles": names}
        trust_id = uuid4().hex
        self.live_trusts[trust_id] = trust
        return {"id": trust_id}

    def delete(self, trust_id):
        if trust_id not in self.live_trusts:
            raise NotFound("trust")
        self.record("untrust")
        del self.live_trusts[trust_id]

    def grant(self, role, *, user, project):
        self.record("grant")
        self.direct.setdefault((user, project), set()).add(role)

    def revoke(self, role, *, user, project):
        if role not in self.direct.get((user, project), ()):
            raise NotFound("role assignment")
        self.record("revoke")
        self.direct[user, project].remove(role)

    def list(self, *, project, effective=False, user=None):
        if self.down:
            raise ConnectFailure("identity service is down")
        return [
            {"role": {"id": role}, "user": {"id": holder}, "scope": {"project": {"id": project}}}
            for (holder, scope), direct in self.direct.items()
            if scope == project and user in (None, holder)
            for role in (self.effective(holder, scope) if effective else direct)
        ]


class Session:
    """One project-scoped SDK connection to the shared fake cloud. Every call presents its token."""

    def __init__(self, cloud, project, user=None, trust_id=None):
        self.cloud, self.project, self.block_storage = cloud, project, self
        self.user, self.trust_id, self.identity = user, trust_id, cloud.identity
        self.session = SimpleNamespace(auth=SimpleNamespace(get_access=lambda _: self.access()))

    def access(self):
        if self.user:
            self.cloud.identity.authorize(self.user, self.project, self.trust_id)
        return SimpleNamespace(project_id=self.project, project_domain_id="d")

    def close(self):
        self.cloud.closed += 1

    def get_volume(self, volume_id):
        self.access()
        if self.cloud.live is None or self.cloud.live.id != volume_id:
            raise ResourceNotFound
        return self.cloud.live

    def volumes(self, **_):
        return [self.cloud.live] if self.cloud.live.project_id == self.project else []

    def snapshots(self, *, all_projects, volume_id):
        assert not all_projects and volume_id == self.cloud.live.id
        return self.cloud.snapshots


class Cloud:
    def __init__(self):
        self.identity = Identity()
        self.live = SimpleNamespace(
            id=str(uuid4()),
            name="dataset",
            size=100,
            status="available",
            project_id=SOURCE,
            attachments=[],
            **FLAGS,
        )
        self.snapshots, self.transfers, self.calls = [], {}, []
        self.closed, self.mounted, self.guest_rc = 0, False, 0
        self.crash = None  # (call, before the change)
        self.fail = {}  # call -> (exception, whether the change was committed anyway)

    def do(self, call, change):
        if self.crash == (call, True):
            raise Crash
        error, committed = self.fail.get(call, (None, True))
        if committed:
            change()
            self.calls.append(call)
        if self.crash == (call, False):
            raise Crash
        if error:
            raise error

    def create(self, conn, volume_id, name):
        conn.access()
        assert self.live.status == "available" and not self.live.attachments
        assert conn.project == self.live.project_id
        item = {"id": str(uuid4()), "name": name, "volume_id": volume_id}

        def change():
            self.transfers[item["id"]] = item
            self.live.status = "awaiting-transfer"

        self.do("out_create" if conn.project == SOURCE else "back_create", change)
        return dict(item, auth_key=KEY + item["id"])

    def accept(self, conn, transfer_id, key):
        conn.access()
        assert key == KEY + transfer_id and self.live.status == "awaiting-transfer"
        assert conn.project != self.live.project_id

        def change():
            del self.transfers[transfer_id]
            self.live.status, self.live.project_id = "available", conn.project

        self.do("back_accept" if conn.project == SOURCE else "out_accept", change)

    def cancel(self, conn, transfer_id):
        conn.access()

        def change():
            del self.transfers[transfer_id]
            self.live.status = "available"

        self.do("cancel", change)

    def attach(self, conn, server, volume):
        assert self.live.project_id == VM and self.live.status == "available" and volume == self.live.id

        def change():
            self.live.attachments = [{"server_id": server, "volume_id": volume}]
            self.live.status = "in-use"

        self.do("attach", change)

    def detach(self, conn, server, volume):
        assert not self.mounted, "never detach a mounted volume"

        def change():
            self.live.attachments, self.live.status = [], "available"

        self.do("detach", change)

    async def guest(self, resident, row, volume, action, size):
        assert volume == self.live.id and self.live.project_id == VM and size == self.live.size
        assert action in {"borrow_mount", "borrow_unmount"}
        if self.guest_rc and not (action == "borrow_unmount" and self.guest_rc == 79):
            return self.guest_rc
        self.do(action, lambda: setattr(self, "mounted", action == "borrow_mount"))
        return 0


@pytest_asyncio.fixture
async def env(monkeypatch, tmp_path):
    # Reuse the database, locks and booking of the owned-volume tests.
    source = getattr(owned_environment, "__wrapped__", None) or owned_environment._get_wrapped_function()
    async for shared in source(monkeypatch, tmp_path):
        cloud = Cloud()

        identity = cloud.identity

        def trust_connection(trust_id):
            trust = identity.live_trusts.get(trust_id, {"project": None})
            return Session(cloud, trust["project"], SERVICE, trust_id)

        graph = asyncio.Lock()

        @asynccontextmanager
        async def graph_lock(conn, *, wait=True):
            async with graph:
                yield SimpleNamespace(assert_owned=AsyncMock())

        @asynccontextmanager
        async def resident_connection(resident):
            yield Session(cloud, resident.project_id)

        @contextmanager
        def caller(principal):
            yield Session(cloud, principal["project_id"], principal["user_id"])

        async def native(call, *args, **kwargs):
            return call(*args, **kwargs)

        access = AsyncMock(return_value={"roles": ["member"]})
        mail = AsyncMock()
        # NOW is fixed at import; a slow suite must not see the wall clock run ahead of it.
        real_clock = worker.base._clock
        monkeypatch.setattr(worker.base, "_clock", lambda now=None: real_clock(now or NOW))
        monkeypatch.setattr(keystone, "service_user_id", lambda: SERVICE)
        monkeypatch.setattr(keystone, "get_admin_project_connection", lambda: Session(cloud, "admin", SERVICE))
        monkeypatch.setattr(
            keystone, "get_admin_connection_for_project", lambda project: Session(cloud, project, SERVICE)
        )
        monkeypatch.setattr(keystone, "get_trust_connection", trust_connection)
        monkeypatch.setattr(keystone, "_get_admin_ks_client", lambda: identity)
        monkeypatch.setattr(identity_roles, "_graph_lock", graph_lock)
        monkeypatch.setattr(identity_roles, "load_catalog", lambda conn: identity.CATALOG)
        monkeypatch.setattr(identity_roles, "_trusted_catalog", lambda: identity.CATALOG)
        for module in (loans, source_access, worker, owned_worker):
            monkeypatch.setattr(module, "run_native", native)
        monkeypatch.setattr(gpu_resident, "_resident_connection", resident_connection)
        monkeypatch.setattr(volume_transfers, "caller_connection", caller)
        monkeypatch.setattr(volume_transfers, "assert_unmanaged", AsyncMock())
        monkeypatch.setattr(domain_scope, "assert_project_domain", lambda *a: None)
        monkeypatch.setattr(loans.project_service, "get_project_access", access)
        monkeypatch.setattr(worker.mail_delivery, "enqueue_notification", mail)
        monkeypatch.setattr(loans, "get_session_factory", lambda: shared.factory)
        monkeypatch.setattr(cinder, "create_volume_transfer", cloud.create)
        monkeypatch.setattr(cinder, "accept_volume_transfer", cloud.accept)
        monkeypatch.setattr(cinder, "delete_volume_transfer", cloud.cancel)
        monkeypatch.setattr(cinder, "list_volume_transfers", lambda conn: list(cloud.transfers.values()))
        source_quota = {key: {"limit": -1, "in_use": 0} for key in ("volumes", "gigabytes")}
        monkeypatch.setattr(
            cinder,
            "get_volume_quota",
            lambda conn, project, **_: source_quota if project == SOURCE else shared.quota,
        )
        monkeypatch.setattr(nova, "attach_volume", cloud.attach)
        monkeypatch.setattr(nova, "detach_volume", cloud.detach)
        monkeypatch.setattr(nova, "list_volume_attachments", lambda *_: cloud.live.attachments)
        monkeypatch.setattr(gpu_resident_volume_guest, "run", cloud.guest)
        yield SimpleNamespace(
            factory=shared.factory,
            cloud=cloud,
            identity=identity,
            quota=shared.quota,
            source_quota=source_quota,
            access=access,
            mail=mail,
            minutes=0,
        )


async def read(env, ident):
    async with env.factory() as session:
        return await session.get(Loan, ident)


async def step(env, ident, minutes=3):
    """One worker pass for this row, letting a simulated process crash escape."""
    env.minutes += minutes
    async with env.factory() as session:
        row = await session.get(Loan, ident)
        resident = await session.get(GpuResidentInstance, RID)
        booking = await session.get(GpuReservation, row.reservation_id)
    await worker._one(row, resident, booking, NOW + timedelta(minutes=env.minutes))
    return await read(env, ident)


async def drive(env, ident, until):
    for _ in range(40):
        row = await read(env, ident)
        if row.step == until:
            return row
        await step(env, ident)
    pytest.fail(f"never reached {until}: {row.step} {row.last_error_code}")


async def borrow(env):
    return (await loans.borrow(OWNER, RID, env.cloud.live.id, accept_transfer=True))["id"]


async def release(ident):
    return await loans.release(OWNER, RID, ident)


def home(env):
    cloud, live = env.cloud, env.cloud.live
    return (
        live.project_id == SOURCE
        and live.status == "available"
        and not live.attachments
        and not cloud.transfers
        and not cloud.mounted
    )


@pytest.mark.asyncio
async def test_round_trip_records_each_step_and_never_changes_the_source(env):
    ident = await borrow(env)
    row = await read(env, ident)
    assert (row.step, row.source_project_id, env.cloud.calls) == ("out_create", SOURCE, [])
    seen = []
    while row.step != "mounted":
        row = await step(env, ident)
        seen.append(row.step)
    assert seen == ["out_create_pending", "out_accept_pending", "attach", "attach_pending", "mount", "mounted"]
    listed = (await loans.list_loans(OWNER, RID))["loans"][0]
    assert listed["mount_path"] == f"/mnt/afterglow/resident_owner/loan-{ident}/dataset"
    assert (listed["home_path"], listed["direct"]) == ("~/data/dataset", False)
    # Idle while in use: the scheduler does not touch a mounted loan.
    assert await worker.tick(now=NOW + timedelta(hours=1)) == 0
    await release(ident)
    row = await drive(env, ident, "returned")
    assert home(env) and row.active_volume_id is row.last_error_code is None and row.source_project_id == SOURCE
    assert env.cloud.calls == CALLS
    assert env.cloud.closed > 0
    # The same volume can be borrowed again.
    assert await borrow(env) != ident


@pytest.mark.asyncio
@pytest.mark.parametrize("before", [True, False])
@pytest.mark.parametrize("call", CALLS)
async def test_crash_at_every_mutation_resumes_and_returns(env, call, before):
    ident = await borrow(env)
    returning = CALLS.index(call) >= 4
    if returning:
        await drive(env, ident, "mounted")
        await release(ident)
    env.cloud.crash = (call, before)
    with pytest.raises(Crash):
        await drive(env, ident, "returned" if returning else "mounted")
    assert (await read(env, ident)).step.endswith("_pending")  # The intent was recorded first.
    env.cloud.crash = None
    if call == "attach" and before:
        # Still unattached after settling is a failed loan; the volume goes home.
        row = await drive(env, ident, "returned")
        assert row.last_error_code == "gpu_volume_loan_attach_failed" and home(env)
        return
    if not returning:
        await drive(env, ident, "mounted")
        await release(ident)
    await drive(env, ident, "returned")
    assert home(env)
    for name in ("out_accept", "attach", "detach", "back_accept"):
        assert env.cloud.calls.count(name) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("committed", [True, False])
@pytest.mark.parametrize("call", [name for name in CALLS if not name.startswith("borrow")])
async def test_ambiguous_provider_answers_are_observed_not_replayed(env, call, committed):
    ident = await borrow(env)
    if CALLS.index(call) >= 4:
        await drive(env, ident, "mounted")
        await release(ident)
    env.cloud.fail[call] = (HttpException("gateway " + KEY, http_status=504), committed)
    await drive(env, ident, call + "_pending")
    calls = list(env.cloud.calls)
    env.cloud.fail.clear()
    if not committed:
        # Inside the settle window an unconfirmed request is only observed.
        await step(env, ident, minutes=0)
        assert env.cloud.calls == calls
    await release(ident)
    await drive(env, ident, "returned")
    assert home(env)


@pytest.mark.asyncio
async def test_lost_create_answer_rotates_the_unknown_key(env):
    ident = await borrow(env)
    env.cloud.crash = ("out_create", False)
    with pytest.raises(Crash):
        await step(env, ident)
    env.cloud.crash = None
    await drive(env, ident, "mounted")
    assert env.cloud.calls[:4] == ["out_create", "cancel", "out_create", "out_accept"]


@pytest.mark.asyncio
async def test_acceptance_seen_only_after_cancelling_still_counts(env):
    ident = await borrow(env)
    await drive(env, ident, "out_create_pending")
    (transfer,) = env.cloud.transfers
    async with env.factory() as session:
        (await session.get(Loan, ident)).step = "out_cancel_pending"
        await session.commit()
    env.cloud.accept(Session(env.cloud, VM), transfer, KEY + transfer)
    assert (await step(env, ident)).step == "attach"


@pytest.mark.asyncio
@pytest.mark.parametrize("status,code", [(413, "return_quota"), (404, "return_blocked")])
async def test_failed_return_is_kept_retried_and_reported(env, status, code):
    ident = await borrow(env)
    await drive(env, ident, "mounted")
    await release(ident)
    env.cloud.fail["back_accept"] = (HttpException("no " + KEY, http_status=status), False)
    for _ in range(40):
        row = await step(env, ident)
    assert row.last_error_code == "gpu_volume_loan_" + code and row.active_volume_id
    assert env.cloud.live.project_id == VM and not env.cloud.live.attachments
    assert {call.kwargs["user_id"] for call in env.mail.await_args_list} == {"owner", "manager"}
    assert len({call.kwargs["event_key"] for call in env.mail.await_args_list}) == 1
    assert KEY not in str(env.mail.await_args_list)
    assert await loans.delayed_returns() == 1
    # Afterglow's own delete paths and removal of the instance stay blocked.
    with pytest.raises(HTTPException, match="빌려 쓰는 볼륨"):
        await loans.assert_not_borrowed(env.cloud.live.id)
    with pytest.raises(HTTPException, match="gpu_resident_has_volumes"):
        await gpu_resident.remove_resident(MANAGER, RID)
    env.cloud.fail.clear()
    await release(ident)  # Retry now.
    await drive(env, ident, "returned")
    assert home(env) and await loans.delayed_returns() == 0
    await loans.assert_not_borrowed(env.cloud.live.id)


@pytest.mark.asyncio
async def test_busy_files_are_never_forced_and_back_off(env):
    ident = await borrow(env)
    await drive(env, ident, "mounted")
    await release(ident)
    env.cloud.guest_rc = 75
    delays = []
    for _ in range(24):
        row = await step(env, ident)
        if row.last_error_code:
            now = worker.base._db_time(NOW + timedelta(minutes=env.minutes))
            delays.append((row.next_at - now).total_seconds())
    delays = [delay for delay in delays if delay > 0]
    assert delays == sorted(delays) and delays[0] == 10 and delays[-1] == 1800
    assert row.last_error_code == "gpu_volume_loan_busy" and env.cloud.mounted
    assert "detach" not in env.cloud.calls
    assert {call.kwargs["user_id"] for call in env.mail.await_args_list} == {"owner", "manager"}
    await release(ident)
    assert (await read(env, ident)).next_at <= worker.base._db_time(worker.base._clock())
    env.cloud.guest_rc = 0
    row = await drive(env, ident, "returned")
    assert home(env) and row.last_error_code is None  # Solved: not shown on the returned volume.


@pytest.mark.asyncio
async def test_unmount_follows_the_end_of_the_users_processes_but_not_forever(env):
    async def booking(**values):
        async with env.factory() as session:
            row = await session.scalar(select(GpuReservation))
            for key, value in values.items():
                setattr(row, key, value)
            await session.commit()

    at = worker.base._db_time
    ident = await borrow(env)
    await drive(env, ident, "mounted")
    ended = NOW + timedelta(minutes=env.minutes)
    await booking(ends_at=at(ended), status="completed", instance_id="server", resource_released_at=None)
    assert (await step(env, ident, minutes=0)).step == "mounted"
    assert (await step(env, ident, minutes=1)).step == "mounted"
    await booking(resource_released_at=at(ended))
    assert (await step(env, ident, minutes=0)).step == "unmount"
    # A withdrawal that cannot finish does not hold the volume: the unmount is an ordinary one either way.
    await booking(resource_released_at=None)
    assert (await step(env, ident, minutes=0)).step == "unmount"
    assert (await step(env, ident, minutes=1)).step == "detach"


@pytest.mark.parametrize("change", ["ended", "completed", "deleted"])
async def test_reservation_end_and_early_completion_return_the_volume(env, change):
    ident = await borrow(env)
    await drive(env, ident, "mounted")
    async with env.factory() as session:
        booking = await session.scalar(select(GpuReservation))
        if change == "ended":
            booking.ends_at = worker.base._db_time(NOW - timedelta(seconds=1))
        elif change == "completed":
            booking.status = "completed"
        else:
            await session.delete(booking)
        await session.commit()
    for hour in range(1, 20):
        await worker.tick(now=NOW + timedelta(hours=hour))
    row = await read(env, ident)
    assert row.step == "returned" and home(env) and not row.release_requested


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", ["out_create", "out_create_pending", "out_accept_pending", "attach_pending", "mount"])
async def test_release_during_hand_over(env, stop):
    ident = await borrow(env)
    await drive(env, ident, stop)
    await release(ident)
    await drive(env, ident, "returned")
    assert home(env) and "borrow_mount" not in env.cloud.calls


@pytest.mark.asyncio
async def test_unknown_filesystem_is_returned_untouched_with_the_reason(env):
    ident = await borrow(env)
    env.cloud.guest_rc = 79
    row = await drive(env, ident, "returned")
    assert row.last_error_code == "gpu_volume_loan_filesystem" and home(env)
    assert "borrow_mount" not in env.cloud.calls


@pytest.mark.asyncio
async def test_permission_lost_before_and_after_hand_over(env):
    ident = await borrow(env)
    await drive(env, ident, "out_create_pending")
    env.access.return_value = {"roles": ["reader"]}
    row = await drive(env, ident, "refused")
    assert row.last_error_code == "gpu_volume_loan_permission" and home(env)
    assert "out_accept" not in env.cloud.calls
    env.access.return_value = {"roles": ["member"]}
    ident = await borrow(env)
    await drive(env, ident, "mounted")
    # The return follows the journal, not the user's current roles.
    env.access.return_value = {"roles": []}
    await release(ident)
    await drive(env, ident, "returned")
    assert home(env)


@pytest.mark.asyncio
async def test_resident_quota_refusal_at_accept_cancels(env):
    ident = await borrow(env)
    env.cloud.fail["out_accept"] = (HttpException("quota", http_status=413), False)
    row = await drive(env, ident, "refused")
    assert row.last_error_code == "gpu_volume_loan_transfer_refused" and home(env)
    assert row.active_volume_id is None


@pytest.mark.asyncio
async def test_deleted_or_stopped_server_does_not_strand_the_volume(env, monkeypatch):
    server = SimpleNamespace(id=SERVER, project_id=VM, status="ACTIVE")
    monkeypatch.setattr(nova, "get_server", lambda *_: server)
    ident = await borrow(env)
    await drive(env, ident, "mounted")
    await release(ident)
    server.status, env.cloud.mounted = "SHUTOFF", False
    await drive(env, ident, "returned")
    assert home(env) and "borrow_unmount" not in env.cloud.calls
    server.status = "ACTIVE"
    ident = await borrow(env)
    await drive(env, ident, "mounted")
    await release(ident)

    def gone(*_):
        raise ResourceNotFound

    monkeypatch.setattr(nova, "get_server", gone)
    env.cloud.mounted, env.cloud.live.attachments, env.cloud.live.status = False, [], "available"
    await drive(env, ident, "returned")
    assert home(env)


@pytest.mark.asyncio
async def test_missing_volume(env):
    ident = await borrow(env)
    live, env.cloud.live = env.cloud.live, None
    row = await step(env, ident)
    assert (row.step, row.last_error_code) == ("refused", "gpu_volume_loan_not_found")
    env.cloud.live = live
    ident = await borrow(env)
    await drive(env, ident, "mounted")
    await release(ident)
    env.cloud.live = None
    for _ in range(4):
        row = await step(env, ident)
    assert row.last_error_code == "gpu_volume_loan_volume_missing" and row.active_volume_id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change,code",
    [
        ({"status": "awaiting-transfer"}, "pending_transfer"),
        ({"status": "in-use", "attachments": [{"server_id": "x"}]}, "attached"),
        ({"status": "error"}, "unavailable"),
        ({"is_bootable": True}, "bootable"),
        ({"is_multiattach": True}, "multiattach"),
        ({"is_" + CIPHERED: True}, CIPHERED),
        ({"is_" + CIPHERED: None}, CIPHERED),
        ({"project_id": "foreign"}, "not_found"),
        ("snapshot", "snapshots"),
        ("role", "permission"),
        ("quota", None),
    ],
)
async def test_refusals_happen_before_any_change(env, change, code):
    if change == "snapshot":
        env.cloud.snapshots = [object()]
    elif change == "role":
        env.access.return_value = {"roles": ["reader"]}
    elif change == "quota":
        env.quota["gigabytes"] = {"limit": 99, "in_use": 0}
    else:
        for name, value in change.items():
            setattr(env.cloud.live, name, value)
    with pytest.raises(HTTPException) as caught:
        await borrow(env)
    assert caught.value.detail == ("gpu_volume_loan_" + code if code else "gpu_resident_volume_quota")
    async with env.factory() as session:
        assert await session.scalar(select(func.count()).select_from(Loan)) == 0
    assert env.cloud.calls == []


@pytest.mark.asyncio
async def test_volume_of_the_instances_own_project_is_attached_without_a_transfer(env):
    live, principal = env.cloud.live, dict(OWNER, project_id=VM)
    live.project_id = VM
    env.cloud.identity.direct[BORROWER, VM] = {"member-id"}
    # Neither matters when the volume does not change hands.
    env.cloud.snapshots = [object()]
    setattr(live, "is_" + CIPHERED, True)
    env.quota["gigabytes"] = {"limit": 1, "in_use": 1}
    row = await loans.borrow(principal, RID, live.id)
    assert (row["step"], row["direct"]) == ("attach", True)
    assert not (await access_rows(env))  # No trust is needed to come back.
    ident = row["id"]
    await drive(env, ident, "mounted")
    assert env.cloud.calls == ["attach", "borrow_mount"]
    await release(ident)
    row = await drive(env, ident, "returned")
    assert env.cloud.calls == ["attach", "borrow_mount", "borrow_unmount", "detach"]
    assert (row.active_volume_id, live.project_id, live.status, live.attachments) == (None, VM, "available", [])


@pytest.mark.asyncio
@pytest.mark.parametrize("call", ["attach", "borrow_mount", "borrow_unmount", "detach"])
@pytest.mark.parametrize("before", [True, False])
async def test_direct_attachment_resumes_after_a_crash(env, call, before):
    env.cloud.live.project_id = VM
    env.cloud.identity.direct[BORROWER, VM] = {"member-id"}
    ident = (await loans.borrow(dict(OWNER, project_id=VM), RID, env.cloud.live.id))["id"]
    returning = call in ("borrow_unmount", "detach")
    if returning:
        await drive(env, ident, "mounted")
        await release(ident)
    env.cloud.crash = (call, before)
    with pytest.raises(Crash):
        await drive(env, ident, "returned" if returning else "mounted")
    env.cloud.crash = None
    if not returning:
        await release(ident)
    await drive(env, ident, "returned")
    assert env.cloud.live.attachments == [] and not env.cloud.mounted and env.cloud.live.project_id == VM


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change,code",
    [
        ({"is_bootable": True}, "bootable"),
        ({"is_multiattach": True}, "multiattach"),
        ({"status": "in-use", "attachments": [{"server_id": "x"}]}, "attached"),
        ({"project_id": SOURCE}, "not_found"),
    ],
)
async def test_direct_attachment_refuses_unsuitable_volumes(env, change, code):
    env.cloud.live.project_id = VM
    env.cloud.identity.direct[BORROWER, VM] = {"member-id"}
    for name, value in change.items():
        setattr(env.cloud.live, name, value)
    with pytest.raises(HTTPException) as caught:
        await loans.borrow(dict(OWNER, project_id=VM), RID, env.cloud.live.id)
    assert caught.value.detail == "gpu_volume_loan_" + code and env.cloud.calls == []


@pytest.mark.asyncio
async def test_taken_name_in_the_home_directory_keeps_the_volume_usable(env):
    env.cloud.guest_rc = 74
    ident = await borrow(env)
    row = await drive(env, ident, "mounted")
    assert row.last_error_code == "gpu_volume_loan_home_blocked"
    listed = (await loans.list_loans(OWNER, RID))["loans"][0]
    assert listed["mount_path"] and listed["home_path"] is None


@pytest.mark.parametrize(
    "name,expected",
    [("results", "results"), ("My data (v2)", "My-data-v2"), ("../../etc", "etc"), ("taken", "taken-0123abcd")]
    + [("한글", "volume-0123abcd"), ("", "volume-0123abcd"), ("-rf", "rf"), ("a" * 80, "a" * 38)],
)
def test_link_name_is_a_plain_file_name(name, expected):
    assert loans.link_name(name, "0123abcd-0000", {"taken"}) == expected


@pytest.mark.asyncio
async def test_snapshot_created_after_the_request_is_refused(env):
    ident = await borrow(env)
    env.cloud.snapshots = [object()]
    row = await step(env, ident)
    assert (row.step, row.last_error_code, env.cloud.calls) == ("refused", "gpu_volume_loan_snapshots", [])


@pytest.mark.asyncio
async def test_isolation_limits_and_http_contract(env):
    app = FastAPI()
    app.include_router(routes.router)
    principal = OWNER
    readers = [value for name, value in vars(routes).items() if name.startswith("get_")]
    for dependency in (routes.require_project_write, *readers):
        app.dependency_overrides[dependency] = lambda: principal
    url = f"/gpu-reservations/resident-instances/{RID}/volumes/loans"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # A client-supplied project is ignored; the verified scope decides.
        body = {"volume_id": env.cloud.live.id, "source_project_id": "foreign", "accept_transfer": True}
        response = await client.post(url, json=body)
        assert response.status_code == 202 and response.json()["source_project_id"] == SOURCE
        ident = response.json()["id"]
        assert (await client.post(url, json=body)).json()["detail"] == "gpu_volume_loan_already_borrowed"
        listing = await client.get(url)
        assert listing.headers["cache-control"] == "no-store" and listing.json()["can_borrow"]
        assert listing.json()["same_project"] is False
        # Still visible after switching projects: the volume left its own list.
        principal = dict(OWNER, project_id="elsewhere")
        assert [row["id"] for row in (await client.get(url)).json()["loans"]] == [ident]
        principal = OTHER
        assert (await client.get(url)).json() == {
            "loans": [],
            "can_borrow": False,
            "same_project": False,
            "shared_writes": False,
        }
        principal = dict(OWNER, project_id=VM)
        listing = (await client.get(url)).json()
        assert listing["same_project"] and listing["can_borrow"]
        principal = OTHER
        assert (await client.post(f"{url}/{ident}/release")).status_code == 404
        foreign = await client.post(url, json=body)
        assert foreign.json()["detail"] == "gpu_resident_volume_active_booking_required"
        principal = MANAGER
        assert not (await client.get(url)).json()["loans"][0]["is_owner"]
        assert (await client.post(f"{url}/{ident}/release")).json()["release_requested"]


@pytest.mark.asyncio
async def test_personal_limit_ignores_loans_and_previous_worker_never_sees_them(env, monkeypatch):
    monkeypatch.setattr(loans.owned, "get_settings", lambda: SimpleNamespace(gpu_resident_volume_user_gb_limit=1))
    await borrow(env)
    async with env.factory() as session:
        assert await session.scalar(select(func.count()).select_from(OwnedVolume)) == 0
    assert await owned_worker.tick(now=NOW) == 0
    monkeypatch.setattr(loans, "MAX_USER_LOANS", 1)
    env.cloud.live.id = str(uuid4())
    with pytest.raises(HTTPException, match="count_limit"):
        await borrow(env)


@pytest.mark.asyncio
async def test_transfer_key_is_sealed_and_never_exposed(env, caplog):
    caplog.set_level(logging.DEBUG)
    ident = await borrow(env)
    row = await drive(env, ident, "out_create_pending")
    assert row.transfer_ciphertext and KEY not in row.transfer_ciphertext
    assert worker._unseal(row) == KEY + row.transfer_id
    env.cloud.fail["out_accept"] = (BadRequestException("invalid auth key " + KEY, http_status=400), False)
    await step(env, ident)
    assert KEY not in str(await loans.list_loans(OWNER, RID))
    env.cloud.fail.clear()
    row = await drive(env, ident, "refused")
    assert row.transfer_ciphertext is row.transfer_id is None
    assert KEY not in caplog.text
    # A receipt is bound to its loan: it cannot be opened for another row.
    row.transfer_id, row.transfer_ciphertext = "t", worker._seal(row, "t", KEY)
    row.source_project_id = "foreign"
    with pytest.raises(Exception):
        worker._unseal(row)


@pytest.mark.asyncio
async def test_unreadable_receipt_is_replaced(env):
    ident = await borrow(env)
    await drive(env, ident, "out_create_pending")
    async with env.factory() as session:
        (await session.get(Loan, ident)).transfer_ciphertext = "AAAA"
        await session.commit()
    await drive(env, ident, "mounted")
    assert env.cloud.calls.count("cancel") == 1


@pytest.mark.asyncio
async def test_tick_isolates_failures_and_logs_no_provider_text(env, monkeypatch, caplog):
    await borrow(env)
    monkeypatch.setattr(worker, "_advance", AsyncMock(side_effect=RuntimeError(KEY)))
    assert await worker.tick(now=NOW + timedelta(minutes=1)) == 1
    assert KEY not in caplog.text
    monkeypatch.setattr(worker, "_one", AsyncMock(side_effect=asyncio.CancelledError))
    with pytest.raises(asyncio.CancelledError):
        await worker.tick(now=NOW + timedelta(hours=2))


@pytest.mark.asyncio
async def test_no_other_screen_can_delete_detach_or_resize_a_borrowed_volume(env, monkeypatch):
    ident = await borrow(env)
    await drive(env, ident, "mounted")
    volume, calls = env.cloud.live.id, list(env.cloud.calls)
    touched = AsyncMock(side_effect=AssertionError("the provider must not be reached"))
    conn = SimpleNamespace(_afterglow_project_id=VM)
    monkeypatch.setattr(volumes, "_assert_volume_owner", AsyncMock())
    monkeypatch.setattr(instances, "read_usage_server", touched)
    monkeypatch.setattr(admin_instances, "_server", lambda *_: SimpleNamespace(id=SERVER, project_id=VM))
    monkeypatch.setattr(admin_instances, "_attached_volumes", lambda *_: [{"volume_id": volume}])
    monkeypatch.setattr(mcp_storage, "run_sdk", touched)
    raw = {"token_info": {}, "conn": conn}
    body = SimpleNamespace(volume_id=volume, delete_on_termination=True, new_size=200)
    bare = {"volume_id": volume, "conn": conn}
    attached = {"instance_id": SERVER, **bare}
    extend = getattr(volumes.extend_volume, "__wrapped__", volumes.extend_volume)
    attempts = [
        volumes.delete_volume(volume_id=volume, **raw),
        volumes.force_delete_volume(volume_id=volume, **raw),
        extend(request=None, volume_id=volume, req=body, **raw),
        volumes.create_volume_transfer(volume_id=volume, req=None, token_info={}),
        instances.attach_volume_to_instance(instance_id=SERVER, body=body, **raw),
        instances.detach_volume_from_instance(instance_id=SERVER, volume_id=volume, **raw),
        instances.update_volume_attachment(instance_id=SERVER, volume_id=volume, body=body, **raw),
        admin.delete_volume(**bare),
        admin.force_delete_admin_volume(**bare),
        admin.extend_volume(req=body, **bare),
        admin_instances.detach_admin_instance_volume(**attached),
        admin_instances.update_admin_instance_volume(body=body, **attached),
        admin_instances.extend_admin_instance_volume(body=body, **attached),
        admin_orphans.cleanup_orphans(req=SimpleNamespace(kind="volume", ids=[volume]), conn=conn, token_info={}),
        mcp_storage.request_project_volume_delete(conn, project_id=VM, volume_id=volume),
        mcp_storage.request_project_volume_extend(conn, project_id=VM, volume_id=volume, size_gb=200),
        mcp_storage.request_project_server_volume_detach(conn, project_id=VM, server_id=SERVER, volume_id=volume),
    ]
    for attempt in attempts:
        with pytest.raises((HTTPException, mcp_storage.McpStorageError), match="빌려 쓰는 볼륨"):
            await attempt
    touched.assert_not_awaited()
    assert env.cloud.calls == calls


@pytest.mark.asyncio
async def test_admin_bulk_delete_skips_a_borrowed_volume_and_continues(env, monkeypatch):
    await borrow(env)
    deleted = []
    monkeypatch.setattr(admin, "_delete_admin_volume", lambda conn, volume_id: deleted.append(volume_id) or VM)
    monkeypatch.setattr(admin, "_invalidate_volume_recovery_caches", AsyncMock())
    monkeypatch.setattr(admin, "rec", AsyncMock())
    ordinary = str(uuid4())
    body = SimpleNamespace(volume_ids=[env.cloud.live.id, ordinary])
    answer = await admin.bulk_delete_admin_volumes(body, None, {})
    assert [row.ok for row in answer.results] == [False, True] and deleted == [ordinary]


@pytest.mark.asyncio
async def test_project_that_lent_a_volume_cannot_be_deleted_until_it_is_back(env, monkeypatch):
    def empty(*_):
        return {"project_id": SOURCE, "can_delete": True, "resources": []}

    async def provider(call, *args, **_):
        return call(*args)

    provider_connection = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(admin_identity, "_project_deletion_inventory", empty)
    monkeypatch.setattr(project_deletion, "inspect_project_resources", empty)
    monkeypatch.setattr(project_ownership_journal, "assert_resolved", AsyncMock())
    monkeypatch.setattr(project_service, "_provider_call", provider)
    skipped = {"kind": "child_projects", "status": "skipped", "count": None}
    monkeypatch.setattr(project_service, "inspect_child_projects", lambda *_: skipped)

    async def reports(project):
        with monkeypatch.context() as patch:
            for name in ("get_admin_project_connection", "_get_admin_ks_client"):
                patch.setattr(keystone, name, lambda: provider_connection)
            return (
                await admin_identity._project_deletion_report(None, project),
                await project_service.inspect_project_empty(project),
            )

    ident = await borrow(env)
    await drive(env, ident, "mounted")
    for report in await reports(SOURCE):
        assert report["can_delete"] is False
        assert report["resources"][-1] == {
            "kind": "lent_volumes",
            "service": "volume",
            "status": "ok",
            "count": 1,
            "samples": [{"id": env.cloud.live.id, "name": "dataset"}],
            "reason": None,
        }
    assert all(report["can_delete"] for report in await reports("unrelated"))
    # An unreadable ledger must not look like an empty project.
    factory = loans.get_session_factory

    def broken():
        raise RuntimeError("database down")

    monkeypatch.setattr(loans, "get_session_factory", lambda: broken)
    for report in await reports(SOURCE):
        assert not report["can_delete"] and report["resources"][-1]["status"] == "unavailable"
    monkeypatch.setattr(loans, "get_session_factory", factory)
    await release(ident)
    await drive(env, ident, "returned")
    assert all(report["can_delete"] for report in await reports(SOURCE))


@pytest.mark.asyncio
async def test_expiry_with_delete_volumes_keeps_borrowed_volumes(env, monkeypatch):
    ident = await borrow(env)
    monkeypatch.setattr(instance_usage_cleanup, "prepare_managed_delete", AsyncMock(return_value={"layer"}))
    lease = SimpleNamespace(current=AsyncMock(return_value=True))
    info = SimpleNamespace(delete_volumes=True)

    async def protected(project):
        return await instance_usage_scheduler._managed_prepare(None, {"id": SERVER, "project_id": project}, info, lease)

    assert await protected(VM) == {"layer", env.cloud.live.id}
    assert await protected("unrelated") == {"layer"}
    await release(ident)
    await drive(env, ident, "returned")
    assert await protected(VM) == {"layer"}


@pytest.mark.asyncio
async def test_unreadable_loan_ledger_blocks_deletion(monkeypatch):
    def broken():
        raise RuntimeError("database down")

    monkeypatch.setattr(loans, "get_session_factory", lambda: broken)
    with pytest.raises(HTTPException) as caught:
        await loans.assert_not_borrowed(str(uuid4()))
    assert caught.value.status_code == 503
    with pytest.raises(RuntimeError):
        await loans.borrowed_volume_ids(VM)


@pytest.mark.asyncio
async def test_moving_a_volume_clears_both_cached_lists_even_if_the_cache_fails(env, monkeypatch):
    forget = AsyncMock(side_effect=RuntimeError("cache down"))
    monkeypatch.setattr(worker, "invalidate", forget)
    ident = await borrow(env)
    await drive(env, ident, "mounted")
    patterns = [f"afterglow:cinder:{project}:volumes*" for project in (SOURCE, VM)]
    assert [call.args[0] for call in forget.await_args_list] == patterns
    await release(ident)
    await drive(env, ident, "returned")
    assert [call.args[0] for call in forget.await_args_list] == patterns * 2 and home(env)


@pytest.mark.asyncio
async def test_return_key_rejected_every_time_still_backs_off_and_reports(env):
    ident = await borrow(env)
    await drive(env, ident, "mounted")
    await release(ident)
    env.cloud.fail["back_accept"] = (BadRequestException("invalid", http_status=400), False)
    for _ in range(60):
        row = await step(env, ident, minutes=31)
    assert env.cloud.calls.count("back_create") > 1  # A fresh key each time, never two at once.
    assert len(env.cloud.transfers) <= 1 and row.attempts >= 3 and row.active_volume_id
    assert row.last_error_code == "gpu_volume_loan_return_blocked"
    assert {call.kwargs["user_id"] for call in env.mail.await_args_list} == {"owner", "manager"}
    env.cloud.fail.clear()
    row = await drive(env, ident, "returned")
    assert home(env) and row.last_error_code is None


# --- Access to the source project -------------------------------------------------


async def access_rows(env):
    async with env.factory() as session:
        return list(await session.scalars(select(Access)))


async def tidy(env, minutes=15):
    """The end of a later scheduler pass."""
    env.minutes += minutes
    await worker.tick(now=NOW + timedelta(minutes=env.minutes))


def service_roles(env):
    return env.identity.direct.get((SERVICE, SOURCE), set())


async def _to_back(env, ident):
    await drive(env, ident, "mounted")
    await release(ident)


@pytest.mark.asyncio
async def test_borrower_trust_carries_the_loan_and_is_removed_afterwards(env):
    ident = await borrow(env)
    ((trust_id, trust),) = env.identity.live_trusts.items()
    assert trust == {"trustor": BORROWER, "trustee": SERVICE, "project": SOURCE, "roles": {"member-id"}}
    assert [(row.loan_id, row.trust_id, row.role_id) for row in await access_rows(env)] == [(ident, trust_id, None)]
    assert trust_id not in str(await loans.list_loans(OWNER, RID))
    await drive(env, ident, "mounted")
    await tidy(env)
    assert list(env.identity.live_trusts) == [trust_id]  # Kept for as long as the volume is away.
    await release(ident)
    await drive(env, ident, "returned")
    await tidy(env)
    assert home(env) and not env.identity.live_trusts and not await access_rows(env)
    await tidy(env)
    # The service account never joined the project: a Personal project tolerates no second member.
    assert env.identity.log == ["trust", "untrust"]


def lose_role(env):
    env.identity.direct[BORROWER, SOURCE] = set()


def lose_trust(env):
    env.identity.live_trusts.clear()


def lose_account(env):
    lose_role(env)
    lose_trust(env)


@pytest.mark.asyncio
@pytest.mark.parametrize("lose", [lose_role, lose_trust, lose_account])
async def test_volume_returns_after_the_borrower_lost_the_source_project(env, lose):
    ident = await borrow(env)
    await drive(env, ident, "mounted")
    lose(env)
    env.access.return_value = {"roles": []}
    env.minutes += 60 * 30  # Long after any user token, and past the end of the reservation.
    await drive(env, ident, "returned")
    assert home(env) and not service_roles(env)
    assert env.identity.log.count("grant") == env.identity.log.count("revoke") > 0
    await tidy(env)
    assert not env.identity.live_trusts and not await access_rows(env)


@pytest.mark.asyncio
async def test_pending_hand_over_is_cancelled_after_the_borrower_lost_the_source_project(env):
    ident = await borrow(env)
    await drive(env, ident, "out_create_pending")
    lose_account(env)
    env.access.return_value = {"roles": []}
    row = await drive(env, ident, "refused")
    assert row.last_error_code == "gpu_volume_loan_permission" and home(env)
    assert "out_accept" not in env.cloud.calls and not service_roles(env)


@pytest.mark.asyncio
@pytest.mark.parametrize("standing", [False, True])
async def test_loan_made_before_delegation_still_returns(env, standing):
    ident = await borrow(env)
    await drive(env, ident, "mounted")
    async with env.factory() as session:
        await session.delete(await session.get(Access, ident))
        await session.commit()
    if standing:
        env.identity.direct[SERVICE, SOURCE] = {"member-id"}
    env.identity.log.clear()
    await release(ident)
    await drive(env, ident, "returned")
    await tidy(env)
    assert home(env) and not await access_rows(env)
    # A role an operator gave is neither repeated nor removed.
    assert service_roles(env) == ({"member-id"} if standing else set())
    assert ("grant" in env.identity.log) is not standing


@pytest.mark.asyncio
@pytest.mark.parametrize("granted", [False, True])
async def test_interrupted_role_is_recorded_first_and_removed_later(env, monkeypatch, granted):
    ident = await borrow(env)
    await _to_back(env, ident)
    await drive(env, ident, "back_create")
    lose_account(env)
    grant = env.identity.grant

    def killed(*args, **kwargs):
        if granted:
            grant(*args, **kwargs)
        raise Crash

    removal = source_access._release_role
    monkeypatch.setattr(env.identity, "grant", killed)
    monkeypatch.setattr(source_access, "_release_role", AsyncMock(side_effect=RuntimeError("process killed")))
    with pytest.raises(Crash):
        await step(env, ident)
    assert [row.role_id for row in await access_rows(env)] == ["member-id"]
    monkeypatch.setattr(env.identity, "grant", grant)
    monkeypatch.setattr(source_access, "_release_role", removal)
    await source_access.cleanup(NOW + timedelta(minutes=env.minutes + 5))
    assert not service_roles(env) and [row.role_id for row in await access_rows(env)] == [None]
    await drive(env, ident, "returned")
    assert home(env) and not service_roles(env)


@pytest.mark.asyncio
async def test_loans_from_one_project_share_the_role(env):
    first, second = (SimpleNamespace(id=str(uuid4()), source_project_id=SOURCE, domain_id="d") for _ in range(2))
    async with source_access.source_connection(first, fallback=True) as one:
        async with source_access.source_connection(second, fallback=True) as two:
            two.access()
        one.access()  # The other loan finished; this one still works.
    assert env.identity.log == ["grant", "revoke"] and not service_roles(env)


@pytest.mark.asyncio
async def test_identity_outage_is_retried_and_grants_nothing(env):
    ident = await borrow(env)
    await _to_back(env, ident)
    await drive(env, ident, "back_create")
    env.identity.down = True
    row = await step(env, ident)
    assert row.step == "back_create" and row.last_error_code == "gpu_volume_loan_return_blocked"
    env.identity.down = False
    await drive(env, ident, "returned")
    assert home(env) and "grant" not in env.identity.log


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", ["trust refused", "trust unusable", "no member role"])
async def test_borrow_is_refused_when_the_volume_could_not_come_back(env, monkeypatch, broken):
    if broken == "trust refused":
        env.identity.fail["trust"] = Forbidden("trusts are disabled")
    elif broken == "trust unusable":
        monkeypatch.setattr(source_access, "_open", AsyncMock(return_value=None))
    else:
        monkeypatch.setattr(identity_roles, "_trusted_catalog", lambda: [])
    with pytest.raises(HTTPException) as caught:
        await borrow(env)
    assert (caught.value.status_code, caught.value.detail) == (503, "gpu_volume_loan_return_unavailable")
    async with env.factory() as session:
        assert await session.scalar(select(func.count()).select_from(Loan)) == 0
    assert env.cloud.calls == [] and not env.identity.live_trusts and not await access_rows(env)


@pytest.mark.asyncio
async def test_volume_does_not_leave_through_a_trust_that_stopped_working(env):
    ident = await borrow(env)
    lose_trust(env)
    row = await step(env, ident)
    assert (row.step, row.last_error_code) == ("refused", "gpu_volume_loan_return_unavailable")
    assert env.cloud.calls == [] and home(env) and row.active_volume_id is None
    assert "grant" not in env.identity.log
    await tidy(env)
    assert not await access_rows(env)


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["volumes", "gigabytes"])
async def test_source_project_over_its_quota_could_not_take_the_volume_back(env, key):
    env.source_quota[key] = {"limit": 5, "in_use": 6}
    with pytest.raises(HTTPException, match="gpu_volume_loan_source_quota"):
        await borrow(env)
    env.source_quota[key] = {"limit": 5, "in_use": 5}  # Exactly full: lending frees the room it needs.
    ident = await borrow(env)
    env.source_quota[key] = {"limit": 4, "in_use": 5}
    row = await step(env, ident)
    assert (row.step, row.last_error_code, env.cloud.calls) == ("refused", "gpu_volume_loan_source_quota", [])


@pytest.mark.asyncio
async def test_refused_or_abandoned_request_leaves_no_trust(env):
    with pytest.raises(HTTPException, match="active_booking_required"):
        await loans.borrow(OTHER, RID, env.cloud.live.id, accept_transfer=True)
    assert env.identity.log == ["trust", "untrust"] and not await access_rows(env)
    # The removal can fail too; the record stays until it succeeds.
    env.identity.fail["untrust"] = ConnectFailure("down")
    with pytest.raises(HTTPException, match="active_booking_required"):
        await loans.borrow(OTHER, RID, env.cloud.live.id, accept_transfer=True)
    assert len(env.identity.live_trusts) == len(await access_rows(env)) == 1
    await tidy(env, minutes=5)  # It might still belong to a request in progress.
    await tidy(env, minutes=6)  # Tried, failed, and postponed.
    env.identity.fail.clear()
    await tidy(env, minutes=1)
    assert len(env.identity.live_trusts) == 1
    await tidy(env, minutes=5)
    assert not env.identity.live_trusts and not await access_rows(env)
