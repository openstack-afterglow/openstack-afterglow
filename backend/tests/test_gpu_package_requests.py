"""Package requests, the package view and repository analyses: states, roles, limits, and what an approval is bound to."""

import asyncio
import base64
import gzip
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

import tests.test_gpu_resident_packages as scenarios
from app.models.activity import ActivityLog
from app.models.db import GpuReservation
from app.models.gpu_package_request import GpuPackageRepositoryAnalysis as Analysis
from app.models.gpu_package_request import GpuPackageRequest as Request
from app.models.gpu_package_request import GpuResidentPackageInventory as Inventory
from app.services import apt_repository_analysis, domain_projects, domain_scope
from app.services import gpu_package_repositories as repositories
from app.services import gpu_package_requests as requests
from app.services import gpu_resident_package_inventory as inventory
from app.services import gpu_resident_packages as packages

DOMAIN, MANAGER, RID, OTHER = scenarios.DOMAIN, scenarios.MANAGER, scenarios.RID, scenarios.LANES[1]
CODE = packages.PREFIX
ALICE = {"domain_id": DOMAIN, "project_id": "booking-project", "user_id": "alice", "username": "Alice"}
BOB = {**ALICE, "user_id": "bob", "username": "Bob"}
SECOND = {**MANAGER, "user_id": "second"}
MANAGERS = {("manager", DOMAIN), ("second", DOMAIN), ("foreign-manager", "other-domain")}
FINGERPRINT = "A" * 40
PPA = {"address": "ppa:tools/ppa"}

SOURCES = """Types: deb
URIs: http://archive.ubuntu.com/ubuntu
Suites: noble
Components: main
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
"""
LOGIN = "https://build:" + "tarsus-login" + "@apt.lab.internal/repo"
PRIVATE = f"deb [signed-by=/etc/apt/keyrings/lab.gpg] {LOGIN} noble main\n"


def packed(text: str) -> str:
    return base64.b64encode(gzip.compress(text.encode())).decode()


