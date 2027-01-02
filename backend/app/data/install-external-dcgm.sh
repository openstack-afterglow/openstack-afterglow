#!/bin/bash
# External hosts: unlike the VM bootstrap, never manage repositories, drivers or existing DCGM installations.
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1
umask 077
mode=${1:-}
owner=${2:-}
state=/var/lib/afterglow-external-dcgm
units=/etc/systemd/system
service=afterglow-external-dcgm.service
vendor=(nvidia-dcgm.service nvidia-dcgm-exporter.service)
# Same native package pair as install-gpu-monitoring.sh; no CUDA toolkit or driver packages.
packages=(datacenter-gpu-manager-4-core datacenter-gpu-manager-exporter)
result() { printf '%s\n' "$1"; exit "${2:-0}"; }
fail() { result "$1" 1; }
trap 'fail operation_failed' ERR
[[ $EUID == 0 && $owner =~ ^[0-9a-f-]{36}$ && ( $mode == install || $mode == remove ) ]] || fail operation_failed
exec 9>/run/lock/afterglow-external-dcgm.lock
flock -n 9 || fail busy

# Read dpkg's actual version even for a package left unpacked by an interrupted install.
version() {
    local record
    record=$(dpkg-query -W -f='${db:Status-Status} ${Version}' "$1" 2>/dev/null) || return 0
    case $record in 'not-installed '*) ;; *) printf '%s' "${record#* }" ;; esac
}
package_identity() {
    local binary
    binary=$(dpkg-query -W -f='${binary:Package}' "$1") || return 1
    [[ $binary =~ ^[a-z0-9.+:-]+$ ]] || return 1
    stat -c '%d:%i:%y' "/var/lib/dpkg/info/$binary.list"
}
owned() { [[ ! -L $state && -f $state/owner && $(cat "$state/owner") == "$owner" ]]; }
owned_link() { [[ -L $1 && $(readlink "$1") == "$2" ]]; }
unused() { [[ ! -e $1 && ! -L $1 ]]; }
own_unit() { [[ ! -L $units/$service ]] && cmp -s "$units/$service" "$state/$service"; }
links_safe() {
    local unit
    unused "$units/$service" || own_unit || return 1
    for unit in "${vendor[@]}"; do
        unused "$units/$unit" || owned_link "$units/$unit" /dev/null || return 1
    done
}
ports() { ss -H -ltn '( sport = :9400 )'; }
ready() {
    local sockets body
    sockets=$(ports) && [[ -n $sockets ]] || return 1
    # No wildcard/IPv6/global listeners, even if a curl to localhost succeeds.
    awk '$4 != "127.0.0.1:9400" { bad=1 } END { exit bad }' <<< "$sockets" || return 1
    body=$(curl --disable --fail --silent --noproxy '*' --max-time 3 --max-filesize 1048576 \
        http://127.0.0.1:9400/metrics) || return 1
    # The VM installer validates utilization and framebuffer samples. Do not require framebuffer on unified memory;
    # require at least one real utilization sample (DCGM also emits large numeric not-supported sentinels).
    awk '/^DCGM_FI_DEV_GPU_UTIL(_RATIO)?\{/ && $0 ~ /[[:space:]]+[0-9.eE+-]+[[:space:]]*$/ {
        limit=($0 ~ /^DCGM_FI_DEV_GPU_UTIL_RATIO/ ? 1 : 100)
        if ($NF+0 >= 0 && $NF+0 <= limit) ok=1
    } END { exit !ok }' <<< "$body"
}

