"""Package work in a resident guest: the reply parser, and the scripts in real containers with systemd and apt.

The container part needs Docker and is opt-in, because it builds images from the distribution archives:
``AFTERGLOW_TEST_PACKAGE_IMAGES="ubuntu:22.04 ubuntu:24.04 ubuntu:24.04+gawk" pytest tests/test_gpu_resident_package_guest.py``
"""

import os
import re
import shutil
import subprocess
import time
from uuid import uuid4

import pytest

from app.services import gpu_resident_package_guest as guest

IMAGES = os.environ.get("AFTERGLOW_TEST_PACKAGE_IMAGES", "").split()
LABEL = ("--label", "description=AgentOS test of Afterglow resident packages")


@pytest.mark.parametrize(
    "name",
    [
        "htop",
        "g++",
        "libstdc++6",
        "python3.11",
        "libc6:i386",
        "libc6:arm64=2.39-0ubuntu8~x",
        "htop=3.0.5-7build2",
        "vim=2:9.1.0016-1ubuntu7.3",
        "libc6:amd64=2.39-0ubuntu8~x",
    ],
)
def test_accepts_debian_names(name):
    assert guest.valid_spec(name)
    assert f"install {name}\n" in guest.request_text({"packages": [name]}, [])


@pytest.mark.parametrize(
    "name",
    [
        "",
        "a",
        "-y",
        "--allow-downgrades",
        "htop-",
        "./x.deb",
        "x.deb",
        "/tmp/x",
        "https://example.org/x.deb",
        "htop/jammy",
        "htop;reboot",
        "$(reboot)",
        "`id`",
        "htop vim",
        "htop\nremove libc6",
        "htop\n",
        "Htop",
        "lib*",
        "lib.?",
        "^task",
        "task^",
        "?installed",
        "htop=",
        "htop=-1",
        "htop=1/2",
        "htop:",
        "htop:a b",
        "hťop",
        "x" * 101,
    ],
)
def test_refuses_everything_that_is_not_one_package(name):
    assert not guest.valid_spec(name)
    with pytest.raises(ValueError):
        guest.request_text({"packages": [name]}, [])


@pytest.mark.parametrize(
    "name",
    [
        "linux-image-6.8.0-50-generic",
        "linux-generic",
        "linux-generic-hwe-22.04",
        "linux-headers-6.8.0-50",
        "linux-modules-nvidia-550-generic",
        "linux-aws",
        "nvidia-driver-550-server",
        "libnvidia-compute-550",
        "xserver-xorg-video-nvidia-550",
        "nvidia-fabricmanager-550",
        "nvidia-container-toolkit",
        "dgx-release:arm64",
        "dgx-spark-config",
        "libnvidia-container1",
        "cuda",
        "cuda-toolkit-12-4",
        "libcudnn-cuda-12",
        "libcublas12",
        "libnccl2",
        "datacenter-gpu-manager",
    ],
)
def test_protects_the_gpu_stack(name):
    assert guest.protected(name)


@pytest.mark.parametrize(
    "name", ["linux-libc-dev", "linux-firmware", "linux-base", "libcurl4", "libcups2", "libnl-3-200", "openssl"]
)
def test_does_not_protect_ordinary_packages(name):
    assert not guest.protected(name)


REPLY = b"packages 1\nos ubuntu 22.04\nkernel 5.15.0-1-generic\n"


def test_parses_a_finished_run():
    phase, report, log = guest.parse(
        REPLY
        + b"outcome partial\ncode download_failed\nstep upgrade done -\nstep install failed download_failed\n"
        + b"warning refresh_incomplete\nchanged upgraded openssl 3.0.2-0 3.0.2-1\n"
        + b"pending nvidia-driver-550 550.1 550.2 550.2 protected\npending vim 1 2 - -\n"
        + b"gpu mismatch 550.1 550.2 0\nreboot 1\nphase done\nlog\nphase queued\n<b>x</b>\n"
    )
    assert (phase, report["outcome"], report["code"]) == ("done", "partial", "download_failed")
    assert report["totals"] == {"pending": 2, "security": 1, "held": 1, "changed": 1}
    assert report["gpu"] == {"state": "mismatch", "kernel_version": "550.1", "library_version": "550.2", "devices": 0}
    assert report["reboot_required"] is True
    assert report["pending"][0]["hold"] == "protected"
    assert log == "phase queued\n<b>x</b>\n"


