"""Login after a booking on a real guest: programs that hold a device are ended, everything else goes on."""

import os
import shutil
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.gpu_resident_access_guest import ACCESS_SCRIPT

GUEST = Path(__file__).parent / "guest"
DEVICES = ("c 1:5 rwm", "c 10:200 rwm", "c 10:229 rwm", "c 10:237 rwm", "c 195:* rwm")


@pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") != "1" or not shutil.which("docker"),
    reason="set AFTERGLOW_TEST_GUEST_DOCKER=1 to run a throwaway systemd container",
)
@pytest.mark.parametrize("release", ["22.04", "24.04"])
def test_only_the_holders_of_a_gpu_end_with_the_booking(tmp_path, release):
    (tmp_path / "access.sh").write_text(ACCESS_SCRIPT)
    for file in ("resident_booking_after.sh", "hold.py"):
        shutil.copy(GUEST / file, tmp_path / file)
    name = f"tarsus-booking-after-{uuid4().hex[:12]}"
    label = ("--label", "purpose=agentos-test")

    def docker(*arguments, check=True, timeout=1800):
        return subprocess.run(["docker", *arguments], check=check, capture_output=True, text=True, timeout=timeout)

    def ready():
        for _ in range(120):
            state = docker("exec", name, "systemctl", "is-system-running", check=False).stdout.strip()
            if state in {"running", "degraded"}:
                return
            time.sleep(1)
        raise AssertionError("the container did not start")

    def part(step):
        return docker("exec", name, "bash", "/t/resident_booking_after.sh", "/t/access.sh", step, check=False)

    dockerfile = str(GUEST / "resident_gpu_limit.Dockerfile")
    docker("build", "-q", "--build-arg", f"RELEASE={release}", "-t", name, *label, "-f", dockerfile, str(tmp_path))
    try:
        docker(
            *("run", "-d", "--name", name, *label, "--network", "none", "--cgroupns", "private", "--hostname", name),
            *("--cap-add", "SYS_ADMIN", "--cap-add", "SYS_PTRACE"),
            *(argument for rule in DEVICES for argument in ("--device-cgroup-rule", rule)),
            *("--security-opt", "apparmor=unconfined", "--security-opt", "seccomp=unconfined"),
            *("--tmpfs", "/run", "--tmpfs", "/run/lock", "-v", f"{tmp_path}:/t:ro", name),
        )
        ready()
        assert part("setup").returncode == 0
        first = part("main")
        docker("restart", "-t", "20", name)
        ready()
        second = part("reboot")
        output = first.stdout + first.stderr + second.stdout + second.stderr
        print(output)
        assert first.returncode == second.returncode == 0 and "ALL-OK" in second.stdout and "FAIL" not in output, output
    finally:
        docker("rm", "-f", name, check=False)
        docker("rmi", "-f", name, check=False)
