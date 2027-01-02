"""The owned-volume script with a real ext4 file system, on request, in a disposable container."""

import os
import re
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.gpu_resident_volume_guest import BORROW_SCRIPT, HOME_LINK, LINK_SCRIPT, SCRIPT


@pytest.mark.parametrize("script", [SCRIPT, BORROW_SCRIPT, LINK_SCRIPT], ids=["owned", "borrowed", "link"])
def test_only_the_user_account_touches_the_home_directory(script):
    assert subprocess.run(["bash", "-n", "-c", script], capture_output=True).returncode == 0
    assert HOME_LINK in script
    # Root learns the home directory only inside the function that hands it to runuser.
    assert not re.search(r"\$home|/home|~", re.sub(r"(?m)^\s*#.*$|=~", "", script.replace(HOME_LINK, "")))
    before, inside = HOME_LINK.split("runuser -u", 1)
    assert not re.search(r"\b(mkdir|ln|rm|mount|chown|chmod|mv)\b", before)
    assert re.search(r"\bln -sT\b", inside)


@pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") != "1" or not shutil.which("docker"),
    reason="set AFTERGLOW_TEST_GUEST_DOCKER=1 to run a privileged throwaway container",
)
def test_owned_script_on_a_loop_device(tmp_path):
    (tmp_path / "owned.sh").write_text(SCRIPT)
    (tmp_path / "link.sh").write_text(LINK_SCRIPT)
    shutil.copy(Path(__file__).parent / "guest" / "owned_volume_loop.sh", tmp_path / "loop.sh")
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--privileged",
            "--name",
            f"tarsus-volume-{uuid4().hex[:8]}",
            "--label",
            "purpose=agentos-test",
            "-v",
            f"{tmp_path}:/t:ro",
        ]
        + ["ubuntu:24.04", "bash", "/t/loop.sh", "/t/owned.sh", "/t/link.sh"],
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0 and "ALL-OK" in result.stdout, result.stdout + result.stderr
