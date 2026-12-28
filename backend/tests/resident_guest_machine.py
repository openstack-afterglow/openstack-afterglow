"""A throwaway machine with real systemd and sshd that looks like the bare-metal server from production.

Ubuntu, eleven people, five services that must never stop, ``Match User`` blocks, a cloud-init file that only root may
read, other sudo rules, and an ``agm_`` account that somebody made before and that also has another person's key.
"""

import os
import shutil
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import pytest

GUEST = Path(__file__).parent / "guest"
LABEL = "agentos.test=resident cleanup test of Afterglow, safe to remove"
BASES = ("ubuntu:22.04", "ubuntu:24.04")
needs_docker = pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") != "1" or not shutil.which("docker"),
    reason="set AFTERGLOW_TEST_GUEST_DOCKER=1 to run a throwaway systemd container",
)
PEOPLE = [f"person{number}" for number in range(1, 12)]

MACHINE = r"""
cd /w
echo "127.0.0.1 $(hostname)" >> /etc/hosts
for key in manager colleague people stranger alice bob new; do
    [ -f $key ] || ssh-keygen -q -t ed25519 -N '' -C '' -f $key
done
userdel -r ubuntu 2>/dev/null
for n in $(seq 11); do
    useradd --create-home --shell /bin/bash person$n
    install -d -m 700 -o person$n -g person$n /home/person$n/.ssh
    install -m 600 -o person$n -g person$n people.pub /home/person$n/.ssh/authorized_keys
    echo "work of person$n" > /home/person$n/work
done
echo 'person1 ALL=(ALL:ALL) NOPASSWD:ALL' > /etc/sudoers.d/person1
echo '%operators ALL=(ALL) /usr/bin/systemctl status *' > /etc/sudoers.d/10-operators
chmod 440 /etc/sudoers.d/*
printf 'PasswordAuthentication yes\n' > /etc/ssh/sshd_config.d/50-cloud-init.conf
chmod 600 /etc/ssh/sshd_config.d/50-cloud-init.conf
cat >> /etc/ssh/sshd_config <<'E'

Match User person2
    X11Forwarding no
    PasswordAuthentication no
Match User person3,person4
    AllowTcpForwarding no
E
for n in $(seq 5); do
    printf '[Service]\nExecStart=/bin/sleep infinity\nRestart=no\n[Install]\nWantedBy=multi-user.target\n' \
        > /etc/systemd/system/workload$n.service
done
systemctl daemon-reload
systemctl enable --now workload{1..5}.service 2>/dev/null
systemctl restart ssh.service
"""

# Everything that has to be the same afterwards. Not: the copies that the account tools make of the previous state,
# what docker writes at every start, and .cache, where PAM notes for every login that it showed its message.
SNAPSHOT = r"""
cd /
find /etc -xdev \( -name 'passwd-' -o -name 'group-' -o -name 'shadow-' -o -name 'gshadow-' -o -name 'subuid-' \
    -o -name 'subgid-' -o -name '.pwd.lock' -o -name mtab -o -name hosts \) -prune -o -printf '%p %y %m %U %G %l\n' | sort
find /etc -xdev -type f ! -name '*-' ! -name .pwd.lock ! -path /etc/hosts -exec sha256sum {} + | sort -k 2
getent passwd; getent group; getent shadow | cut -d: -f1,2,8
for user in $(getent passwd | cut -d: -f1); do echo "# $user"; sshd -T -C "user=$user,host=h,addr=192.0.2.7"; done | sha256sum
find /home /mnt /var/lib/afterglow* -xdev ! -path '*/.cache*' -printf '%p %y %m %U %G\n' 2>/dev/null | sort
find /home -xdev -type f ! -path '*/.cache*' -exec sha256sum {} + | sort -k 2
systemctl show -p MainPID workload{1..5}.service
visudo -c 2>&1
nft list tables
apt-mark showhold
"""


def docker(*arguments, check=True, timeout=900, stdin=None):
    return subprocess.run(
        ["docker", *arguments], check=check, capture_output=True, text=True, timeout=timeout, input=stdin
    )


class Machine:
    def __init__(self, base: str, context: Path):
        self.name = f"tarsus-cleanup-{uuid4().hex[:8]}"
        image = f"tarsus-cleanup-{base.replace(':', '-')}"
        docker(
            "build", "-q", "-t", image, "--label", LABEL, "--build-arg", f"BASE={base}",
            "-f", str(GUEST / "resident_cleanup.Dockerfile"), str(context),
        )  # fmt: skip
        docker(
            "run", "-d", "--name", self.name, "--label", LABEL, "--cgroupns=private", "--cap-add", "SYS_ADMIN",
            "--cap-add", "NET_ADMIN", "--cap-add", "SYS_PTRACE", "--security-opt", "apparmor=unconfined", "--security-opt", "seccomp=unconfined",
            "--tmpfs", "/run", "--tmpfs", "/run/lock", "-p", "127.0.0.1::22", image,
        )  # fmt: skip
        self.booted()

    def booted(self):
        for _ in range(120):
            state = docker("exec", self.name, "systemctl", "is-system-running", check=False).stdout.strip()
            if state in {"running", "degraded"}:
                return
            time.sleep(0.5)
        raise RuntimeError("the machine does not start")

    @property
    def port(self) -> int:
        return int(docker("port", self.name, "22/tcp").stdout.split()[0].rsplit(":", 1)[1])

    def shell(self, script: str, *, check=True) -> str:
        done = docker("exec", "-i", self.name, "bash", "-s", stdin="set -u\n" + script, check=False)
        if check and done.returncode:
            raise AssertionError(f"exit {done.returncode}\n{done.stdout[-3000:]}\n{done.stderr[-3000:]}")
        return done.stdout

    def public(self, key: str) -> str:
        return " ".join(self.shell(f"cat /w/{key}.pub").split()[:2])

    def ssh(self, user: str, key: str, command: str, *, stdin: str | None = None) -> subprocess.CompletedProcess:
        """A real login through sshd, as Afterglow or a person makes it."""
        options = "-F none -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null"
        options += " -o LogLevel=ERROR -o ConnectTimeout=5 -o IdentitiesOnly=yes"
        return docker(
            "exec", "-i", self.name, "ssh", *options.split(), "-i", f"/w/{key}", f"{user}@127.0.0.1", command,
            check=False, stdin=stdin or "",
        )  # fmt: skip

    def works(self, user: str, key: str) -> bool:
        return self.ssh(user, key, "true").returncode == 0

    def restart(self):
        """The power goes away and comes back."""
        docker("kill", self.name)
        docker("start", self.name)
        self.booted()

    def remove(self):
        docker("rm", "-f", "-v", self.name, check=False)


@pytest.fixture(params=BASES)
def machine(request, tmp_path):
    built = Machine(request.param, tmp_path)
    try:
        built.shell(MACHINE)
        yield built
    finally:
        built.remove()
