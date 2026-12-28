"""GitHub accounts as booking access: the real lookup, booking and worker code against a fake GitHub."""

import base64
import os
import shlex
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import Integer, MetaData, update

from app.models.db import GpuReservation, VmGithubSshUser
from app.models.gpu_reservations import (
    CreateResidentReservationRequest,
    UpdateResidentReservationRequest,
    ssh_key_identity,
)
from app.services import github_ssh, gpu_github_keys, gpu_resident, gpu_resident_ssh
from app.services import gpu_reservations as base
from tests.test_gpu_resident import (  # noqa: F401
    ED25519,
    TOKEN,
    USER,
    _api,
    _call,
    _pin_vm,
    _reservation_row,
    _seed_mode,
    _seed_resident,
    store,
    vm,
)


def _key(index: int, kind: str = "ssh-ed25519") -> str:
    return f"{kind} " + base64.b64encode(kind.encode() + bytes([index + 1]) * 40).decode()


A, B, C = _key(1), _key(2, "ssh-rsa"), _key(3, "ecdsa-sha2-nistp256")
SK_TYPE = "sk-" + "ecdsa-sha2-nistp256@openssh.com"
DSS, SK_ECDSA = _key(4, "ssh-dss"), _key(5, SK_TYPE)
TOO_MANY = [_key(n) for n in range(github_ssh.MAX_KEYS + 1)]


class FakeGitHub:
    """api.github.com at the HTTP layer; ``fail`` answers every request with this status or raises."""

    def __init__(self):
        self.login, self.user_id, self.type = "OctoCat", 583231, "User"
        self.keys = [A, B, C]
        self.fail = None
        self.headers = {}
        self.requests = []

    def __call__(self, request):
        self.requests.append(str(request.url).removeprefix("https://api.github.com"))
        assert request.url.host == "api.github.com"
        if isinstance(self.fail, Exception):
            raise self.fail
        if self.fail:
            return httpx.Response(self.fail, json={}, headers=self.headers)
        name = request.url.path.split("/")[2]
        if self.login is None or name.lower() != self.login.lower():
            return httpx.Response(404, json={"message": "Not Found"})
        if request.url.path.endswith("/keys"):
            return httpx.Response(200, json=[{"id": n, "key": key} for n, key in enumerate(self.keys)])
        profile = {"id": self.user_id, "login": self.login, "type": self.type}
        return httpx.Response(200, json={**profile, "html_url": f"https://github.com/{self.login}"})


@pytest.fixture
def github(monkeypatch):
    fake = FakeGitHub()
    client = httpx.AsyncClient
    monkeypatch.setattr(
        github_ssh.httpx, "AsyncClient", lambda **kwargs: client(**{"transport": httpx.MockTransport(fake), **kwargs})
    )
    fake.lookups = []

    async def uncached(key, ttl, load, *, refresh=False):
        fake.lookups.append((key, ttl, refresh))
        return await load()

    monkeypatch.setattr(github_ssh, "cached_call", uncached)
    return fake


@pytest_asyncio.fixture
async def lane(store, vm, github, monkeypatch):  # noqa: F811
    # MySQL BIGINT AUTO_INCREMENT is not SQLite INTEGER PRIMARY KEY.
    accounts = VmGithubSshUser.__table__.to_metadata(MetaData())
    accounts.c.id.type = Integer()
    async with store() as session:
        connection = await session.connection()
        await connection.run_sync(accounts.create)
        await session.commit()
    monkeypatch.setattr(github_ssh, "get_session_factory", lambda: store)
    await _seed_mode(store)
    return await _pin_vm(await _seed_resident(store), vm)


def _next_hour():
    return datetime.fromtimestamp(int(datetime.now(UTC).timestamp()) + 3600, UTC)


def _booking(resident, start, **changes):
    body = {
        "resident_id": resident.resident_id,
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=2)).isoformat(),
        "github_username": "octocat",
    }
    return CreateResidentReservationRequest.model_validate({**body, **changes})


