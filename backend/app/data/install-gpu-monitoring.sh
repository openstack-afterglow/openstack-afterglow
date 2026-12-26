#!/usr/bin/env bash
# One-line install, like k3s:  curl -sfL https://<afterglow>/install-gpu-monitoring.sh | sudo sh -s - install
# A piped run has no file to keep as afterglow-gpu or to resume from after a reboot, and sh cannot run the Bash
# below. So a piped run (sh, or bash -s) fetches this installer from the Afterglow that served it into a temporary
# file and runs that copy with Bash and the same arguments. Only POSIX sh is allowed up to the matching `fi`.
served_afterglow_url='__AFTERGLOW_SERVED_ORIGIN__'
if [ -z "${BASH_VERSION:-}" ] || [ -z "${BASH_SOURCE:-}" ]; then
  afterglow_gpu_origin=${AFTERGLOW_URL:-$served_afterglow_url}
  afterglow_gpu_origin=${afterglow_gpu_origin%/}
  case $afterglow_gpu_origin in
    https://* | http://*) ;;
    *)
      afterglow_gpu_origin=
      if [ -z "${BASH_VERSION:-}" ]; then
        echo 'Error: no Afterglow URL: pipe the installer from https://<afterglow>/install-gpu-monitoring.sh or set AFTERGLOW_URL.' >&2
        exit 1
      fi
      ;;
  esac
  # Without a known Afterglow, `bash -s` keeps running this stream in place (no reboot resume, no kept copy).
  if [ -n "$afterglow_gpu_origin" ]; then
    for afterglow_gpu_tool in bash curl mktemp; do
      if ! command -v "$afterglow_gpu_tool" >/dev/null 2>&1; then
        echo "Error: $afterglow_gpu_tool is required." >&2
        exit 1
      fi
    done
    afterglow_gpu_proto='=https'
    case $afterglow_gpu_origin in http://*) afterglow_gpu_proto='=http,https' ;; esac
    afterglow_gpu_copy=$(mktemp "${TMPDIR:-/tmp}/install-gpu-monitoring.XXXXXXXX") || exit 1
    if curl --disable --fail --silent --show-error --location --proto "$afterglow_gpu_proto" \
        --proto-redir "$afterglow_gpu_proto" --max-time 60 --output "$afterglow_gpu_copy" \
        "$afterglow_gpu_origin/install-gpu-monitoring.sh"; then
      # stdin is the rest of the pipe; prompts read /dev/tty.
      bash "$afterglow_gpu_copy" "$@" </dev/null
      afterglow_gpu_status=$?
    else
      echo "Error: could not download $afterglow_gpu_origin/install-gpu-monitoring.sh." >&2
      afterglow_gpu_status=1
    fi
    rm -f "$afterglow_gpu_copy"
    exit "$afterglow_gpu_status"
  fi
fi
set -euo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive

usage() {
  cat <<'EOF'
Usage: curl -sfL https://<afterglow>/install-gpu-monitoring.sh | sudo sh -s - [COMMAND] [options]
       sudo bash install-gpu-monitoring.sh [COMMAND] [options]
       sudo afterglow-gpu COMMAND [options]
       afterglow-gpu status

Install in one line (driver when none works, DCGM exporter, registration, reboot and resume when needed):
  curl -sfL https://<afterglow>/install-gpu-monitoring.sh | sudo sh -s - install
Every command below also works piped the same way, e.g. "| sudo sh -s - update --yes --reboot".
A piped run downloads this installer from the Afterglow that served it (or AFTERGLOW_URL) and runs that copy.

Manage the NVIDIA driver and DCGM monitoring on an Ubuntu 22.04 or 24.04 GPU guest (amd64 or arm64).
Keep a working NVIDIA driver by default. When a terminal is available, ask before changing it.

Every run as root keeps a copy of this installer at /opt/afterglow/install-gpu-monitoring.sh, links it as
/usr/local/bin/afterglow-gpu and remembers the Afterglow URL. Commands:
  afterglow-gpu install              Unattended install: same as --unattended --reboot --migrate-dcgm.
  afterglow-gpu status               Read-only driver, DCGM and update status (same as --check). No root needed.
  afterglow-gpu update               Download the newest installer from Afterglow, install a newer Ubuntu-recommended
                                     driver when there is one (never downgrade), upgrade DCGM to the newest
                                     packages, restart it and register with Afterglow again.
  afterglow-gpu reinstall            Reinstall the driver package and the DCGM packages, then register again.
  afterglow-gpu reinstall-monitoring Reinstall only the DCGM packages and keep the driver.
  afterglow-gpu register             Report this instance to Afterglow service discovery again.
  afterglow-gpu self-update          Only replace the installed installer with the newest copy from Afterglow.
  afterglow-gpu help                 Show this help.
Commands accept the options below, e.g. sudo afterglow-gpu update --yes --reboot.

Modes:
  --check                  Read-only status: installed driver, newest driver Ubuntu offers, and whether an
                           update is available. Exit 0 up to date, 10 update available, 11 no working driver.
  --tui                    Interactive menu (whiptail, dialog, or plain prompts) to choose and confirm the setup.
  --unattended             For cloud-init: no prompts, implies --yes, waits for APT locks, never reads a terminal.

Driver:
  --upgrade                Use the Ubuntu-recommended driver instead of keeping the current driver.
  --update                 Like --upgrade, but keep the current driver unless Ubuntu recommends a newer version,
                           and also --upgrade-monitoring. Used by "afterglow-gpu update".
  --driver-version BRANCH  Install an exact package branch, e.g. 580, 580-open, or 580-server-open.
  --reinstall-driver       Reinstall the installed driver packages (or the --driver-version branch) and rebuild DKMS.
  --yes, -y                Answer yes to confirmations.
  --reboot                 With --yes or --unattended: reboot when the new driver needs it and resume the setup
                           after boot. Needs an installer file: a saved file, the kept copy, or a piped run that
                           knows its Afterglow URL.

Monitoring:
  --skip-monitoring        Manage the driver only; do not install DCGM.
  --upgrade-monitoring     Upgrade the DCGM packages to the newest version and restart them, even when they work.
  --reinstall-monitoring   Reinstall the DCGM packages and restart them, even when they work.
  --migrate-dcgm           Allow replacing conflicting legacy DCGM packages (not the driver).
  --register-only          Only report this instance to Afterglow; the exporter must already serve metrics.
  --afterglow-url URL      Afterglow origin (e.g. https://cloud.example.com). After the exporter is ready,
                           report this instance to Afterglow service discovery. Also read from AFTERGLOW_URL,
                           then from the URL a previous run remembered, then from the Afterglow server that
                           served this installer. Without any of them, registration is skipped.
                           A failed registration never fails the install.
  --help                   Show this help.

Exit 2 after a driver package install if a reboot is required and --reboot was not given. Reboot and run the
same command again.
The installer never changes firewall rules.
EOF
}

fail() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

package_installed() {
  [[ $(dpkg-query -W -f='${Status}' "$1" 2>/dev/null) == 'install ok installed' ]]
}

probe_driver() {
  driver_version=
  smi_result=
  command -v nvidia-smi >/dev/null || return 1
  smi_result=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>&1) || return 1
  driver_version=${smi_result%%$'\n'*}
  [[ $driver_version =~ ^[0-9]+\.[0-9]+(\.[0-9]+)*$ ]]
}