@pytest.mark.parametrize(
    "tail",
    [
        b"",
        b"phase done\n",
        b"phase nonsense\n",
        b"outcome succeeded\nphase upgrade\n",
        b"phase upgrade\nchanged upgraded <script> 1 2\n",
        b"phase upgrade\nanything else\n",
        b"phase upgrade\ncode Permission denied for bob\n",
        b"phase upgrade\n\xff\n",
        b"outcome succeeded\nphase done\ngpu ok 1;x 2 3\n",
    ],
)
def test_refuses_replies_outside_of_the_protocol(tail):
    with pytest.raises(guest.GuestReplyInvalid):
        guest.parse(REPLY + tail)
    with pytest.raises(guest.GuestReplyInvalid):
        guest.parse(b"Welcome!\n" + REPLY + b"phase upgrade\n")


def test_report_rows_are_bounded_but_counted():
    rows = b"".join(b"changed installed pkg%d - 1\n" % n for n in range(1500))
    _, report, _ = guest.parse(REPLY + b"outcome succeeded\nphase done\n" + rows)
    assert (len(report["changed"]), report["totals"]["changed"]) == (guest.MAX_ROWS, 1500)


def test_log_has_no_control_characters_or_logins():
    raw = (
        b"a\x1b[31mred\x1b[0m\x07\x00 \x1b]0;title\x07b\rc\r\n\xff "
        + "\u202eevil\u2066 \U0001f600 한국어\n".encode()
        + b"Err https://user:hunter2x@repo.example/x\n"
    )
    text = guest.clean_log(raw)
    assert text == "ared b\nc\n\ufffd evil \ufffd 한국어\nErr https://***@repo.example/x\n"
    assert len(guest.clean_log(b"x" * 100_000)) == guest.MAX_LOG


def test_awk_variables_are_not_words_that_gnu_awk_reserves():
    reserved = {"include", "load", "namespace", "func", "function", "switch", "case", "default", "BEGINFILE", "ENDFILE"}
    for script in (guest.GUARD, guest.JOB):
        assert not reserved & set(re.findall(r"-v ([A-Za-z_]+)=", script))


def test_names_never_reach_the_command_line():
    command = guest.command(str(uuid4()), "run", cancel=False, started=False)
    assert command.startswith("sudo -n /bin/bash -c ")
    assert len(command) < 100_000  # One argument of the guest's login shell; Linux allows 128 KiB.
    for script in (guest.SYNC, guest.JOB, guest.GUARD):
        assert "@NAME@" not in script and "@PROTECTED@" not in script and "@LOG@" not in script
        checked = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True)
        assert checked.returncode == 0, checked.stderr


# --- real guests --------------------------------------------------------------

SETUP = r"""
set -eu
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q --no-install-recommends systemd systemd-sysv dbus dpkg-dev python3 procps sudo ca-certificates
rm -f /lib/systemd/system/multi-user.target.wants/*
systemctl mask apt-daily.timer apt-daily-upgrade.timer systemd-logind.service getty.target >/dev/null
"""