async def _booked(resident):
    start = _next_hour()
    return start, await gpu_resident.create_resident_reservation(object(), TOKEN, _booking(resident, start))


async def _tick(vm, now):  # noqa: F811
    """Run the worker and return the access commands it sent to the guest with the keys on their input."""
    vm.ssh_commands.clear()
    await gpu_resident.resident_tick(now=now)
    await gpu_resident.access_tick(now=now)
    commands = [(shlex.split(command), keys) for command, keys in vm.ssh_commands]
    return [(words[6], keys) for words, keys in commands if len(words) > 6 and words[6] in {"grant", "revoke"}]


def _fingerprints(*keys):
    return [ssh_key_identity(key)[2] for key in keys]


# --- lookup ---------------------------------------------------------------------


async def test_lookup_shows_every_supported_key_and_names_skipped_types(lane, github):
    github.keys = [f"{A} laptop", DSS, B, SK_ECDSA, A, "no-key", 'command="x" ' + C, "ssh-ed25519 AAAA=broken="]
    found = await gpu_github_keys.lookup(TOKEN, "octocat")
    assert found == {
        "id": 583231,
        "login": "OctoCat",
        "keys": [
            {"key_type": "ssh-ed25519", "fingerprint": _fingerprints(A)[0], "comment": "laptop"},
            {"key_type": "ssh-rsa", "fingerprint": _fingerprints(B)[0], "comment": None},
        ],
        "skipped": sorted(["no-key", SK_TYPE, "ssh-dss", "ssh-ed25519", "unknown"]),
        "saved": True,
    }
    other = {**TOKEN, "user_id": "user-2"}
    assert [row["login"] for row in await gpu_github_keys.list_accounts(TOKEN)] == ["OctoCat"]
    assert await gpu_github_keys.list_accounts(other) == []
    await gpu_github_keys.forget_account(other, 583231)
    assert len(await gpu_github_keys.list_accounts(TOKEN)) == 1
    await gpu_github_keys.forget_account(TOKEN, 583231)
    assert await gpu_github_keys.list_accounts(TOKEN) == []


async def test_a_lookup_without_storage_still_works_and_says_it_was_not_saved(lane, monkeypatch):
    monkeypatch.setattr(github_ssh, "get_session_factory", lambda: None)
    assert (await gpu_github_keys.lookup(TOKEN, "octocat"))["saved"] is False
    assert (await _booked(lane))[1]["status"] == "scheduled"
    with pytest.raises(HTTPException) as unavailable:
        await gpu_github_keys.list_accounts(TOKEN)
    assert unavailable.value.status_code == 503


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ({"fail": 403, "headers": {"retry-after": "77"}}, 429, "rate_limited"),
        ({"fail": 429}, 429, "rate_limited"),
        ({"fail": 502}, 503, "unavailable"),
        ({"fail": httpx.ReadTimeout("slow")}, 503, "unavailable"),
        ({"login": "somebody-else"}, 422, "not_found"),
        ({"type": "Organization"}, 422, "not_found"),
        ({"fail": 301, "headers": {"location": "https://example.invalid"}}, 422, "not_found"),
        ({"keys": []}, 422, "no_keys"),
        ({"keys": [DSS]}, 422, "unsupported"),
        ({"keys": TOO_MANY}, 422, "too_many"),
    ],
)
async def test_every_failure_has_its_own_message_in_lookup_and_booking(lane, github, change, status, code):
    for name, value in change.items():
        setattr(github, name, value)
    with pytest.raises(HTTPException) as looked_up:
        await gpu_github_keys.lookup(TOKEN, "octocat")
    with pytest.raises(HTTPException) as booked:
        await _booked(lane)
    for failure in (looked_up.value, booked.value):
        assert (failure.status_code, failure.detail) == (status, "gpu_ssh_key_github_" + code)
        assert (failure.headers or {}).get("Retry-After") == change.get("headers", {}).get("retry-after")


