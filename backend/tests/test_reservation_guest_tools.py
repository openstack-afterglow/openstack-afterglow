import json
import subprocess
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services import gpu_access, gpu_resident_end_report, gpu_server_script
from app.services import reservation_guest_tools as tools
from app.services.work_dispatcher import DispatcherUnavailable
from tests.test_gpu_server_setup import BASE, DATA


@pytest.mark.parametrize("reason", sorted(tools._REASONS))
def test_guest_status_is_an_allowlisted_record(reason):
    assert tools.parse_status(f"{reason} 2 1736000000\n") == (reason, 1736000000)
    assert tools.parse_status(f"{reason} 0 1736000000") is None
    assert tools.parse_status(f"{reason} 2 1736000000 extra") is None


def test_console_is_advisory_and_uses_latest_complete_record():
    assert tools.parse_status("interrupted 2 10", console=True) is None
    assert tools.parse_status("AFTERGLOW-GUEST-TOOLS/1 secret 1 12", console=True) is None
    assert tools.parse_status(
        "ignored\r\nAFTERGLOW-GUEST-TOOLS/1 interrupted 1 10\r\n"
        "AFTERGLOW-GUEST-TOOLS/1 ready 1 10\r\nnoise\r\nAFTERGLOW-GUEST-TOOLS/1 partial",
        console=True,
    ) == ("ready", 10)


@pytest.mark.parametrize("with_account", [False, True])
def test_cloud_init_queues_same_installer_without_waiting_for_packages(with_account):
    ssh = gpu_access.on_demand_userdata("booker", public_key=None, github_username="guest") if with_account else None
    config = json.loads(tools.on_demand_userdata(ssh).split("\n", 1)[1])
    assert config.get("users") == (json.loads(ssh.split("\n", 1)[1])["users"] if with_account else None)
    assert len(config["runcmd"]) == 1
    bash, flag, program = config["runcmd"][0]
    assert (bash, flag) == ("/bin/bash", "-c")
    assert tools._SOURCE.read_text().strip() in program
    assert tools._ROOTLESS.read_text().strip() in program
    assert ("printf '%s\\n' booker" in program) is with_account
    assert "enable --now --no-block" in program
    subprocess.run(["bash", "-n"], text=True, input=program, check=True)


@pytest.mark.parametrize("kind", ["external", "linked"])
def test_setup_uses_same_installer_without_waiting_for_it(kind):
    rendered = gpu_server_script.render_setup(kind, DATA, f"{BASE}/api/v1/setup/test")
    assert tools._SOURCE.read_text().strip() in rendered
    assert "queue_guest_tools </dev/null >/dev/null 2>&1 &\n    report" in rendered
    subprocess.run(["bash", "-n"], text=True, input=rendered, check=True)


@pytest.mark.asyncio
async def test_tick_uses_backoff_and_stops_permanently_after_terminal_state(monkeypatch):
    observer = AsyncMock(
        side_effect=[
            TimeoutError,
            (("download", 1300), ("docker_packages", 1300)),
            (("ready", 1400), ("docker_ready", 1400)),
        ]
    )
    monkeypatch.setattr(tools, "_resident", observer)
    now = 1000
    monkeypatch.setattr(tools.time, "time", lambda: now)
    cache = {}

    async def get(key):
        return cache.get(key)

    async def set_value(key, value, ttl):
        assert ttl > 3600
        cache[key] = value

    monkeypatch.setattr(tools.cache, "get_backend", lambda: SimpleNamespace(get=get, set=set_value))
    row = SimpleNamespace()
    assert await tools.detail("resident", "r") == {"state": "pending", "retry_at": None}
    await tools._observe("resident", row, "r")
    assert await tools.detail("resident", "r") == {
        "state": "unreachable",
        "retry_at": 1030,
        "docker": {
            "state": "unreachable",
            "retry_at": None,
            "stages": {"engine": "unreachable", "toolkit": "unreachable", "gpu": "unreachable"},
        },
    }
    now = 1029
    await tools._observe("resident", row, "r")
    assert observer.await_count == 1
    now = 1030
    await tools._observe("resident", row, "r")
    assert await tools.detail("resident", "r") == {
        "state": "download",
        "retry_at": 1300,
        "docker": {
            "state": "docker_packages",
            "retry_at": 1300,
            "stages": {"engine": "docker_packages", "toolkit": "pending", "gpu": "pending"},
        },
    }
    now = 1300
    await tools._observe("resident", row, "r")
    now = 9999
    await tools._observe("resident", row, "r")
    assert observer.await_count == 3
    assert await tools.detail("resident", "r") == {
        "state": "ready",
        "retry_at": None,
        "docker": {
            "state": "docker_ready",
            "retry_at": None,
            "stages": {"engine": "docker_ready", "toolkit": "skipped", "gpu": "skipped"},
        },
    }
    assert await tools.detail("resident", "excluded", expected=False) is None