# A small archive of our own, for the cases a real archive cannot give on demand.
REPOSITORY = r"""
set -eu
rm -rf /repo; mkdir -p /repo/main /repo/security
pkg() { # directory name version control-lines postinst conffile
    d=$(mktemp -d); mkdir -p "$d/DEBIAN" "$d/etc/ag" "$d/usr/share/ag"; chmod 755 "$d"
    printf 'Package: %s\nVersion: %s\nArchitecture: all\nMaintainer: t <t@example.org>\nDescription: test\n%s' \
        "$2" "$3" "$4" >"$d/DEBIAN/control"
    echo "$3" >"$d/usr/share/ag/$2"
    if [ -n "$6" ]; then echo "$6" >"$d/etc/ag/$2.conf"; echo "/etc/ag/$2.conf" >"$d/DEBIAN/conffiles"; fi
    if [ -n "$5" ]; then printf '#!/bin/sh\n%s\n' "$5" >"$d/DEBIAN/postinst"; chmod 755 "$d/DEBIAN/postinst"; fi
    dpkg-deb --build --root-owner-group "$d" "/repo/$1/$2_$3_all.deb" >/dev/null
    rm -rf "$d"
}
pkg main ag-app 1.0 '' '' 'version one'
pkg main ag-lib 1.0 '' '' ''
pkg main ag-old 1.0 '' '' ''
pkg main nvidia-ag-driver 550.1 '' '' ''
pkg main linux-image-ag 1.0 '' '' ''
dpkg -i /repo/main/*.deb >/dev/null
pkg main ag-app 2.0 '' '' 'version two'
pkg main ag-lib 3.0 '' '' ''
pkg security ag-lib 2.0 '' '' ''
pkg main nvidia-ag-driver 550.2 '' '' ''
pkg main nvidia-ag-extra 550.1 '' '' ''
pkg security linux-image-ag 2.0 '' '' ''
pkg main ag-new 1.0 '' '' ''
pkg main ag-replacer 1.0 'Conflicts: ag-old
' '' ''
pkg main ag-wants-gpu 1.0 'Depends: nvidia-ag-extra
' '' ''
pkg main ag-slow 1.0 '' 'touch /tmp/slow-started; sleep 15; touch /tmp/slow-finished' ''
pkg main ag-broken 1.0 '' 'exit 1' ''
arch=$(dpkg --print-architecture)
for s in main security; do
    suite=stable; if [ $s = security ]; then suite=stable-security; fi
    cd /repo/$s
    mkdir -p dists/$suite/main/binary-$arch
    dpkg-scanpackages -m . >dists/$suite/main/binary-$arch/Packages 2>/dev/null
    cd dists/$suite
    f=main/binary-$arch/Packages
    printf 'Origin: ag\nSuite: %s\nCodename: %s\nArchitectures: %s\nComponents: main\nSHA256:\n %s %s %s\n' \
        $suite $suite $arch "$(sha256sum <$f | cut -d' ' -f1)" "$(stat -c %s $f)" "$f" >Release
done
rm -rf /etc/apt/sources.list /etc/apt/sources.list.d/*
echo 'deb [trusted=yes] file:/repo/main stable main' >/etc/apt/sources.list.d/ag.list
echo 'deb [trusted=yes] file:/repo/security stable-security main' >>/etc/apt/sources.list.d/ag.list
"""

CLEAN = (
    "dpkg --purge --force-all $(dpkg-query -W -f '${Package}\\n' 'ag-*' 'nvidia-ag-*' linux-image-ag 2>/dev/null)"
    " >/dev/null 2>&1; "
)


