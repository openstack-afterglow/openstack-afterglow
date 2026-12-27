"""The setup command as a person runs it: downloaded over HTTP by curl in a throwaway systemd container.

The API, the script, SSH, sudo, apt and the package check are real. Replaced are the address policy (the server listens
on the loopback address of this machine), the identity service, and HTTPS: containers reach this process over HTTP.
"""

import asyncio
import os
import shutil
import socket
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
import uvicorn
from fastapi import FastAPI

from app.api.compute.gpu_server_setup import public_router
from app.services import (
    gpu_external_servers,
    gpu_resident,
    gpu_resident_package_worker,
    gpu_resident_ssh,
    gpu_server_script,
    gpu_server_setup,
)
from app.services import gpu_reservations as base
from tests.test_gpu_external_server_container import docker, login, published, shell
from tests.test_gpu_external_servers import env, lab, new_key, read  # noqa: F401 — env and lab are fixtures
from tests.test_gpu_server_setup import DATA, MANAGER, request, statuses

GUEST = Path(__file__).parent / "guest"
LABEL = "agentos.test=AgentOS test: Afterglow server setup"
IMAGES = ("ubuntu:22.04", "ubuntu:24.04", "debian:12")
HOST = "host.docker.internal"
pytestmark = pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") != "1" or not shutil.which("docker"),
    reason="set AFTERGLOW_TEST_GUEST_DOCKER=1 to run a throwaway systemd container",
)

PACKAGES = "dpkg-query -W -f '${db:Status-Abbrev} ${Package}:${Architecture} ${Version}\\n' | sort"
# Everything that must stay as it was whatever happens.
UNTOUCHED = """
sha256sum /etc/ssh/sshd_config /etc/ssh/ssh_host_*; ls -la /etc/ssh/sshd_config.d
systemctl show -p MainPID,ActiveEnterTimestamp ssh.service; cat /proc/1/stat | cut -d' ' -f22
getent passwd carol root; getent shadow carol root; ls -lAR --time-style=full-iso /home/carol
pgrep -u carol -f 'sleep 7777'
"""
STATE = r"""
found() {
    for path in /etc /home /root /var/lib/afterglow-management; do
        if [ -e "$path" ]; then
            find "$path" \( -path /var/lib/afterglow-management/guest-tools -o -name '*afterglow-reservation-tools*' \) \
                -prune -o "$@"
        fi
    done | sort
}
found ! -type d -printf '%p %m %U %G %s %T@ %l\n'
found -type d -printf '%p %m %U %G\n'
"""


@pytest.fixture(params=IMAGES)
def server(request, tmp_path):  # noqa: F811
    name = f"tarsus-setup-{uuid4().hex[:8]}"
    docker(
        "build", "-q", "-t", name, "--label", LABEL, "--build-arg", f"BASE={request.param}",
        "-f", str(GUEST / "server_setup.Dockerfile"), str(tmp_path),
    )  # fmt: skip
    try:
        docker(
            "run", "-d", "--name", name, "--label", LABEL, "--cgroupns=private", "--cap-add", "SYS_ADMIN",
            "--security-opt", "apparmor=unconfined", "--security-opt", "seccomp=unconfined",
            "--add-host", f"{HOST}:host-gateway",
            "--tmpfs", "/run", "--tmpfs", "/run/lock", "-p", "127.0.0.1::22", name,
        )  # fmt: skip
        for _ in range(120):
            state = docker("exec", name, "systemctl", "is-system-running", check=False).stdout.strip()
            if state in {"running", "degraded"}:
                break
            time.sleep(1)
        shell(
            name,
            """
            systemctl start ssh
            useradd --create-home --shell /bin/bash carol
            echo mine > /home/carol/file
            setsid -f setpriv --reuid carol --regid carol --clear-groups sleep 7777 >/dev/null 2>&1
            """,
        )
        yield name
    finally:
        docker("rm", "-f", "-v", name, check=False)
        docker("rmi", "-f", name, check=False)