candidate_version() {
  local policy
  policy=$(apt-cache policy "$1") || return 1
  awk '$1 == "Candidate:" && $2 != "(none)" {print $2; exit}' <<< "$policy"
}

install_driver() {
  local reinstall_option=()
  if [[ ${1-} == --reinstall ]]; then
    reinstall_option=(--reinstall)
    shift
  fi
  local plan action affected
  plan=$(apt-get --simulate install ${reinstall_option[@]+"${reinstall_option[@]}"} "$@") || fail "APT could not resolve $*."
  while read -r action affected _; do
    affected=${affected%%:*}
    case $action:$affected in
      Remv:nvidia-driver-*|Remv:nvidia-dkms-*|Remv:nvidia-headless-*|Remv:nvidia-open*|\
      Remv:nvidia-kernel-*|Remv:nvidia-utils-*|Remv:nvidia-compute-utils-*|\
      Remv:nvidia-firmware-*|Remv:nvidia-fabricmanager-*|Remv:nvidia-settings|\
      Remv:libnvidia-*|Remv:libcuda*|Remv:cuda-drivers*|Remv:linux-*nvidia*|\
      Remv:xserver-xorg-video-nvidia-*) ;;
      Remv:*) fail "Installing $* would remove non-driver package $affected." ;;
      Purg:*) fail "Installing $* would purge package $affected." ;;
    esac
  done <<< "$plan"
  apt-get install -y ${reinstall_option[@]+"${reinstall_option[@]}"} "$@"
}

install_keyring() (
  local_repo=$1
  keyring_dir=$(mktemp -d "${TMPDIR:-/tmp}/afterglow-gpu.XXXXXXXX")
  trap 'rm -rf -- "$keyring_dir"' EXIT
  keyring_file=$keyring_dir/cuda-keyring_1.1-1_all.deb
  curl --disable --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    --max-time 30 --output "$keyring_file" "$local_repo/${keyring_file##*/}"
  dpkg -i "$keyring_file"
)

# Ubuntu's own archive lags behind NVIDIA. `ubuntu-drivers` recommends from every enabled repository, so the
# NVIDIA CUDA repository must be enabled before the driver is chosen, or the first install gets an older
# branch than the one `update` would recommend moments later.
ensure_nvidia_repo() {
  package_installed cuda-keyring && return 0
  if ! command -v curl >/dev/null; then
    if (( !apt_updated )); then
      apt-get update
      apt_updated=1
    fi
    apt-get install -y --no-remove curl ca-certificates
  fi
  install_keyring "https://developer.download.nvidia.com/compute/cuda/repos/$cuda_release/$cuda_arch"
  apt_updated=0
}

metric_sample_present() {
  local metric=$1 metrics=$2
  grep -Eq "^${metric}(\\{[^}]*\\})?[[:space:]]+[^[:space:]]+" <<< "$metrics"
}