class Guest:
    def __init__(self, image):
        self.name = f"tarsus-packages-{uuid4().hex[:12]}"
        # "ubuntu:24.04+gawk" is the image with GNU awk, which reserves words that mawk accepts as variables.
        image, _, extra = image.partition("+")
        base = f"tarsus-packages-base:{image.replace(':', '-').replace('/', '-')}{'-' + extra if extra else ''}"
        if subprocess.run(["docker", "image", "inspect", base], capture_output=True).returncode:
            build = f"{self.name}-build"
            setup = SETUP.replace("apt-get install -y -q", f"apt-get install -y -q {extra}", 1)
            subprocess.run(["docker", "run", "--name", build, *LABEL, image, "bash", "-c", setup], check=True)
            subprocess.run(["docker", "commit", build, base], check=True, capture_output=True)
            subprocess.run(["docker", "rm", build], check=True, capture_output=True)
        subprocess.run(
            ["docker", "run", "-d", "--name", self.name, *LABEL, "--privileged", "--cgroupns=private"]
            + ["--tmpfs", "/run", "--tmpfs", "/run/lock", "-e", "container=docker", base, "/sbin/init"],
            check=True,
            capture_output=True,
        )
        for _ in range(60):
            if self.run("systemctl is-system-running", check=False).stdout.strip() in {"running", "degraded"}:
                break
            time.sleep(0.5)
        else:
            self.close()
            pytest.fail("systemd did not start in the container")

    def run(self, command, *, stdin="", check=True):
        result = subprocess.run(
            ["docker", "exec", "-i", self.name, "/bin/bash", "-c", command], input=stdin.encode(), capture_output=True
        )
        result.stdout, result.stderr = result.stdout.decode("utf-8", "replace"), result.stderr.decode()
        if check and result.returncode:
            raise AssertionError(f"{command[-300:]}: {result.returncode}\n{result.stdout}\n{result.stderr}")
        return result

    def sync(self, operation, kind="run", *, cancel=False, started=False, removals=(), lock_wait=None, **request):
        """Exactly what the management SSH would execute."""
        text = guest.request_text(request, list(removals))
        if lock_wait is not None:
            text += f"lock_wait {lock_wait}\n"
        result = self.run(guest.command(operation, kind, cancel=cancel, started=started), stdin=text)
        return guest.parse(result.stdout.encode())

    def wait(self, operation, kind="run", *, timeout=240, **request):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            phase, report, log = self.sync(operation, kind, **request)
            if phase == "done":
                return report, log
            time.sleep(0.5)
        pytest.fail(f"still {phase}\n{log}")

    def perform(self, kind="run", **request):
        report, self.log = self.wait(str(uuid4()), kind, **request)
        return report

    def begin_slow(self, operation):
        for _ in range(200):
            self.sync(operation, packages=["ag-slow"])
            if self.run("test -e /tmp/slow-started", check=False).returncode == 0:
                return
            time.sleep(0.2)
        pytest.fail("the slow package was not installed")

    def version(self, name):
        status = self.run(f"dpkg-query -W -f '${{db:Status-Status}} ${{Version}}' {name}", check=False).stdout
        return status.removeprefix("installed ") if status.startswith("installed ") else None

    def close(self):
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True)


@pytest.fixture(scope="module", params=IMAGES or ["none"])
def machine(request):
    if not IMAGES or not shutil.which("docker"):
        pytest.skip("AFTERGLOW_TEST_PACKAGE_IMAGES and Docker are required for real guests")
    created = Guest(request.param)
    created.run("cp -a /etc/apt /root/apt-before")
    yield created
    created.close()


@pytest.fixture
def box(machine):
    """The small archive, with every test package back at its first version."""
    machine.run(
        "pkill -f '[l]ock-frontend';"
        "while systemctl list-units --plain --no-legend 'afterglow-resident-packages-*' | grep -q .; do sleep 1; done;"
        "rm -f /usr/bin/nvidia-smi /run/reboot-required /tmp/slow-* /var/lib/dpkg/updates/[0-9]*;"
        "apt-mark unhold $(apt-mark showhold) >/dev/null 2>&1; " + CLEAN + "rm -rf /etc/ag"
    )
    machine.run(REPOSITORY)
    return machine


def rows(report, key="changed"):
    return {(row["action"], row["name"]): (row["old"], row["new"]) for row in report[key]}


def test_check_reports_without_changing_anything(box):
    before = box.run("dpkg-query -W; apt-mark showhold").stdout
    report = box.perform("check", update="all", packages=["ag-new"])
    assert report["outcome"] == "succeeded", box.log
    assert report["os"]["id"] in {"ubuntu", "debian"}
    pending = {row["name"]: row for row in report["pending"]}
    assert pending["ag-app"] == {"name": "ag-app", "old": "1.0", "new": "2.0", "security": False, "hold": None}
    # Fixed by 2.0 in the security archive although the newest version comes from elsewhere.
    assert pending["ag-lib"]["security"] and pending["ag-lib"]["new"] == "3.0"
    assert pending["nvidia-ag-driver"]["hold"] == "protected"
    assert pending["linux-image-ag"]["hold"] == "protected" and pending["linux-image-ag"]["security"]
    assert report["totals"] == {"pending": 4, "security": 2, "held": 2, "changed": 0}
    assert rows(report, "plan") == {
        ("upgrade", "ag-app"): ("1.0", "2.0"),
        ("upgrade", "ag-lib"): ("1.0", "3.0"),
        ("install", "ag-new"): (None, "1.0"),
    }
    assert report["gpu"]["state"] == "absent"
    assert box.run("dpkg-query -W; apt-mark showhold").stdout == before


