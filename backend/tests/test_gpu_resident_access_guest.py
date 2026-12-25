"""The booking account script: static safety always, a real sshd under systemd in a container on request."""

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.gpu_resident_access_guest import ACCESS_SCRIPT

GUEST = Path(__file__).parent / "guest"


def test_script_parses_and_never_touches_home_files():
    assert subprocess.run(["bash", "-n", "-c", ACCESS_SCRIPT], capture_output=True).returncode == 0
    assert not re.search(r"\b(userdel|deluser|pkill|killall|umount|chown)\b|rm -[a-z]*r|\.ssh/|\$home", ACCESS_SCRIPT)
    # One command line argument; Linux limits it to 128 KiB.
    assert len(ACCESS_SCRIPT.encode()) < 60_000


@pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") != "1" or not shutil.which("docker"),
    reason="set AFTERGLOW_TEST_GUEST_DOCKER=1 to run a throwaway systemd container",
)
def test_script_with_real_logins(tmp_path):
    (tmp_path / "access.sh").write_text(ACCESS_SCRIPT)
    shutil.copy(GUEST / "resident_ssh_access.sh", tmp_path / "harness.sh")
    name = f"afterglow-test-access-{uuid4().hex[:12]}"

    def docker(*arguments, check=True, timeout=900):
        return subprocess.run(["docker", *arguments], check=check, capture_output=True, text=True, timeout=timeout)

    dockerfile = GUEST / "resident_ssh_access.Dockerfile"
    docker("build", "-q", "-t", name, "-f", str(dockerfile), str(tmp_path))
    try:
        docker(
            *("run", "-d", "--name", name, "--network", "none", "--cgroupns", "private", "--cap-add", "SYS_ADMIN"),
            *("--security-opt", "apparmor=unconfined", "--security-opt", "seccomp=unconfined"),
            *("--tmpfs", "/run", "--tmpfs", "/run/lock", "-v", f"{tmp_path}:/t:ro", name),
        )
        for _ in range(60):
            state = docker("exec", name, "systemctl", "is-system-running", check=False).stdout.strip()
            if state in {"running", "degraded"}:
                break
            time.sleep(1)
        result = docker("exec", name, "bash", "/t/harness.sh", "/t/access.sh", check=False)
        assert result.returncode == 0 and "ALL-OK" in result.stdout, result.stdout + result.stderr
    finally:
        docker("rm", "-f", name, check=False)
        docker("rmi", "-f", name, check=False)
