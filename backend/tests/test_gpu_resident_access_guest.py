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
    assert not re.search(r"\b(userdel|deluser|pkill|killall|umount|chown)\b|rm -[a-z]*r|\.ssh/", ACCESS_SCRIPT)
    from app.services.gpu_resident_end_guest import END_AUDIT

    compile(END_AUDIT.split("<<'PY'\n")[1].rsplit("\nPY\n", 1)[0], "resident-end", "exec")
    # The login shell gets the quoted script as one argument; Linux limits it to 128 KiB.
    from app.services.gpu_resident_ssh import root_script

    assert len(root_script(ACCESS_SCRIPT, *["x" * 100] * 6).encode()) < 100_000


STUBS = r"""
cat() {
    if [ "$#" = 1 ] && [ "$1" = /proc/sys/kernel/random/uuid ]; then
        echo '77badba3-a55d-4209-9055-e5ca55605101'
    else
        command cat "$@"
    fi
}
getent() {
    if [ "$1" = shadow ]; then echo "$2:!::::::$(cat "$T/expired-$2" 2>/dev/null):"; return; fi
    if [ $# = 1 ]; then cat "$T/passwd"; else grep "^$2:" "$T/passwd"; fi
}
id() { getent passwd "$3" | cut -d: -f3; }
useradd() {
    if [ "$1" = -D ]; then echo "HOME=$T/home"; return; fi
    # Numbers that no process of the machine has: on Linux the script looks for them in the real /proc.
    local name=${@: -1} next=$((64000 + $(wc -l < "$T/passwd")))
    local args=("$@") comment= i
    for ((i=0;i<${#args[@]}-1;i++)); do
        if [[ ${args[i]} == --comment ]]; then comment=${args[i+1]}; fi
    done
    echo "$name:x:$next:$next:$comment:/home:/bin/bash" >> "$T/passwd"
    echo 1 > "$T/expired-$name"
}
usermod() { printf '%s' "$3" > "$T/expired-$5"; echo "expire=$3 key=$([ -e "$keys/$5" ] && echo yes)" >> "$T/log"; }
sshd() {
    if [ "$1" = -T ]; then
        local name=${3#user=}
        name=${name%%,*}
        if [ -f "$config_dir/00-afterglow-resident-$name.conf" ]; then sed -n 's/^    //p' "$config_dir/00-afterglow-resident-$name.conf"; fi
    elif [ "$1" = -V ]; then
        echo "OpenSSH_$(cat "$T/version")p1 Ubuntu" >&2
        return 1
    else
        [ ! -e "$T/sshd-broken" ]
    fi
}
systemctl() { :; }
date() { if [ "$1" = -d ]; then echo "local<$2>"; else command date "$@"; fi; }
flock() { :; }
sleep() { :; }
find() { :; }
install() { mkdir -p "${@: -1}"; }
mv() { command mv -f "$3" "$4"; }
signal_stub() { echo "signal $1" >> "$T/log"; }
"""


def _uuid(index: int) -> str:
    return f"GPU-{index:08x}-1111-2222-3333-{index:012x}"


def _inventory(count: int = 8, mig: dict[int, str] | None = None) -> str:
    return "".join(f"{i}, {_uuid(i)}, {(mig or {}).get(i, '[N/A]')}\n" for i in range(count))


