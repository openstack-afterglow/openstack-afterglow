"""CPU, memory and task caps of booking accounts: parsing always, real logins in a container on request."""

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import pytest

from app.services import gpu_resident_resource_guest as resources
from app.services.gpu_resident_access_guest import ACCESS_SCRIPT

GUEST = Path(__file__).parent / "guest"
BOOKING = str(uuid4())


def test_only_exact_results_of_a_guest_are_accepted():
    output = (
        f"limit alice {BOOKING} enforced - -\n"
        f"resources alice {BOOKING} enforced - - 800 65536 8192\n"
        f"resources bob {BOOKING} not_enforced bypass sudo,docker 800 - 8192\n"
        f"resources carol {BOOKING} not_enforced disabled - - - -\n"
        f"resources eve {BOOKING} enforced bypass - 800 1 1\n"  # contradicts itself
        f"resources eve {BOOKING} enforced - sudo 800 1 1\n"
        f"resources eve {BOOKING} not_enforced <script> - 1 1 1\n"
        f"resources eve {BOOKING} not_enforced bypass everything 1 1 1\n"
        f"resources eve {BOOKING} enforced - - -1 1 1\n"
        f"resources eve {BOOKING} enforced - - 1 1\n"
        "resources eve no-booking enforced - - 1 1 1\nnoise\n"
    ).encode() + b"\xff\xfe\n"
    assert resources.parse(output) == {
        ("alice", BOOKING): {
            "state": "enforced",
            "reason": None,
            "ways": [],
            "cpu_percent": 800,
            "memory_mib": 65536,
            "tasks": 8192,
        },
        ("bob", BOOKING): {
            "state": "not_enforced",
            "reason": "bypass",
            "ways": ["docker", "sudo"],
            "cpu_percent": 800,
            "memory_mib": None,
            "tasks": 8192,
        },
        ("carol", BOOKING): {
            "state": "not_enforced",
            "reason": "disabled",
            "ways": [],
            "cpu_percent": None,
            "memory_mib": None,
            "tasks": None,
        },
    }
    assert resources.parse(b"") == {}


def test_every_reason_is_known_and_nothing_is_ended_reloaded_or_restarted():
    # Those of the shared check of the guest come from the GPU limit.
    assert set(re.findall(r"limit_reason=([a-z]+)", resources.RESOURCES)) | {"cgroup", "login"} == resources.REASONS
    assert not re.search(
        r"daemon-reload|systemctl (re)?start|\brevert\b|usermod|end_processes|signal_user|\bkill\b|remount|quotaon",
        resources.RESOURCES,
    )
    assert resources.RESOURCES in ACCESS_SCRIPT


@pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") != "1" or not shutil.which("docker"),
    reason="set AFTERGLOW_TEST_GUEST_DOCKER=1 to run a disposable systemd container",
)
@pytest.mark.parametrize("release", ["22.04", "24.04"])
def test_caps_with_real_logins(tmp_path, release):
    (tmp_path / "access.sh").write_text(ACCESS_SCRIPT)
    shutil.copy(GUEST / "resident_resource_limit.sh", tmp_path / "harness.sh")
    name = f"tarsus-resources-{uuid4().hex[:12]}"
    labels = ("--label", "purpose=agentos-test")

    def docker(*arguments, check=True, timeout=1200):
        return subprocess.run(["docker", *arguments], check=check, capture_output=True, text=True, timeout=timeout)

    def ready():
        for _ in range(120):
            state = docker("exec", name, "systemctl", "is-system-running", check=False).stdout.strip()
            if state in {"running", "degraded"}:
                return
            time.sleep(1)
        raise AssertionError("the container did not start")

    def part(step):
        return docker("exec", name, "bash", "/t/harness.sh", "/t/access.sh", step, check=False)

    dockerfile = str(GUEST / "resident_gpu_limit.Dockerfile")
    docker("build", "-q", "--build-arg", f"RELEASE={release}", "-t", name, *labels, "-f", dockerfile, str(tmp_path))
    try:
        docker(
            *("run", "-d", "--name", name, *labels, "--network", "none", "--cgroupns", "private", "--hostname", name),
            # As on a real server, root sees the cgroup of every process. c 195: the node of the GPU limit's own test.
            *("--cap-add", "SYS_ADMIN", "--cap-add", "SYS_PTRACE", "--device-cgroup-rule", "c 195:* rwm"),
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
