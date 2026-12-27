"""The GPU limit of booking accounts: parsing always, real logins under systemd in a container on request."""

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import pytest

from app.services import gpu_resident_limit_guest as limit
from app.services.gpu_resident_access_guest import ACCESS_SCRIPT

GUEST = Path(__file__).parent / "guest"
BOOKING = str(uuid4())


def test_only_exact_results_of_a_guest_are_accepted():
    output = (
        f"limit alice {BOOKING} enforced - -\n"
        f"limit bob {BOOKING} not_enforced bypass sudo,docker\n"
        f"limit carol {BOOKING} not_enforced driver -\n"
        f"limit eve {BOOKING} enforced bypass docker\n"  # contradicts itself
        f"limit eve {BOOKING} enforced - sudo\n"
        f"limit eve {BOOKING} not_enforced <script> -\n"
        f"limit eve {BOOKING} not_enforced bypass everything\n"
        f"limit eve {BOOKING} not_enforced - -\n"
        "limit eve no-booking enforced - -\nnoise\n"
    ).encode() + b"\xff\xfe\n"
    assert limit.parse(output) == {
        ("alice", BOOKING): {"state": "enforced", "reason": None, "ways": []},
        ("bob", BOOKING): {"state": "not_enforced", "reason": "bypass", "ways": ["docker", "sudo"]},
        ("carol", BOOKING): {"state": "not_enforced", "reason": "driver", "ways": []},
    }
    assert limit.parse(b"") == {}
    assert limit.parse_check(b"check enforced - -\n") == {"state": "enforced", "reason": None, "ways": []}
    assert limit.parse_check(b"check not_enforced driver mail\n")["reason"] == "driver"
    assert limit.parse_check(b"check enforced driver -\n") is limit.parse_check(b"") is None


def test_every_reason_of_the_script_is_known_and_nothing_is_reloaded_or_restarted():
    assert set(re.findall(r"limit_reason=([a-z]+)", limit.LIMIT)) == limit.REASONS - {"disabled"}
    assert set(re.findall(r"add_way ([a-z_]+)", limit.LIMIT)) | {"disk", "libvirt"} == limit.WAYS
    assert not re.search(r"daemon-reload|systemctl (re)?start|\brevert\b|usermod|gpasswd|apt|dnf", limit.LIMIT)
    assert limit.LIMIT in ACCESS_SCRIPT


@pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") != "1" or not shutil.which("docker"),
    reason="set AFTERGLOW_TEST_GUEST_DOCKER=1 to run a throwaway systemd container",
)
@pytest.mark.parametrize("release", ["22.04", "24.04"])
def test_limit_with_real_logins(tmp_path, release):
    (tmp_path / "access.sh").write_text(ACCESS_SCRIPT)
    shutil.copy(GUEST / "resident_gpu_limit.sh", tmp_path / "harness.sh")
    name = f"tarsus-gpu-limit-{uuid4().hex[:12]}"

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
        return docker("exec", name, "bash", "/t/harness.sh", "/t/access.sh", step, check=False)

    dockerfile = GUEST / "resident_gpu_limit.Dockerfile"
    docker(
        "build",
        "-q",
        "--build-arg",
        f"RELEASE={release}",
        "-t",
        name,
        "--label",
        "purpose=agentos-test",
        "-f",
        str(dockerfile),
        str(tmp_path),
    )
    try:
        docker(
            *("run", "-d", "--name", name, "--label", "purpose=agentos-test", "--network", "none"),
            *("--cgroupns", "private", "--cap-add", "SYS_ADMIN", "--hostname", name),
            # Match the root helper's process visibility on a real guest.
            "--cap-add",
            "SYS_PTRACE",
            *(
                arg
                for rule in (
                    "c 195:* rwm",
                    "c 226:* rwm",
                    "c 10:200 rwm",
                    "c 508:* rwm",
                    "c 509:* rwm",
                    "c 510:* rwm",
                    "c 511:* rwm",
                )
                for arg in ("--device-cgroup-rule", rule)
            ),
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
