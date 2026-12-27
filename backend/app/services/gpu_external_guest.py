"""Read-only scripts for a server outside of OpenStack: what it is before it is added, and how busy it is afterwards.

Neither changes anything on the server. Their output is untrusted: it is bounded, parsed line by line and never logged.
"""

import re

from app.services.gpu_resident_access_guest import CONFIG_SUPPORTED

MAX_OUTPUT = 32 * 1024
MAX_USAGE_OUTPUT = 1024 * 1024 + MAX_OUTPUT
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
awk '/^cpu[0-9]+ / { n++ } END { if (n) print "vcpus", n }' /proc/stat
awk '$1 == "MemTotal:" { print "ram_mib", int($2 / 1024); exit }' /proc/meminfo
[ "$(id -u)" = 0 ] && echo 'root 1'
printf 'architecture %s\n' "$(uname -m)"
# In particular, /proc/cpuinfo's ARM "model name" can be missing or only a core model.
cpu=$(tr -d '\000' 2>/dev/null </sys/firmware/devicetree/base/cpus/cpu@0/model) || cpu=
if [ -z "$cpu" ]; then
    cpu=$(lscpu 2>/dev/null | awk -F: '$1 == "Model name" { sub(/^[ \t]+/, "", $2); print $2; exit }')
fi
[ -n "$cpu" ] && printf 'cpu_model %s\n' "$cpu"
awk '$1 == "MemTotal:" && $3 == "kB" { print "memory_kib", $2; exit }' /proc/meminfo
awk -F= '$1 == "PRETTY_NAME" { gsub(/["\\]/, "", $2); print "os " $2; exit }' /etc/os-release 2>/dev/null
[ -d /run/systemd/system ] && echo 'systemd 1'
for tool in @TOOLS@; do command -v "$tool" >/dev/null || echo "missing $tool"; done
config_supported && sshd -t 2>/dev/null && echo 'sshd 1'
if sshd -T -C user=root,host=localhost,addr=127.0.0.1 2>/dev/null |
    grep -Eiq '^(allowusers|allowgroups) '; then echo 'allow_list 1'; fi
if grep -Eq '^ID="?(ubuntu|debian)"?$' /etc/os-release 2>/dev/null &&
    command -v apt-get >/dev/null && command -v systemd-run >/dev/null; then echo 'packages 1'; fi
if command -v nvidia-smi >/dev/null; then
    details=$(timeout -k 2 10 nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2>/dev/null)
    case $? in
        0) [ -n "$details" ] && { echo 'source nvidia-smi'; printf '%s\n' "$details" | sed 's/^/gpu_spec /'; exit 0; } ;;
        124|137) ;;
        *) if names=$(timeout -k 2 10 nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null) && [ -n "$names" ]; then
               echo 'source nvidia-smi'; printf '%s\n' "$names" | sed 's/^/gpu /'; exit 0
           fi ;;
    esac
fi
if command -v lspci >/dev/null; then
    # Display and 3D controllers of NVIDIA and AMD; not the graphics of a management controller.
    lspci -nn 2>/dev/null | grep -E '\[(0300|0302|0380)\]:.*\[(10de|1002):' |
        sed -E 's/^[^]]*\]: //; s/ \[(10de|1002):[0-9a-f]{4}\].*$//; s/^/gpu /'
    echo 'source lspci'
fi
exit 0
"""
).replace("@TOOLS@", _TOOLS)

# Runs as the management account; none of this needs root. What a machine does not expose to it is left out.
USAGE = r"""export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
awk '{ print "uptime", $1; exit }' /proc/uptime
awk '$1 == "cpu" { printf "cpu %.0f %.0f\n", $2 + $3 + $4 + $6 + $7 + $8 + $9 + $5, $5 + $6; exit }' /proc/stat
awk '$1 == "MemTotal:" { t = $2 } $1 == "MemAvailable:" { a = $2 } END { print "memory", t, a }' /proc/meminfo
awk '{ print "load", $1; exit }' /proc/loadavg
awk '/^cpu[0-9]+ / { n++ } END { if (n) print "vcpus", n }' /proc/stat
awk '$1 == "MemTotal:" { print "ram_mib", int($2 / 1024); exit }' /proc/meminfo
timeout 5 df -P -k / 2>/dev/null | awk 'NR == 2 { print "root", $2, $4 }'
# Only real devices: the traffic of a bridge, a container or a volume on top of them would count twice.
for disk in /sys/block/*; do [ -e "$disk/device" ] && echo "${disk##*/}"; done |
    awk 'FILENAME == "-" { known[$1]; next } $3 in known { n++; r += $6; w += $10 }
        END { if (n) printf "disk %.0f %.0f\n", r * 512, w * 512 }' - /proc/diskstats
