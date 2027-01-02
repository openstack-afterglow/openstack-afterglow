"""An external server from the first contact to its removal, against a real sshd under systemd in a container.

The container stands for a bare-metal server that already has users. Only the address policy is replaced: the server
listens on the loopback address of the machine that runs the test.
"""

import asyncio
import os
import re
import shutil
import subprocess
import time
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import asyncssh
import pytest

from app.services import gpu_access, gpu_external_servers, gpu_resident, gpu_resident_ssh
from tests.test_gpu_external_servers import (  # noqa: F401 — env and lab are fixtures
    ALICE,
    BOB,
    MANAGER,
    NOW,
    add,
    book,
    booking,
    env,
    lab,
    new_key,
    read,
    refusal,
    tick,
)

GUEST = Path(__file__).parent / "guest"
pytestmark = pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") != "1" or not shutil.which("docker"),
    reason="set AFTERGLOW_TEST_GUEST_DOCKER=1 to run a throwaway systemd container",
)


def docker(*arguments, check=True, timeout=900, stdin=None):
    return subprocess.run(
        ["docker", *arguments], check=check, capture_output=True, text=True, timeout=timeout, input=stdin
    )


@pytest.fixture
def server(tmp_path):
    name = f"tarsus-external-{uuid4().hex[:8]}"
    label = "agentos.test=external server test of Afterglow, safe to remove"
    docker(
        "build", "-q", "-t", name, "--label", label, "-f", str(GUEST / "resident_ssh_access.Dockerfile"), str(tmp_path)
    )
    try:
        docker(
            "run", "-d", "--name", name, "--label", label, "--cgroupns=private", "--cap-add", "SYS_ADMIN",
            "--cap-add", "SYS_PTRACE",  # Match the audit visibility of root on a real guest.
            "--security-opt", "apparmor=unconfined", "--security-opt", "seccomp=unconfined",
            "--tmpfs", "/run", "--tmpfs", "/run/lock", "-p", "127.0.0.1::22", name,
        )  # fmt: skip
        for _ in range(120):
            state = docker("exec", name, "systemctl", "is-system-running", check=False).stdout.strip()
            if state in {"running", "degraded"}:
                break
            time.sleep(1)
        yield name
    finally:
        docker("rm", "-f", "-v", name, check=False)
        docker("rmi", "-f", name, check=False)


def shell(name, script):
    return docker("exec", "-i", name, "bash", "-s", stdin="set -euo pipefail\n" + script).stdout


async def login(port, user, key):
    try:
        async with asyncssh.connect(
            "127.0.0.1", port, username=user, client_keys=[key], known_hosts=None, config=None
        ) as conn:
            return (await conn.run("id -un")).stdout.strip()
    except (asyncssh.Error, OSError):
        return None


def published(name) -> int:
    return int(docker("port", name, "22/tcp").stdout.split()[0].rsplit(":", 1)[1])


