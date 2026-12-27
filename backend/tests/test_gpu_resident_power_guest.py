"""The shutdown script, run by bash against fake system tools. Nothing is ever switched off."""

import subprocess

import pytest

from app.services.gpu_resident_power_guest import SHUTDOWN

UNSET = "4294967295"
OWN = "0::/user.slice/user-1001.slice/session-7.scope"
MANAGER = "0::/user.slice/user-1001.slice/user@1001.service/init.scope"
SYSTEM = "0::/system.slice/some.service"
# pid: (uid, real uid, audit login uid, cgroup)
IDLE = {
    1: (0, 0, UNSET, "0::/init.scope"),
    40: (990, 990, UNSET, SYSTEM),  # polkitd and friends have system UIDs above 500 on Ubuntu
    41: (0, 0, UNSET, "0::/system.slice/system-getty.slice/getty@tty1.service"),
    42: (65534, 65534, UNSET, SYSTEM),
    50: (1001, 1001, "1001", MANAGER),  # the management account's own user manager
    60: (0, 0, "1001", OWN),  # sshd of this very connection
    61: (1001, 1001, "1001", OWN),
}


def run(tmp_path, *, processes=None, sessions="7 1001 agm\n", compute=None, containers=None):
    processes = IDLE | (processes or {})
    proc = tmp_path / "proc"
    (proc / "self").mkdir(parents=True)
    (proc / "self" / "loginuid").write_text("1001")
    for pid, (_, _, audit, cgroup) in processes.items():
        (proc / str(pid)).mkdir()
        (proc / str(pid) / "loginuid").write_text(audit)
        (proc / str(pid) / "cgroup").write_text(cgroup + "\n")
    listing = "".join(f"{pid} {uid} {ruid}\n" for pid, (uid, ruid, _, _) in processes.items())
    tools = {
        "id": "echo 0",
        "cat": f'exec /bin/cat "{proc}${{1#/proc}}"',
        "loginctl": f'if [ "$1" = list-sessions ]; then printf "{sessions}"; else echo manager; fi',
        "ps": f'printf "{listing}"',
        "awk": "echo 1000",
        "timeout": 'shift 3; exec "$@"',
        "systemctl": f'echo "$@" > "{tmp_path}/poweroff"',
    }
    for name, output in (("nvidia-smi", compute), ("docker", containers)):
        if output is not None:
            tools[name] = output
    (tmp_path / "tools").mkdir()
    for name, body in tools.items():
        path = tmp_path / "tools" / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)
    done = subprocess.run(
        ["/bin/bash", "-c", SHUTDOWN, "bash", "7"],
        env={"PATH": str(tmp_path / "tools"), "SUDO_UID": "1001"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    asked = tmp_path / "poweroff"
    return done.returncode, asked.read_text().split() if asked.exists() else None


def test_an_idle_guest_is_shut_down_normally(tmp_path):
    status, asked = run(tmp_path, compute="true", containers="true")
    assert status == 0
    assert asked == ["--no-block", "--check-inhibitors=yes", "poweroff"]


@pytest.mark.parametrize(
    "work",
    [
        {"sessions": "7 1001 agm\n9 1002 alice\n"},
        {"sessions": "7 1001 agm\n9 0 root\n"},
        {"processes": {70: (1002, 1002, UNSET, SYSTEM)}},  # a service that runs as a person
        {"processes": {70: (0, 0, "1002", SYSTEM)}},  # started by a person, then sudo
        {"processes": {70: (0, 1002, UNSET, SYSTEM)}},
        {"processes": {70: (1001, 1001, "1001", "0::/user.slice/user-1001.slice/user@1001.service/app.slice/x")}},
        {"compute": "echo 4242"},
        {"containers": "echo 0f3a"},
    ],
)
def test_somebody_working_keeps_it_on(tmp_path, work):
    assert run(tmp_path, **work) == (42, None)


@pytest.mark.parametrize(
    "broken",
    [
        {"compute": "exit 9"},
        {"compute": "echo '[N/A]'"},
        {"containers": "exit 1"},
        {"processes": {70: (0, 0, "x", SYSTEM)}},
    ],
)
def test_what_cannot_be_determined_keeps_it_on(tmp_path, broken):
    assert run(tmp_path, **broken) == (43, None)
