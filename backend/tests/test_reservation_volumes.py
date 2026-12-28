"""New volumes for a running booking, consent to the move, and the boundary for cluster file systems."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from openstack.exceptions import HttpException
from sqlalchemy import func, select

from app.api.compute import gpu_resident_volumes as routes
from app.models.db import GpuReservation
from app.models.gpu_resident_volume import GpuResidentVolumeLoan as Loan
from app.services import cluster_filesystem, gpu_resident_volume_guest
from app.services import gpu_resident_volume_loans as loans
from tests.test_gpu_resident_volume_loans import (
    BORROWER,
    FLAGS,
    SERVICE,
    SOURCE,
    VM,
    Session,
    access_rows,
    drive,
    env,  # noqa: F401 — fixture
    read,
    release,
    step,
)
from tests.test_gpu_resident_volumes import OTHER, OWNER, RID


@pytest.fixture
def cinder_create(env, monkeypatch):  # noqa: F811
    """Cinder's create: the volume belongs to the token's project and is not ready at once."""
    made = SimpleNamespace(requests=[], fail=None, multiattach=True, actions=[])
    env.cloud.live = None

    def create_volume(session, *, name, size, volume_type=None, **extra):
        session.access()
        made.requests.append((session.project, session.user, name, size, volume_type))
        if made.fail:
            raise made.fail
        env.cloud.live = SimpleNamespace(
            id=str(uuid4()),
            name=name,
            size=size,
            status="creating",
            project_id=session.project,
            attachments=[],
            **dict(FLAGS, is_multiattach=bool(volume_type) and made.multiattach),
            **extra,
        )
        return env.cloud.live

    monkeypatch.setattr(Session, "create_volume", create_volume, raising=False)
    guest = env.cloud.guest

    async def run(resident, row, volume, action, size):
        made.actions.append(action)
        return await guest(resident, row, volume, "borrow_mount" if action == "borrow_init" else action, size)

    monkeypatch.setattr(gpu_resident_volume_guest, "run", run)
    yield made
    cluster_filesystem.register(None)


async def create(**changes):
    options = {"accept_transfer": True, **changes}
    return await loans.create(options.pop("principal", OWNER), RID, "results", 20, **options)


async def count(env):  # noqa: F811
    async with env.factory() as session:
        return await session.scalar(select(func.count()).select_from(Loan))


@pytest.mark.asyncio
async def test_new_volume_is_made_in_the_users_project_formatted_once_and_returned(env, cinder_create):  # noqa: F811
    row = await create()
    ident = row["id"]
    assert (row["step"], row["initialize"], row["source_project_id"]) == ("new", True, SOURCE)
    # The user's own token makes it, so their quota and their permissions decide.
    assert cinder_create.requests == [(SOURCE, BORROWER, "results", 20, None)]
    assert (await step(env, ident)).step == "new"  # Cinder is still creating it.
    env.cloud.live.status = "available"
    row = await drive(env, ident, "mounted")
    assert cinder_create.actions == ["borrow_init"] and row.initialize is False
    await release(ident)
    await drive(env, ident, "returned")
    assert (env.cloud.live.project_id, env.cloud.live.status, env.cloud.live.attachments) == (SOURCE, "available", [])
    # Borrowed again it is an ordinary volume with data: nothing may format it.
    again = (await loans.borrow(OWNER, RID, env.cloud.live.id, accept_transfer=True))["id"]
    await drive(env, again, "mounted")
    assert cinder_create.actions == ["borrow_init", "borrow_unmount", "borrow_mount"]


@pytest.mark.asyncio
async def test_new_volume_in_the_instances_project_never_changes_hands(env, cinder_create):  # noqa: F811
    env.cloud.identity.direct[BORROWER, VM] = {"member-id"}
    row = await create(principal=dict(OWNER, project_id=VM), accept_transfer=False)
    assert row["direct"] and not await access_rows(env)
    env.cloud.live.status = "available"
    await drive(env, row["id"], "mounted")
    assert env.cloud.calls == ["attach", "borrow_mount"] and not env.cloud.transfers


@pytest.mark.asyncio
async def test_ownership_never_changes_without_consent(env, cinder_create):  # noqa: F811
    for call in (create(accept_transfer=False), loans.borrow(OWNER, RID, str(uuid4()))):
        with pytest.raises(HTTPException, match="gpu_volume_loan_transfer_consent"):
            await call
    assert cinder_create.requests == [] and await count(env) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [
        {"snapshot_id": "snap"},
        {"source_volume_id": "clone"},
        {"is_bootable": True},
        {"is_multiattach": True},
        {"metadata": {}},
        {"metadata": {loans.TAG: "another-loan"}},
        {"size": 21},
    ],
)
async def test_anything_that_may_hold_data_is_never_initialized(env, cinder_create, change):  # noqa: F811
    ident = (await create())["id"]
    vars(env.cloud.live).update(change, status="available")
    row = await step(env, ident)
    assert (row.step, row.last_error_code) == ("refused", "gpu_volume_loan_not_new")
    assert env.cloud.live.project_id == SOURCE and cinder_create.actions == []


@pytest.mark.asyncio
async def test_failed_slow_deleted_and_released_creates_end_without_touching_the_volume(env, cinder_create):  # noqa: F811
    ident = (await create())["id"]
    env.cloud.live.status = "error"
    row = await step(env, ident)
    assert (row.step, row.last_error_code) == ("refused", "gpu_volume_loan_create_failed")
    ident = (await create())["id"]
    row = await step(env, ident, minutes=11)
    assert (row.step, row.last_error_code) == ("refused", "gpu_volume_loan_create_failed")
    ident = (await create())["id"]
    await release(ident)
    assert (await step(env, ident)).step == "returned"
    ident = (await create())["id"]
    env.cloud.live = SimpleNamespace(id="other")
    assert (await step(env, ident)).last_error_code == "gpu_volume_loan_not_found"
    assert env.cloud.calls == []


@pytest.mark.asyncio
async def test_booking_that_ends_while_cinder_creates_leaves_the_volume_at_home(env, cinder_create):  # noqa: F811
    ident = (await create())["id"]
    async with env.factory() as session:
        row = await session.get(Loan, ident)
        (await session.get(GpuReservation, row.reservation_id)).status = "completed"
        await session.commit()
    env.cloud.live.status = "available"
    assert (await step(env, ident)).step == "returned"
    assert env.cloud.live.project_id == SOURCE and env.cloud.calls == []


@pytest.mark.asyncio
async def test_a_disk_that_is_not_blank_goes_home_unformatted(env, cinder_create):  # noqa: F811
    ident = (await create())["id"]
    env.cloud.live.status = "available"
    env.cloud.guest_rc = 79
    row = await drive(env, ident, "returned")
    assert row.last_error_code == "gpu_volume_loan_filesystem" and row.initialize
    assert env.cloud.live.project_id == SOURCE


@pytest.mark.asyncio
async def test_refused_before_creating_anything(env, cinder_create):  # noqa: F811
    with pytest.raises(HTTPException, match="active_booking_required"):
        await create(principal=OTHER)
    env.source_quota["gigabytes"] = {"limit": 25, "in_use": 6}
    with pytest.raises(HTTPException, match="gpu_volume_loan_project_quota"):
        await create()
    env.source_quota["gigabytes"] = {"limit": 26, "in_use": 6}
    env.quota["gigabytes"] = {"limit": 10, "in_use": 0}
    with pytest.raises(HTTPException, match="gpu_resident_volume_quota"):
        await create()
    assert cinder_create.requests == [] and await count(env) == 0 and not await access_rows(env)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,code,http", [(413, "project_quota", 409), (403, "create_refused", 403), (504, "create_unconfirmed", 503)]
)
async def test_provider_refusal_leaves_no_loan_and_no_delegation(env, cinder_create, status, code, http):  # noqa: F811
    cinder_create.fail = HttpException("private text", http_status=status)
    with pytest.raises(HTTPException, match="gpu_volume_loan_" + code) as caught:
        await create()
    assert caught.value.status_code == http and "private" not in caught.value.detail
    assert await count(env) == 0 and not await access_rows(env) and not env.identity.live_trusts


@pytest.mark.asyncio
async def test_new_volumes_waiting_to_move_count_against_the_destination(env, cinder_create):  # noqa: F811
    env.quota["gigabytes"] = {"limit": 30, "in_use": 0}
    await create()
    with pytest.raises(HTTPException, match="gpu_resident_volume_quota"):
        await create()


class Cluster:
    def __init__(self):
        self.seen = []

    async def attach(self, attachment):
        self.seen.append(attachment)
        return {"id": "cluster-row", "step": "queued"}


@pytest.mark.asyncio
async def test_multiattach_is_refused_without_a_cluster_file_system(env, cinder_create):  # noqa: F811
    with pytest.raises(HTTPException, match="gpu_volume_loan_cluster_filesystem_required"):
        await create(multiattach=True)
    assert cinder_create.requests == []
    assert (await loans.list_loans(OWNER, RID))["shared_writes"] is False


@pytest.mark.asyncio
async def test_multiattach_goes_only_to_the_provisioner(env, cinder_create):  # noqa: F811
    cluster = Cluster()
    cluster_filesystem.register(cluster)
    assert (await loans.list_loans(OWNER, RID))["shared_writes"] is True
    assert (await create(multiattach=True))["id"] == "cluster-row"
    (made,) = cluster.seen
    assert (made.new, made.source_project_id, made.volume_id) == (True, SOURCE, env.cloud.live.id)
    assert cinder_create.requests == [(SOURCE, BORROWER, "results", 20, "multiattach")]
    env.cloud.live.status = "available"
    await loans.borrow(OWNER, RID, env.cloud.live.id, accept_transfer=True)
    assert cluster.seen[1].new is False
    # No loan exists, so the worker that mounts ext4 and XFS can never see this volume.
    assert await count(env) == 0 and cinder_create.actions == [] and not env.identity.live_trusts


@pytest.mark.asyncio
async def test_type_that_is_not_multiattach_is_not_handed_over(env, cinder_create):  # noqa: F811
    cluster = Cluster()
    cluster_filesystem.register(cluster)
    cinder_create.multiattach = False
    with pytest.raises(HTTPException, match="created_not_attached"):
        await create(multiattach=True)
    assert cluster.seen == []


@pytest.mark.asyncio
async def test_http_contract(env, cinder_create):  # noqa: F811
    app = FastAPI()
    app.include_router(routes.router)
    readers = [value for name, value in vars(routes).items() if name.startswith("get_")]
    for dependency in (routes.require_project_write, *readers):
        app.dependency_overrides[dependency] = lambda: OWNER
    url = f"/gpu-reservations/resident-instances/{RID}/volumes/loans/new"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        good = {"name": " 결과 데이터 ", "size_gb": 20, "accept_transfer": True}
        for bad in ({"name": " "}, {"name": "a\nb"}, {"size_gb": 0}, {"size_gb": "20"}, {"accept_transfer": "yes"}):
            assert (await client.post(url, json=good | bad)).status_code == 422
        refused = await client.post(url, json=good | {"accept_transfer": False})
        assert (refused.status_code, refused.json()["detail"]) == (409, "gpu_volume_loan_transfer_consent")
        made = await client.post(url, json=good | {"source_project_id": "foreign"})
        assert made.status_code == 202
        assert (made.json()["name"], made.json()["source_project_id"]) == ("결과 데이터", SOURCE)
    row = await read(env, made.json()["id"])
    assert row.user_id == BORROWER != SERVICE