async def test_a_bare_metal_server_from_first_contact_to_removal(lab, server, monkeypatch):  # noqa: F811
    lab.server.port = published(server)
    account = gpu_resident_ssh.management_account(MANAGER["domain_id"])
    alice, carol = new_key("ssh-ed25519"), new_key("ssh-ed25519")
    # Somebody already works on this server, and one of them has the name of a person who books.
    shell(
        server,
        f"""
        useradd --create-home --shell /bin/bash carol
        install -d -m 700 -o carol /home/carol/.ssh
        echo '{carol.export_public_key().decode().strip()}' > /home/carol/.ssh/authorized_keys
        chown carol /home/carol/.ssh/authorized_keys
        useradd --create-home --shell /bin/bash bob
        echo untouched > /home/bob/file
        setsid -f setpriv --reuid carol --regid carol --clear-groups sleep 7777 >/dev/null 2>&1
        """,
    )
    watched = "sha256sum /etc/ssh/sshd_config; getent shadow carol bob; getent passwd carol bob; pgrep -u carol -f 'sleep 7777'"
    before = shell(server, watched)
    assert await refusal(add(lab)) == (409, "gpu_external_login_failed")

    # What the wizard tells the manager to run.
    public = await gpu_resident_ssh.ensure_management_key(MANAGER["domain_id"])
    commands = gpu_external_servers.setup_command(account, public)
    shell(server, commands)
    shell(server, commands)  # Running it twice does no harm.
    row_id = await add(lab)
    await tick()
    row = await read(lab.env, row_id)
    assert (row.status, row.last_error_code) == ("ready", None)
    assert row.instance_request["os"].startswith("Ubuntu")
    assert row.gpu_count == 0
    own = shell(server, 'for file in /etc/ssh/ssh_host_*_key.pub; do ssh-keygen -lf "$file"; done')
    assert f" {gpu_external_servers.fingerprint(row.ssh_host_key)} " in own

    key = alice.export_public_key().decode().strip()
    monkeypatch.setattr("tests.test_gpu_external_servers.KEY", key)
    created = await book(row)
    await tick()
    assert (await booking(lab, created["reservation_id"])).status == "active"
    assert await login(lab.server.port, "alice", alice) == "alice"
    assert await login(lab.server.port, "carol", carol) == "carol"
    assert await login(lab.server.port, "carol", alice) is None

    await tick(start=NOW + timedelta(hours=3))
    ended = await booking(lab, created["reservation_id"])
    assert ended.status == "completed"
    assert ended.resource_released_at is not None, (ended.last_error_code, ended.session_end_report)
    assert ended.session_end_report["clean"] is True
    assert await login(lab.server.port, "alice", alice) is None

    # bob exists on the server and is not ours: his booking gets a suffixed account and his own stays as it was.
    other = await book(row, BOB, start=NOW + timedelta(hours=4))
    await tick(start=NOW + timedelta(hours=4))
    opened = await booking(lab, other["reservation_id"])
    resolved = gpu_access.suffixed_linux_username("bob", BOB["user_id"])
    assert (opened.status, opened.access_user) == ("active", resolved)
    assert await login(lab.server.port, resolved, alice) == resolved
    assert await login(lab.server.port, "bob", alice) is None
    await tick(start=NOW + timedelta(hours=7))
    assert await login(lab.server.port, resolved, alice) is None

    # Another booking is open when the management ends: the removal waits for it.
    last = await book(row, ALICE, start=NOW + timedelta(hours=8))
    await tick(start=NOW + timedelta(hours=8))
    assert await login(lab.server.port, "alice", alice) == "alice"
    assert await refusal(gpu_resident.remove_resident(MANAGER, row_id)) == (409, "gpu_resident_has_open_reservations")
    await tick(start=NOW + timedelta(hours=11))
    assert (await booking(lab, last["reservation_id"])).resource_released_at is not None
    await gpu_resident.remove_resident(MANAGER, row_id)
    await tick(start=NOW + timedelta(hours=11))
    assert await read(lab.env, row_id) is None

    assert await login(lab.server.port, "alice", alice) is None
    assert await login(lab.server.port, "carol", carol) == "carol"
    assert shell(server, watched) == before
    assert shell(
        server, "cat /home/bob/file; test -d /home/alice && echo kept; ls /etc/ssh/afterglow-resident-keys"
    ).split() == [
        "untouched",
        "kept",
    ]
    assert docker("inspect", "-f", "{{.State.Running}}", server).stdout.strip() == "true"
    # logind may keep the management user manager briefly after the last SSH session.
    shell(server, f"timeout 30 bash -c 'while pgrep -u {account} >/dev/null; do sleep 0.25; done'")
    # What the page tells the manager to run after the removal.
    shell(server, gpu_external_servers.cleanup_command(MANAGER["domain_id"], account, public))
    assert shell(server, f"getent passwd {account} || echo gone").strip() == "gone"
    assert re.fullmatch(r"\s*", shell(server, f"ls /etc/sudoers.d | grep {account} || :"))


async def test_a_server_that_was_installed_again_is_not_managed(lab, server):  # noqa: F811
    lab.server.port = published(server)
    public = await gpu_resident_ssh.ensure_management_key(MANAGER["domain_id"])
    shell(server, gpu_external_servers.setup_command(gpu_resident_ssh.management_account(MANAGER["domain_id"]), public))
    row_id = await add(lab)
    await tick()
    assert (await read(lab.env, row_id)).status == "ready"
    shell(server, "rm /etc/ssh/ssh_host_*; ssh-keygen -A; systemctl restart ssh.service")
    await asyncio.sleep(1)
    await tick()
    row = await read(lab.env, row_id)
    assert (row.status, row.last_error_code) == ("error", gpu_resident_ssh.HOST_KEY_MISMATCH)


async def test_an_existing_account_keeps_its_keys_and_files(server):  # noqa: F811
    """A manager may enter an account that somebody already uses."""
    public = new_key("ssh-ed25519").export_public_key().decode().strip()
    shell(
        server,
        """
        useradd --create-home --home-dir /srv/ops --shell /bin/bash ops
        install -d -m 700 -o ops /srv/ops/.ssh
        echo 'ssh-ed25519 AAAAexisting ops' > /srv/ops/.ssh/authorized_keys
        echo '# rule of the administrator' > /etc/sudoers.d/ops
        """,
    )
    keys = "cat /srv/ops/.ssh/authorized_keys"
    before = shell(server, keys)
    commands = gpu_external_servers.setup_command("ops", public)
    shell(server, commands)
    shell(server, commands)
    assert shell(server, keys) == before + public + "\n"
    assert shell(server, "su ops -c 'sudo -n id -u'").strip() == "0"
    shell(server, gpu_external_servers.cleanup_command(MANAGER["domain_id"], "ops", public))
    assert shell(server, keys) == before
    assert shell(server, "cat /etc/sudoers.d/ops; ls /etc/sudoers.d | grep afterglow || :").strip() == (
        "# rule of the administrator"
    )
