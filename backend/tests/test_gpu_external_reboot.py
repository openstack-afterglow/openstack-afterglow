"""An external server is restarted only while its manager allows it. The default is no, also for older rows."""

import re
import shlex
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select

from app.api import deps
from app.api.compute import gpu_external_servers as routes
from app.models.activity import ActivityLog
from app.models.db import GpuResidentInstance
from app.services import (
    domain_scope,
    gpu_external_policy,
    gpu_external_servers,
    gpu_resident,
    gpu_resident_capabilities,
    gpu_resident_package_worker,
    gpu_resident_packages,
    gpu_shared_volume_guest,
    gpu_shared_volume_worker,
)
from tests.test_gpu_external_servers import (  # noqa: F401 — env and lab are fixtures
    ALICE,
    MANAGER,
    NOW,
    OTHER_DOMAIN,
    PACKAGES,
    add,
    book,
    confirmed,
    env,
    lab,
    read,
    ready,
    refusal,
    tick,
)

PREFIX = gpu_resident_packages.PREFIX
DENIED, GPU_DENIED = PREFIX + "reboot_not_allowed", PREFIX + "gpu_not_allowed"
SERVICES = Path(gpu_resident.__file__).parent


class Guest:
    """The package job of a server, as far as Afterglow sees it: it stops only for a cancellation it was told about."""

    def __init__(self):
        self.jobs: dict[str, dict] = {}
        self.told: list[tuple[str, str]] = []  # Every command: (kind, "start" or "cancel").
        self.restarts = 0
        self.waits = False  # Another program holds the package lock, so the job cannot go on yet.

    def __call__(self, command):
        *_, operation, kind, cancel, started, _job, _guard = shlex.split(command)
        self.told.append((kind, "cancel" if cancel == "1" else "start"))
        if operation not in self.jobs:
            assert started == "0"
            self.jobs[operation] = {"kind": kind, "outcome": None}
        job = self.jobs[operation]
        if job["outcome"] is None:
            if cancel == "1":
                job["outcome"] = "cancelled"
            elif not self.waits:
                self.restarts += kind == "reboot"
                job["outcome"] = "succeeded"
        head = "packages 1\nos ubuntu 24.04\nkernel 6.8.0-1-generic\n"
        if job["outcome"] is None:
            return head + "phase waiting_lock\nlog\n"
        code = "code cancelled\n" if job["outcome"] == "cancelled" else ""
        return f"{head}outcome {job['outcome']}\n{code}reboot {int(kind != 'reboot')}\nphase done\nlog\n"


@pytest.fixture
def guest(lab):  # noqa: F811
    lab.server.packages = Guest()
    return lab.server.packages


async def stored(lab, row, value):  # noqa: F811
    """Change only the database, as another controller would. ``None`` removes the key like an older release."""
    async with lab.factory() as session:
        current = await session.get(GpuResidentInstance, row.resident_id)
        request = {**current.instance_request, "reboot_allowed": value}
        if value is None:
            del request["reboot_allowed"]
        current.instance_request = request
        await session.commit()


async def answer(call):
    (item,) = (await call)["items"]
    return item["operation"] or item["error_code"]


async def check(row, **fields):
    request = gpu_resident_packages.CheckRequest(resident_ids=[row.resident_id], **{"update": "all", **fields})
    return await answer(gpu_resident_packages.check(MANAGER, request))


async def checked(row, **fields):
    accepted = await check(row, **fields)
    await gpu_resident_package_worker.tick(now=NOW)
    assert (await operation(accepted))["status"] == "succeeded"
    return accepted


async def run(row, check_id):
    item = {"resident_id": row.resident_id, "check_id": check_id, "affected_ids": []}
    return await answer(gpu_resident_packages.run(MANAGER, gpu_resident_packages.RunRequest(instances=[item])))


async def reboot(row):
    item = {"resident_id": row.resident_id, "affected_ids": []}
    return await answer(gpu_resident_packages.reboot(MANAGER, gpu_resident_packages.RebootRequest(instances=[item])))


async def operation(accepted):
    return await gpu_resident_packages.read(MANAGER, accepted["id"])


async def work():
    await gpu_resident_package_worker.tick(now=NOW)