def test_updates_and_installs_in_one_operation_and_holds_the_gpu_stack(box):
    box.run("echo 'edited by hand' >/etc/ag/ag-app.conf; apt-mark hold ag-old")
    report = box.perform(update="all", packages=["ag-new=1.0"])
    assert report["outcome"] == "succeeded", box.log
    assert rows(report) == {
        ("upgraded", "ag-app"): ("1.0", "2.0"),
        ("upgraded", "ag-lib"): ("1.0", "3.0"),
        ("installed", "ag-new"): (None, "1.0"),
    }
    assert {row["name"]: row["hold"] for row in report["pending"]} == {
        "nvidia-ag-driver": "protected",
        "linux-image-ag": "protected",
    }
    assert box.run("cat /etc/ag/ag-app.conf").stdout == "edited by hand\n"
    assert box.version("nvidia-ag-driver") == "550.1"
    # Only the administrator's own hold is left.
    assert box.run("apt-mark showhold").stdout.split() == ["ag-old"]
    # The state is only readable by root, also the log that maintainer scripts write to.
    assert box.run("stat -c '%a %U' /var/lib/afterglow-resident-packages").stdout.strip() == "700 root"


def test_security_only_takes_the_security_versions(box):
    report = box.perform(update="security")
    assert report["outcome"] == "succeeded", box.log
    assert rows(report) == {("upgraded", "ag-lib"): ("1.0", "2.0")}
    assert box.version("linux-image-ag") == "1.0"


def test_gpu_packages_are_changed_only_when_included(box):
    report = box.perform(update="all", include_gpu=True)
    assert report["outcome"] == "succeeded", box.log
    assert box.version("nvidia-ag-driver") == "550.2" and box.version("linux-image-ag") == "2.0"
    assert report["pending"] == []


def test_refuses_protected_and_unknown_names(box):
    report = box.perform(packages=["nvidia-ag-extra"])
    assert (report["outcome"], report["code"], report["blocked"]) == (
        "failed",
        "protected_package",
        ["nvidia-ag-extra"],
    )
    report = box.perform(packages=["ag-wants-gpu"])
    assert (report["code"], report["blocked"]) == ("protected_dependency", ["nvidia-ag-extra"]), box.log
    # apt would take "ag.new" as a regular expression.
    report = box.perform(packages=["ag.new", "ag-new"])
    assert (report["outcome"], report["code"], report["unknown"]) == ("failed", "package_unknown", ["ag.new"])
    assert report["changed"] == [] and box.version("ag-new") is None
    assert box.perform(packages=["ag-new=9.9"])["code"] == "version_unknown"
    report = box.perform(packages=["ag-app=1.0"], update="all")
    assert (report["outcome"], report["code"]) == ("partial", "downgrade"), box.log


def test_raw_requests_are_validated_in_the_guest_again(box):
    for line in ("install --reinstall", "install ag-new;reboot", "install ./x.deb", "update all now", "shell id"):
        operation = str(uuid4())
        box.run(guest.command(operation, "run", cancel=False, started=False), stdin=line + "\n")
        report, _ = box.wait(operation)
        assert (report["outcome"], report["code"]) == ("failed", "request_invalid"), line


def test_removes_only_what_was_agreed(box):
    report = box.perform("check", packages=["ag-replacer"])
    assert report["removals"] == [{"step": "install", "name": "ag-old"}]
    report = box.perform(packages=["ag-replacer"])
    assert (report["outcome"], report["code"]) == ("failed", "removal_required")
    assert box.version("ag-old") == "1.0"
    report = box.perform(packages=["ag-replacer"], removals=["ag-lib"])
    assert report["code"] == "removal_required" and box.version("ag-old") == "1.0"
    report = box.perform(packages=["ag-replacer"], removals=["ag-old"])
    assert report["outcome"] == "succeeded", box.log
    assert rows(report)[("removed", "ag-old")] == ("1.0", None)