async def test_api_previews_without_key_material_and_rejects_mixed_sources(lane, github, monkeypatch):
    app = _api(monkeypatch, manager=False)
    path = "/api/v1/gpu-reservations/github-accounts"
    preview = await _call(app, "POST", path, json={"username": " octocat "})
    assert preview.status_code == 200 and preview.headers["cache-control"] == "no-store"
    assert set(preview.json()["keys"][0]) == {"key_type", "fingerprint", "comment"}
    assert not any(key.split()[1] in preview.text for key in (A, B, C))
    listed = await _call(app, "GET", path)
    assert [row["login"] for row in listed.json()["accounts"]] == ["OctoCat"]
    assert (await _call(app, "DELETE", f"{path}/583231")).status_code == 204
    github.requests.clear()
    for username in ("", "-x", "a/../b", "x" * 40, "a b"):
        assert (await _call(app, "POST", path, json={"username": username})).status_code == 422
    assert github.requests == []
    for sources in ({"ssh_public_key": ED25519}, {"key_name": "laptop"}, {"github_username": None}):
        with pytest.raises(ValidationError):
            _booking(lane, _next_hour(), **sources)


async def test_the_preview_is_reused_for_the_booking_and_the_start_asks_again(github):
    await github_ssh.resolve_keys("OctoCat")
    await gpu_github_keys.at_start({"login": "octocat", "id": 583231, "keys": [A]})
    cache = "afterglow:github_ssh_keys:octocat"
    assert github.lookups == [(cache, 60, False), (cache, 60, True)]
    assert github.requests[1] == f"/users/OctoCat/keys?per_page={github_ssh.MAX_KEYS + 1}"


# --- booking --------------------------------------------------------------------


async def test_booking_stores_all_keys_and_shows_only_method_and_fingerprints(lane, github):
    github.keys.append(DSS)
    _, booking = await _booked(lane)
    assert booking["ssh_access"] == {
        "method": "github",
        "github_login": "OctoCat",
        "keys": [
            {"key_type": key.split()[0], "fingerprint": fingerprint}
            for key, fingerprint in zip((A, B, C), _fingerprints(A, B, C), strict=True)
        ],
        "skipped": ["ssh-dss"],
        "source": "booking",
    }
    assert booking["instance_request"] == {"resident_id": lane.resident_id}
    row = await base._read_reservation(booking["reservation_id"])
    assert row.ssh_public_key == A and row.instance_request["github"]["keys"] == [A, B, C]
    assert base._dto(row, project_id=row.project_id, domain_id=row.domain_id, user_id="user-2")["ssh_access"] is None


async def test_a_repeated_request_is_idempotent_even_without_github(lane, github):
    start, request_id = _next_hour(), str(uuid4())
    request = _booking(lane, start, reservation_id=request_id)
    first = await gpu_resident.create_resident_reservation(object(), TOKEN, request)
    github.keys = [B]
    assert await gpu_resident.create_resident_reservation(object(), TOKEN, request) == first
    github.fail = 500
    assert await gpu_resident.create_resident_reservation(object(), TOKEN, request) == first
    other = _booking(lane, start, reservation_id=request_id, github_username=None, ssh_public_key=A)
    with pytest.raises(HTTPException) as conflict:
        await gpu_resident.create_resident_reservation(object(), TOKEN, other)
    assert conflict.value.detail == "gpu_reservation_idempotency_conflict"


