"""The borrow script: static safety always, real filesystems in a container on request."""

import os
import re
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.gpu_resident_volume_guest import BORROW_SCRIPT, SCRIPT


def test_borrow_script_has_no_destructive_command():
    forbidden = r"\b(mkfs|mke2fs|e2fsck|fsck|xfs_repair|resize2fs|xfs_growfs|tune2fs|e2label|xfs_admin|wipefs(?! --noh)|parted|sfdisk|dd|fstab)\b"
    assert not re.search(forbidden, BORROW_SCRIPT)
    assert re.search(forbidden, SCRIPT)  # The pattern does match the owned-volume script.
    assert "umount -- " in BORROW_SCRIPT and not re.search(r"umount\s+-\S*[lf]", BORROW_SCRIPT)
    assert "chown " not in re.sub(r"(?m)^\s*#.*$", "", BORROW_SCRIPT)
    assert subprocess.run(["bash", "-n", "-c", BORROW_SCRIPT], capture_output=True).returncode == 0


@pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") != "1" or not shutil.which("docker"),
    reason="set AFTERGLOW_TEST_GUEST_DOCKER=1 to run a privileged throwaway container",
)
def test_borrow_script_on_loop_devices(tmp_path):
    (tmp_path / "borrow.sh").write_text(BORROW_SCRIPT)
    harness = Path(__file__).parent / "guest" / "borrowed_volume_loop.sh"
    shutil.copy(harness, tmp_path / "loop.sh")
    setup = "apt-get update -qq && apt-get install -yqq xfsprogs acl fdisk e2fsprogs >/dev/null 2>&1"
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--privileged",
            "--name",
            f"tarsus-loan-{uuid4().hex[:8]}",
            "--label",
            "purpose=agentos-test",
            "-v",
            f"{tmp_path}:/t:ro",
            "ubuntu:24.04",
        ]
        + ["bash", "-c", f"{setup} && bash /t/loop.sh /t/borrow.sh"],
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0 and "ALL-OK" in result.stdout, result.stdout + result.stderr
