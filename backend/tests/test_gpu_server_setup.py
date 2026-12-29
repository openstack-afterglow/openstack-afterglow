"""The setup command of a server: who gets which script, what a report may do, and the whole way of one server."""

import asyncio
import json
import subprocess
import time
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from pydantic import TypeAdapter, ValidationError
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select

from app.api import space_deps
from app.api.deps import require_domain_manager
from app.config import get_settings
from app.main import app
from app.models.activity import ActivityLog
from app.models.db import GpuResidentInstance
from app.services import (
    gpu_external_guest,
    gpu_external_policy,
    gpu_external_servers,
    gpu_resident,
    gpu_resident_packages,
    gpu_resident_ssh,
    gpu_server_script,
    gpu_server_setup,
)
from tests.test_gpu_external_servers import (  # noqa: F401 — env and lab are fixtures
    DOMAIN,
    MANAGER,
    OTHER_DOMAIN,
    add,
    env,
    lab,
    new_key,
    refusal,
    report,
    tick,
)

BASE = "https://cloud.example.org"
KEY_BLOB = "A" * 68
REQUEST = TypeAdapter(gpu_server_setup.SetupRequest)
DATA = {
    "principal": {key: MANAGER[key] for key in ("project_id", "domain_id", "user_id", "username")},
    "account": "agm_0123456789",
    "public_key": f"ssh-ed25519 {KEY_BLOB}",
    "request": {},
}


@pytest.fixture
def public(monkeypatch):
    monkeypatch.setitem(get_settings().__dict__, "public_api_base", BASE)


@pytest_asyncio.fixture
async def client():
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as found:
        yield found