def test_the_guard_stops_dpkg_itself(box):
    """Even if the plan were wrong, dpkg does not start."""
    box.run(
        "mkdir -p /tmp/guard; echo 0 >/tmp/guard/include; echo ag-lib >/tmp/guard/agreed; cat >/tmp/guard/guard;"
        "chmod 700 /tmp/guard/guard; apt-get update -q",
        stdin=guest.GUARD,
    )
    apt = (
        "apt-get -y -o DPkg::Pre-Install-Pkgs::=/tmp/guard/guard -o DPkg::Tools::Options::/tmp/guard/guard::Version=3 "
    )
    refused = box.run(apt + "install ag-replacer", check=False)
    assert refused.returncode and "removal not agreed: ag-old" in refused.stderr
    refused = box.run(apt + "install nvidia-ag-driver", check=False)
    assert refused.returncode and "protected package: nvidia-ag-driver" in refused.stderr
    assert box.version("ag-old") == "1.0" and box.version("nvidia-ag-driver") == "550.1"
    assert box.run("cat /tmp/guard/ours", check=False).stdout == "", "a refused change is not noted"
    box.run(apt + "install ag-new")
    assert "ag-new -\n" in box.run("cat /tmp/guard/ours").stdout


LOCK = """python3 -c 'import fcntl, time
f = open("/var/lib/dpkg/lock-frontend", "w"); fcntl.lockf(f, fcntl.LOCK_EX); time.sleep({})'"""


def test_waits_for_the_package_lock_for_a_bounded_time(box):
    subprocess.run(["docker", "exec", "-d", box.name, "bash", "-c", LOCK.format(12)], check=True)
    time.sleep(1)
    operation, phases = str(uuid4()), set()
    for _ in range(400):
        phase, report, log = box.sync(operation, packages=["ag-new"])
        phases.add(phase)
        if phase == "done":
            break
        time.sleep(0.2)
    assert "waiting_lock" in phases and report["outcome"] == "succeeded", log
    subprocess.run(["docker", "exec", "-d", box.name, "bash", "-c", LOCK.format(25)], check=True)
    time.sleep(1)
    report = box.perform(update="all", lock_wait=5)
    assert (report["outcome"], report["code"], report["changed"]) == ("failed", "locked", [])
    assert box.run("apt-mark showhold").stdout == "", "the temporary holds must not outlive the operation"


OTHER_PROGRAM = """python3 -c 'import fcntl, os, subprocess, time
f = open("/var/lib/dpkg/lock-frontend", "w"); fcntl.lockf(f, fcntl.LOCK_EX); time.sleep(6)
subprocess.run(["dpkg", "-r", "ag-old"], check=True, env=dict(os.environ, DPKG_FRONTEND_LOCKED="1"))
time.sleep({})'"""


def test_changes_of_other_programs_are_not_reported_as_its_own(box):
    """unattended-upgrades holds the lock and changes packages while the operation waits."""
    subprocess.run(["docker", "exec", "-d", box.name, "bash", "-c", OTHER_PROGRAM.format(30)], check=True)
    time.sleep(1)
    report = box.perform(update="all", lock_wait=10)
    assert box.version("ag-old") is None, "the other program did its change while the operation waited"
    assert (report["outcome"], report["code"], report["changed"]) == ("failed", "locked", [])
    report = box.perform(packages=["ag-new"])
    assert report["outcome"] == "succeeded", box.log
    assert {name for _, name in rows(report)} >= {"ag-new"} and ("removed", "ag-old") not in rows(report)


def test_an_operation_runs_once_and_a_cancellation_lets_dpkg_finish(box):
    operation = str(uuid4())
    box.begin_slow(operation)
    phase, _, _ = box.sync(operation, packages=["ag-slow"], cancel=True, started=True)
    assert phase == "install"
    # Another operation does not start next to it.
    assert box.sync(str(uuid4()), packages=["ag-new"])[0] == "queued"
    report, log = box.wait(operation, packages=["ag-slow"], started=True)
    assert box.run("test -e /tmp/slow-finished", check=False).returncode == 0, "dpkg was interrupted"
    assert report["outcome"] == "succeeded" and rows(report) == {("installed", "ag-slow"): (None, "1.0")}, log
    # Starting it again only shows the same result.
    box.run("dpkg --purge ag-slow; rm /tmp/slow-*")
    assert box.sync(operation, packages=["ag-slow"])[1] == report
    time.sleep(2)
    assert box.version("ag-slow") is None


