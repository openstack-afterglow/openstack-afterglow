"""The only borrow script that may format: static order always, real file systems in a container on request."""

import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services import gpu_resident_volume_guest as guest


def test_format_comes_after_every_proof_that_the_disk_is_blank():
    script = guest.INITIALIZE_SCRIPT
    assert script.count("mkfs") == 1 and "mkfs" not in guest.BORROW_SCRIPT
    before = script[: script.index("mkfs.ext4")]
    for proof in ("! $actual", "wipefs --noheadings", "blkid -p", "[[ $rc == 2 ]]", "getsize64", "/dev/zero"):
        assert proof in before, proof
    assert subprocess.run(["bash", "-n", "-c", script], capture_output=True).returncode == 0


@pytest.mark.asyncio
async def test_only_the_initialize_action_sends_the_formatting_script(monkeypatch):
    sent = []

    async def run_status(resident, host, command):
        sent.append(command)
        return 0

    monkeypatch.setattr(guest.gpu_resident_ssh, "run_status", run_status)
    ident = str(uuid4())
    row = SimpleNamespace(
        id=ident, revision=1, access_user="booker", mount_path=f"/mnt/afterglow/booker/loan-{ident}/a"
    )
    resident = SimpleNamespace(ssh_user="ubuntu", floating_ip="192.0.2.1")
    for action in ("borrow_init", "borrow_mount", "borrow_unmount"):
        await guest.run(resident, row, str(uuid4()), action, 1)
    assert ["mkfs" in command for command in sent] == [True, False, False]
    assert "borrow_init" not in sent[0]


@pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") != "1" or not shutil.which("docker"),
    reason="set AFTERGLOW_TEST_GUEST_DOCKER=1 to run a privileged throwaway container",
)
def test_new_volume_script_on_loop_devices(tmp_path):
    (tmp_path / "init.sh").write_text(guest.INITIALIZE_SCRIPT)
    (tmp_path / "borrow.sh").write_text(guest.BORROW_SCRIPT)
    shutil.copy(Path(__file__).parent / "guest" / "new_volume_loop.sh", tmp_path / "loop.sh")
    setup = "apt-get update -qq && apt-get install -yqq xfsprogs acl fdisk e2fsprogs >/dev/null 2>&1"
    result = subprocess.run(
        ["docker", "run", "--rm", "--privileged", "--name", f"tarsus-new-volume-{uuid4().hex[:8]}"]
        + ["--label", "purpose=agentos-test", "-v", f"{tmp_path}:/t:ro", "ubuntu:24.04"]
        + ["bash", "-c", f"{setup} && bash /t/loop.sh /t/init.sh /t/borrow.sh"],
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0 and "ALL-OK" in result.stdout, result.stdout + result.stderr
