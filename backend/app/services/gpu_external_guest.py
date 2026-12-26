"""Read-only scripts for a server outside of OpenStack: what it is before it is added, and how busy it is afterwards.

Neither changes anything on the server. Their output is untrusted: it is bounded, parsed line by line and never logged.
"""

import re

from app.services.gpu_resident_access_guest import CONFIG_SUPPORTED

MAX_OUTPUT = 32 * 1024
MAX_GPUS = 64
_TOOLS = "getent useradd usermod flock setpriv timeout awk install mktemp sshd systemctl"

# Runs as root through sudo, because sshd reads its configuration only for root.
INSPECT = (
    r"""set -u
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
sshd_config=/etc/ssh/sshd_config
config_dir=/etc/ssh/sshd_config.d
"""
    + CONFIG_SUPPORTED
    + r"""echo 'external 1'
[ "$(id -u)" = 0 ] && echo 'root 1'
awk -F= '$1 == "PRETTY_NAME" { gsub(/["\\]/, "", $2); print "os " $2; exit }' /etc/os-release 2>/dev/null
[ -d /run/systemd/system ] && echo 'systemd 1'
for tool in @TOOLS@; do command -v "$tool" >/dev/null || echo "missing $tool"; done
config_supported && sshd -t 2>/dev/null && echo 'sshd 1'
if sshd -T -C user=root,host=localhost,addr=127.0.0.1 2>/dev/null |
    grep -Eiq '^(allowusers|allowgroups) '; then echo 'allow_list 1'; fi
if grep -Eq '^ID="?(ubuntu|debian)"?$' /etc/os-release 2>/dev/null &&
    command -v apt-get >/dev/null && command -v systemd-run >/dev/null; then echo 'packages 1'; fi
if command -v nvidia-smi >/dev/null &&
    names=$(timeout 20 nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null) && [ -n "$names" ]; then
    echo 'source nvidia-smi'
    printf '%s\n' "$names" | sed 's/^/gpu /'
elif command -v lspci >/dev/null; then
    # Display and 3D controllers of NVIDIA and AMD; not the graphics of a management controller.
    lspci -nn 2>/dev/null | grep -E '\[(0300|0302|0380)\]:.*\[(10de|1002):' |
        sed -E 's/^[^]]*\]: //; s/ \[(10de|1002):[0-9a-f]{4}\].*$//; s/^/gpu /'
    echo 'source lspci'
fi
exit 0
"""
).replace("@TOOLS@", _TOOLS)

# Runs as the management account; none of this needs root.
USAGE = r"""export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
awk '$1 == "cpu" { print "cpu", $2 + $3 + $4 + $6 + $7 + $8 + $9 + $5, $5 + $6; exit }' /proc/stat
awk '$1 == "MemTotal:" { t = $2 } $1 == "MemAvailable:" { a = $2 } END { print "memory", t, a }' /proc/meminfo
if command -v nvidia-smi >/dev/null; then
    timeout 10 nvidia-smi --query-gpu=index,utilization.gpu,memory.used,memory.total \
        --format=csv,noheader,nounits 2>/dev/null | tr -d ' ' | tr ',' ' ' | sed 's/^/gpu /'
fi
exit 0
"""


class ReplyInvalid(Exception):
    """The server did not answer like the script."""


def _lines(output: bytes) -> list[tuple[str, str]]:
    text = output.decode("utf-8", errors="replace")
    return [(key, value.strip()) for key, _, value in (line.partition(" ") for line in text.splitlines())]


def _label(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9 .,+_/()\[\]-]", "", value).strip()[:80]


def parse_inspection(output: bytes) -> dict:
    lines = _lines(output)
    if ("external", "1") not in lines:
        raise ReplyInvalid
    flags = {key for key, value in lines if value == "1"}
    names = [name for key, value in lines if key == "gpu" and (name := _label(value))]
    if len(names) > MAX_GPUS:
        raise ReplyInvalid
    models: dict[str, int] = {}
    for name in names:
        models[name] = models.get(name, 0) + 1
    source = next((value for key, value in lines if key == "source" and value in {"nvidia-smi", "lspci"}), None)
    problems = [
        code
        for code, found in {
            "sudo": "root" in flags,
            "systemd": "systemd" in flags,
            "tools": not any(key == "missing" for key, _ in lines),
            "sshd_layout": "sshd" in flags,
            # Booking accounts are not on such a list, so sshd would refuse every booking.
            "sshd_allow_list": "allow_list" not in flags,
        }.items()
        if not found
    ]
    warnings = []
    if not names:
        warnings.append("no_gpu")
    elif source != "nvidia-smi":
        warnings.append("no_driver")
    if "packages" not in flags:
        warnings.append("packages")
    return {
        "os": next((_label(value) for key, value in lines if key == "os"), ""),
        "gpus": [{"model": model, "count": count} for model, count in models.items()],
        "gpu_count": len(names),
        "gpu_source": source if names else None,
        "packages": "packages" in flags,
        "problems": problems,
        "warnings": warnings,
    }


def _numbers(value: str, count: int) -> list[float] | None:
    parts = value.split()
    if len(parts) != count or not all(re.fullmatch(r"\d{1,18}(\.\d{1,3})?", part) for part in parts):
        return None
    return [float(part) for part in parts]


def _percent(part: float, whole: float) -> float | None:
    return round(min(100.0, 100 * part / whole), 1) if whole > 0 and part >= 0 else None


def parse_usage(output: bytes) -> dict:
    """CPU counters since the start of the server, and percentages of memory and of each GPU."""
    result: dict = {"cpu": None, "memory": None, "gpus": {}}
    for key, value in _lines(output):
        if key == "cpu" and (numbers := _numbers(value, 2)):
            result["cpu"] = numbers
        elif key == "memory" and (numbers := _numbers(value, 2)):
            result["memory"] = _percent(numbers[0] - numbers[1], numbers[0])
        elif key == "gpu" and (numbers := _numbers(value, 4)) and numbers[0] < MAX_GPUS:
            result["gpus"][int(numbers[0])] = [min(100.0, numbers[1]), _percent(numbers[2], numbers[3])]
    return result