def test_stopping_the_unit_lets_dpkg_finish(box):
    """What a shutdown of the guest does to the unit."""
    operation = str(uuid4())
    box.begin_slow(operation)
    box.run(f"systemctl stop afterglow-resident-packages-{operation}")
    report, _ = box.wait(operation, packages=["ag-slow"], started=True)
    assert report["outcome"] == "succeeded" and box.version("ag-slow") == "1.0"


def test_a_cancelled_start_can_never_begin(box):
    operation = str(uuid4())
    phase, report, _ = box.sync(operation, packages=["ag-new"], cancel=True)
    assert (phase, report["outcome"]) == ("done", "cancelled")
    assert box.sync(operation, packages=["ag-new"])[1]["outcome"] == "cancelled"
    assert box.version("ag-new") is None


def test_lost_state_is_not_started_again(box):
    phase, report, _ = box.sync(str(uuid4()), packages=["ag-new"], started=True)
    assert (phase, report["code"]) == ("done", "state_lost")
    assert box.version("ag-new") is None


def test_a_killed_operation_is_reported_with_the_interrupted_package_state(box):
    operation = str(uuid4())
    box.begin_slow(operation)
    box.run(f"systemctl kill --signal=KILL afterglow-resident-packages-{operation}; sleep 1")
    report, _ = box.wait(operation, packages=["ag-slow"], started=True)
    assert report["code"] == "interrupted" and "dpkg_interrupted" in report["warnings"]
    assert box.run("apt-mark showhold").stdout == ""
    # The next one sees the damage and does not touch anything.
    report = box.perform(update="all")
    assert (report["outcome"], report["code"], report["changed"]) == ("failed", "dpkg_interrupted", [])
    assert box.perform("reboot")["code"] == "dpkg_interrupted"


def test_a_failing_package_is_partial(box):
    report = box.perform(update="all", packages=["ag-broken"])
    assert (report["outcome"], report["code"]) == ("partial", "dpkg_failed"), box.log
    assert report["steps"]["upgrade"]["state"] == "done"
    assert "dpkg_interrupted" in report["warnings"]


def test_a_broken_repository_is_visible_but_does_not_block_the_others(box):
    box.run("echo 'deb [trusted=yes] file:/repo/missing stable main' >/etc/apt/sources.list.d/broken.list")
    report = box.perform(update="all")
    assert (report["outcome"], report["code"]) == ("partial", "refresh_incomplete"), box.log
    assert report["warnings"] == ["refresh_incomplete"] and box.version("ag-app") == "2.0"


def test_checks_the_disk_first(box):
    box.run("mount -t tmpfs -o size=20m tmpfs /var/cache/apt/archives")
    try:
        report = box.perform(update="all")
    finally:
        box.run("umount /var/cache/apt/archives")
    assert (report["outcome"], report["code"], report["changed"]) == ("failed", "disk_space", [])


SMI = """#!/bin/sh
case $(dpkg-query -W -f '${Version}' nvidia-ag-driver) in
550.1) echo 550.1; echo 550.1 ;;
*) echo 'Failed to initialize NVML: Driver/library version mismatch'; echo 'NVML library version: 550.2'; exit 18 ;;
esac
"""


def test_reports_a_driver_and_library_mismatch(box):
    box.run("cat >/usr/bin/nvidia-smi; chmod 755 /usr/bin/nvidia-smi", stdin=SMI)
    report = box.perform(update="all")
    assert report["outcome"] == "succeeded" and report["gpu"]["state"] == "ok" and report["gpu"]["devices"] == 2
    report = box.perform(update="all", include_gpu=True)
    assert (report["outcome"], report["code"]) == ("partial", "gpu_broken"), box.log
    assert (report["gpu"]["state"], report["gpu"]["library_version"]) == ("mismatch", "550.2")
    assert report["reboot_required"] is True