async def setting(row, allowed, who=MANAGER, confirmation=None):
    name = confirmation if confirmation is not None else row.name if allowed else ""
    request = gpu_external_servers.RebootSettingRequest(allowed=allowed, confirmation=name)
    return await gpu_external_servers.set_reboot_allowed(who, row.resident_id, request)


# --- the default ----------------------------------------------------------------


async def test_a_new_server_may_not_be_restarted(lab):  # noqa: F811
    row = await ready(lab)
    assert row.instance_request["reboot_allowed"] is False
    shown = (await gpu_resident.get_settings(MANAGER))["resident_instances"][0]
    assert (shown["external"]["reboot_allowed"], shown["capabilities"]["reboot"]) == (False, False)
    assert shown["capabilities"]["packages"] is True
    (listed,) = (await gpu_resident_packages.view(MANAGER))["instances"]
    assert (listed["reboot_allowed"], listed["blocker"]) == (False, None)


@pytest.mark.parametrize("value", [None, False, 0, 1, "true", "yes", [], {}, [True]], ids=repr)
def test_only_a_stored_true_allows_a_restart(value):
    def can(request):
        row = SimpleNamespace(management="external", gpu_count=1, instance_request=request)
        return gpu_resident_capabilities.capabilities(row)["reboot"]

    assert can({"packages": True, "reboot_allowed": value}) is False
    assert can({"packages": True}) is False  # Registered before the setting existed.
    assert can(value) is False
    assert can({"packages": True, "reboot_allowed": True}) is True
    assert can({"packages": False, "reboot_allowed": True}) is False


@pytest.mark.parametrize("management", ["managed", "linked"])
def test_instances_of_openstack_are_not_affected(management):
    row = SimpleNamespace(management=management, gpu_count=1, instance_request={})
    assert gpu_resident_capabilities.capabilities(row)["reboot"] is True
    for kind, request in (("reboot", {}), ("run", {"include_gpu": True})):
        assert gpu_resident_packages.denied(row, kind, request) is None


# --- the API --------------------------------------------------------------------


@pytest.mark.parametrize("value", [False, None])
async def test_a_restart_is_refused_when_it_is_requested(lab, guest, value):  # noqa: F811
    row = await ready(lab)
    await stored(lab, row, value)
    await checked(row)  # Reports that a restart is required.
    assert await reboot(row) == DENIED
    await work()
    assert guest.restarts == 0 and [kind for kind, _ in guest.told] == ["check"]


async def test_changes_of_the_kernel_and_the_driver_are_refused_and_others_are_not(lab, guest):  # noqa: F811
    row = await ready(lab)
    assert await check(row, include_gpu=True) == GPU_DENIED
    assert guest.told == []
    accepted = await run(row, (await checked(row))["id"])
    await work()
    assert (await operation(accepted))["status"] == "succeeded"
    await tick(3)
    assert [kind for kind, _ in guest.told] == ["check", "run"] and guest.restarts == 0


async def test_a_check_from_before_the_setting_changed_cannot_be_run(lab, guest):  # noqa: F811
    row = await ready(lab)
    await setting(row, True)
    seen = await checked(row, include_gpu=True)
    (listed,) = (await gpu_resident_packages.view(MANAGER))["instances"]
    assert listed["check_id"] == seen["id"]
    await setting(row, False)
    (listed,) = (await gpu_resident_packages.view(MANAGER))["instances"]
    assert listed["check_id"] is None
    assert await run(row, seen["id"]) == GPU_DENIED


# --- the worker -----------------------------------------------------------------


async def accept(row, kind):
    await setting(row, True)
    seen = await checked(row, include_gpu=kind == "run")
    accepted = await (reboot(row) if kind == "reboot" else run(row, seen["id"]))
    assert accepted["status"] == "working"
    return accepted


async def test_an_allowed_restart_still_works(lab, guest):  # noqa: F811
    accepted = await accept(await ready(lab), "reboot")
    await work()
    assert ((await operation(accepted))["status"], guest.restarts) == ("succeeded", 1)