@pytest_asyncio.fixture
async def service(lab, monkeypatch):  # noqa: F811
    """The public part of the API, and the scheduler that looks at new servers and works on package checks."""
    with socket.socket() as free:
        free.bind(("0.0.0.0", 0))
        port = free.getsockname()[1]
    monkeypatch.setattr(gpu_server_script, "base_url", lambda: f"http://{HOST}:{port}")
    monkeypatch.setattr(gpu_server_setup.domain_scope, "principal_is_domain_manager", AsyncMock(return_value=True))
    monkeypatch.setattr(base, "_clock", lambda value=None: value or datetime.now(UTC).replace(microsecond=0))
    api = FastAPI()
    api.include_router(public_router, prefix=gpu_server_script.PATH)
    running = uvicorn.Server(uvicorn.Config(api, host="0.0.0.0", port=port, log_level="warning"))
    serving = asyncio.create_task(running.serve())

    async def scheduler():
        while True:
            await gpu_resident.resident_tick(now=datetime.now(UTC))
            await gpu_resident_package_worker.tick()
            await asyncio.sleep(1)

    working = asyncio.create_task(scheduler())
    while not running.started:
        await asyncio.sleep(0.05)
    yield SimpleNamespace(lab=lab, port=port, broken=working.done)
    working.cancel()
    running.should_exit = True
    await asyncio.gather(serving, working, return_exceptions=True)


async def run(name, command, check=True):
    """As typed by a person, without a terminal."""
    result = await asyncio.to_thread(
        docker, "exec", name, "bash", "-c", f"set -o pipefail; {command}", check=False, timeout=600
    )
    text = result.stdout + result.stderr
    assert not check or result.returncode == 0, text
    return SimpleNamespace(code=result.returncode, text=text)


async def prepare_again(name):
    """The same script for another join, so that only the server and not the registration matters."""
    public = await gpu_resident_ssh.ensure_management_key(MANAGER["domain_id"])
    data = {**DATA, "account": gpu_resident_ssh.management_account(MANAGER["domain_id"]), "public_key": public}
    _, url = await gpu_server_script.issue("linked", data)
    return await run(name, f"curl -fsSL {url} | sudo bash")