for port in /sys/class/net/*; do [ -e "$port/device" ] && echo "${port##*/}"; done |
    awk 'FILENAME == "-" { known[$1]; next } { sub(/:/, " ") } $1 in known { n++; r += $2; t += $10 }
        END { if (n) printf "network %.0f %.0f\n", r, t }' - /proc/net/dev
for sensor in /sys/class/hwmon/hwmon*; do
    case $(cat "$sensor/name" 2>/dev/null) in
        coretemp|k10temp|zenpower|cpu_thermal|cpu-thermal|soc_thermal) cat "$sensor"/temp*_input 2>/dev/null | sed 's/^/cpu_temp /' ;;
    esac
done
# Most kernels show the energy counter of the processor only to root.
for zone in /sys/class/powercap/intel-rapl:*; do
    case $(cat "$zone/name" 2>/dev/null) in
        package-*) [ -r "$zone/energy_uj" ] && sed 's/^/energy /' "$zone/energy_uj" 2>/dev/null ;;
    esac
done
# Unified memory (GB10) has no memory.used: only its processes, compute and graphics, show what the GPU holds.
# One line per GPU whose every process could be read; a GPU without processes holds 0.
if command -v nvidia-smi >/dev/null && pids=$(timeout -k 2 10 nvidia-smi -q -d PIDS 2>/dev/null); then
    printf '%s\n' "$pids" | awk '/^GPU [0-9A-Fa-f]+:[0-9A-Fa-f]+:/ { n++; next }
        n && /^ *Processes( *: *None)? *$/ { seen[n] = 1 }
        n && /^ *Used GPU Memory *:/ { if ($NF == "MiB" && $(NF-1) ~ /^[0-9]+$/) sum[n] += $(NF-1); else bad[n] = 1 }
        END { for (i = 1; i <= n; i++) if (seen[i] && !bad[i]) printf "gpu_proc %d %.0f\n", i - 1, sum[i] }'
fi
# No proxy, redirects, curlrc or remote host. A successful DCGM response is authoritative even when
# it has no samples for an optional field. Only fall back if the exporter cannot be read.
if command -v curl >/dev/null &&
   metrics=$(curl --disable --fail --silent --noproxy '*' --max-time 3 --max-filesize 1048576 http://127.0.0.1:9400/metrics) &&
   printf '%s\n' "$metrics" | grep -Eq '^DCGM_FI_DEV_|^# (HELP|TYPE) DCGM_FI_DEV_'; then
    printf 'dcgm_begin 1\n'
    printf '%s\n' "$metrics" | awk '/^DCGM_FI_DEV_/ { print "dcgm", $0 }'
    exit 0
fi
if command -v nvidia-smi >/dev/null; then
    gpus() { timeout -k 2 10 nvidia-smi --query-gpu="index,name,$1" --format=csv,noheader,nounits 2>/dev/null; }
    basic=utilization.gpu,memory.used,memory.total
    more=power.draw,power.limit,temperature.gpu,temperature.memory,clocks.sm,clocks.mem,fan.speed
    rows=$(gpus "$basic,$more,clocks_throttle_reasons.active")
    # A driver that does not know one of the fields refuses the whole question; one that hangs is not asked again.
    case $? in
        0) ;;
        124|137) rows= ;;
        *) rows=$(gpus "$basic")
           case $? in 0) ;; 124|137) rows= ;; *) rows=$(gpus utilization.gpu) || rows= ;; esac ;;
    esac
    [ -n "$rows" ] && printf '%s\n' "$rows" | sed 's/^/gpu /'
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


_SIZE_LIMITS = {"vcpus": 1_000_000, "ram_mib": 2**31 - 1}


def _size(value: str, ceiling: int) -> int | None:
    """A positive whole number that a server can plausibly have."""
    return int(value) if re.fullmatch(r"[0-9]{1,10}", value) and 0 < int(value) <= ceiling else None


def unified_gpu(model: str) -> bool:
    # NVIDIA documents GB10 as using the system memory pool. Missing VRAM alone proves nothing.
    return re.search(r"\bGB10\b", model, re.IGNORECASE) is not None


GPU_MEMORY_METRICS = frozenset({"gpu_mem", "gpu_mem_used", "gpu_mem_total"})
_ARCHITECTURES = {"aarch64": "arm64", "arm64": "arm64", "x86_64": "amd64", "amd64": "amd64"}
HARDWARE_FIELDS = ("architecture", "cpu_model", "memory_kind", "system_memory_bytes", "dedicated_vram_bytes")