@pytest.mark.parametrize(("kind", "code"), [("reboot", DENIED), ("run", GPU_DENIED)])
async def test_a_queued_operation_is_not_sent_after_the_setting_changed(lab, guest, kind, code):  # noqa: F811
    row = await ready(lab)
    accepted = await accept(row, kind)
    await stored(lab, row, False)
    await work()
    shown = await operation(accepted)
    assert (shown["status"], shown["error_code"]) == ("failed", code)
    assert guest.told == [("check", "start")] and guest.restarts == 0


@pytest.mark.parametrize(("kind", "code"), [("reboot", DENIED), ("run", GPU_DENIED)])
async def test_the_setting_is_read_again_after_the_login(lab, guest, monkeypatch, kind, code):  # noqa: F811
    row = await ready(lab)
    accepted = await accept(row, kind)
    require = gpu_external_policy.require

    async def slow(address, **fields):  # Asked after the worker looked, before the connection is made.
        await stored(lab, row, False)
        return await require(address, **fields)

    monkeypatch.setattr(gpu_external_policy, "require", slow)
    await work()
    assert guest.told == [("check", "start")]
    await work()
    shown = await operation(accepted)
    assert (shown["status"], shown["error_code"]) == ("cancelled", code)
    assert guest.told[1:] == [(kind, "cancel")] and guest.restarts == 0


async def test_forbidding_stops_a_restart_that_the_server_has_not_begun(lab, guest):  # noqa: F811
    row = await ready(lab)
    accepted = await accept(row, "reboot")
    guest.waits = True
    await work()
    assert ((await operation(accepted))["phase"], guest.restarts) == ("waiting_lock", 0)
    await setting(row, False)
    guest.waits = False
    await work()
    shown = await operation(accepted)
    assert (shown["status"], shown["error_code"], guest.restarts) == ("cancelled", DENIED, 0)


async def test_an_unreadable_setting_sends_nothing(lab, guest, monkeypatch):  # noqa: F811
    accepted = await accept(await ready(lab), "reboot")
    monkeypatch.setattr(gpu_resident_package_worker, "_denied", AsyncMock(side_effect=HTTPException(503, "database")))
    await work()
    assert guest.told == [("check", "start")]
    assert (await operation(accepted))["status"] == "working"


@pytest.mark.db
async def test_forbidding_with_the_locks_of_mariadb(lab, guest):  # noqa: F811
    await test_forbidding_stops_a_restart_that_the_server_has_not_begun(lab, guest)


@pytest.mark.db
@pytest.mark.parametrize(("kind", "code"), [("reboot", DENIED), ("run", GPU_DENIED)])
async def test_a_queued_operation_with_the_locks_of_mariadb(lab, guest, kind, code):  # noqa: F811
    row = await ready(lab)
    accepted = await accept(row, kind)
    await setting(row, False)
    await work()
    shown = await operation(accepted)
    assert (shown["status"], shown["error_code"]) == ("failed", code)
    assert guest.told == [("check", "start")] and guest.restarts == 0


# --- changing the setting ---------------------------------------------------------


async def test_allowing_needs_the_name_and_forbidding_nothing(lab):  # noqa: F811
    row = await ready(lab)
    lab.server.commands.clear()
    assert await refusal(setting(row, True, confirmation="Metal")) == (409, "gpu_external_reboot_confirmation")
    assert (await read(lab.env, row.resident_id)).instance_request["reboot_allowed"] is False
    shown = await setting(row, True)
    assert (shown["external"]["reboot_allowed"], shown["capabilities"]["reboot"]) == (True, True)
    await setting(row, True)  # Changes nothing and is not recorded again.
    shown = await setting(row, False)
    assert (shown["external"]["reboot_allowed"], shown["capabilities"]["reboot"]) == (False, False)
    async with lab.factory() as session:
        logs = (
            await session.scalars(select(ActivityLog).where(ActivityLog.action == "gpu.external_reboot_setting"))
        ).all()
    assert [(entry.user_id, entry.resource_id, entry.extra) for entry in sorted(logs, key=lambda item: item.id)] == [
        (MANAGER["user_id"], row.resident_id, {"reboot_allowed": True}),
        (MANAGER["user_id"], row.resident_id, {"reboot_allowed": False}),
    ]
    assert lab.server.commands == []  # The server is not contacted.


