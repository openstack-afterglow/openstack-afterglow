"""The guest launcher must hand scripts to systemd unchanged."""

import os
import shutil
import stat
import subprocess
import sys

import pytest

from app.services.gpu_resident_volume_guest import LAUNCH

# What systemd does to a command line: $$ is a dollar, unknown variables become empty.
SYSTEMD_RUN = """#!{python}
import re, subprocess, sys
args = sys.argv[1:]
while args[0].startswith("--"):
    args = args[2:] if args[0] == "--unit" else args[1:]
expand = lambda m: "$" if m[0] == "$$" else ""
sys.exit(subprocess.run([re.sub(r"\\$\\$|\\$\\{{[^}}]*\\}}|\\$\\w+", expand, a) for a in args]).returncode and 0)
"""

PROBE = r"""set -euo pipefail
declare -A found=(); found[$1]=1
[[ ${#found[@]} == 1 && $1 == "a b" && $2 == '$HOME %n "x"' ]] || exit 41
printf '%s' "${!found[@]}" > "$3"
exit 7
"""


@pytest.mark.skipif(not shutil.which("flock"), reason="needs util-linux flock")
def test_scripts_reach_systemd_unchanged(tmp_path):
    tools = tmp_path / "bin"
    tools.mkdir()
    for name, body in {
        "systemd-run": SYSTEMD_RUN.format(python=sys.executable),
        "systemctl": "#!/bin/sh\necho inactive\n",
    }.items():
        (tools / name).write_text(body)
        (tools / name).chmod(stat.S_IRWXU)
    launch = LAUNCH.replace("PATH=/usr/sbin", f"PATH={tools}:/usr/sbin").replace(
        "/run/afterglow-resident", f"{tmp_path}/run-afterglow-resident"
    )
    assert launch.count(str(tmp_path)) == 2
    out = tmp_path / "out"

    def run(revision):
        command = ["/bin/bash", "-c", launch, "bash", "job-1", revision, "/bin/bash", "-c", PROBE, "bash"]
        command += ["a b", '$HOME %n "x"', str(out)]
        return subprocess.run(command, env=dict(os.environ), check=False).returncode

    assert run("1") == 78  # started
    assert run("1") == 7  # the script's own result, not a mangled one
    assert out.read_text() == "a b"
    assert run("2") == 78  # another revision runs again