FAKE_SYSTEMCTL = """#!/bin/sh
case "$*" in *reboot) echo x >>/tmp/reboots ;; *) exec /usr/bin/systemctl "$@" ;; esac
"""


def test_reboot_is_requested_once_and_confirmed_by_the_new_boot(box):
    """A container cannot boot again, so ``systemctl reboot`` is replaced and the recorded boot is changed."""
    box.run("touch /run/reboot-required")
    assert box.perform("check")["reboot_required"] is True
    box.run("rm -f /tmp/reboots; cat >/usr/sbin/systemctl; chmod 755 /usr/sbin/systemctl", stdin=FAKE_SYSTEMCTL)
    operation = str(uuid4())
    try:
        for _ in range(100):
            _, _, log = box.sync(operation, "reboot")
            if box.run("test -e /tmp/reboots", check=False).returncode == 0:
                break
            time.sleep(0.2)
        time.sleep(1)
        for _ in range(3):
            assert box.sync(operation, "reboot", started=True)[0] == "reboot", log
        assert box.run("cat /tmp/reboots").stdout == "x\n"
        box.run(f"rm /run/reboot-required; echo other >/var/lib/afterglow-resident-packages/{operation}/boot")
        report, _ = box.wait(operation, "reboot", started=True)
        assert (report["outcome"], report["reboot_required"]) == ("succeeded", False)
        assert box.run("cat /tmp/reboots").stdout == "x\n"
    finally:
        box.run("rm -f /usr/sbin/systemctl")


def test_a_reboot_that_is_cancelled_while_it_waits_never_happens(box):
    """What Afterglow sends when the manager of a server forbids restarts after the request was accepted."""
    box.run("rm -f /tmp/reboots; cat >/usr/sbin/systemctl; chmod 755 /usr/sbin/systemctl", stdin=FAKE_SYSTEMCTL)
    subprocess.run(["docker", "exec", "-d", box.name, "bash", "-c", LOCK.format(12)], check=True)
    time.sleep(1)
    operation = str(uuid4())
    try:
        for _ in range(100):
            if box.sync(operation, "reboot")[0] == "waiting_lock":
                break
            time.sleep(0.1)
        else:
            pytest.fail("the job did not wait for the package lock")
        report, log = box.wait(operation, "reboot", cancel=True, started=True)
        assert (report["outcome"], report["code"]) in {("cancelled", "cancelled"), ("failed", "cancelled")}, log
        time.sleep(12)  # The lock is free again.
        for _ in range(3):
            assert box.sync(operation, "reboot", started=True)[1] == report
        unknown = str(uuid4())
        assert box.sync(unknown, "reboot", cancel=True)[1]["outcome"] == "cancelled"
        assert box.sync(unknown, "reboot")[1]["outcome"] == "cancelled"
        assert box.run("test -e /tmp/reboots", check=False).returncode != 0
    finally:
        box.run("rm -f /usr/sbin/systemctl")


def test_refuses_other_systems(box):
    box.run("sed 's/^ID=.*/ID=\"rocky\"/' /usr/lib/os-release >/tmp/os; rm /etc/os-release; cp /tmp/os /etc/os-release")
    try:
        phase, report, _ = box.sync(str(uuid4()), "check")
    finally:
        box.run("rm /etc/os-release; ln -s ../usr/lib/os-release /etc/os-release")
    assert (phase, report["code"], report["os"]["id"]) == ("done", "unsupported_os", "rocky")


def test_with_the_distribution_archive(machine):
    """Real mirrors: a check, a real installation and the real security updates."""
    machine.run(CLEAN + "rm -rf /etc/apt; cp -a /root/apt-before /etc/apt")
    report = machine.perform("check", update="security", packages=["tree"], timeout=600)
    assert report["outcome"] == "succeeded", machine.log
    assert any(row["name"] == "tree" for row in report["plan"])
    report = machine.perform(update="security", packages=["tree"], timeout=900)
    assert report["outcome"] == "succeeded", machine.log
    assert machine.version("tree") and report["totals"]["security"] == report["totals"]["held"], report["pending"]