def encoded(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def snapshot() -> dict:
    """What the guest sends after a finished check."""
    return {
        "system": packed("amd64 noble\n"),
        "update": packed(f"Hit:1 http://archive.ubuntu.com/ubuntu noble InRelease\nW: {LOGIN} is slow\n"),
        "installed": packed("htop 3.0\nlibssl3 3.0.2\nopenssl 1\n"),
        "available": packed("btop 1.3\nhtop 3.3\nopenssl 2\n"),
        "origins": packed(
            " openssl | 2 | http://archive.ubuntu.com/ubuntu noble-security/main amd64 Packages\n"
            " htop | 3.3 | https://apt.lab.internal/repo noble/main amd64 Packages\n"
        ),
        "held": packed("htop\n"),
        "sources": packed(
            f"file {encoded('/etc/apt/sources.list.d/ubuntu.sources')} {encoded(SOURCES)}\n"
            f"file {encoded('/etc/apt/sources.list.d/lab.list')} {encoded(PRIVATE)}\n"
        ),
    }


def analysed(address, target, wanted):
    return {
        "kind": address.kind,
        "address": f"ppa:{address.value}",
        "name": "ppa-tools-ppa",
        "title": "Tools",
        "owner": "tools",
        "docs": None,
        "uri": f"https://ppa.launchpadcontent.net/{address.value}/ubuntu",
        "suite": target.codename,
        "parts": ["main"],
        "pin": "release:LP-PPA-tools",
        "keys": [{"fingerprint": FINGERPRINT}],
        "signer": FINGERPRINT,
        "packages": [{"name": name} for name in wanted],
        "warnings": [],
        "usable": True,
    }


@asynccontextmanager
async def prepared(monkeypatch, engine):
    """Also used with a real MariaDB by ``test_gpu_package_requests_db``."""
    async with scenarios.prepared(monkeypatch, engine) as state:
        state.fetches = []
        state.analysis = {}

        async def is_manager(principal, *, operation=None):
            return (principal["user_id"], principal["domain_id"]) in MANAGERS

        async def analyse(address, target, wanted, installed, *, key_url=""):
            state.fetches.append((address, target, wanted, installed))
            await asyncio.sleep(0)
            if code := state.analysis.get("refused"):
                raise apt_repository_analysis.Refused(code)
            return {**analysed(address, target, wanted), **state.analysis}, b"key bytes"

        monkeypatch.setattr(domain_scope, "principal_is_domain_manager", is_manager)
        monkeypatch.setattr(
            domain_scope, "domain_context", lambda user, domain: {"is_domain_manager": (user, domain) in MANAGERS}
        )
        monkeypatch.setattr(apt_repository_analysis, "analyse", analyse)
        yield state


@pytest_asyncio.fixture
async def env(monkeypatch, tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'requests.sqlite'}")
    async with engine.begin() as conn:
        for model in scenarios.MODELS:
            await conn.run_sync(model.__table__.create)
    async with prepared(monkeypatch, engine) as state:
        yield state
    await engine.dispose()


def refused(code, status=409):
    return pytest.raises(HTTPException, match=f"^{status}: {CODE}{code}$")


async def inspect(env, resident=RID):
    """A finished check, so that the instance has a package view."""
    env.guests.report = {"inventory": snapshot()}
    checked = await scenarios.check(env, resident)
    env.guests.report = {}
    return checked


async def later(env):
    """A booking that is too far away to be affected by an installation now."""
    return await scenarios.book(env, status="scheduled", start=30)


def body(names=("btop",), *, resident=RID, repository=None, reason="needed for the course"):
    return requests.CreateRequest(resident_id=resident, packages=list(names), repository=repository, reason=reason)


async def ask(env, *args, who=ALICE, **kwargs):
    return (await requests.create(who, body(*args, **kwargs)))[0]


def planned(*rows, removals=()):
    return {
        "steps": {"install": {"state": "planned", "code": "removal_required" if removals else None}},
        "plan": [
            {"step": "install", "action": "install" if old is None else "upgrade", "name": name, "old": old, "new": new}
            for name, old, new in rows
        ],
        "removals": [{"step": "install", "name": name} for name in removals],
    }


async def look(env, request, *, names=None, repository=None, report=None, who=MANAGER):
    """A manager simulates the request on the instance and sees the result."""
    env.guests.report = report or planned(("btop", None, "1.3"))
    choice = requests.RequestCheck(packages=names or request["packages"], repository=repository)
    operation = await requests.check(who, request["id"], choice)
    await scenarios.tick(env)
    env.guests.report = {"steps": {"install": {"state": "done", "code": None}}}
    return await packages.read(who, operation["id"])


def approve(request, checked, *affected, who=MANAGER, **changes):
    value = {"check_id": checked["id"], "digest": checked["digest"], "affected_ids": affected, "removals": []}
    return requests.approve(who, request["id"], requests.ApproveRequest(**{**value, **changes}))


def reject(request, reason="not now"):
    return requests.reject(MANAGER, request["id"], requests.RejectRequest(reason=reason))


async def analysis(env, *, names=("btop",), who=MANAGER, resident=RID, place=None, **options):
    request = repositories.AnalysisRequest(
        resident_id=resident, repository=place or PPA, packages=list(names), **options
    )
    return await repositories.analyse(who, request)


async def state(env, request):
    return (await scenarios.read(env, Request, request["id"])).state


async def events(env):
    async with env.factory() as session:
        rows = await session.scalars(select(ActivityLog).where(ActivityLog.action == "instance.package_request"))
        return {row.extra["event"]: row for row in rows}


# --- the way of a request -----------------------------------------------------------


async def test_from_the_question_to_the_installation(env):
    await scenarios.book(env)
    request = await ask(env, ["btop", "htop"])
    assert (request["state"], request["can_cancel"], request["name"]) == ("requested", True, "lane-0")
    (shown,) = (await requests.listing(MANAGER))["items"]
    assert (shown["user"], shown["booking"]["status"]) == ("Alice", "active")

    # The manager takes a part of it.
    checked = await look(env, request, names=["btop"])
    assert checked["request"]["request_id"] == request["id"] and checked["digest"]
    assert env.guests.started[-1][1] == "check" and await state(env, request) == "requested"
    # This check cannot be run past the request, and the page for direct work does not offer it.
    lane = await scenarios.lane()
    affected = [item["id"] for item in lane["affected"]]
    assert lane["check_id"] is None and len(affected) == 1
    with refused("request_decision_required"):
        await scenarios.run(checked["id"], *affected)

    operation = await approve(request, checked, *affected)
    assert await state(env, request) == "approved"
    await scenarios.tick(env)
    resident, kind, sent = env.guests.started[-1]
    assert (resident, kind, sent["packages"]) == (RID, "run", ["btop"])
    assert sent["expected"] == [{"action": "install", "name": "btop", "old": None, "new": "1.3"}]
    (own,) = (await requests.mine(ALICE))["items"]
    assert (own["state"], own["approved_packages"], own["can_cancel"]) == ("installed", ["btop"], False)
    assert not {"decided_by", "operation_id", "user"} & own.keys()

    logged = await events(env)
    assert set(logged) == {"requested", "approved", "installed"}
    assert logged["requested"].user_id == "alice" and logged["approved"].user_id == "manager"
    extra = logged["installed"].extra
    assert (extra["requested_by"], extra["decided_by"]) == ("alice", "manager")
    assert (extra["operation_id"], extra["packages"]) == (operation["id"], ["btop"])
    assert [user for user, event, _ in env.mails if event == "installed"] == ["alice"]


async def test_the_person_can_follow_a_long_installation(env):
    await later(env)
    request = await ask(env)
    await approve(request, await look(env, request))
    env.guests.outcome = None
    await scenarios.tick(env)
    assert await state(env, request) == "installing"
    env.guests.outcome = "succeeded"
    await scenarios.tick(env, 60)
    assert await state(env, request) == "installed"


async def test_a_failure_reaches_the_person(env):
    await later(env)
    request = await ask(env)
    await approve(request, await look(env, request))
    env.guests.outcome, env.guests.code = "failed", "download_failed"
    env.guests.report = {"steps": {"install": {"state": "failed", "code": "download_failed"}}}
    await scenarios.tick(env)
    (own,) = (await requests.mine(ALICE))["items"]
    assert (own["state"], own["error_code"]) == ("failed", CODE + "download_failed")
    assert (await events(env))["failed"].status == "failed"


async def test_a_rejection_has_a_reason(env):
    await scenarios.book(env)
    request = await ask(env)
    with pytest.raises(ValidationError):
        requests.RejectRequest(reason="  \n ")
    await reject(request, "Use the module instead")
    (own,) = (await requests.mine(ALICE))["items"]
    assert (own["state"], own["decision_note"]) == ("rejected", "Use the module instead")
    assert any("Use the module instead" in text for user, _, text in env.mails if user == "alice")
    for call in (
        reject(request),
        requests.cancel(ALICE, request["id"]),
        requests.check(MANAGER, request["id"], requests.RequestCheck(packages=["btop"])),
    ):
        with refused("request_decided"):
            await call


async def test_a_person_can_cancel_until_the_decision(env):
    await later(env)
    request = await ask(env)
    checked = await look(env, request)
    for _ in range(2):
        assert (await requests.cancel(ALICE, request["id"]))["state"] == "cancelled"
    with refused("request_decided"):
        await approve(request, checked)
    second = await ask(env)
    await approve(second, await look(env, second))
    with refused("request_decided"):
        await requests.cancel(ALICE, second["id"])


# --- what an approval is bound to -----------------------------------------------------


async def test_an_approval_is_for_exactly_what_was_shown(env):
    await later(env)
    request = await ask(env)
    first = await look(env, request)
    second = await look(env, request, report=planned(("btop", None, "1.4")))
    assert first["digest"] != second["digest"]
    with refused("check_required"):  # An older look.
        await approve(request, first)
    with refused("plan_changed"):  # The newest check, with what an older one showed.
        await approve(request, second, digest=first["digest"])
    env.now += packages.CHECK_VALID
    with refused("check_required"):
        await approve(request, second)
    assert await state(env, request) == "requested" and env.guests.started[-1][1] == "check"


async def test_removals_and_bookings_are_part_of_the_approval(env):
    booking = await scenarios.book(env)
    request = await ask(env)
    checked = await look(env, request, report=planned(("btop", None, "1.3"), removals=["old-top"]))
    with refused("confirmation"):
        await approve(request, checked)
    with refused("removal_required"):
        await approve(request, checked, booking)
    with refused("removals_changed"):
        await approve(request, checked, booking, removals=["old-top", "openssl"])
    operation = await approve(request, checked, booking, removals=["old-top"])
    assert operation["request"]["removals"] == ["old-top"]
    row = await scenarios.read(env, Request, request["id"])
    assert (row.approved["removals"], row.approved["digest"]) == (["old-top"], checked["digest"])


@pytest.mark.parametrize("field", ["uri", "suite", "parts", "priority", "pin", "fingerprints", "key_sha256"])
def test_the_digest_covers_the_repository(field):
    repository = {"name": "a", "uri": "b", "suite": "c", "parts": "d", "priority": 100, "pin": "host"}
    repository |= {"fingerprints": ["F"], "key_sha256": "0"}

    def digest(value):
        return packages.digest(SimpleNamespace(resident_id=RID, request={"repository": value}, report={}))

    assert digest(repository) != digest({**repository, field: "other"})


@pytest.mark.parametrize("field", ["name", "old", "new", "action"])
def test_the_digest_covers_every_change(field):
    row = {"step": "install", "action": "upgrade", "name": "a", "old": "1", "new": "2"}

    def digest(value):
        return packages.digest(SimpleNamespace(resident_id=RID, request={}, report={"plan": [value]}))

    assert digest(row) != digest({**row, field: "other"})


async def test_a_manager_checks_only_what_was_asked_for(env):
    await inspect(env)
    await later(env)
    request = await ask(env, ["btop", "nvidia-driver-550"], repository=PPA)
    for names in (["curl"], ["btop", "curl"]):
        with refused("request_other_packages"):
            await requests.check(MANAGER, request["id"], requests.RequestCheck(packages=names))
    # A driver in a request is not a decision to change the driver.
    with refused("gpu_choice_required"):
        await requests.check(MANAGER, request["id"], requests.RequestCheck(packages=["nvidia-driver-550"]))
    other = await analysis(env, place={"address": "ppa:other/ppa"})
    with refused("request_other_repository"):
        await look(env, request, names=["btop"], repository={"analysis_id": other["id"]})
    found = await analysis(env)
    checked = await look(env, request, names=["btop"], repository={"analysis_id": found["id"]})
    assert checked["request"]["repository"]["priority"] == "low"
    assert checked["request"]["repository"]["fingerprints"] == [FINGERPRINT]
    await approve(request, checked)
    row = await scenarios.read(env, Request, request["id"])
    assert row.approved["repository"]["uri"] == "https://ppa.launchpadcontent.net/tools/ppa/ubuntu"
    assert "key" not in row.approved["repository"]
    await scenarios.tick(env)
    sent = env.guests.started[-1][2]["repository"]
    assert base64.b64decode(sent["key"]) == b"key bytes" and sent["priority"] == 100
    assert (await events(env))["installed"].extra["repository"]["fingerprints"] == [FINGERPRINT]


async def test_an_ended_booking_only_leaves_the_rejection(env):
    booking = await scenarios.book(env)
    request = await ask(env)
    checked = await look(env, request)
    await scenarios.change(env, GpuReservation, booking, status="cancelled")
    assert (await requests.listing(MANAGER))["items"][0]["booking"] is None
    with refused("booking_ended"):
        await approve(request, checked)
    await reject(request)


async def test_a_direct_run_needs_no_request_but_what_was_shown(env):
    env.guests.report = planned(("btop", None, "1.3"))
    direct = packages.CheckRequest(resident_ids=[RID], packages=["btop"])
    accepted = await scenarios.ask(packages.check(MANAGER, direct))
    await scenarios.tick(env)
    lane = await scenarios.lane()
    assert lane["check_id"] == accepted["id"]
    item = {"resident_id": RID, "check_id": accepted["id"], "affected_ids": []}
    for digest, code in (("0" * 64, CODE + "plan_changed"), (lane["digest"], None)):
        request = packages.RunRequest(instances=[{**item, "digest": digest}])
        assert (await packages.run(MANAGER, request))["items"][0]["error_code"] == code


# --- limits ---------------------------------------------------------------------------


async def test_limits_of_one_person(env):
    await scenarios.book(env)
    first = await ask(env, ["pkg-0"])
    with refused("request_exists"):
        await ask(env, ["pkg-0"])
    others = [await ask(env, [f"pkg-{number}"]) for number in range(1, requests.MAX_OPEN)]
    with refused("request_limit", 429):
        await ask(env, ["one-more"])
    await scenarios.book(env, user="bob", start=5)
    assert (await ask(env, who=BOB))["state"] == "requested"
    for request in (first, *others):
        await requests.cancel(ALICE, request["id"])
    for number in range(requests.MAX_PER_DAY - requests.MAX_OPEN):
        await requests.cancel(ALICE, (await ask(env, [f"more-{number}"]))["id"])
    with refused("request_limit", 429):
        await ask(env, ["too-many"])


async def test_managers_get_one_mail_for_a_queue(env, monkeypatch):
    await scenarios.book(env)
    found = [{"user_id": "manager", "system_account": False}, {"user_id": "robot", "system_account": True}]
    monkeypatch.setattr(domain_projects, "managers", lambda domain: {"items": found, "default_project_id": "default"})
    first, tell = await requests.create(ALICE, body(["one"]))
    assert tell

    async def queued(**values):
        env.mails.append(values)

    monkeypatch.setattr(requests.mail_delivery, "enqueue_notification", queued)
    await requests.notify_managers(DOMAIN, first["id"])
    assert [(mail["user_id"], mail["project_id"]) for mail in env.mails] == [("manager", "default")]
    second, tell = await requests.create(ALICE, body(["two"]))
    assert not tell
    for request in (first, second):
        await requests.cancel(ALICE, request["id"])
    assert not (await requests.create(ALICE, body(["three"])))[1]  # Asked and cancelled a moment ago.


@pytest.mark.parametrize(
    "change",
    [
        {"packages": ["-y"]},
        {"packages": []},
        {"packages": ["htop", "htop=1"]},
        {"packages": ["https://example.org/x.deb"]},
        {"packages": [f"p{n}x" for n in range(packages.MAX_PACKAGES + 1)]},
        {"reason": "x"},
        {"reason": "x" * 1001},
        {"state": "approved"},
        {"user_id": "bob"},
    ],
    ids=["option", "nothing", "twice", "file", "too many", "no reason", "long reason", "state", "somebody else"],
)
def test_refuses_requests_that_are_not_exactly_understood(change):
    with pytest.raises(ValidationError):
        requests.CreateRequest(**{"resident_id": RID, "packages": ["btop"], "reason": "for a course", **change})


@pytest.mark.parametrize(
    "address", ["http://example.org/apt", "https://127.0.0.1/apt", "https://u:p@example.org/apt", "file:///etc/apt"]
)
async def test_an_address_that_is_never_fetched_is_not_stored(env, address):
    await scenarios.book(env)
    with pytest.raises(HTTPException) as raised:
        await ask(env, repository={"address": address})
    assert raised.value.status_code == 422 and env.fetches == []


async def test_a_question_fetches_nothing(env):
    await scenarios.book(env)
    request = await ask(env, repository=PPA)
    assert request["repository"]["address"] == "ppa:tools/ppa" and env.fetches == []


# --- analyses ---------------------------------------------------------------------------


async def test_analyses_are_cached_counted_and_bound_to_the_system(env, monkeypatch):
    with refused("not_checked"):
        await analysis(env)
    await inspect(env)
    first = await analysis(env)
    assert first["cached"] is False and "pin" not in first and first["place"]["value"] == "tools/ppa"
    _, target, wanted, installed = env.fetches[0]
    assert (target.codename, target.architecture, target.version) == ("noble", "amd64", "24.04")
    assert (wanted, installed["openssl"]) == (["btop"], "1")
    assert (await analysis(env))["id"] == first["id"] and len(env.fetches) == 1
    monkeypatch.setattr(repositories, "PER_HOUR", 3)
    env.now += timedelta(seconds=1)
    assert (await analysis(env, refresh=True))["id"] != first["id"]
    await analysis(env, names=["htop"])
    with refused("analysis_limit", 429):
        await analysis(env, names=["curl"])
    assert (await analysis(env))["cached"] is True  # An answer from the cache costs nothing.
    assert (await analysis(env, names=["curl"], who=SECOND))["cached"] is False


async def test_a_failed_fetch_counts_too(env, monkeypatch):
    await inspect(env)
    monkeypatch.setattr(repositories, "PER_HOUR", 2)
    env.analysis["refused"] = "address_refused"
    for _ in range(2):
        with pytest.raises(HTTPException, match=CODE + "address_refused"):
            await analysis(env)
    with refused("analysis_limit", 429):
        await analysis(env)


async def test_only_a_fresh_usable_analysis_of_this_instance_is_added(env):
    for resident in (RID, OTHER):
        await inspect(env, resident)
    found = await analysis(env)

    async def add(key, resident=RID):
        choice = {"analysis_id": key}
        request = packages.CheckRequest(resident_ids=[resident], packages=["btop"], repository=choice)
        return (await packages.check(MANAGER, request))["items"][0]["error_code"]

    assert await add(str(uuid4())) == CODE + "analysis_required"
    assert await add(found["id"], OTHER) == CODE + "analysis_required"
    for wrong in ({"usable": False}, {"uri": "http://archive.ubuntu.com/ubuntu"}, {"suite": "noble;id"}):
        env.analysis = wrong
        assert await add((await analysis(env, refresh=True))["id"]) == CODE + "repository_unusable"
    env.now += repositories.USABLE
    assert await add(found["id"]) == CODE + "analysis_required"
    with pytest.raises(ValidationError):
        packages.CheckRequest(resident_ids=[RID, OTHER], repository={"analysis_id": found["id"]})


# --- the package view --------------------------------------------------------------------


async def test_what_managers_and_people_with_a_booking_see(env):
    assert (await inventory.view(MANAGER, RID))["checked"] is False
    await inspect(env)
    full = await inventory.view(MANAGER, RID)
    assert (full["manager"], full["statement"], full["installed_total"]) == (True, "security", 3)
    lab = next(row for row in full["sources"] if "lab" in row["path"])
    assert lab["login"] and not lab["public"]
    assert full["upgradable"][0]["origin"] == "archive.ubuntu.com noble-security/main"
    assert len(full["messages"]) == 1 and "tarsus-login" not in str(full)

    await scenarios.book(env, start=20)
    seen = await inventory.view(ALICE, RID)
    assert (seen["manager"], seen["statement"], seen["held"], seen["messages"]) == (False, "security", ["htop"], [])
    for hidden in ("tarsus-login", "apt.lab.internal", "/etc/apt", "/usr/share", "Kim"):
        assert hidden not in str(seen), hidden
    assert {row.get("uri") for row in seen["sources"]} == {"http://archive.ubuntu.com/ubuntu", None}

    found = await inventory.search(ALICE, RID, "available", "TOP", 0)
    assert [(row["name"], row["installed"], row["held"]) for row in found["items"]] == [
        ("btop", None, False),
        ("htop", "3.0", True),
    ]
    assert (await inventory.search(ALICE, RID, "installed", "openssl", 0))["items"][0]["update"] == "2"
    assert (await inventory.search(ALICE, RID, "installed", ".*", 0))["total"] == 0


@pytest.mark.parametrize("ending", ["cancelled", "ended", "other instance"])
async def test_without_a_current_booking_there_is_nothing_to_see(env, ending):
    await inspect(env)
    booking = await scenarios.book(env, resident=OTHER if ending == "other instance" else RID)
    if ending == "cancelled":
        await scenarios.change(env, GpuReservation, booking, status="cancelled")
    if ending == "ended":
        env.now += timedelta(hours=4)
    for call in (inventory.view(ALICE, RID), inventory.search(ALICE, RID, "installed", "", 0)):
        with refused("not_found", 404):
            await call
    with refused("booking_required", 403):
        await ask(env)


async def test_another_system_is_shown_as_not_supported(env):
    env.guests.report = {"os": {"id": "rocky", "version": "9"}}
    env.guests.outcome, env.guests.code = "failed", "unsupported_os"
    await scenarios.check(env)
    assert (await inventory.view(MANAGER, RID))["supported"] is False


async def test_nothing_is_left_when_an_instance_is_removed(env):
    await inspect(env)
    await scenarios.book(env)
    await analysis(env)
    await ask(env)
    async with env.factory() as session:
        await packages.forget(session, RID)
        await session.commit()
        for model in (Inventory, Analysis, Request):
            assert (await session.scalars(select(model))).all() == []