async def test_the_choice_can_be_made_while_the_server_is_added(lab):  # noqa: F811
    request = await confirmed(lab)
    for fields in ({"reboot_allowed": True}, {"reboot_allowed": True, "reboot_confirmation": "other"}):
        with pytest.raises(ValidationError):
            gpu_external_servers.AddRequest(**{**request.model_dump(), **fields})
    for value in ("true", 1, None):
        with pytest.raises(ValidationError):
            gpu_external_servers.AddRequest(**{**request.model_dump(), "reboot_allowed": value})
    resident_id = await add(lab, reboot_allowed=True, reboot_confirmation="metal")
    assert (await read(lab.env, resident_id)).instance_request["reboot_allowed"] is True
    async with lab.factory() as session:
        entry = await session.scalar(select(ActivityLog).where(ActivityLog.action == "gpu.external_add"))
    assert entry.extra == {"reboot_allowed": True}


@pytest.mark.parametrize("allowed", [False, True])
async def test_another_check_of_the_server_keeps_the_choice(lab, allowed):  # noqa: F811
    row = await ready(lab)
    await setting(row, allowed)
    await gpu_external_servers.recheck(MANAGER, row.resident_id)
    assert (await read(lab.env, row.resident_id)).instance_request["reboot_allowed"] is allowed


async def test_only_a_manager_of_the_domain_changes_it(lab, monkeypatch):  # noqa: F811
    row = await ready(lab)
    app = FastAPI()
    app.include_router(routes.router)
    url = f"/gpu-reservations/external-servers/{row.resident_id}/reboot-setting"
    who = {}
    app.dependency_overrides[deps.get_token_info] = lambda: who
    monkeypatch.setattr(
        domain_scope, "domain_context", lambda user, _domain: {"is_domain_manager": user != ALICE["user_id"]}
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:

        async def put(principal, **body):
            who.clear()
            who.update(principal)
            return await client.put(url, json=body)

        allow = {"allowed": True, "confirmation": row.name}
        assert (await put(ALICE, **allow)).status_code == 403
        assert (await put(OTHER_DOMAIN, **allow)).status_code == 404
        for wrong in ({}, {"allowed": "true"}, {"allowed": True, "force": True}):
            assert (await put(MANAGER, **wrong)).status_code == 422
        assert (await put(MANAGER, allowed=True)).status_code == 409
        assert (await read(lab.env, row.resident_id)).instance_request["reboot_allowed"] is False
        assert (await put(MANAGER, **allow)).json()["external"]["reboot_allowed"] is True
        assert (await put(ALICE, allowed=False)).status_code == 403
        assert (await put(OTHER_DOMAIN, allowed=False)).status_code == 404
        assert (await put(MANAGER, allowed=False)).json()["external"]["reboot_allowed"] is False


@pytest.mark.parametrize("management", ["external", "linked", "managed"])
async def test_instance_settings_uses_domain_permission_and_reports_only_applicable_policy(
    lab,  # noqa: F811
    monkeypatch,
    management,
):
    from app.api.compute import gpu_reservations as reservation_routes
    from app.services import reservation_guest_tools

    row = await ready(lab)
    async with lab.factory() as session:
        saved = await session.get(GpuResidentInstance, row.resident_id)
        saved.management = management
        # Ordinary managed and linked registrations don't persist the external reboot flag.
        if management != "external":
            saved.instance_request = {}
        await session.commit()

    app = FastAPI()
    app.include_router(reservation_routes.router)
    app.include_router(routes.router)
    who = {**ALICE, "is_system_admin": True}
    app.dependency_overrides[deps.get_token_info] = lambda: who
    monkeypatch.setattr(
        domain_scope, "domain_context", lambda user, _domain: {"is_domain_manager": user != ALICE["user_id"]}
    )
    verify = AsyncMock()
    monkeypatch.setattr(gpu_resident.base, "_verify_project_domain", verify)
    guest_status = AsyncMock(return_value={"state": "ready", "retry_at": None})
    monkeypatch.setattr(reservation_guest_tools, "detail", guest_status)
    lab.server.commands.clear()
    url = f"/gpu-reservations/resident-instances/{row.resident_id}/settings"
    reboot_url = f"/gpu-reservations/external-servers/{row.resident_id}/reboot-setting"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get(url)).status_code == 403
        who.update(OTHER_DOMAIN)
        assert (await client.get(url)).status_code == 404
        guest_status.assert_not_awaited()
        who.update(MANAGER)
        response = await client.get(url)
        assert response.status_code == 200
        verify.assert_awaited_with(MANAGER["project_id"], MANAGER["domain_id"])
        data = response.json()
        assert data["management"] == management and data["name"] == row.name
        assert data["guest_tools"] == {"state": "ready", "retry_at": None}
        assert data["capabilities"]["power"] is (management == "managed")
        assert data["reboot_allowed"] is (False if management == "external" else None)
        guest_status.assert_awaited_once_with("resident", row.resident_id)
        if management != "external":
            assert (await client.put(reboot_url, json={"allowed": True, "confirmation": row.name})).status_code == 404
        async with lab.factory() as session:
            saved = await session.get(GpuResidentInstance, row.resident_id)
            saved.status = "removing"
            await session.commit()
        assert (await client.get(url)).status_code == 404
    assert lab.server.commands == []