async def test_editing_keeps_replaces_and_leaves_the_github_account(lane, github):
    start, booking = await _booked(lane)

    async def edit(row, **access):
        request = UpdateResidentReservationRequest(
            revision=row["revision"], starts_at=start, ends_at=start + timedelta(hours=5), **access
        )
        return await gpu_resident.update_resident_reservation(object(), TOKEN, row["reservation_id"], request)

    github.fail = 429
    longer = await edit(booking, github_username="OCTOCAT")
    assert longer["ends_at"] != booking["ends_at"] and longer["ssh_access"] == booking["ssh_access"]
    with pytest.raises(HTTPException) as another:
        await edit(longer, github_username="hubot")
    assert another.value.detail == "gpu_ssh_key_github_rate_limited"
    github.fail, github.keys = None, [B]
    fresh = await edit(longer, github_username="octocat")
    assert [key["fingerprint"] for key in fresh["ssh_access"]["keys"]] == _fingerprints(B)
    pasted = await edit(fresh, ssh_public_key=ED25519)
    assert pasted["ssh_access"]["method"] == "key"
    row = await base._read_reservation(booking["reservation_id"])
    request = {key: value for key, value in row.instance_request.items() if not key.startswith("_")}
    assert (row.ssh_public_key, request) == (ED25519, {"resident_id": lane.resident_id})
    assert (await edit(pasted, github_username="octocat"))["ssh_access"]["method"] == "github"


# --- start ----------------------------------------------------------------------


async def test_the_start_reads_the_keys_again_and_later_changes_do_not_matter(lane, github, vm):  # noqa: F811
    start, booking = await _booked(lane)
    github.keys = [C, A]
    assert await _tick(vm, start) == [("grant", f"{C}\n{A}\n")]
    row = await base._read_reservation(booking["reservation_id"])
    assert (row.status, row.ssh_public_key, row.instance_request["github"]["keys"]) == ("active", C, [C, A])
    assert (
        base._dto(row, project_id=row.project_id, domain_id=row.domain_id, user_id=USER)["ssh_access"]["source"]
        == "start"
    )
    # Nothing on GitHub reaches a running booking; a repeated grant would use the same keys.
    github.keys, asked = [B], len(github.requests)
    assert await _tick(vm, start + timedelta(minutes=30)) == []
    assert len(github.requests) == asked
    assert gpu_github_keys.granted_keys(row) == f"{C}\n{A}"
    assert await _tick(vm, start + timedelta(hours=2)) == [("revoke", "")]


async def test_an_account_that_has_to_be_opened_again_gets_every_key(lane, github, vm):  # noqa: F811
    start, _ = await _booked(lane)
    assert await _tick(vm, start) == [("grant", f"{A}\n{B}\n{C}\n")]
    vm.exit_status = {"sync": 65}  # The guest lost its root-owned files, for example after an upgrade.
    assert await _tick(vm, start + timedelta(minutes=30)) == [("grant", f"{A}\n{B}\n{C}\n")]


@pytest.mark.parametrize("fail", [403, 500, httpx.ConnectError("no route")])
async def test_without_github_the_verified_keys_are_used_and_it_is_said(lane, github, vm, fail):  # noqa: F811
    start, booking = await _booked(lane)
    github.fail = fail
    assert await _tick(vm, start) == [("grant", f"{A}\n{B}\n{C}\n")]
    row = await base._read_reservation(booking["reservation_id"])
    assert row.status == "active"
    assert (
        base._dto(row, project_id=row.project_id, domain_id=row.domain_id, user_id=USER)["ssh_access"]["source"]
        == "fallback"
    )


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"keys": []}, "no_keys"),
        ({"keys": [DSS]}, "unsupported"),
        ({"login": None}, "not_found"),
        ({"fail": 301}, "not_found"),
        ({"user_id": 99}, "account_changed"),
        ({"keys": TOO_MANY}, "too_many"),
    ],
)
async def test_an_account_without_usable_keys_gets_no_access_until_it_has(lane, github, vm, change, code):  # noqa: F811
    start, booking = await _booked(lane)
    before = {name: getattr(github, name) for name in change}
    for name, value in change.items():
        setattr(github, name, value)
    assert await _tick(vm, start) == []
    row = await base._read_reservation(booking["reservation_id"])
    assert (row.status, row.last_error_code) == ("waiting_capacity", "gpu_ssh_key_github_" + code)
    assert row.instance_id is None
    for name, value in before.items():
        setattr(github, name, value)
    asked = len(github.requests)
    assert await _tick(vm, start + timedelta(minutes=1)) == []
    assert len(github.requests) == asked
    assert await _tick(vm, start + timedelta(minutes=6)) == [("grant", f"{A}\n{B}\n{C}\n")]
    assert (await base._read_reservation(booking["reservation_id"])).last_error_code is None