def _fake_nvidia(root: Path) -> None:
    """``nvidia-smi`` prints ``$T/smi`` and fails without it; ``timeout`` is not there on every development machine."""
    (root / "bin").mkdir()
    for name, body in {
        "nvidia-smi": '[ "$1" = --query-gpu=index,uuid,mig.mode.current ] && cat "$T/smi"',
        "timeout": 'shift 3\nexec "$@"',
    }.items():
        (root / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
        (root / "bin" / name).chmod(0o755)


@pytest.mark.parametrize(
    ("inventory", "indices", "status", "chosen"),
    [
        (_inventory(), "3,4", 0, [3, 4]),
        (_inventory(mig={3: "Disabled", 5: "Enabled"}), "3", 0, [3]),
        # A broken GPU that is not booked does not matter.
        (_inventory(3) + "3, [Unknown Error], [Unknown Error]\n", "1", 0, [1]),
        (_inventory(), "", 0, []),
        (_inventory(mig={4: "Enabled"}), "3,4", 69, None),
        (_inventory(3), "3", 70, None),
        ("3, [Unknown Error], [N/A]\n", "3", 70, None),
        (f"3, {_uuid(3)}, [Unknown Error]\n", "3", 70, None),
        (f"3, MIG-{_uuid(3)[4:]}, Disabled\n", "3", 70, None),
        (f"3, {_uuid(3)}, [N/A]\n3, {_uuid(4)}, [N/A]\n", "3", 70, None),
        (f"3, {_uuid(3)}, [N/A]\n4, {_uuid(3)}, [N/A]\n", "3,4", 70, None),
        ("", "3", 70, None),
        (None, "3", 70, None),
    ],
)
def test_booked_gpus_are_named_by_uuid_or_not_at_all(tmp_path, inventory, indices, status, chosen):
    """A device limit renumbers the visible GPUs from 0, so the host indices must never reach the session."""
    _fake_nvidia(tmp_path)
    if inventory is not None:
        (tmp_path / "smi").write_text(inventory)
    function = ACCESS_SCRIPT[ACCESS_SCRIPT.index("gpu_list=''") : ACCESS_SCRIPT.index("config_text() {")]
    result = subprocess.run(
        ["bash", "-c", f'set -eu\n{function}\nrc=0; select_gpus "$1" || rc=$?; echo "$rc:$visible"', "bash", indices],
        env={"T": str(tmp_path), "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=True,
    )
    got, names = result.stdout.strip().split(":", 1)
    assert int(got) == status
    if chosen is not None:
        assert names == ",".join(map(_uuid, chosen))


def test_a_failing_driver_is_asked_once_in_a_run(tmp_path):
    """A hanging ``nvidia-smi`` must not be waited for once per booking of one check."""
    _fake_nvidia(tmp_path)
    (tmp_path / "bin" / "nvidia-smi").write_text('#!/bin/sh\necho call >> "$T/calls"\nexit 1\n')
    function = ACCESS_SCRIPT[ACCESS_SCRIPT.index("gpu_list=''") : ACCESS_SCRIPT.index("config_text() {")]
    subprocess.run(
        ["bash", "-c", f"set -eu\n{function}\n! select_gpus 3\n! select_gpus 4"],
        env={"T": str(tmp_path), "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"},
        check=True,
    )
    assert (tmp_path / "calls").read_text() == "call\n"


def test_only_the_bound_account_and_booking_are_opened_and_closed(tmp_path):
    """The decisions of the script, with the system commands replaced; real logins are tested below."""
    ours, other = str(uuid4()), str(uuid4())
    key = "ssh-ed25519 AAAA"
    guest = tmp_path / "ssh"
    (guest / "conf.d").mkdir(parents=True)
    (guest / "sshd_config").write_text("Include /etc/ssh/sshd_config.d/*.conf\n")
    (tmp_path / "passwd").write_text("stranger:x:1001:1001::/home:/bin/bash\n")
    (tmp_path / "version").write_text("9.6")
    log = tmp_path / "log"
    _fake_nvidia(tmp_path)
    (tmp_path / "smi").write_text(_inventory(3))
    script = ACCESS_SCRIPT
    for old, new in {
        "state=/var/lib/afterglow-resident-access": "state=$T/state",
        "sshd_config=/etc/ssh/sshd_config\n": "sshd_config=$T/ssh/sshd_config\n",
        "config_dir=/etc/ssh/sshd_config.d": "config_dir=$T/ssh/conf.d",
        "keys=/etc/ssh/afterglow-resident-keys": "keys=$T/keys",
        # Never a real signal, even if the test runs as root.
        "timeout -s KILL 5 setpriv": 'signal_stub "$1"; : setpriv',
        "PATH=/usr/sbin:": "PATH=$T/bin:/usr/sbin:",
        # The made-up UIDs may belong to real programs of this computer.
        "if cat /proc/[0-9]*/status": "if cat /dev/null",
    }.items():
        assert script.count(old) == 1
        script = script.replace(old, new)

    dispatch = "case $action in\nresolve)"
    assert script.count(dispatch) == 1
    # A device limit that is applied anew locks the account until it holds; the grant opens it again.
    limit = 'reconcile_limit() { [ "$2" = off ] || usermod --lock --expiredate 1 -- "$user"; }\n'
    script = script.replace(dispatch, 'end_audit() { return "$4"; }\n' + limit + dispatch)

    def run(*arguments, stdin=""):
        log.write_text("")
        result = subprocess.run(
            ["bash", "-c", STUBS + script, "bash", *arguments],
            env={"T": str(tmp_path), "PATH": os.environ["PATH"]},
            input=stdin,
            capture_output=True,
            text=True,
        )
        return result.returncode, log.read_text().splitlines()

    alice_key = tmp_path / "keys" / "alice"
    grant = ("grant", "alice", ours, "20990101000000Z", "0,2")
    assert run("grant", "stranger", *grant[2:], stdin=key + "\n")[0] not in (0, 64, 65, 66, 75)
    assert run(*grant, stdin=key + "\n") == (0, ["expire=1 key=", "expire= key=yes"])
    assert alice_key.read_text() == f'expiry-time="20990101000000Z" {key}\n'
    config = guest / "conf.d" / "00-afterglow-resident-alice.conf"
    assert f"AuthorizedKeysFile {alice_key}\n" in config.read_text()
    names = f"{_uuid(0)},{_uuid(2)}"
    selection = f"    SetEnv CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES={names} NVIDIA_VISIBLE_DEVICES={names}\n"
    assert selection in config.read_text()
    state = log.parent / "state"
    # A leftover intent from an interrupted older grant cannot confer ownership.
    (state / "stranger.creating").touch()
    assert run("revoke", "stranger", ours) == (75, [])
    assert run("grant", "stranger", *grant[2:], stdin=key + "\n") == (67, [])
    assert not (state / "stranger.uid").exists()
    assert run(*grant, stdin=key + "\n") == (0, ["expire= key=yes"])
    assert run(*grant, stdin=f"{key}\nssh-ed25519 BBBB\n")[0] == 0
    assert alice_key.read_text().splitlines() == [
        f'expiry-time="20990101000000Z" {item}' for item in (key, "ssh-ed25519 BBBB")
    ]
    assert run(*grant, stdin="")[0] == 1
    (tmp_path / "keys").rename(tmp_path / "moved")
    (tmp_path / "keys").symlink_to(tmp_path / "moved")
    assert run(*grant, stdin=key + "\n") == (1, [])
    (tmp_path / "keys").unlink()
    (tmp_path / "moved").rename(tmp_path / "keys")
    (tmp_path / "version").write_text("8.9")
    assert run(*grant, stdin=key + "\n")[0] == 0
    assert alice_key.read_text() == f'expiry-time="local<20990101 00:00:00 UTC>" {key}\n'
    assert run("grant", "alice", other, *grant[3:], stdin=key + "\n")[0] == 68
    assert run("revoke", "alice", other) == (0, [])
    passwd = log.parent / "passwd"
    valid_passwd = passwd.read_text()
    alice_uid = (state / "alice.uid").read_text().strip()
    passwd.write_text(valid_passwd + f"alias:x:{alice_uid}:1001::/home:/bin/bash\n")
    assert run("revoke", "alice", ours) == (75, [])
    passwd.write_text(valid_passwd.replace(f"alice:x:{alice_uid}:", "alice:x:2222:"))
    assert run("revoke", "alice", ours) == (75, [])
    passwd.write_text(valid_passwd)
    assert run(*grant, stdin=key + "\n") == (0, ["expire= key=yes"])
    assert run("sync", f"active:alice:{ours}") == (0, [])
    assert run("sync", f"held:alice:{ours}") == run("sync") == (0, [])
    assert run("sync", f"active:alice:{ours}", f"active:bob:{other}") == (65, [])

    # A booking opened by an earlier release, with host indices: the check asks for a grant, which replaces them.
    current = f"active:alice:{ours}:off:0,2"
    assert run("sync", current) == (0, [])
    written = config.read_text()
    config.write_text(written.replace(names, "0,2"))
    assert run("sync", current) == (65, [])
    # Without a UUID nothing is replaced and the open booking stays open.
    (tmp_path / "smi").write_text(_inventory(3, mig={2: "Enabled"}))
    assert run(*grant, stdin=key + "\n") == (69, [])
    # A new device limit at the same time must not leave the open booking locked.
    assert run(*grant, "0,2", stdin=key + "\n") == (69, ["expire=1 key=yes", "expire= key=yes"])
    assert alice_key.exists()
    (tmp_path / "smi").unlink()
    assert run("sync", current) == (65, [])
    assert run(*grant, stdin=key + "\n") == (70, [])
    assert alice_key.exists() and "CUDA_VISIBLE_DEVICES=0,2 " in config.read_text()
    # The whole server needs no names, and works without nvidia-smi.
    assert run("sync", f"active:alice:{ours}:off:all") == (65, [])
    (tmp_path / "smi").write_text(_inventory(3))
    assert run(*grant, stdin=key + "\n")[0] == 0
    assert config.read_text() == written
    assert run("sync", current) == (0, [])
    # A new booking does not open with a selection that cannot be made.
    bob = ("grant", "bob", other, "20990101000000Z", "3")
    assert run(*bob, stdin=key + "\n")[0] == 70
    assert run(*bob, "3", stdin=key + "\n")[1][-1] == "expire=1 key="
    assert not (tmp_path / "keys" / "bob").exists()
    assert not (guest / "conf.d" / "00-afterglow-resident-bob.conf").exists()
    assert run("revoke", "bob", other)[0] == 0
    # An extension only moves the time in the key file, and only to later.
    (tmp_path / "version").write_text("9.6")
    extend = ("extend", "alice", ours)
    assert run(*extend, "20990102000000Z", stdin=key + "\n") == (0, [])
    assert alice_key.read_text() == f'expiry-time="20990102000000Z" {key}\n'
    assert run(*extend, "20990101000000Z", stdin=key + "\n") == (0, [])
    assert run(*grant, stdin=key + "\n")[0] == 0
    assert alice_key.read_text() == f'expiry-time="20990102000000Z" {key}\n'
    assert run("extend", "alice", other, "20990103000000Z", stdin=key + "\n") == (65, [])
    assert run("extend", "bob", other, "20990103000000Z", stdin=key + "\n") == (65, [])
    assert run(*extend, "tomorrow", stdin=key + "\n") == run(*extend, "20990103000000Z") == (1, [])
    assert alice_key.read_text() == f'expiry-time="20990102000000Z" {key}\n'
    assert alice_key.exists()

    # A configuration that sshd refuses: closed all the same, and withdrawn once it can be verified.
    (tmp_path / "sshd-broken").touch()
    before = config.read_text()
    code, events = run("revoke", "alice", ours)
    assert code == 66 and events[0].startswith("expire=1") and events[1:] == ["signal KILL"] * len(events[1:])
    assert not alice_key.exists() and config.read_text() == before
    (tmp_path / "sshd-broken").unlink()
    assert run("revoke", "alice", ours)[0] == 0
    assert "SetEnv" not in config.read_text() and "AuthorizedKeysFile" in config.read_text()
    assert run("sync") == (0, [])
    assert not (tmp_path / "expired-stranger").exists()

    # Resolve under the same lock as access; never adopt a UID just because a name matches.
    digest = "a" * 64
    alternate = "stranger_aaaaaaaa"
    assert run("resolve", "stranger", alternate, digest, "", "admin") == (0, [])
    assert (tmp_path / "state" / f"{alternate}.owner").read_text().strip() == digest
    assert not (tmp_path / "state" / "stranger.uid").exists()
    assert run("resolve", "stranger", alternate, "b" * 64, "", "admin") == (67, [])
    assert run("resolve", "stranger", alternate, digest, "", "admin") == (0, [])
    passwd = tmp_path / "passwd"
    passwd.write_text("".join(line for line in passwd.read_text().splitlines(True) if not line.startswith("stranger:")))
    assert run("resolve", "stranger", alternate, digest, "", "admin") == (0, [])
    assert "stranger:" not in passwd.read_text()


@pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") != "1" or not shutil.which("docker"),
    reason="set AFTERGLOW_TEST_GUEST_DOCKER=1 to run a throwaway systemd container",
)
@pytest.mark.parametrize("release", ["22.04", "24.04"])
def test_script_with_real_logins(tmp_path, release):
    (tmp_path / "access.sh").write_text(ACCESS_SCRIPT.replace("/proc/driver/nvidia/gpus", "/w/nvidia-gpus"))
    shutil.copy(GUEST / "resident_ssh_access.sh", tmp_path / "harness.sh")
    name = f"tarsus-resident-access-{uuid4().hex[:12]}"

    def docker(*arguments, check=True, timeout=900):
        return subprocess.run(["docker", *arguments], check=check, capture_output=True, text=True, timeout=timeout)

    dockerfile = GUEST / "resident_ssh_access.Dockerfile"
    build = ("build", "-q", "--build-arg", f"RELEASE={release}", "--label", "purpose=AgentOS test", "-t", name)
    docker(*build, "-f", str(dockerfile), str(tmp_path))
    try:
        docker(
            *(
                "run",
                "-d",
                "--name",
                name,
                "--label",
                "purpose=AgentOS test",
                "--network",
                "none",
                "--cgroupns",
                "private",
                "--cap-add",
                "SYS_ADMIN",
                # As root on a real guest: read which devices other accounts hold open.
                "--cap-add",
                "SYS_PTRACE",
            ),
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