# --- every other way ----------------------------------------------------------------

RESTARTS = re.compile(
    r"systemctl[^\n]*\b(reboot|poweroff|halt|kexec|suspend|hibernate|isolate|soft-reboot|rescue|emergency)\b"
    r"|\b(shutdown|poweroff|telinit|kexec) +-|/proc/sysrq|^\s*(sudo )?(reboot|poweroff|halt)\s*$",
    re.MULTILINE,
)


def test_only_known_guest_scripts_can_restart_or_shut_down_a_machine():
    """All ask for the setting (power: through the ``power`` capability). A new script has to be added here."""
    found = {path.name for path in SERVICES.glob("gpu_*.py") if RESTARTS.search(path.read_text())}
    assert found == {"gpu_resident_package_guest.py", "gpu_resident_power_guest.py", "gpu_shared_volume_guest.py"}


@pytest.mark.parametrize("allowed", [False, True])
async def test_shared_volumes_never_restart_an_external_server(lab, allowed):  # noqa: F811
    row = await ready(lab)
    await setting(row, allowed)
    row = await read(lab.env, row.resident_id)
    lab.server.commands.clear()
    assert await gpu_shared_volume_guest.reboot(row) == 75
    for step in ("prepare", "restart", "restart_wait"):
        node = SimpleNamespace(step=step, resident_id=row.resident_id, allow_restart=True, confirmed_ids=[])
        with pytest.raises(gpu_shared_volume_worker.Stop, match="^resident_unavailable$"):
            await gpu_shared_volume_worker._prepare(node, row, None, NOW)
    assert lab.server.commands == []


async def test_the_whole_life_of_a_server_sends_no_restart(lab, guest):  # noqa: F811
    """Preparation, bookings, updates, recovery after a failure and removal, with every command that was sent."""
    row = await ready(lab)
    await gpu_external_servers.recheck(MANAGER, row.resident_id)
    await run(row, (await checked(row))["id"])
    await tick()
    await book(row)
    await tick()
    lab.server.status["sudo"] = 1
    await tick()
    lab.server.status["sudo"] = 0
    gpu_external_servers._retry_at.clear()
    await tick(2)
    await tick(2, start=NOW + timedelta(hours=3))
    await gpu_resident.remove_resident(MANAGER, row.resident_id)
    await tick(start=NOW + timedelta(hours=3))
    assert await read(lab.env, row.resident_id) is None
    assert lab.env.cloud.events == []  # Nova was asked for nothing.
    others = [command for command in lab.server.commands if PACKAGES not in command]
    assert len(others) > 5 and not any(RESTARTS.search(command) for command in others)
    assert guest.told and {kind for kind, _ in guest.told} == {"check", "run"}


@pytest.fixture(autouse=True)
def _any_minute(monkeypatch):
    """The booking starts "now"; the quarter-hour grid is tested in test_gpu_reservation_quarter_hour."""
    from app.services import gpu_reservations

    monkeypatch.setattr(gpu_reservations, "require_step", lambda *_: None)