def parse_inspection(output: bytes) -> dict:
    lines = _lines(output)
    if ("external", "1") not in lines:
        raise ReplyInvalid
    flags = {key for key, value in lines if value == "1"}

    def first(field: str) -> str:
        return next((value for key, value in lines if key == field), "")

    devices = []
    for key, value in lines:
        if key == "gpu_spec":
            name, sep, total = value.rpartition(",")
            if sep and (label := _label(name)):
                devices.append((label, _reading(total.strip())))
        elif key == "gpu" and (label := _label(value)):
            devices.append((label, None))
    names = [name for name, _ in devices]
    unified = any(unified_gpu(name) for name in names)
    architecture = _ARCHITECTURES.get(first("architecture"))
    cpu_model = _label(first("cpu_model")) or None
    if unified and architecture == "arm64":
        cpu_model = "NVIDIA Grace (GB10)"
    memory_kib = first("memory_kib")
    memory = int(memory_kib) if re.fullmatch(r"[0-9]{1,15}", memory_kib) else 0
    dedicated = (
        sum(total for _, total in devices if total is not None)
        if devices and all(total is not None and total > 0 for _, total in devices) and not unified
        else None
    )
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

    def size(key: str) -> int | None:
        return next((found for k, v in lines if k == key and (found := _size(v, _SIZE_LIMITS[key]))), None)

    vram = [int(v) if re.fullmatch(r"[0-9]{1,8}", v) and int(v) > 0 else None for k, v in lines if k == "vram"]
    if not vram:
        vram = [int(total) if total is not None and total > 0 else None for _, total in devices]
    return {
        "architecture": architecture,
        "cpu_model": cpu_model,
        "memory_kind": "unified" if unified else "dedicated" if dedicated is not None else None,
        "system_memory_bytes": memory * 1024 if memory else None,
        "dedicated_vram_bytes": int(dedicated * 1024**2) if dedicated is not None else None,
        "hardware": {
            "vcpus": size("vcpus"),
            "ram_mb": size("ram_mib"),
            "gpu_vram_mib": vram
            if source == "nvidia-smi" and not unified and len(vram) == len(names) and names
            else None,
        },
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


def _reading(text: str) -> float | None:
    """nvidia-smi writes [N/A], [Not Supported] or [Unknown Error] for what a GPU does not have."""
    return float(text) if re.fullmatch(r"\d{1,9}(\.\d{1,3})?", text) else None


# Bits of the clock event reasons that mean power or heat: power cap, slowdown, thermal, thermal, power brake.
_HELD_DOWN = 0x4 | 0x8 | 0x20 | 0x40 | 0x80
_GPU_FIELDS = (
    "gpu_util",
    "gpu_mem_used",
    "gpu_mem_total",
    "gpu_power",
    "gpu_power_limit",
    "gpu_temp",
    "gpu_mem_temp",
    "gpu_clock",
    "gpu_mem_clock",
    "gpu_fan",
)


def _gpu(parts: list[str]) -> dict[str, float | None]:
    values = dict(zip(_GPU_FIELDS, map(_reading, parts), strict=False))
    found: dict[str, float | None] = {name: values.get(name) for name in _GPU_FIELDS}
    used, total = found["gpu_mem_used"], found["gpu_mem_total"]
    found["gpu_mem"] = _percent(used, total) if used is not None and total is not None else None
    for name in ("gpu_mem_used", "gpu_mem_total"):  # MiB
        found[name] = None if found[name] is None else found[name] * 1024 * 1024
    if found["gpu_util"] is not None:
        found["gpu_util"] = min(100.0, found["gpu_util"])
    reasons = parts[len(_GPU_FIELDS)] if len(parts) > len(_GPU_FIELDS) else ""
    active = int(reasons, 16) if re.fullmatch(r"0x[0-9A-Fa-f]{1,16}", reasons) else None
    found["gpu_throttle"] = None if active is None else 100.0 if active & _HELD_DOWN else 0.0
    return found


def parse_usage(output: bytes, *, unified: bool = False) -> dict:
    from app.services import gpu_external_dcgm

    """What the server measured now: ``gauges``, ``counters`` that only grow until it restarts, and its GPUs.

    Everything that the server did not say, or not as expected, is absent.
    """
    gauges: dict[str, float] = {}
    counters: dict[str, float] = {}
    gpus: dict[int, dict[str, float | None]] = {}
    models: dict[int, str] = {}
    sizes: dict[str, int] = {}
    pairs = {
        "cpu": ("cpu_total", "cpu_idle"),
        "disk": ("disk_read", "disk_write"),
        "network": ("network_rx", "network_tx"),
    }
    processes: dict[int, int] = {}
    system_memory: list[float] | None = None
    lines = _lines(output)
    for key, value in lines:
        if key == "gpu_proc" and (match := re.fullmatch(r"(\d{1,2}) (\d{1,9})", value)):
            processes[int(match[1])] = int(match[2]) * 1024 * 1024
        elif key in pairs and (numbers := _numbers(value, 2)):
            counters.update(zip(pairs[key], numbers, strict=True))
        elif key in _SIZE_LIMITS and (size := _size(value, _SIZE_LIMITS[key])):
            sizes[key] = size
        elif key == "uptime" and (numbers := _numbers(value, 1)):
            counters["uptime"] = numbers[0]
        elif key == "energy" and (numbers := _numbers(value, 1)):  # One line for each processor.
            counters["cpu_energy"] = counters.get("cpu_energy", 0.0) + numbers[0]
        elif key in {"memory", "root"} and (numbers := _numbers(value, 2)):
            if key == "memory" and 0 <= numbers[1] <= numbers[0]:
                system_memory = numbers  # total and available, KiB
            share = _percent(numbers[0] - numbers[1], numbers[0])
            if share is not None:
                gauges["memory" if key == "memory" else "disk_usage"] = share
        elif key == "load" and (numbers := _numbers(value, 1)):
            gauges["load"] = numbers[0]
        elif key == "cpu_temp" and (numbers := _numbers(value, 1)) and 0 < numbers[0] < 200_000:
            gauges["cpu_temp"] = max(gauges.get("cpu_temp", 0.0), numbers[0] / 1000)
        elif key == "gpu":
            index, name, *parts = [part.strip() for part in value.split(",")] + [""]
            if re.fullmatch(r"\d{1,2}", index) and int(index) < MAX_GPUS:
                gpus[int(index)] = _gpu(parts[:-1] if len(parts) > 1 else [])
                if label := _label(name):
                    models[int(index)] = label
                    if unified_gpu(label):
                        gpus[int(index)].update(dict.fromkeys(GPU_MEMORY_METRICS))
    if any(key == "dcgm_begin" for key, _ in lines):
        gpus, models = gpu_external_dcgm.parse([value for key, value in lines if key == "dcgm"], unified=unified)
    elif unified:
        for values in gpus.values():
            values.update(dict.fromkeys(GPU_MEMORY_METRICS))
    if system_memory and (unified or any(unified_gpu(name) for name in models.values())):
        gauges.update(_shared_memory(*system_memory, gpus, processes))
    vram = [gpus[index].get("gpu_mem_total") for index in sorted(gpus)]
    hardware = {
        "vcpus": sizes.get("vcpus"),
        "ram_mb": sizes.get("ram_mib"),
        "gpu_vram_mib": [int(value // (1024 * 1024)) if value else None for value in vram] or None,
    }
    return {"gauges": gauges, "counters": counters, "gpus": gpus, "models": models, "hardware": hardware}


def _shared_memory(total: float, available: float, gpus: dict, processes: dict[int, int]) -> dict[str, float]:
    """One pool for CPU and GPU: what the GPU processes hold, and the rest of the used system memory.

    Without a value of every GPU the split is unknown, and nothing but the size of the pool is published.
    """
    found = {"memory_total": total * 1024}
    if gpus and all(index in processes for index in gpus):
        used = (total - available) * 1024
        # The two are read one after the other; the share of the GPU never exceeds what is in use.
        held = min(sum(processes[index] for index in gpus), used)
        found.update(memory_gpu=held, memory_system=used - held)
    return found


def rates(before: dict[str, float], after: dict[str, float]) -> dict[str, float]:
    """What changed per second between two samples. A server that restarted in between has none."""
    seconds = after.get("uptime", 0.0) - before.get("uptime", 0.0)
    if "uptime" not in before or seconds <= 0:
        return {}
    grown = {key: after[key] - before[key] for key in after if key in before and after[key] >= before[key]}
    found = {
        key: grown[key] / seconds for key in ("disk_read", "disk_write", "network_rx", "network_tx") if key in grown
    }
    if "cpu_energy" in grown:  # Microjoules
        found["cpu_power"] = grown["cpu_energy"] / 1_000_000 / seconds
    if grown.get("cpu_total") and "cpu_idle" in grown:
        found["cpu"] = min(100.0, max(0.0, 100 * (1 - grown["cpu_idle"] / grown["cpu_total"])))
    return {key: round(value, 1) for key, value in found.items()}