@pytest.fixture
def joining(lab, public, monkeypatch):  # noqa: F811
    """A lab in which the scheduler works while a setup is being followed."""
    monkeypatch.setattr(gpu_server_setup, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(gpu_server_setup, "READY_SECONDS", 5)
    lab.manager = True

    async def is_manager(principal, **_):
        assert {"project_id", "domain_id", "user_id", "username"} <= set(principal)
        return lab.manager

    monkeypatch.setattr(gpu_server_setup.domain_scope, "principal_is_domain_manager", is_manager)

    async def packages(_principal, _resident_id):
        return "done", None, {"pending": 7, "security": 2}

    monkeypatch.setattr(gpu_server_setup, "_check_packages", packages)
    return lab


def request(lab, **fields):  # noqa: F811
    values = {"kind": "external", "name": "metal", "address": "127.0.0.1", "ssh_port": lab.server.port}
    return REQUEST.validate_python({**values, "accept_root": True, **fields})


async def made(lab, who=MANAGER, **fields):  # noqa: F811
    answer = await gpu_server_setup.create(who, request(lab, **fields))
    return answer["id"], answer["command"].split()[2].rsplit("/", 1)[1]


def body(*keys, port=22) -> bytes:
    lines = [f"port {port}"]
    lines += ["key " + " ".join(key.export_public_key().decode().split()[:2]) for key in keys]
    return ("\n".join(lines) + "\n").encode()


async def followed(setup_id, who=MANAGER):
    while gpu_server_setup._running:
        await asyncio.gather(*gpu_server_setup._running)
    return await gpu_server_setup.view(who, setup_id)


def statuses(shown):
    return {stage["name"]: stage["status"] for stage in shown["stages"]}


async def residents(lab):  # noqa: F811
    async with lab.factory() as session:
        return (await session.scalars(select(GpuResidentInstance))).all()


# --- the command --------------------------------------------------------------


async def test_the_command_has_the_public_address_and_a_random_code_that_is_stored_nowhere(joining, _fake_redis_global):
    answer = await gpu_server_setup.create(MANAGER, request(joining))
    url = answer["command"].split()[2]
    code = url.rsplit("/", 1)[1]
    assert answer["command"] == f"curl -fsSL {BASE}/api/v1/setup/{code} | sudo bash"
    assert answer["download_command"].splitlines()[-1] == "sudo bash afterglow-setup.sh"
    assert len(code) == 24  # 144 bits
    assert 0 < answer["expires_at"] - time.time() <= 30 * 60
    stored = ""
    for key in await _fake_redis_global.keys("*"):
        kind = await _fake_redis_global.type(key)
        stored += key + str(await (_fake_redis_global.hgetall(key) if kind == "hash" else _fake_redis_global.get(key)))
        assert 0 < await _fake_redis_global.ttl(key) <= 60 * 60
    assert code not in stored and "PRIVATE" not in stored
    async with joining.factory() as session:
        entry = await session.scalar(select(ActivityLog).where(ActivityLog.action == gpu_server_setup.ACTION))
    assert (entry.user_id, entry.project_id, entry.extra["kind"]) == (MANAGER["user_id"], "", "external")
    assert code not in json.dumps(entry.extra)
    assert "command" not in await gpu_server_setup.view(MANAGER, answer["id"])


async def test_without_a_public_https_address_there_is_no_command(joining, monkeypatch):
    for value in ("", "http://cloud.example.org", "https://cloud.example.org/x;id", "https://user@cloud.example.org"):
        monkeypatch.setitem(get_settings().__dict__, "public_api_base", value)
        assert await refusal(gpu_server_setup.create(MANAGER, request(joining))) == (
            409,
            "gpu_external_setup_no_address",
        )
        settings = await gpu_resident.get_settings(MANAGER)
        assert settings["server_setup_available"] is False
        assert "useradd" in settings["external_setup_command"]


async def test_what_cannot_work_is_refused_before_the_command_exists(joining, monkeypatch):
    joining.policy.refusal = gpu_external_policy.REFUSED
    assert await refusal(made(joining)) == (422, gpu_external_policy.REFUSED)
    assert joining.policy.asked == [("127.0.0.1", True)]
    joining.policy.refusal = None
    await add(joining)
    assert await refusal(made(joining)) == (409, "gpu_resident_name_taken")
    assert await refusal(made(joining, name="other")) == (409, "gpu_external_already_registered")
    monkeypatch.setitem(get_settings().__dict__, "gpu_resident_external_networks", "")
    assert await refusal(made(joining, name="other")) == (409, "gpu_external_disabled")


async def test_making_commands_is_limited(joining, monkeypatch):
    monkeypatch.setattr(gpu_server_setup, "CREATE_LIMITS", ((timedelta(minutes=1), 2),))
    await made(joining)
    await made(joining)
    assert await refusal(made(joining)) == (429, "gpu_external_setup_too_many")


@pytest.mark.parametrize(
    "fields",
    [
        {"accept_root": False},
        {"ssh_user": "root"},
        {"ssh_user": "a;id"},
        {"ssh_user": "a\nb"},
        {"reboot_allowed": True},
        {"reboot_allowed": True, "reboot_confirmation": "other"},
        {"domain_id": "domain-2"},
        {"kind": "cleanup"},
    ],
)
def test_the_request_is_as_strict_as_adding_by_hand(fields):
    values = {"kind": "external", "name": "metal", "address": "10.0.0.1", "accept_root": True}
    with pytest.raises(ValidationError):
        REQUEST.validate_python({**values, **fields})


@pytest.mark.parametrize(
    "change",
    [
        {"account": "a b"},
        {"account": "a'$(id)"},
        {"account": "agm\n"},
        {"public_key": f"ssh-ed25519 {KEY_BLOB}\nid"},
        {"public_key": f'command="id" ssh-ed25519 {KEY_BLOB}'},
        {"public_key": f"ssh-ed25519 {KEY_BLOB}'; id #"},
    ],
    ids=range(6),
)
def test_no_value_can_leave_its_place_in_the_script(change):
    with pytest.raises(ValueError):
        gpu_server_script.render_setup("external", {**DATA, **change}, f"{BASE}/api/v1/setup/x")


@pytest.mark.parametrize(
    "url", ["https://a/x\n", 'https://a/x"', "https://a/$(id)", "file:///etc/passwd", "https://a/x y"]
)
def test_no_address_can_leave_its_place_in_the_script(url):
    with pytest.raises(ValueError):
        gpu_server_script.render_setup("external", DATA, url)


# --- the public endpoint ------------------------------------------------------


async def test_the_script_is_plain_text_with_the_account_and_the_public_key_only(public, client):
    _, url = await gpu_server_script.issue("external", DATA)
    path = url.removeprefix(BASE)
    answer = await client.get(path, headers={"Host": "evil.example", "X-Forwarded-Host": "evil.example"})
    assert answer.status_code == 200
    assert answer.headers["content-type"] == "text/plain; charset=utf-8"
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["x-content-type-options"] == "nosniff"
    text = answer.text
    assert text.startswith("#!/bin/bash\n") and "evil.example" not in text and "__AFTERGLOW_" not in text
    assert "account=agm_0123456789\n" in text and f"public_key='ssh-ed25519 {KEY_BLOB}'\n" in text
    assert f"report_url={url}\n" in text
    for private in ("PRIVATE KEY", *DATA["principal"].values()):
        assert private not in text
    assert subprocess.run(["bash", "-n"], input=text, text=True, capture_output=True).returncode == 0
    assert (await client.get(path)).text == text  # It may be fetched again.


async def test_every_code_that_does_not_work_gets_the_same_harmless_script(public, client, monkeypatch):
    _, url = await gpu_server_script.issue("external", DATA)
    good = url.rsplit("/", 1)[1]
    paths = ["A" * 24, "x", good[:-1], good + "A", good + "%0a", "a/b/c", "%2e%2e%2fhealth", "", "ü" * 24, "$(id)"]
    answers = [await client.get(f"/api/v1/setup/{path}") for path in paths]
    answers += [
        await client.get(f"/api/v1/setup/{'A' * 24}/status"),
        await client.post(f"/api/v1/setup/{'A' * 24}/report", content=b"x"),
    ]
    monkeypatch.setattr(gpu_server_script.time, "time", lambda now=time.time(): now + 31 * 60)
    answers += [
        await client.get(f"/api/v1/setup/{good}"),
        await client.post(f"/api/v1/setup/{good}/report", content=b"x"),
    ]
    assert {(answer.status_code, answer.text, answer.headers["content-type"]) for answer in answers} == {
        (404, answers[0].text, "text/plain; charset=utf-8")
    }
    assert {answer.headers["cache-control"] for answer in answers} == {"no-store"}
    ran = subprocess.run(["bash"], input=answers[0].text, text=True, capture_output=True)
    assert ran.returncode == 1 and ran.stdout == "" and "expired" in ran.stderr


async def test_the_public_endpoint_is_limited_and_says_so_in_a_script(client, monkeypatch):
    monkeypatch.setattr("app.api.compute.gpu_server_setup.FETCHES_PER_MINUTE", 2)
    codes = [(await client.get(f"/api/v1/setup/{'A' * 24}")).status_code for _ in range(3)]
    assert codes == [404, 404, 429]
    text = (await client.get(f"/api/v1/setup/{'A' * 24}")).text
    assert subprocess.run(["bash"], input=text, text=True, capture_output=True).returncode == 1


async def test_without_redis_nothing_is_served(public, client, monkeypatch):
    async def broken():
        raise RedisConnectionError

    monkeypatch.setattr(gpu_server_script.cache, "_get_redis", broken)
    answer = await client.get(f"/api/v1/setup/{'A' * 24}")
    assert (answer.status_code, answer.headers["content-type"]) == (503, "text/plain; charset=utf-8")
    assert subprocess.run(["bash"], input=answer.text, text=True, capture_output=True).returncode == 1


async def test_the_code_is_not_in_the_log_of_requests(public, client, caplog):
    _, url = await gpu_server_script.issue("external", DATA)
    code = url.rsplit("/", 1)[1]
    with caplog.at_level("DEBUG"):
        await client.get(f"/api/v1/setup/{code}")
        await client.get(f"/api/v1/setup/{code}/status")
        await client.post(f"/api/v1/setup/{code}/report", content=b"nothing")
    ours = [record for record in caplog.records if not record.name.startswith("httpx")]
    assert ours and all(code not in record.getMessage() + str(record.__dict__) for record in ours)


async def test_the_manager_endpoints_need_a_manager_and_never_cache(joining, client):
    path = "/api/v1/gpu-reservations/server-setups"
    assert (await client.post(path, json={})).status_code in {401, 403}
    app.dependency_overrides[require_domain_manager] = lambda: MANAGER
    app.dependency_overrides[space_deps.require_reservation_space] = lambda: None
    try:
        payload = {"kind": "external", "name": "metal", "address": "127.0.0.1", "accept_root": True}
        answer = await client.post(path, json=payload)
        assert answer.status_code == 201 and answer.headers["cache-control"] == "no-store"
        setup = f"{path}/{answer.json()['id']}"
        assert (await client.get(setup)).json()["state"] == "waiting"
        assert (await client.post(path, json={**payload, "accept_root": False})).status_code == 422
        app.dependency_overrides[require_domain_manager] = lambda: OTHER_DOMAIN
        assert (await client.get(setup)).status_code == (await client.delete(setup)).status_code == 404
        app.dependency_overrides[require_domain_manager] = lambda: MANAGER
        assert (await client.delete(setup)).json()["state"] == "cancelled"
    finally:
        app.dependency_overrides.pop(require_domain_manager, None)


# --- the script text ----------------------------------------------------------


def test_a_download_that_was_cut_off_runs_nothing(tmp_path):
    text = gpu_server_script.render_setup("external", DATA, f"{BASE}/api/v1/setup/x").encode()
    whole = subprocess.run(["bash"], input=text, capture_output=True, cwd=tmp_path)
    assert b"Afterglow" in whole.stdout and whole.returncode == 1  # Not root here.
    end = len(text) - 1  # Without the last line break it is still the whole script.
    cuts = sorted({*range(0, end, 997), *range(end - 40, end)})
    for cut in cuts:
        ran = subprocess.run(["bash"], input=text[:cut], capture_output=True, cwd=tmp_path)
        assert ran.stdout == b"" and b"Afterglow" not in ran.stderr, cut
    assert list(tmp_path.iterdir()) == []


def test_the_script_looks_for_every_program_that_the_check_wants():
    text = gpu_server_script.render_setup("external", DATA, f"{BASE}/api/v1/setup/x")
    listed = {line.split()[0] for line in text.split("<<'TOOLS'\n")[1].split("\nTOOLS\n")[0].splitlines()}
    assert set(gpu_external_guest._TOOLS.split()) - {"systemctl"} <= listed


# --- reports ------------------------------------------------------------------


KEY_LINE = b"key ssh-ed25519 " + new_key("ssh-ed25519").export_public_key().split()[1]


@pytest.mark.parametrize(
    "text",
    [
        b"",
        b"port 22\n",
        b"port 0\n" + KEY_LINE,
        b"port 65536\n" + KEY_LINE,
        b"address 10.0.0.1\n" + KEY_LINE,
        KEY_LINE + b" comment",
        b"key ssh-ed25519 AAAA",
        b"key ssh-dss AAAA",
        b"\xff\n" + KEY_LINE,
        KEY_LINE + b"\n" * 40 + b"x",
    ],
    # The key is new in every process, and all processes of a parallel run must collect the same names.
    ids=range(10),
)
async def test_a_report_with_anything_unknown_is_refused(text):
    with pytest.raises(Exception) as caught:
        gpu_server_setup.parse_report(text)
    assert caught.value.status_code == 400


async def test_a_long_report_is_not_read_to_its_end(public, client):
    _, url = await gpu_server_script.issue("external", DATA)
    assert (await client.post(url.removeprefix(BASE) + "/report", content=b"x" * 9000)).status_code == 400


async def test_a_reported_server_is_checked_registered_and_has_its_packages_read(joining):
    setup_id, code = await made(joining)
    assert await gpu_server_setup.script(code)
    shown = await gpu_server_setup.view(MANAGER, setup_id)
    assert shown["fetched"] is True and statuses(shown)["setup"] == "running"  # Not a word about success.
    joining.policy.asked.clear()
    assert await gpu_server_setup.report(code, body(new_key("ecdsa-sha2-nistp256"), joining.server.key))
    shown = await followed(setup_id)
    assert shown["state"] == "done", shown
    assert set(statuses(shown).values()) == {"done"}
    assert shown["packages"] == {"pending": 7, "security": 2}
    assert shown["host_key_fingerprint"] == joining.server.key.get_fingerprint()
    assert shown["facts"]["gpu_count"] == 2
    (row,) = await residents(joining)
    assert (row.resident_id, row.name, row.domain_id) == (shown["resident_id"], "metal", DOMAIN)
    assert row.instance_request["reboot_allowed"] is False
    assert len(joining.policy.asked) >= 4 and {address for address, _ in joining.policy.asked} == {"127.0.0.1"}
    text = await gpu_server_setup.status_text(code)
    assert text.startswith("afterglow-join 1\nstage 1 done ") and text.endswith("\nstate done\n")
    # One registration ends the command.
    assert await gpu_server_setup.script(code) is None
    assert await gpu_server_setup.report(code, body(joining.server.key)) is False
    assert (await gpu_server_setup.cancel(MANAGER, setup_id))["state"] == "done"


async def test_a_foreign_host_key_stops_before_any_login(joining):
    setup_id, code = await made(joining)
    await gpu_server_setup.report(code, body(new_key("ssh-ed25519")))
    shown = await followed(setup_id)
    assert (shown["state"], shown["error_code"]) == ("failed", gpu_resident_ssh.HOST_KEY_MISMATCH)
    assert statuses(shown)["host_key"] == "failed" and statuses(shown)["check"] == "pending"
    assert joining.server.commands == [] and await residents(joining) == []
    text = await gpu_server_setup.status_text(code)
    assert "another host key" in text and text.endswith("state failed\n")
    # The same command may run again, for example after the address was given to the right server.
    await gpu_server_setup.report(code, body(joining.server.key))
    assert (await followed(setup_id))["state"] == "done"


async def test_the_rights_of_the_manager_are_proven_again(joining):
    setup_id, code = await made(joining)
    joining.manager = False
    joining.policy.asked.clear()
    await gpu_server_setup.report(code, body(joining.server.key))
    shown = await followed(setup_id)
    assert shown["error_code"] == "gpu_external_setup_not_manager"
    assert joining.policy.asked == [] and await residents(joining) == []


async def test_the_policy_decides_again_when_the_server_reports(joining):
    setup_id, code = await made(joining)
    joining.policy.refusal = gpu_external_policy.REFUSED
    await gpu_server_setup.report(code, body(joining.server.key))
    assert (await followed(setup_id))["error_code"] == gpu_external_policy.REFUSED
    assert joining.server.commands == []


async def test_a_problem_of_the_server_is_named_and_can_be_corrected(joining):
    setup_id, code = await made(joining)
    joining.server.report = report(b"allow_list 1")
    await gpu_server_setup.report(code, body(joining.server.key))
    shown = await followed(setup_id)
    assert (shown["error_code"], statuses(shown)["check"]) == ("gpu_external_sshd_allow_list", "failed")
    joining.server.report = report()
    await gpu_server_setup.report(code, body(joining.server.key))
    assert (await followed(setup_id))["state"] == "done"


async def test_another_port_is_explained_and_never_tried(joining):
    port = joining.server.port
    await joining.server.stop()
    setup_id, code = await made(joining)
    await gpu_server_setup.report(code, body(joining.server.key, port=2222))
    shown = await followed(setup_id)
    assert (shown["error_code"], shown["ports"]) == ("gpu_external_setup_port", [2222])
    await gpu_server_setup.report(code, body(joining.server.key, port=port))
    assert (await followed(setup_id))["error_code"] == gpu_resident_ssh.UNREACHABLE


async def test_reports_at_the_same_time_register_once(joining):
    setup_id, code = await made(joining)
    await asyncio.gather(*(gpu_server_setup.report(code, body(joining.server.key)) for _ in range(5)))
    assert len(gpu_server_setup._running) == 1
    assert (await followed(setup_id))["state"] == "done"
    assert len(await residents(joining)) == 1


async def test_a_cancelled_command_does_nothing_more(joining):
    setup_id, code = await made(joining)
    assert (await gpu_server_setup.cancel(MANAGER, setup_id))["state"] == "cancelled"
    assert await gpu_server_setup.script(code) is None
    assert await gpu_server_setup.report(code, body(joining.server.key)) is False
    assert "state cancelled" in await gpu_server_setup.status_text(code)
    assert await residents(joining) == []


async def test_cancelling_while_the_server_is_checked_stops_before_the_registration(joining, monkeypatch):
    setup_id, code = await made(joining)
    check = gpu_external_servers.check

    async def cancelled_meanwhile(*arguments):
        await gpu_server_setup.cancel(MANAGER, setup_id)
        return await check(*arguments)

    monkeypatch.setattr(gpu_external_servers, "check", cancelled_meanwhile)
    await gpu_server_setup.report(code, body(joining.server.key))
    assert (await followed(setup_id))["state"] == "cancelled"
    assert await residents(joining) == []


async def test_a_registration_that_has_begun_cannot_be_cancelled(joining, monkeypatch):
    setup_id, code = await made(joining)
    register, answers = gpu_external_servers.add, []

    async def too_late(*arguments):
        answers.append(await refusal(gpu_server_setup.cancel(MANAGER, setup_id)))
        return await register(*arguments)

    monkeypatch.setattr(gpu_external_servers, "add", too_late)
    await gpu_server_setup.report(code, body(joining.server.key))
    assert (await followed(setup_id))["state"] == "done"
    assert answers == [(409, "gpu_external_setup_busy")]


async def test_a_process_that_ended_leaves_a_command_that_can_run_again(joining, _fake_redis_global, monkeypatch):
    setup_id, code = await made(joining)
    store = gpu_server_script.write

    async def lost(task_id, **fields):
        if "resident_id" in fields:
            raise asyncio.CancelledError  # The worker is stopped right after the registration.
        await store(task_id, **fields)

    monkeypatch.setattr(gpu_server_script, "write", lost)
    await gpu_server_setup.report(code, body(joining.server.key))
    await asyncio.gather(*gpu_server_setup._running, return_exceptions=True)
    monkeypatch.setattr(gpu_server_script, "write", store)
    shown = await gpu_server_setup.view(MANAGER, setup_id)
    assert (shown["state"], shown["error_code"]) == ("failed", "gpu_external_setup_interrupted")
    await gpu_server_setup.report(code, body(joining.server.key))
    shown = await followed(setup_id)
    assert shown["state"] == "done" and len(await residents(joining)) == 1


async def test_one_domain_never_sees_or_uses_the_command_of_another(joining):
    setup_id, code = await made(joining)
    other_id, other_code = await made(joining, OTHER_DOMAIN, name="theirs")
    assert await refusal(gpu_server_setup.view(OTHER_DOMAIN, setup_id)) == (404, "gpu_external_setup_not_found")
    assert await refusal(gpu_server_setup.cancel(OTHER_DOMAIN, setup_id)) == (404, "gpu_external_setup_not_found")
    ours, theirs = await gpu_server_setup.script(code), await gpu_server_setup.script(other_code)
    keys = [(await gpu_resident_ssh.ensure_management_key(domain)).split()[1] for domain in (DOMAIN, "domain-2")]
    accounts = [gpu_resident_ssh.management_account(domain) for domain in (DOMAIN, "domain-2")]
    for text, own, foreign in ((ours, 0, 1), (theirs, 1, 0)):
        assert keys[own] in text and accounts[own] in text
        assert keys[foreign] not in text and accounts[foreign] not in text
    # Whoever has this code decides nothing about the domain: the server joins the one that made it.
    await gpu_server_setup.report(other_code, body(joining.server.key))
    assert (await followed(other_id, OTHER_DOMAIN))["state"] == "done"
    assert [row.domain_id for row in await residents(joining)] == ["domain-2"]


async def test_an_instance_of_this_cloud_is_only_prepared(joining):
    body_ = {"kind": "linked", "instance_id": "server-1"}
    answer = await gpu_server_setup.create(MANAGER, REQUEST.validate_python(body_))
    code = answer["command"].split()[2].rsplit("/", 1)[1]
    assert [stage["name"] for stage in answer["stages"]] == ["setup"]
    joining.policy.asked.clear()
    await gpu_server_setup.report(code, body(joining.server.key))
    shown = await gpu_server_setup.view(MANAGER, answer["id"])
    assert (shown["state"], shown["resident_id"]) == ("done", None)
    assert joining.policy.asked == [] and joining.server.commands == []


# --- packages -----------------------------------------------------------------


async def test_the_package_check_waits_for_the_scheduler_and_only_checks(lab, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gpu_server_setup, "POLL_SECONDS", 0.01)
    resident_id, asked = await add(lab), []

    async def check(principal, wanted):
        asked.append(wanted)
        return {"items": [{"operation": {"id": str(uuid4())}, "error_code": None}]}

    monkeypatch.setattr(gpu_resident_packages, "check", check)
    monkeypatch.setattr(gpu_server_setup, "READY_SECONDS", 0.05)
    assert (await gpu_server_setup._check_packages(MANAGER, resident_id))[0] == "skipped"  # Nothing looked at it yet.
    assert asked == []
    monkeypatch.setattr(gpu_server_setup, "READY_SECONDS", 5)
    outcome = SimpleNamespace(outcome="succeeded", error_code=None, report={"totals": {"pending": 3, "security": 1}})
    storage = gpu_server_setup.base._storage

    class Session:
        def __init__(self, session):
            self.session = session

        async def get(self, model, key):
            if model is GpuResidentInstance:
                return await self.session.get(model, key)
            return outcome

    class Storage:
        async def __aenter__(self):
            self.inner = storage()
            return Session(await self.inner.__aenter__())

        async def __aexit__(self, *error):
            return await self.inner.__aexit__(*error)

    await tick()
    monkeypatch.setattr(gpu_server_setup.base, "_storage", Storage)
    result = await gpu_server_setup._check_packages(MANAGER, resident_id)
    assert result == ("done", None, {"pending": 3, "security": 1})
    (wanted,) = asked
    assert (wanted.update, wanted.packages, wanted.include_gpu) == ("none", [], False)


async def test_packages_are_skipped_where_they_cannot_be_managed(lab):  # noqa: F811
    lab.server.report = report(without=b"packages")
    resident_id = await add(lab)
    await tick()
    expected = ("skipped", "gpu_resident_packages_unsupported", None)
    assert await gpu_server_setup._check_packages(MANAGER, resident_id) == expected