if [[ $mode == remove ]]; then
    unused "$state" && result removed
    owned && links_safe || fail ownership_conflict
    installed=()
    if [[ -f $state/apt-authorized ]]; then
        for package in "${packages[@]}"; do
            current=$(version "$package")
            [[ -n $current ]] || continue
            grep -Fxq "$package $current" "$state/packages" || fail ownership_conflict
            identity=$(package_identity "$package") || fail ownership_conflict
            [[ -f $state/package-identities ]] &&
                grep -Fxq "$package $identity" "$state/package-identities" || fail ownership_conflict
            installed+=("$package")
        done
    fi
    if ((${#installed[@]})); then
        dpkg --no-act --purge "${installed[@]}" >&2 || fail package_conflict
    fi
    if own_unit; then
        systemctl stop "$service"
        systemctl disable "$service" >&2
    fi
    # dpkg does not resolve removals or run autoremove; dependency checks remain enabled.
    if ((${#installed[@]})); then
        dpkg --purge "${installed[@]}" >&2 || fail package_conflict
    fi
    if own_unit; then rm -- "$units/$service"; fi
    for unit in "${vendor[@]}"; do
        if owned_link "$units/$unit" /dev/null; then rm -- "$units/$unit"; fi
    done
    systemctl daemon-reload
    rm -rf -- "$state"
    result removed
fi

if ! unused "$state"; then
    owned && links_safe || fail ownership_conflict
    if [[ -f $state/complete ]] && systemctl is-active --quiet "$service" && ready; then result installed; fi
    # Recovery is deliberately explicit: neither retry nor another registration adopts partial packages.
    fail partial_install
fi

. /etc/os-release
case $ID:$VERSION_ID:$(dpkg --print-architecture) in
    ubuntu:22.04:amd64|ubuntu:22.04:arm64|ubuntu:24.04:amd64|ubuntu:24.04:arm64) ;;
    *) fail unsupported_os ;;
esac
for tool in nvidia-smi curl ss systemctl pgrep; do command -v "$tool" >/dev/null || fail prerequisites; done
timeout -k 2 8 nvidia-smi -L >&2 || fail prerequisites
for unit in "${vendor[@]}" "$service"; do
    unused "$units/$unit" || fail service_conflict
    if systemctl is-active --quiet "$unit"; then fail service_conflict; fi
    if ! unused "$units/$unit.d" || ! unused "/run/systemd/system/$unit" ||
       ! unused "/run/systemd/system/$unit.d"; then fail service_conflict; fi
done
listeners=$(ports) || fail prerequisites
if [[ -n $listeners ]] || pgrep -x nv-hostengine >/dev/null || pgrep -x dcgm-exporter >/dev/null; then
    fail service_conflict
fi
for package in "${packages[@]}" datacenter-gpu-manager datacenter-gpu-manager-config; do
    [[ -z $(version "$package") ]] || fail package_conflict
done
[[ -z $(dpkg --audit) ]] || fail package_conflict
options=(--no-install-recommends --no-remove --no-upgrade)
for package in "${packages[@]}"; do
    candidate=$(apt-cache policy "$package" | awk '$1=="Candidate:" { print $2 }')
    [[ $candidate =~ ^[a-zA-Z0-9.+:~_-]+$ ]] || fail repo_missing
done
plan=$(apt-get --simulate "${options[@]}" install "${packages[@]}") || fail package_conflict
pinned=()
for package in "${packages[@]}"; do
    # An installed version (shown in square brackets) is never accepted.
    candidate=$(awk -v p="$package" '$1=="Inst" && $2==p && $3 ~ /^\(/ { print substr($3,2) }' <<< "$plan")
    [[ $candidate =~ ^[a-zA-Z0-9.+:~_-]+$ ]] || fail package_conflict
    pinned+=("$package=$candidate")
done
# Reject upgrades, removals, and every dependency outside the two dedicated packages.
awk -v a="${packages[0]}" -v b="${packages[1]}" '
    $1=="Remv" || $1=="Purg" { bad=1 }
    $1=="Inst" || $1=="Conf" { if ($2!=a && $2!=b) bad=1 }
    $1=="Inst" { n++ }
    END { exit bad || n!=2 }
' <<< "$plan" || fail package_conflict

mkdir -m 700 -- "$state"
printf '%s\n' "$owner" > "$state/owner"
for pin in "${pinned[@]}"; do printf '%s %s\n' "${pin%%=*}" "${pin#*=}"; done > "$state/packages"
# Check the actual archive list under APT's lock, not just a simulation made before taking that lock.
cat > "$state/apt-guard" <<'GUARD'
#!/bin/bash
set -euo pipefail
manifest=${0%/*}/packages
seen=()
while IFS= read -r archive; do
    package=$(dpkg-deb -f "$archive" Package)
    version=$(dpkg-deb -f "$archive" Version)
    grep -Fxq "$package $version" "$manifest"
    if dpkg-query -W -f='${db:Status-Status}\n' "$package" 2>/dev/null | grep -qvx 'not-installed'; then exit 1; fi
    seen+=("$package")
done
[[ ${#seen[@]} == 2 && ${seen[0]} != "${seen[1]}" ]]
# Only claim packages if APT reached this guard and they were still absent under its lock.
touch "${0%/*}/apt-authorized"
GUARD
chmod 700 "$state/apt-guard"
# Vendor postinst must not start a wildcard exporter or separate hostengine. Use embedded DCGM instead.
for unit in "${vendor[@]}"; do ln -s /dev/null "$units/$unit"; done
systemctl daemon-reload
apt-get install -y "${options[@]}" -o "DPkg::Pre-Install-Pkgs::=$state/apt-guard" "${pinned[@]}" >&2 || fail apt_failed
# A manually reinstalled package, even at the same version, will have a different dpkg list file.
# If APT was interrupted before we could record ownership, fail closed on cleanup.
for package in "${packages[@]}"; do
    identity=$(package_identity "$package") || fail ownership_conflict
    printf '%s %s\n' "$package" "$identity"
done > "$state/package-identities.tmp"
mv -T "$state/package-identities.tmp" "$state/package-identities"
[[ -x /usr/bin/dcgm-exporter && -r /etc/dcgm-exporter/default-counters.csv ]] || fail package_layout

# Keep the vendor list intact. Extend a private copy with the same optional fields as the guest installer.
cp /etc/dcgm-exporter/default-counters.csv "$state/default.csv"
cp "$state/default.csv" "$state/counters.csv"
if grep -Eq '^[[:space:]]*DCGM_FI_DEV_GPU_UTIL_RATIO[[:space:]]*,' "$state/counters.csv"; then
    fields=(BOARD_POWER_WATTS BOARD_POWER_LIMIT_ENFORCED_WATTS GPU_TEMP_CELSIUS MEMORY_TEMP_CELSIUS
            SM_CLOCK_HERTZ MEMORY_CLOCK_HERTZ FAN_SPEED_RATIO CLOCKS_EVENT_REASONS)
else
    fields=(POWER_USAGE POWER_MGMT_LIMIT GPU_TEMP MEMORY_TEMP SM_CLOCK MEM_CLOCK FAN_SPEED CLOCK_THROTTLE_REASONS)
fi
printf '\n# Added by Afterglow (external monitoring)\n' >> "$state/counters.csv"
for field in "${fields[@]}"; do
    grep -Eq "^[[:space:]]*DCGM_FI_DEV_${field}[[:space:]]*," "$state/counters.csv" ||
        printf 'DCGM_FI_DEV_%s, gauge, GPU %s.\n' "$field" "$field" >> "$state/counters.csv"
done
cat > "$state/$service" <<'UNIT'
[Unit]
Description=Afterglow external NVIDIA DCGM exporter (loopback only)
[Service]
ExecStart=/usr/bin/dcgm-exporter -a 127.0.0.1:9400 -f /var/lib/afterglow-external-dcgm/counters.csv
Restart=on-failure
[Install]
WantedBy=multi-user.target
UNIT
chmod 644 "$state/$service"
install -m 644 "$state/$service" "$units/$service"
systemctl daemon-reload
wait_ready() {
    for attempt in 1 2 3 4 5; do
        if systemctl is-active --quiet "$service" && ready; then return 0; fi
        if ((attempt < 5)); then sleep 2; fi
    done
    return 1
}
if ! systemctl enable --now "$service" >&2 || ! wait_ready; then
    # An older exporter can reject optional counters. Keep a working base list if possible.
    cp "$state/default.csv" "$state/counters.csv"
    if ! systemctl restart "$service" >&2 || ! wait_ready; then
        systemctl disable --now "$service" >&2
        fail metrics_unavailable
    fi
fi
touch "$state/complete"
result installed