@pytest.mark.asyncio
async def test_lost_worker_lease_never_becomes_tool_status(monkeypatch):
    monkeypatch.setattr(tools, "_read", AsyncMock(return_value={}))
    monkeypatch.setattr(tools, "_resident", AsyncMock(side_effect=DispatcherUnavailable))
    with pytest.raises(DispatcherUnavailable):
        await tools._observe("resident", SimpleNamespace(), "r")


@pytest.mark.asyncio
@pytest.mark.parametrize("matches", [False, True])
async def test_on_demand_console_is_scoped_to_exact_project_and_reservation(monkeypatch, matches):
    row = SimpleNamespace(project_id="owner", reservation_id="r", instance_id="i")

    @asynccontextmanager
    async def connection(project):
        assert project == "owner"
        yield "conn"

    async def run(method, conn, ident, *args):
        assert (conn, ident) == ("conn", "i")
        if method is tools.nova.get_server:
            return {
                "project_id": "owner" if matches else "not-the-owner",
                "metadata": {"afterglow_gpu_reservation_id": "r", "afterglow_reservation_guest_tools": "1"},
            }
        assert matches and method is tools.nova.get_console_output and args == (600,)
        return "AFTERGLOW-GUEST-TOOLS/1 packages 3 1234\nAFTERGLOW-ROOTLESS-DOCKER/1 docker_gpu 3 4567\n"

    monkeypatch.setattr(tools.base, "_reservation_connection", connection)
    monkeypatch.setattr(tools.base, "run_native", run)
    assert await tools._on_demand(row) == ((("packages", 1234), ("docker_gpu", 4567)) if matches else (None, None))


@pytest.mark.parametrize("reason", sorted(tools._DOCKER_REASONS))
def test_rootless_record_does_not_override_tools_status(reason):
    output = f"ready 2 20\n{reason} 2 30\n"
    assert tools.parse_status(output) == ("ready", 20)
    assert tools.parse_status(output, docker=True) == (reason, 30)
    assert tools.parse_status(f"{reason} 1 20 extra", docker=True) is None


@pytest.mark.parametrize("value", ["stopped", "unknown", False])
def test_end_report_validates_rootless_verdict(value):
    report = {
        "clean": True,
        "found": [],
        "cleared": [],
        "remaining": [],
        "remaining_count": 0,
        "issues": [],
        "rootless": value,
    }
    encoded = f"end {json.dumps(report)}\n".encode()
    assert gpu_resident_end_report.parse(encoded) == (report if value == "stopped" else None)


def test_nvidia_toolkit_failure_is_distinct_from_cdi_failure():
    assert tools._docker_stages("docker_toolkit_packages") == {
        "engine": "docker_installed",
        "toolkit": "docker_toolkit_packages",
        "gpu": "pending",
    }
    assert tools._docker_stages("docker_gpu") == {
        "engine": "docker_installed",
        "toolkit": "docker_installed",
        "gpu": "docker_gpu",
    }
