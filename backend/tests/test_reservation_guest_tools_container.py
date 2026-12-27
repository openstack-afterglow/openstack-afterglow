"""Real apt, official uv tarball and guest ownership markers; no SSH or cloud services."""

import os
import shutil
import subprocess
from uuid import uuid4

import pytest

from app.services import reservation_guest_tools as tools

pytestmark = pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_GUEST_DOCKER") != "1" or not shutil.which("docker"),
    reason="set AFTERGLOW_TEST_GUEST_DOCKER=1 to run throwaway Ubuntu containers",
)


def docker(*args, source=None, check=True):
    return subprocess.run(["docker", *args], input=source, text=True, capture_output=True, check=check, timeout=360)


@pytest.fixture(params=["22.04", "24.04"])
def ubuntu(request):
    name = f"tarsus-reservation-tools-{request.param}-{uuid4().hex[:8]}"
    try:
        docker(
            "run",
            "--rm",
            "-d",
            "--name",
            name,
            "--label",
            "agentos.test=AgentOS test: guest tools",
            f"ubuntu:{request.param}",
            "sleep",
            "600",
        )
        yield name
    finally:
        docker("rm", "-f", "-v", name, check=False)


def root(name, program, *, check=True):
    result = docker("exec", "-i", name, "bash", "-se", source=program, check=False)
    if check:
        assert result.returncode == 0, result.stdout[-6000:] + result.stderr[-6000:]
    return result


def test_install_with_real_apt_and_uv_preserves_packages_and_user_files(ubuntu):
    script = tools._SOURCE.read_text()
    root(ubuntu, "dpkg-query -W -f='${Package}:${Architecture} ${Version}\\n' | sort > /root/before")
    root(ubuntu, script)
    root(
        ubuntu,
        r"""
        state=/var/lib/afterglow-management/guest-tools
        if [ "$(uname -m)" = aarch64 ]; then
            test "$(dpkg --print-architecture)" = arm64
            # e_machine (ELF64 little-endian) = 183 on native AArch64.
            for tool in uv uvx; do
                test "$(od -An -tu2 -j18 -N2 /usr/local/bin/$tool | xargs)" = 183
            done
        fi
        grep -q '^ready 1 ' "$state/status"
        test "$(stat -c '%u:%g:%a' "$state")" = 0:0:700
        for tool in uv uvx; do
            path=/usr/local/bin/$tool
            test "$(stat -c '%u:%g:%a' "$path")" = 0:0:755
            echo "$(cat "$state/$tool.sha256")  $path" | sha256sum --check
            "$path" --version | grep -q '^uv\(x\)\? 0\.14\.0'
        done
        dpkg-query -W -f='${Package}:${Architecture} ${Version}\n' | sort > /root/after
        test -z "$(comm -23 /root/before /root/after)"
        for package in curl wget ca-certificates; do
            test "$(dpkg-query -W -f='${Status}' "$package")" = 'install ok installed'
        done
        useradd -m booker
        runuser -l booker -c 'test "$(/usr/local/bin/uv cache dir)" = /home/booker/.cache/uv'
        stat -c '%i %Y' /usr/local/bin/uv /usr/local/bin/uvx "$state/status" > /root/stats
    """,
    )
    root(ubuntu, script)
    root(
        ubuntu,
        r"""
        state=/var/lib/afterglow-management/guest-tools
        stat -c '%i %Y' /usr/local/bin/uv /usr/local/bin/uvx "$state/status" | cmp - /root/stats
        dpkg-query -W -f='${Package}:${Architecture} ${Version}\n' | sort | cmp - /root/after
        # Simulate an administrator replacing one executable after the original install.
        printf '#!/bin/sh\necho existing\n' > /usr/local/bin/uv
        rm "$state/status"
    """,
    )
    root(ubuntu, script)
    root(
        ubuntu,
        """
        state=/var/lib/afterglow-management/guest-tools
        grep -q '^preserved 1 ' "$state/status"
        test "$(/usr/local/bin/uv)" = existing
        test "$(sha256sum /usr/local/bin/uv | cut -d ' ' -f1)" != "$(cat "$state/uv.sha256")"
        rm /usr/local/bin/uv /usr/local/bin/uvx "$state/status" "$state/uv.sha256" "$state/uvx.sha256"
    """,
    )
    assert root(ubuntu, script.replace('== "$checksum"', '== "invalid"'), check=False).returncode != 0
    root(
        ubuntu,
        """
        state=/var/lib/afterglow-management/guest-tools
        grep -q '^checksum 1 ' "$state/status"
        test ! -e /usr/local/bin/uv && test ! -e /usr/local/bin/uvx
        rm "$state/status"
    """,
    )
    # The host is reachable, but the guest cannot reach its outbound proxy; no test server is contacted.
    assert root(ubuntu, "export https_proxy=http://127.0.0.1:9\n" + script, check=False).returncode != 0
    root(ubuntu, script)  # A good network does not bypass the recorded deadline.
    root(
        ubuntu,
        """
        state=/var/lib/afterglow-management/guest-tools
        grep -q '^download 1 ' "$state/status"
        test ! -e /usr/local/bin/uv && test ! -e /usr/local/bin/uvx
        now=$(date +%s)
        printf 'download 1 %s\\n' "$((now-1))" > "$state/status"
    """,
    )
    root(ubuntu, script)
    root(ubuntu, "grep -q '^ready 2 ' /var/lib/afterglow-management/guest-tools/status")


def test_locked_dpkg_is_a_retryable_failure_without_package_changes(ubuntu):
    root(
        ubuntu,
        r"""
        dpkg-query -W -f='${Package}:${Architecture} ${Version}\n' | sort >/root/before
        # dpkg takes a POSIX fcntl write lock; a flock on the same file would not test this.
        perl -MFcntl=:DEFAULT -e '
            open(my $f, ">>", "/var/lib/dpkg/lock-frontend") or die $!;
            my $lock = pack("ssx4qqix4", F_WRLCK, 0, 0, 0, 0);
            fcntl($f, F_SETLK, $lock) or die $!;
            open(my $ready, ">", "/run/test-dpkg-locked") or die $!;
            close($ready);
            sleep 300;
        ' </dev/null >/root/lock-test.log 2>&1 &
        for i in {1..30}; do test ! -f /run/test-dpkg-locked || break; sleep 0.1; done
        test -f /run/test-dpkg-locked || { cat /root/lock-test.log >&2; exit 1; }
        """,
    )
    result = root(ubuntu, tools._SOURCE.read_text(), check=False)
    assert result.returncode != 0 and "lock" in result.stderr, result.stderr
    root(
        ubuntu,
        r"""
        state=/var/lib/afterglow-management/guest-tools
        grep -q '^packages 1 ' "$state/status"
        test ! -e /usr/local/bin/uv
        dpkg-query -W -f='${Package}:${Architecture} ${Version}\n' | sort | cmp - /root/before
        """,
    )