async def test_a_refused_booking_can_be_repaired_with_another_key(lane, github, vm, monkeypatch):  # noqa: F811
    start, booking = await _booked(lane)
    github.keys = []
    await _tick(vm, start)
    row = await base._read_reservation(booking["reservation_id"])
    request = UpdateResidentReservationRequest(
        revision=row.revision, starts_at=start, ends_at=start + timedelta(hours=1), ssh_public_key=ED25519
    )
    clock = base._clock
    monkeypatch.setattr(base, "_clock", lambda value=None: clock(value or start))
    await gpu_resident.update_resident_reservation(object(), TOKEN, row.reservation_id, request)
    assert await _tick(vm, start + timedelta(minutes=1)) == [("grant", f"{ED25519}\n")]


async def test_a_refused_booking_ends_without_access(lane, github, vm):  # noqa: F811
    start, booking = await _booked(lane)
    github.keys = []
    await _tick(vm, start)
    assert await _tick(vm, start + timedelta(hours=2)) == []
    row = await base._read_reservation(booking["reservation_id"])
    assert (row.status, row.last_error_code) == ("failed", "gpu_reservation_window_elapsed")


async def test_bookings_from_before_this_release_work_as_they_did(lane, github, vm, store):  # noqa: F811
    now = datetime.fromtimestamp(int(datetime.now(UTC).timestamp()), UTC)
    row = await _reservation_row(store, lane, status="scheduled", start=now, end=now + timedelta(hours=1))
    async with store() as session:
        await session.execute(update(GpuReservation).values(ssh_public_key=A))
        await session.commit()
    row = await base._read_reservation(row.reservation_id)
    shown = base._dto(row, project_id=row.project_id, domain_id=row.domain_id, user_id=USER)["ssh_access"]
    fingerprint = _fingerprints(A)[0]
    assert shown == {"method": "key", "keys": [{"key_type": "ssh-ed25519", "fingerprint": fingerprint}]}
    assert await _tick(vm, now) == [("grant", f"{A}\n")]
    assert github.requests == []


# --- guest ----------------------------------------------------------------------


@pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") != "1" or not shutil.which("docker"),
    reason="set AFTERGLOW_TEST_GUEST_DOCKER=1 to run a throwaway container with a real sshd",
)
def test_every_key_of_a_booking_logs_in_through_a_real_sshd(tmp_path):
    (tmp_path / "access.sh").write_text(gpu_resident_ssh.ACCESS_SCRIPT)
    shutil.copy(Path(__file__).parent / "guest" / "resident_booking_keys.sh", tmp_path / "keys.sh")
    setup = "apt-get update -qq && apt-get install -yqq openssh-server openssh-client sudo procps >/dev/null 2>&1"
    result = subprocess.run(
        ["docker", "run", "--rm", "--name", f"tarsus-booking-keys-{uuid4().hex[:8]}"]
        + ["--label", "description=AgentOS test: keys of a resident GPU booking"]
        + ["-v", f"{tmp_path}:/t:ro", "ubuntu:24.04", "bash", "-c", f"{setup} && bash /t/keys.sh /t/access.sh"],
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0 and "ALL-OK" in result.stdout, result.stdout + result.stderr


@pytest.fixture(autouse=True)
def _any_minute(monkeypatch):
    """These bookings start "now"; the quarter-hour grid is tested in test_gpu_reservation_quarter_hour."""
    from app.services import gpu_reservations

    monkeypatch.setattr(gpu_reservations, "require_step", lambda *_: None)