metrics_ready() {
  local metrics
  metrics=$(curl --disable --fail --silent --noproxy '*' --max-time 3 http://127.0.0.1:9400/metrics) || return 1
  if ! metric_sample_present DCGM_FI_DEV_GPU_UTIL "$metrics" &&
     ! metric_sample_present DCGM_FI_DEV_GPU_UTIL_RATIO "$metrics"; then
    return 1
  fi
  # FB_RESERVED is optional: images that ship their own default-counters.csv (and older exporters) omit it,
  # and Afterglow's VRAM queries treat a missing reserved series as zero.
  if metric_sample_present DCGM_FI_DEV_FB_USED "$metrics" &&
     metric_sample_present DCGM_FI_DEV_FB_FREE "$metrics"; then
    return 0
  fi
  if metric_sample_present DCGM_FI_DEV_FB_USED_BYTES "$metrics" &&
     metric_sample_present DCGM_FI_DEV_FB_CAPACITY_BYTES "$metrics"; then
    return 0
  fi
  return 1
}

# NVIDIA's list of counters leaves out what Afterglow draws as well: the power limit, the fan and why a clock is held
# down. They go below a marker at the end of the list, so that they can be taken away again without a trace.
counters_file=${AFTERGLOW_GPU_COUNTERS_FILE:-/etc/dcgm-exporter/default-counters.csv}
counters_marker='# Added by Afterglow (install-gpu-monitoring.sh)'

remove_added_counters() {
  local kept
  [[ -f $counters_file ]] && grep -Fqx "$counters_marker" "$counters_file" || return 0
  kept=$(mktemp "${TMPDIR:-/tmp}/afterglow-gpu-counters.XXXXXXXX")
  awk -v marker="$counters_marker" '$0 == marker {exit} {print}' "$counters_file" > "$kept"
  cat "$kept" > "$counters_file"
  rm -f "$kept"
}

add_missing_counters() {
  local entry added=() complete=1
  [[ -f $counters_file ]] || return 1
  local wanted=(
    'DCGM_FI_DEV_POWER_USAGE, gauge, Power draw (in W).'
    'DCGM_FI_DEV_POWER_MGMT_LIMIT, gauge, Power limit (in W).'
    'DCGM_FI_DEV_GPU_TEMP, gauge, GPU temperature (in C).'
    'DCGM_FI_DEV_MEMORY_TEMP, gauge, Memory temperature (in C).'
    'DCGM_FI_DEV_SM_CLOCK, gauge, SM clock frequency (in MHz).'
    'DCGM_FI_DEV_MEM_CLOCK, gauge, Memory clock frequency (in MHz).'
    'DCGM_FI_DEV_FAN_SPEED, gauge, Fan speed (in %).'
    'DCGM_FI_DEV_CLOCK_THROTTLE_REASONS, gauge, Why the clock is held down (bitmask).'
  )
  if grep -Eq '^[[:space:]]*DCGM_FI_DEV_GPU_UTIL_RATIO[[:space:]]*,' "$counters_file"; then
    wanted=(
      'DCGM_FI_DEV_BOARD_POWER_WATTS, gauge, Power draw (in W).'
      'DCGM_FI_DEV_BOARD_POWER_LIMIT_ENFORCED_WATTS, gauge, Power limit (in W).'
      'DCGM_FI_DEV_GPU_TEMP_CELSIUS, gauge, GPU temperature (in C).'
      'DCGM_FI_DEV_MEMORY_TEMP_CELSIUS, gauge, Memory temperature (in C).'
      'DCGM_FI_DEV_SM_CLOCK_HERTZ, gauge, SM clock frequency in hertz.'
      'DCGM_FI_DEV_MEMORY_CLOCK_HERTZ, gauge, Memory clock frequency in hertz.'
      'DCGM_FI_DEV_FAN_SPEED_RATIO, gauge, Fan speed as a ratio of its maximum speed.'
      'DCGM_FI_DEV_CLOCKS_EVENT_REASONS, gauge, Why the clock is held down (bitmask).'
    )
  fi
  for entry in "${wanted[@]}"; do
    if ! grep -Eq "^[[:space:]]*${entry%%,*}[[:space:]]*," "$counters_file"; then
      complete=0
    fi
  done
  (( !complete )) || return 1
  # Write the whole addition again: an older one may be shorter.
  remove_added_counters
  for entry in "${wanted[@]}"; do
    grep -Eq "^[[:space:]]*${entry%%,*}[[:space:]]*," "$counters_file" || added+=("$entry")
  done
  printf '%s\n' "$counters_marker" "${added[@]}" >> "$counters_file"
}

wait_for_metrics() {
  local attempt
  for attempt in 1 2 3 4 5; do
    if metrics_ready; then return 0; fi
    if (( attempt < 5 )); then sleep 2; fi
  done
  return 1
}

# Monitoring that works must keep working: an exporter that refuses the longer list gets its own list back.
extend_counters() {
  add_missing_counters || return 0
  systemctl restart nvidia-dcgm-exporter.service || true
  if wait_for_metrics; then
    printf 'Added GPU counters (power limit, fan, clock events) to %s.\n' "$counters_file"
    return 0
  fi
  remove_added_counters
  systemctl restart nvidia-dcgm-exporter.service || true
  wait_for_metrics || true
  printf 'Warning: the exporter did not accept the additional GPU counters; its own list was restored.\n' >&2
}

# Ask Afterglow service discovery to scrape this guest. Afterglow reads the instance IP from Nova and
# probes the exporter itself, so nothing here is trusted beyond the instance ID. Returns 1 when the
# registration was attempted and failed; install paths ignore that, "afterglow-gpu register" reports it.
register_with_afterglow() {
  local base=$1 meta id attempt response code body
  if [[ -z $base ]]; then
    printf 'Skipping Afterglow service discovery registration: pass --afterglow-url or set AFTERGLOW_URL.\n'
    return 0
  fi
  meta=$(curl --disable --fail --silent --noproxy '*' --max-time 3 \
    http://169.254.169.254/openstack/latest/meta_data.json) || meta=
  if [[ ! $meta =~ \"uuid\"[[:space:]]*:[[:space:]]*\"([0-9a-fA-F-]{36})\" ]]; then
    printf 'Warning: not registered with Afterglow: no OpenStack instance ID in the metadata service.\n' >&2
    return 1
  fi
  id=${BASH_REMATCH[1]}
  for attempt in 1 2 3; do
    response=$(curl --disable --silent --max-time 20 --header 'Content-Type: application/json' \
      --data "{\"instance_id\":\"$id\"}" --write-out $'\n%{http_code}' \
      "${base%/}/api/v1/sd/dcgm/register") || response=$'\n000'
    code=${response##*$'\n'}
    body=${response%$'\n'*}
    case $code in
      200)
        printf 'Registered %s with Afterglow service discovery: %s\n' "$id" "$body"
        return 0
        ;;
      000|502|503) (( attempt < 3 )) && sleep 5 ;;
      *) break ;;
    esac
  done
  printf 'Warning: NOT registered with Afterglow service discovery (HTTP %s): %s\n' "$code" "$body" >&2
  printf "Run 'sudo afterglow-gpu register' once the exporter port is reachable from Afterglow.\n" >&2
  return 1
}

# ---- Installed command set (afterglow-gpu) ----------------------------------------------------

# Keep this installer at a stable path, link it as afterglow-gpu, and remember the Afterglow URL so the
# commands work without repeating it. A streamed install (curl | bash) has no file to keep; it downloads
# one from Afterglow when the URL is known.
install_command_set() {
  local source=${BASH_SOURCE[0]:-} staged
  mkdir -p -- "$gpu_home" "$gpu_bin"
  if [[ -f $source ]]; then
    if [[ ! $source -ef $installed_installer ]]; then
      staged=$(mktemp "$gpu_home/.install-gpu-monitoring.XXXXXXXX")
      cp -- "$source" "$staged"
      chmod 0755 "$staged"
      mv -f -- "$staged" "$installed_installer"
    fi
  elif [[ ! -f $installed_installer && -n $afterglow_url ]]; then
    self_update_installer || true
  fi
  if [[ -n $afterglow_url ]]; then
    printf 'AFTERGLOW_URL=%s\n' "${afterglow_url%/}" > "$gpu_config"
  fi
  if [[ -f $installed_installer ]]; then
    ln -sfn -- "$installed_installer" "$gpu_bin/afterglow-gpu"
    printf "Installer kept at %s. Later checks and updates: 'afterglow-gpu help'.\n" "$installed_installer"
  fi
}

# Replace the kept installer with the newest copy Afterglow serves. Only a Bash script that parses and
# carries the afterglow-gpu command set replaces it. Returns 1 when nothing could be installed.
self_update_installer() {
  local source=${afterglow_url%/}/install-gpu-monitoring.sh download protocols='=https'
  [[ $afterglow_url != http://* ]] || protocols='=http,https'
  mkdir -p -- "$gpu_home" "$gpu_bin"
  download=$(mktemp "$gpu_home/.install-gpu-monitoring.XXXXXXXX")
  if ! curl --disable --fail --silent --show-error --location --proto "$protocols" --proto-redir "$protocols" \
      --max-time 60 --output "$download" "$source"; then
    rm -f -- "$download"
    printf 'Warning: could not download the installer from %s.\n' "$source" >&2
    return 1
  fi
  if [[ $(head -n 1 "$download") != '#!/usr/bin/env bash' ]] || ! grep -q 'afterglow-gpu self-update' "$download" ||
     ! "$BASH" -n "$download"; then
    rm -f -- "$download"
    printf 'Warning: %s did not return a valid Afterglow GPU installer.\n' "$source" >&2
    return 1
  fi
  if [[ -f $installed_installer ]] && cmp -s -- "$download" "$installed_installer"; then
    rm -f -- "$download"
    printf 'Installer is already the newest version from %s.\n' "$source"
  else
    chmod 0755 "$download"
    mv -f -- "$download" "$installed_installer"
    printf 'Installed the newest installer from %s at %s.\n' "$source" "$installed_installer"
  fi
  ln -sfn -- "$installed_installer" "$gpu_bin/afterglow-gpu"
}

# ---- Status and version checks (read-only) ----------------------------------------------------

# 580.105.08, 1:580.105.08-0ubuntu1 -> 580.105.08
version_core() {
  local version=${1#*:}
  printf '%s' "${version%%-*}"
}

# True when dotted version $1 is older than $2.
version_lt() {
  local -a left right
  local index x y
  IFS=. read -ra left <<< "$1"
  IFS=. read -ra right <<< "$2"
  for (( index = 0; index < ${#left[@]} || index < ${#right[@]}; index++ )); do
    x=${left[index]:-0}
    y=${right[index]:-0}
    [[ $x =~ ^[0-9]+$ ]] || x=0
    [[ $y =~ ^[0-9]+$ ]] || y=0
    (( 10#$x < 10#$y )) && return 0
    (( 10#$x > 10#$y )) && return 1
  done
  return 1
}

installed_driver_package() {
  dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' 'nvidia-driver-*' 2>/dev/null |
    awk '$1 == "ii" && $2 ~ /^nvidia-driver-[0-9]+(-server(-open)?|-open)?$/ {print $2; exit}' || true
}

# Display and tie-break order of the variants of one driver branch:
# -open (0) < -server-open (1) < plain (2) < -server (3).
driver_rank() {
  case ${1#nvidia-driver-} in
    *-server-open) printf 1 ;;
    *-open) printf 0 ;;
    *-server) printf 3 ;;
    *) printf 2 ;;
  esac
}

# Newline-separated nvidia-driver-* list: highest branch first, then -open, -server-open, plain, -server.
sorted_driver_packages() {
  local package branch
  while read -r package; do
    [[ -n $package ]] || continue
    branch=${package#nvidia-driver-}
    branch=${branch%%-*}
    printf '%s %s %s\n' "$branch" "$(driver_rank "$package")" "$package"
  done <<< "$1" | sort -k1,1nr -k2,2n -k3,3 | awk '{print $3}'
}

# Newest package in the list: highest branch, then highest candidate version within the branch,
# then the variant order above, so the result does not depend on the order ubuntu-drivers lists them.
newest_driver_package() {
  local package best= best_branch=-1 best_version= best_rank=0 branch rank version candidate take
  while read -r package; do
    [[ -n $package ]] || continue
    branch=${package#nvidia-driver-}
    branch=${branch%%-*}
    (( branch >= best_branch )) || continue
    rank=$(driver_rank "$package")
    candidate=$(candidate_version "$package") || candidate=
    version=$(version_core "$candidate")
    take=0
    if (( branch > best_branch )); then
      take=1
    elif version_lt "$best_version" "$version"; then
      take=1
    elif ! version_lt "$version" "$best_version" && (( rank < best_rank )); then
      take=1
    fi
    if (( take )); then
      best=$package
      best_branch=$branch
      best_version=$version
      best_rank=$rank
    fi
  done <<< "$1"
  printf '%s' "$best"
}

# Fills the globals used by print_status and the TUI. Needs probe_driver to have run.
collect_status() {
  local recommendations candidate
  module_version=$(modinfo -F version nvidia 2>/dev/null) || module_version=
  installed_pkg=$(installed_driver_package)
  rec_pkg=
  rec_version=
  newest_pkg=
  newest_version=
  available_pkgs=
  if command -v ubuntu-drivers >/dev/null; then
    recommendations=$(ubuntu-drivers devices 2>/dev/null) || recommendations=
    rec_pkg=$(awk '/^[[:space:]]*driver[[:space:]]*:/ && / recommended[[:space:]]*$/ {
      if ($3 ~ /^nvidia-driver-[0-9]+(-server(-open)?|-open)?$/) {print $3; exit}
    }' <<< "$recommendations")
    available_pkgs=$(awk '/^[[:space:]]*driver[[:space:]]*:/ &&
      $3 ~ /^nvidia-driver-[0-9]+(-server(-open)?|-open)?$/ {print $3}' <<< "$recommendations")
    newest_pkg=$(newest_driver_package "$available_pkgs")
    if [[ -n $rec_pkg ]]; then
      candidate=$(candidate_version "$rec_pkg") || candidate=
      [[ -z $candidate ]] || rec_version=$(version_core "$candidate")
    fi
    if [[ -n $newest_pkg ]]; then
      candidate=$(candidate_version "$newest_pkg") || candidate=
      [[ -z $candidate ]] || newest_version=$(version_core "$candidate")
    fi
  fi
  status_code=0
  if [[ -z $driver_version ]]; then
    status_code=11
    status_text='NO WORKING DRIVER. Install one with --upgrade, or use --tui.'
  elif [[ -z $rec_version ]]; then
    status_text='Working driver. Ubuntu offered no recommendation to compare with.'
  elif (( ${driver_version%%.*} > ${rec_version%%.*} )); then
    status_text="UP TO DATE. Installed branch ${driver_version%%.*} is newer than Ubuntu's recommendation ($rec_pkg)."
  elif (( ${driver_version%%.*} < ${rec_version%%.*} )) || version_lt "$driver_version" "$rec_version"; then
    status_code=10
    status_text="UPDATE AVAILABLE: $driver_version -> $rec_version ($rec_pkg). Use --upgrade, or --tui."
  else
    status_text='UP TO DATE with the Ubuntu-recommended driver.'
  fi
}

print_status() {
  local reboot_needed=no
  if [[ -e /run/reboot-required ]] || [[ -n $module_version && -n $driver_version && $module_version != "$driver_version" ]]; then
    reboot_needed=yes
  fi
  printf 'Loaded driver    : %s\n' "${driver_version:-none (${smi_result:-nvidia-smi unavailable})}"
  if [[ -n $installed_pkg ]]; then
    printf 'Driver package   : %s\n' "$installed_pkg"
  fi
  if [[ -n $module_version ]]; then
    printf 'Installed module : %s\n' "$module_version"
  fi
  if [[ -n $rec_pkg ]]; then
    printf 'Recommended      : %s %s\n' "$rec_pkg" "${rec_version:-(no APT candidate)}"
  else
    printf 'Recommended      : unknown (ubuntu-drivers unavailable or no recommendation)\n'
  fi
  if [[ -n $newest_pkg && $newest_pkg != "$rec_pkg" ]]; then
    printf 'Newest branch    : %s %s (not the Ubuntu recommendation)\n' "$newest_pkg" "${newest_version:-(no APT candidate)}"
  fi
  printf 'Status           : %s\n' "$status_text"
  if systemctl is-active --quiet nvidia-dcgm.service && systemctl is-active --quiet nvidia-dcgm-exporter.service; then
    printf 'DCGM monitoring  : running\n'
  else
    printf 'DCGM monitoring  : not running\n'
  fi
  printf 'Reboot required  : %s\n' "$reboot_needed"
}

# ---- Unattended resume after reboot -----------------------------------------------------------

cleanup_resume() {
  local state_dir=${AFTERGLOW_GPU_STATE_DIR:-/var/lib/afterglow-gpu}
  local unit_dir=${AFTERGLOW_GPU_UNIT_DIR:-/etc/systemd/system}
  systemctl disable afterglow-gpu-resume.service >/dev/null 2>&1 || true
  rm -f -- "$unit_dir/afterglow-gpu-resume.service"
  if [[ ${state_dir##*/} == afterglow-gpu* ]]; then
    rm -rf -- "$state_dir"
  fi
  systemctl daemon-reload >/dev/null 2>&1 || true
}

finish() {
  if [[ -n ${apt_conf-} ]]; then
    rm -f -- "$apt_conf"
  fi
  if [[ -n ${AFTERGLOW_GPU_RESUME-} ]]; then
    cleanup_resume
  fi
}

# Save this installer, schedule one boot-time rerun with the same intent, and reboot.
schedule_resume_reboot() {
  local state_dir=${AFTERGLOW_GPU_STATE_DIR:-/var/lib/afterglow-gpu}
  local unit_dir=${AFTERGLOW_GPU_UNIT_DIR:-/etc/systemd/system}
  local -a resume_args=()
  if (( unattended )); then resume_args+=(--unattended); else resume_args+=(--yes); fi
  if (( upgrade_requested )); then resume_args+=(--upgrade); fi
  if (( update_mode )); then resume_args+=(--update); fi
  if (( upgrade_monitoring )); then resume_args+=(--upgrade-monitoring); fi
  if (( reinstall_monitoring )); then resume_args+=(--reinstall-monitoring); fi
  if [[ -n $forced_branch ]]; then resume_args+=(--driver-version "$forced_branch"); fi
  if (( migrate_dcgm )); then resume_args+=(--migrate-dcgm); fi
  if (( skip_monitoring )); then resume_args+=(--skip-monitoring); fi
  if [[ -n $afterglow_url ]]; then resume_args+=(--afterglow-url "$afterglow_url"); fi
  mkdir -p -- "$state_dir" "$unit_dir"
  cp -- "${BASH_SOURCE[0]}" "$state_dir/install-gpu-monitoring.sh"
  printf '%s\n' "${resume_args[@]}" > "$state_dir/args"
  cat > "$state_dir/resume.sh" <<RESUME
#!/bin/bash
set -eu
export AFTERGLOW_GPU_RESUME=1 AFTERGLOW_GPU_STATE_DIR='$state_dir' AFTERGLOW_GPU_UNIT_DIR='$unit_dir'
mapfile -t args < '$state_dir/args'
exec /bin/bash '$state_dir/install-gpu-monitoring.sh' "\${args[@]}"
RESUME
  chmod 0755 "$state_dir/resume.sh"
  cat > "$unit_dir/afterglow-gpu-resume.service" <<UNIT
[Unit]
Description=Resume Afterglow GPU setup after reboot
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
TimeoutStartSec=0
ExecStart=/bin/bash $state_dir/resume.sh

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  systemctl enable afterglow-gpu-resume.service
  printf 'A reboot is required to load the NVIDIA driver. Setup resumes automatically after boot.\n'
  systemctl --no-block reboot
}

confirm_reinstall() {
  local answer=
  if (( assume_yes )); then
    return 0
  fi
  if { exec 3<>/dev/tty; } 2>/dev/null; then
    printf 'Reinstall NVIDIA driver package %s? Running GPU workloads may be interrupted. [y/N] ' "$1" >&3
    read -r answer <&3 || answer=
    exec 3>&-
    case $answer in y|Y|yes|Yes|YES) return 0 ;; esac
    fail 'Driver reinstall cancelled.'
  fi
  fail 'Reinstalling the NVIDIA driver needs confirmation: rerun with --yes.'
}

# ---- TUI --------------------------------------------------------------------------------------

ui_cancel() {
  printf 'Cancelled; nothing was changed.\n' >&2
  exit 1
}

ui_open() {
  ui_tty=${AFTERGLOW_GPU_TTY:-/dev/tty}
  { : <>"$ui_tty"; } 2>/dev/null || fail '--tui needs an interactive terminal.'
  if command -v whiptail >/dev/null; then
    ui_tool=whiptail
  elif command -v dialog >/dev/null; then
    ui_tool=dialog
  else
    ui_tool=plain
  fi
}

# whiptail and dialog draw on stdout and print the answer on stderr; keep the screen on the terminal and
# return the answer through the command substitution.
ui_run() {
  "$ui_tool" "$@" 3>&1 1>"$ui_tty" 2>&3 <"$ui_tty"
}

plain_ask() {
  local answer
  IFS= read -r answer <"$ui_tty" || ui_cancel
  printf '%s' "$answer"
}

ui_msg() {
  if [[ $ui_tool == plain ]]; then
    printf '\n== %s ==\n%s\n' "$1" "$2" >"$ui_tty"
  else
    ui_run --title "$1" --msgbox "$2" 22 78 >/dev/null || true
  fi
}

ui_yesno() {
  local answer
  if [[ $ui_tool == plain ]]; then
    printf '\n== %s ==\n%s [y/N] ' "$1" "$2" >"$ui_tty"
    answer=$(plain_ask)
    [[ $answer == [yY] || $answer == [yY][eE][sS] ]]
  else
    ui_run --title "$1" --yesno "$2" 16 78 >/dev/null
  fi
}

ui_input() {
  local answer
  if [[ $ui_tool == plain ]]; then
    printf '\n== %s ==\n%s [%s] ' "$1" "$2" "$3" >"$ui_tty"
    answer=$(plain_ask)
    printf '%s' "${answer:-$3}"
  else
    ui_run --title "$1" --inputbox "$2" 12 78 "$3" || ui_cancel
  fi
}

# ui_menu TITLE TEXT TAG ITEM [TAG ITEM...] prints the chosen tag.
ui_menu() {
  local title=$1 text=$2 tag
  local -a tags=()
  local index=1
  shift 2
  if [[ $ui_tool == plain ]]; then
    printf '\n== %s ==\n%s\n' "$title" "$text" >"$ui_tty"
    while (( $# )); do
      tags+=("$1")
      printf '  %d) %s\n' "$index" "$2" >"$ui_tty"
      index=$((index + 1))
      shift 2
    done
    printf 'Choose [1-%d]: ' "${#tags[@]}" >"$ui_tty"
    tag=$(plain_ask)
    [[ $tag =~ ^[0-9]+$ ]] && (( tag >= 1 && tag <= ${#tags[@]} )) || ui_cancel
    printf '%s' "${tags[tag-1]}"
  else
    ui_run --title "$title" --menu "$text" 20 78 10 "$@" || ui_cancel
  fi
}

# Interactive configuration. Sets upgrade, forced_branch, reinstall, skip_monitoring and afterglow_url.
run_tui() {
  local choice package url summary
  local -a items=()
  ui_open
  ensure_nvidia_repo
  if (( !apt_updated )); then
    apt-get update
    apt_updated=1
  fi
  if ! command -v ubuntu-drivers >/dev/null; then
    apt-get install -y --no-remove ubuntu-drivers-common
  fi
  collect_status
  ui_msg 'Afterglow GPU setup' "$(print_status)"
  if [[ -n $driver_version ]]; then
    items+=(keep 'Keep the current driver')
  fi
  if [[ -n $rec_pkg ]]; then
    if [[ -n $driver_version ]]; then
      items+=(update "Update to the Ubuntu-recommended driver ($rec_pkg ${rec_version:-?})")
    else
      items+=(update "Install the Ubuntu-recommended driver ($rec_pkg ${rec_version:-?})")
    fi
  fi
  if [[ -n $available_pkgs ]]; then
    items+=(branch 'Choose a specific driver branch')
  fi
  if [[ -n $installed_pkg ]]; then
    items+=(reinstall "Reinstall the current driver ($installed_pkg)")
  fi
  items+=(quit 'Quit without changes')
  choice=$(ui_menu 'Driver' 'What should happen to the NVIDIA driver?' "${items[@]}")
  summary='Driver     : '
  case $choice in
    quit) printf 'No changes made.\n'; exit 0 ;;
    keep) summary+='keep the current driver' ;;
    update) upgrade=1; summary+="install $rec_pkg" ;;
    reinstall) reinstall=1; summary+="reinstall $installed_pkg" ;;
    branch)
      items=()
      while read -r package; do
        [[ -z $package ]] || items+=("$package" "${package#nvidia-driver-}")
      done <<< "$(sorted_driver_packages "$available_pkgs")"
      package=$(ui_menu 'Driver branch' 'Choose the driver package to install.' "${items[@]}")
      forced_branch=${package#nvidia-driver-}
      upgrade=1
      summary+="install $package"
      ;;
  esac
  if ui_yesno 'DCGM monitoring' 'Install the NVIDIA DCGM exporter (GPU metrics on port 9400)?'; then
    skip_monitoring=0
    summary+=$'\nMonitoring : install DCGM exporter'
    if [[ -z $afterglow_url ]]; then
      while :; do
        url=$(ui_input 'Afterglow service discovery' 'Afterglow URL to register this instance with (leave empty to skip):' '')
        [[ -z $url || $url =~ ^https?://[^/[:space:]]+/?$ ]] && break
        ui_msg 'Invalid URL' 'Use the form https://host[:port].'
      done
      afterglow_url=$url
    fi
    summary+=$'\nRegistration: '"${afterglow_url:-skipped}"
  else
    skip_monitoring=1
    summary+=$'\nMonitoring : skipped'
  fi
  ui_yesno 'Confirm' "$summary"$'\n\nApply these changes now?' || { printf 'No changes made.\n'; exit 0; }
  assume_yes=1
}

# Parse the whole install block before doing any work, including when streamed.
(
upgrade=0
upgrade_requested=0
forced_branch=
migrate_dcgm=0
check=0
tui=0
unattended=0
assume_yes=0
reinstall=0
reboot=0
skip_monitoring=0
driver_changed=0
update_mode=0
upgrade_monitoring=0
reinstall_monitoring=0
register_only=0
self_update=0
self_update_only=0
gpu_home=${AFTERGLOW_GPU_HOME:-/opt/afterglow}
gpu_bin=${AFTERGLOW_GPU_BIN_DIR:-/usr/local/bin}
installed_installer=$gpu_home/install-gpu-monitoring.sh
gpu_config=$gpu_home/gpu-monitoring.conf
afterglow_url=${AFTERGLOW_URL-}
# "afterglow-gpu COMMAND [options]": each command is a fixed option set; options after it still apply.
if (( $# )) && [[ $1 != -* ]]; then
  command_name=$1
  shift
  case $command_name in
    install) set -- --unattended --reboot --migrate-dcgm "$@" ;;
    status) set -- --check "$@" ;;
    update) self_update=1; set -- --update --migrate-dcgm "$@" ;;
    reinstall) set -- --reinstall-driver --reinstall-monitoring --migrate-dcgm "$@" ;;
    reinstall-monitoring) set -- --reinstall-monitoring --migrate-dcgm "$@" ;;
    register) set -- --register-only "$@" ;;
    self-update) self_update=1; self_update_only=1 ;;
    help) usage; exit 0 ;;
    *) fail "Unknown command: $command_name (see 'afterglow-gpu help')." ;;
  esac
fi
command_args=("$@")
while (( $# )); do
  case $1 in
    --help|-h) usage; exit 0 ;;
    --upgrade) upgrade=1; upgrade_requested=1; shift ;;
    --update) update_mode=1; upgrade=1; upgrade_monitoring=1; shift ;;
    --driver-version)
      (( $# >= 2 )) || fail '--driver-version requires a package branch.'
      [[ $2 =~ ^[0-9]+(-server(-open)?|-open)?$ ]] || fail "Invalid NVIDIA driver package branch: $2"
      forced_branch=$2
      upgrade=1
      shift 2
      ;;
    --migrate-dcgm) migrate_dcgm=1; shift ;;
    --check) check=1; shift ;;
    --tui) tui=1; shift ;;
    --unattended) unattended=1; assume_yes=1; shift ;;
    --yes|-y) assume_yes=1; shift ;;
    --reinstall-driver) reinstall=1; shift ;;
    --reboot) reboot=1; shift ;;
    --skip-monitoring) skip_monitoring=1; shift ;;
    --upgrade-monitoring) upgrade_monitoring=1; shift ;;
    --reinstall-monitoring) reinstall_monitoring=1; shift ;;
    --register-only) register_only=1; shift ;;
    --afterglow-url)
      (( $# >= 2 )) || fail '--afterglow-url requires an Afterglow origin.'
      [[ $2 =~ ^https?://[^/[:space:]]+/?$ ]] || fail "Invalid Afterglow URL (expected https://host[:port]): $2"
      afterglow_url=$2
      shift 2
      ;;
    *) fail "Unknown option: $1 (see --help)." ;;
  esac
done
# The URL a previous run remembered; only a well-formed origin line is read, the file is never sourced.
if [[ -z $afterglow_url && -f $gpu_config ]]; then
  while IFS= read -r config_line || [[ -n $config_line ]]; do
    if [[ $config_line =~ ^AFTERGLOW_URL=(https?://[^/[:space:]]+)/?$ ]]; then
      afterglow_url=${BASH_REMATCH[1]}
    fi
  done < "$gpu_config"
fi
# served_afterglow_url (top of file) holds the public origin of the Afterglow that served this copy.
if [[ -z $afterglow_url && $served_afterglow_url =~ ^https?://[^/[:space:]]+$ ]]; then
  afterglow_url=$served_afterglow_url
fi
[[ -z $afterglow_url || $afterglow_url =~ ^https?://[^/[:space:]]+/?$ ]] ||
  fail "Invalid Afterglow URL (expected https://host[:port]): $afterglow_url"

if (( check )) && (( upgrade || reinstall || tui || unattended || assume_yes || reboot || skip_monitoring || migrate_dcgm ||
                     upgrade_monitoring || reinstall_monitoring || register_only )); then
  fail '--check changes nothing and cannot be combined with other action options.'
fi
if (( register_only )) && (( upgrade || reinstall || tui || skip_monitoring || upgrade_monitoring || reinstall_monitoring )); then
  fail '--register-only only registers an already working exporter and cannot be combined with install options.'
fi
(( !(skip_monitoring && (upgrade_monitoring || reinstall_monitoring)) )) ||
  fail '--skip-monitoring cannot be combined with --upgrade-monitoring or --reinstall-monitoring.'
(( !(tui && unattended) )) || fail '--tui and --unattended cannot be combined.'
(( !(reinstall && upgrade_requested) )) ||
  fail '--reinstall-driver cannot be combined with --upgrade; add --driver-version to reinstall a specific branch.'
(( !reboot )) || (( assume_yes )) || fail '--reboot requires --unattended or --yes.'
(( !reboot )) || [[ -f ${BASH_SOURCE[0]:-} ]] ||
  fail '--reboot needs an installer file: save it first, or pipe it from your Afterglow (it then fetches a copy).'

is_root=0
if [[ $(id -u) == 0 ]]; then is_root=1; fi
(( is_root )) || (( check )) || fail 'Run this installer as root (sudo).'

if (( self_update )); then
  if [[ -n $afterglow_url ]]; then
    if ! self_update_installer; then
      (( !self_update_only )) || fail 'The installer was not updated.'
      printf 'Warning: continuing with the installed copy.\n' >&2
    fi
  else
    (( !self_update_only )) ||
      fail 'No Afterglow URL is known: rerun the installer once with --afterglow-url https://<afterglow host>.'
    printf 'Skipping installer self-update: no Afterglow URL is known (pass --afterglow-url).\n' >&2
  fi
  (( !self_update_only )) || exit 0
  # Continue with the newest code: the kept installer runs the same options.
  if [[ -f $installed_installer ]]; then
    exec /bin/bash "$installed_installer" ${command_args[@]+"${command_args[@]}"}
  fi
fi
if (( assume_yes )); then
  export NEEDRESTART_MODE=a NEEDRESTART_SUSPEND=1 APT_LISTCHANGES_FRONTEND=none
fi
# Never stop at a dpkg conffile prompt (a piped or cloud-init run has no terminal, and an image may ship its
# own /etc/dcgm-exporter/default-counters.csv): keep locally changed configuration files. Unattended runs
# also wait for APT locks.
apt_conf=
if (( !check )); then
  apt_conf=$(mktemp "${TMPDIR:-/tmp}/afterglow-gpu-apt.XXXXXXXX")
  printf 'DPkg::Options { "--force-confdef"; "--force-confold"; };\n' > "$apt_conf"
  if (( unattended )); then
    printf 'DPkg::Lock::Timeout "600";\nAcquire::Retries "3";\n' >> "$apt_conf"
  fi
  export APT_CONFIG=$apt_conf
fi
trap finish EXIT
os_release=$(awk -F= '$1 == "ID" {id=$2} $1 == "VERSION_ID" {version=$2}
  END {gsub(/"/, "", id); gsub(/"/, "", version); print id, version}' /etc/os-release)
read -r distro version <<< "$os_release"
case $distro:$version in
  ubuntu:22.04|ubuntu:24.04) cuda_release=ubuntu${version//./} ;;
  *) fail "Unsupported OS: $distro $version. Use Ubuntu 22.04 or 24.04." ;;
esac
arch=$(dpkg --print-architecture)
case $arch in
  amd64) cuda_arch=x86_64 ;;
  arm64) cuda_arch=sbsa ;;
  *) fail "Unsupported architecture: $arch. Use amd64 or arm64." ;;
esac
printf 'OS: Ubuntu %s (%s)\n' "$version" "$arch"

apt_updated=0
if ! command -v lspci >/dev/null; then
  (( is_root )) || fail 'lspci (pciutils) is not installed; rerun as root to install it.'
  apt-get update
  apt_updated=1
  apt-get install -y --no-remove pciutils
fi
pci_devices=$(lspci -nn -d 10de:) || fail 'Could not inspect NVIDIA PCI devices.'
gpus=$(awk '/\[(03|12)[[:xdigit:]][[:xdigit:]]\]:/ {print}' <<< "$pci_devices")
[[ -n $gpus ]] || fail 'No NVIDIA GPU detected in PCI inventory.'
printf 'NVIDIA GPUs:\n%s\n' "$gpus"

smi_result=
driver_version=
if probe_driver; then
  printf 'NVIDIA driver: %s (nvidia-smi works)\n' "$driver_version"
else
  printf 'No working NVIDIA driver: %s\n' "${smi_result:-nvidia-smi unavailable or returned no driver version}"
fi

if (( check )); then
  if (( is_root )); then
    if (( !apt_updated )); then
      apt-get update
      apt_updated=1
    fi
    if ! command -v ubuntu-drivers >/dev/null; then
      apt-get install -y --no-remove ubuntu-drivers-common
    fi
  fi
  collect_status
  print_status
  if [[ -f $installed_installer ]]; then
    printf 'Installer        : %s (afterglow-gpu)\n' "$installed_installer"
  else
    printf 'Installer        : not kept yet (run the installer once as root)\n'
  fi
  printf 'Afterglow URL    : %s\n' "${afterglow_url:-not configured}"
  if (( !is_root )) && ! command -v ubuntu-drivers >/dev/null; then
    printf 'Install ubuntu-drivers-common or rerun as root to compare with the recommended driver.\n'
  fi
  exit "$status_code"
fi

if (( tui )); then
  run_tui
fi
install_command_set

if (( register_only )); then
  [[ -n $afterglow_url ]] ||
    fail 'No Afterglow URL is known: pass --afterglow-url https://<afterglow host>.'
  metrics_ready ||
    fail "DCGM exporter does not serve GPU metrics at http://127.0.0.1:9400/metrics. Run 'sudo afterglow-gpu reinstall-monitoring'."
  register_with_afterglow "$afterglow_url" || exit 1
  exit 0
fi

if [[ -n $driver_version ]]; then
  if (( !upgrade && !reinstall && !tui && !unattended )) && { exec 3<>/dev/tty; } 2>/dev/null; then
    printf 'Upgrade to the Ubuntu-recommended NVIDIA driver? [y/N] ' >&3
    if read -r answer <&3; then
      case $answer in y|Y|yes|Yes|YES) upgrade=1 ;; esac
    fi
    exec 3>&-
  fi
else
  upgrade=1
fi

if (( upgrade || reinstall )); then
  ensure_nvidia_repo
  if (( !apt_updated )); then
    apt-get update
    apt_updated=1
  fi
  installed_now=
  keep_reason=
  if (( reinstall )); then
    installed_now=$(installed_driver_package)
  fi
  if [[ -n $forced_branch ]]; then
    driver_package=nvidia-driver-$forced_branch
  elif [[ -n $installed_now ]]; then
    driver_package=$installed_now
  else
    if ! command -v ubuntu-drivers >/dev/null; then
      apt-get install -y --no-remove ubuntu-drivers-common
    fi
    recommendations=$(ubuntu-drivers devices) || fail 'Ubuntu driver detection failed.'
    driver_package=$(awk '/^[[:space:]]*driver[[:space:]]*:/ && / recommended[[:space:]]*$/ {
      if ($3 ~ /^nvidia-driver-[0-9]+(-server(-open)?|-open)?$/) {print $3; exit}
    }' <<< "$recommendations")
    if [[ -z $driver_package ]]; then
      (( update_mode )) && [[ -n $driver_version ]] ||
        fail 'Ubuntu did not recommend an NVIDIA driver package for this GPU.'
      keep_reason='Ubuntu recommends no NVIDIA driver package to compare with'
    fi
  fi
  # An update keeps a working driver that is already at least as new as Ubuntu's recommendation.
  if [[ -z $keep_reason ]]; then
    requested_branch=${driver_package#nvidia-driver-}
    requested_branch=${requested_branch%%-*}
    if [[ -z $forced_branch && -n $driver_version && ${driver_version%%.*} -gt $requested_branch ]]; then
      (( update_mode )) ||
        fail "Ubuntu recommends older branch $requested_branch; keeping NVIDIA driver $driver_version. Use --driver-version to select a different branch explicitly."
      keep_reason="installed branch ${driver_version%%.*} is newer than Ubuntu's recommendation ($driver_package)"
    fi
  fi
  if [[ -z $keep_reason ]]; then
    candidate=$(candidate_version "$driver_package") || fail "Could not inspect the APT candidate for $driver_package."
    candidate=${candidate#*:}
    [[ $candidate == "$requested_branch".* ]] || fail "No matching APT candidate for $driver_package. Check your enabled repositories."
    if (( update_mode && !reinstall )) && [[ -z $forced_branch && -n $driver_version ]] &&
       ! version_lt "$driver_version" "$(version_core "$candidate")"; then
      keep_reason="it is up to date with Ubuntu's recommendation ($driver_package $(version_core "$candidate"))"
    fi
  fi

  if [[ -n $keep_reason ]]; then
    printf 'Keeping working NVIDIA driver %s: %s.\n' "$driver_version" "$keep_reason"
  else
    driver_install=("$driver_package")
    if (( reinstall )) && package_installed "$driver_package"; then
      dkms_package=nvidia-dkms-${driver_package#nvidia-driver-}
      if package_installed "$dkms_package"; then
        driver_install+=("$dkms_package")
      fi
      confirm_reinstall "$driver_package"
      printf 'Reinstalling NVIDIA driver package: %s\n' "${driver_install[*]}"
      install_driver --reinstall "${driver_install[@]}"
    else
      printf 'Installing NVIDIA driver package: %s\n' "$driver_package"
      install_driver "$driver_package"
    fi
    driver_changed=1
    if ! probe_driver && command -v modprobe >/dev/null; then
      modprobe nvidia || true
      probe_driver || true
    fi
    installed_module=$(modinfo -F version nvidia 2>/dev/null) || installed_module=
    if [[ ! $driver_version =~ ^${requested_branch}\.[0-9]+(\.[0-9]+)*$ ||
          ( -n $installed_module && $installed_module != "$driver_version" ) ]]; then
      if [[ -n $installed_module || -e /run/reboot-required ]]; then
        if (( reboot )); then
          schedule_resume_reboot
          exit 0
        fi
        printf 'NVIDIA driver not ready. Reboot required; reboot and run the same command again. DCGM was not changed.\n' >&2
        exit 2
      fi
      fail "NVIDIA driver not ready after installing $driver_package: ${smi_result:-nvidia-smi unavailable}. Check the NVIDIA kernel module and Secure Boot. DCGM was not changed."
    fi
    printf 'NVIDIA driver: %s (nvidia-smi works)\n' "$driver_version"
  fi
else
  printf 'Keeping working NVIDIA driver %s.\n' "$driver_version"
fi

if (( driver_changed )) && systemctl is-active --quiet nvidia-dcgm.service; then
  systemctl restart nvidia-dcgm.service nvidia-dcgm-exporter.service || true
fi
if (( skip_monitoring )); then
  printf 'Skipping DCGM monitoring (--skip-monitoring).\n'
  exit 0
fi

if ! command -v curl >/dev/null; then
  if (( !apt_updated )); then
    apt-get update
    apt_updated=1
  fi
  apt-get install -y --no-remove curl ca-certificates
fi

if (( !upgrade_monitoring && !reinstall_monitoring )) &&
   systemctl is-active --quiet nvidia-dcgm.service &&
   systemctl is-active --quiet nvidia-dcgm-exporter.service && metrics_ready; then
  systemctl enable nvidia-dcgm.service nvidia-dcgm-exporter.service
  printf 'DCGM monitoring already works at http://127.0.0.1:9400/metrics.\n'
  extend_counters
  register_with_afterglow "$afterglow_url" || true
  exit 0
fi

remove=()
for legacy in datacenter-gpu-manager datacenter-gpu-manager-config; do
  if package_installed "$legacy"; then
    remove+=("$legacy")
  fi
done
if (( ${#remove[@]} )); then
  (( migrate_dcgm )) || fail "Replacing legacy DCGM requires removing: ${remove[*]}. Rerun with --migrate-dcgm to approve."
  printf 'Replacing legacy DCGM packages: %s\n' "${remove[*]}"
fi

if ! package_installed cuda-keyring; then
  install_keyring "https://developer.download.nvidia.com/compute/cuda/repos/$cuda_release/$cuda_arch"
  apt_updated=0
fi
if (( !apt_updated )); then
  apt-get update
fi

# Current NVIDIA exporter depends on DCGM 4 core, which conflicts with the DCGM 3 package.
packages=(datacenter-gpu-manager-4-core datacenter-gpu-manager-exporter)
install_options=(--no-install-recommends)
if (( reinstall_monitoring )) && package_installed datacenter-gpu-manager-4-core &&
   package_installed datacenter-gpu-manager-exporter; then
  install_options+=(--reinstall)
  printf 'Reinstalling DCGM packages: %s\n' "${packages[*]}"
elif (( upgrade_monitoring )); then
  printf 'Upgrading DCGM packages to the newest version: %s\n' "${packages[*]}"
fi
if (( ! ${#remove[@]} )); then
  install_options+=(--no-remove)
else
  for legacy in "${remove[@]}"; do
    packages+=("$legacy-")
  done
fi
plan=$(apt-get --simulate "${install_options[@]}" install "${packages[@]}") || fail 'APT could not resolve the NVIDIA DCGM packages.'
while read -r action package _; do
  package=${package%%:*}
  case $action:$package in
    Remv:datacenter-gpu-manager|Remv:datacenter-gpu-manager-config)
      [[ " ${remove[*]-} " == *" $package "* ]] || fail "DCGM install would remove $package without approval."
      ;;
    Remv:*) fail "DCGM install would remove unrelated package $package." ;;
    Purg:*) fail "DCGM install would purge package $package." ;;
    Inst:nvidia-*|Inst:libnvidia-*|Inst:libcuda*|Inst:cuda-drivers*|Inst:linux-*nvidia*)
      fail "DCGM install would change NVIDIA driver package $package."
      ;;
  esac
done <<< "$plan"
# The package may only replace a list of counters that looks like its own.
remove_added_counters
apt-get install -y "${install_options[@]}" "${packages[@]}"

systemctl enable --now nvidia-dcgm.service
systemctl enable --now nvidia-dcgm-exporter.service
if (( upgrade_monitoring || reinstall_monitoring )); then
  # enable --now leaves running services on the old binaries.
  systemctl restart nvidia-dcgm.service nvidia-dcgm-exporter.service
fi
for attempt in 1 2 3 4 5; do
  if metrics_ready && systemctl is-active --quiet nvidia-dcgm.service &&
     systemctl is-active --quiet nvidia-dcgm-exporter.service; then
    printf 'DCGM monitoring ready at http://127.0.0.1:9400/metrics.\n'
    extend_counters
    register_with_afterglow "$afterglow_url" || true
    exit 0
  fi
  if (( attempt < 5 )); then
    sleep 2
  fi
done
fail 'Required GPU utilization/framebuffer samples missing on port 9400. Check journalctl -u nvidia-dcgm.service -u nvidia-dcgm-exporter.service.'
)