async def test_one_command_prepares_checks_and_adds_a_server(service, server):
    lab = service.lab  # noqa: F811
    lab.server.port = published(server)
    before, packages = shell(server, UNTOUCHED), shell(server, PACKAGES).splitlines()
    assert "sudo" not in {line.split()[1].split(":")[0] for line in packages}

    answer = await gpu_server_setup.create(MANAGER, request(lab))
    url = answer["command"].split()[2]

    # A download that was cut off does nothing, also as root.
    size = int((await run(server, f"curl -fsSL {url} -o /tmp/whole; stat -c %s /tmp/whole")).text)
    state = shell(server, STATE)
    for cut in (100, size // 3, size // 2, size - 600, size - 30, size - 12, size - 3, size - 2):
        cutted = await run(server, f"head -c {cut} /tmp/whole | bash", check=False)
        assert "Afterglow" not in cutted.text, cut
    assert shell(server, STATE) == state and shell(server, PACKAGES).splitlines() == packages

    first = await run(server, f"curl -fsSL {url} | bash")  # There is no sudo here yet.
    print(first.text)
    assert not service.broken()
    shown = await gpu_server_setup.view(MANAGER, answer["id"])
    assert shown["state"] == "done", shown
    assert set(statuses(shown).values()) == {"done"}, shown
    assert set(shown["packages"]) == {"pending", "security"}
    assert "Afterglow에 추가했습니다" in first.text and "Installed: " in first.text
    row = await read(lab.env, shown["resident_id"])
    assert (row.status, row.last_error_code) == ("ready", None)
    if shell(server, "uname -m").strip() == "aarch64":
        assert shell(server, "dpkg --print-architecture").strip() == "arm64"
        assert "Architecture: arm64" in first.text
        assert row.instance_request["architecture"] == "arm64"

    for key in shown["host_keys"]:
        assert key["fingerprint"] in first.text
    assert shown["host_key_fingerprint"] in {key["fingerprint"] for key in shown["host_keys"]}

    # What was there is there as it was: same versions, same sshd process, same people.
    after = shell(server, PACKAGES).splitlines()
    assert set(packages) <= set(after)
    added = {line.split()[1] for line in set(after) - set(packages)}
    recorded = shell(server, "cat /var/lib/afterglow-management/*.setup").splitlines()
    # The independent timer can install wget before or after this read; it does not belong to the setup account.
    assert {line.split()[1] for line in recorded if line.startswith("package ")} == {
        name for name in added if not name.startswith("wget:")
    }
    assert any(name.startswith("sudo:") for name in added)
    assert shell(server, UNTOUCHED) == before
    account = gpu_resident_ssh.management_account(MANAGER["domain_id"])
    marks = shell(server, f"cd /var/lib/afterglow-management; stat -c '%a %U' .; ls -p | grep -v '/$'; cat {account}")
    assert marks.split() == [
        "700",
        "root",
        account,
        f"{account}.nokeys",
        f"{account}.nossh",
        f"{account}.setup",
        "created",
    ]
    modes = shell(
        server, f"stat -c '%a %U %G' /home/{account}/.ssh /home/{account}/.ssh/* /etc/sudoers.d/afterglow-{account}"
    )
    assert modes.splitlines() == [f"700 {account} {account}", f"600 {account} {account}", "440 root root"]

    # Again: nothing changes, not even a time.
    state = shell(server, STATE)
    again = await prepare_again(server)
    assert "Nothing had to be changed" in again.text and "Go back to the wizard" in again.text
    assert shell(server, STATE) == state
    assert {line for line in shell(server, PACKAGES).splitlines() if " wget:" not in line} == {
        line for line in after if " wget:" not in line
    }
    # The used command is over.
    used = await run(server, f"curl -sSL {url} | sudo bash", check=False)
    assert used.code == 1 and "was used already" in used.text


async def test_an_account_with_other_keys_keeps_them_and_wrong_answers_are_explained(service, server):
    lab = service.lab  # noqa: F811
    lab.server.port = published(server)
    mine = new_key("ssh-ed25519")
    # The last line has no line break, as an editor may leave it.
    shell(
        server,
        f"""
        useradd --create-home --shell /bin/bash ops
        install -d -m 755 -o ops -g ops /home/ops/.ssh
        printf '%s' '{mine.export_public_key().decode().strip()} me@home' > /home/ops/.ssh/authorized_keys
        chown ops:ops /home/ops/.ssh/authorized_keys
        cp /home/ops/.ssh/authorized_keys /root/before
        getent shadow ops > /root/shadow
        """,
    )
    answer = await gpu_server_setup.create(MANAGER, request(lab, ssh_user="ops"))
    # As on a system without apt: no package is installed, and the text says what is missing.
    shell(server, "cp --remove-destination $(readlink -f /etc/os-release) /etc/os-release; cp /etc/os-release /root/os")
    shell(server, "sed -i 's/^ID=.*/ID=rocky/' /etc/os-release")
    packages = shell(server, PACKAGES)
    refused = await run(server, answer["command"].replace("sudo ", ""), check=False)
    assert refused.code == 1 and "These commands are missing: sudo visudo" in refused.text
    assert shell(server, PACKAGES) == packages
    shell(server, "test ! -e /var/lib/afterglow-management; cp /root/os /etc/os-release")
    shell(server, "apt-get install -yqq --no-install-recommends sudo >/dev/null 2>&1")
    shell(server, "sed -i 's/^ID=.*/ID=rocky/' /etc/os-release")

    added = await run(server, answer["command"])
    assert "This is not Ubuntu or Debian" in added.text
    shown = await gpu_server_setup.view(MANAGER, answer["id"])
    assert (shown["state"], statuses(shown)["packages"]) == ("done", "skipped"), shown
    keys = shell(server, "cat /home/ops/.ssh/authorized_keys").splitlines()
    assert len(keys) == 2 and keys[0].endswith("me@home")
    assert await login(lab.server.port, "ops", mine) == "ops"
    shell(server, "getent shadow ops | cmp - /root/shadow; cmp /root/before /var/lib/afterglow-management/ops.keys")
    assert shell(server, "cat /var/lib/afterglow-management/ops").strip() == "existing"
    assert "account " not in shell(server, "cat /var/lib/afterglow-management/ops.setup")


async def test_the_script_says_what_stops_it(service, server):
    lab = service.lab  # noqa: F811
    lab.server.port = published(server)
    answer = await gpu_server_setup.create(MANAGER, request(lab))
    url = answer["command"].split()[2]
    await run(server, f"curl -fsSL {url} -o /tmp/setup.sh; chmod 644 /tmp/setup.sh")
    state = shell(server, STATE)
    person = await run(server, "setpriv --reuid carol --regid carol --clear-groups bash /tmp/setup.sh", check=False)
    assert person.code == 1 and "sudo bash" in person.text
    # A GPU without a driver is reported and nothing about it is installed.
    shell(
        server,
        """
        mkdir -p /tmp/pci/a; echo 0x10de > /tmp/pci/a/vendor; echo 0x030200 > /tmp/pci/a/class
        sed 's#/sys/bus/pci/devices#/tmp/pci#; s#^{ main .*#{ main </dev/null; }#' /tmp/setup.sh > /tmp/gpu.sh
        """,
    )
    assert shell(server, STATE) == state
    # Afterglow does not answer: the server is prepared and nothing else is claimed.
    shell(server, "sed -i 's#^    report_url=.*#    report_url=http://127.0.0.1:9/x#' /tmp/gpu.sh")
    alone = await run(server, "bash /tmp/gpu.sh", check=False)
    assert alone.code == 1 and "it was not added to Afterglow" in alone.text
    assert "nvidia-smi does not answer" in alone.text and "never installs one" in alone.text
    assert "nvidia" not in shell(server, PACKAGES)
    assert (await gpu_server_setup.view(MANAGER, answer["id"]))["state"] == "waiting"
    # The steps by hand go on from here.
    seen = await gpu_external_servers.read_host_key(
        MANAGER, gpu_external_servers.HostKeyRequest(address="127.0.0.1", ssh_port=lab.server.port)
    )
    facts = await gpu_external_servers.check(
        MANAGER,
        gpu_external_servers.CheckRequest(
            address="127.0.0.1", ssh_port=lab.server.port, host_key_fingerprint=seen["fingerprint"]
        ),
    )
    assert facts["problems"] == [] and seen["fingerprint"] in alone.text
    # Another server answers at that address: it is not added.
    shell(server, 'sed -i "s#^    report_url=.*#    report_url=$REAL#" /tmp/gpu.sh'.replace("$REAL", url))
    shell(server, "mkdir /tmp/ssh; ssh-keygen -q -t ed25519 -N '' -f /tmp/ssh/ssh_host_ed25519_key")
    shell(server, "sed -i 's#sshd -T 2>/dev/null || :#:#; s#/etc/ssh/ssh_host_#/tmp/ssh/ssh_host_#' /tmp/gpu.sh")
    foreign = await run(server, "bash /tmp/gpu.sh", check=False)
    assert foreign.code == 1 and "another host key than this one" in foreign.text, foreign.text
    assert (await gpu_server_setup.view(MANAGER, answer["id"]))["resident_id"] is None


def test_a_machine_without_systemd_is_left_alone():
    text = gpu_server_script.render_setup("external", DATA, "https://cloud.example.org/api/v1/setup/x")
    ran = subprocess.run(
        ["docker", "run", "--rm", "-i", "--name", f"tarsus-setup-{uuid4().hex[:8]}", "--label", LABEL, "debian:12", "bash"],
        input=text, text=True, capture_output=True,
    )  # fmt: skip
    assert ran.returncode == 1 and "Only servers that run systemd" in ran.stderr
