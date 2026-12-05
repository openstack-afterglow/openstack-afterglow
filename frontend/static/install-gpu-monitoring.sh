#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive

usage() {
  cat <<'EOF'
Usage: sudo bash install-gpu-monitoring.sh [--upgrade] [--driver-version BRANCH] [--migrate-dcgm]

Install NVIDIA DCGM monitoring on an Ubuntu 22.04 or 24.04 GPU guest (amd64 or arm64).
Keep a working NVIDIA driver by default. When a terminal is available, ask before changing it.
  --upgrade                Use the Ubuntu-recommended driver instead of keeping the current driver.
  --driver-version BRANCH  Install an exact package branch, e.g. 580, 580-open, or 580-server-open.
  --migrate-dcgm           Allow replacing conflicting legacy DCGM packages (not the driver).
  --help                   Show this help.

Exit 2 after a driver package install if a reboot is required. Reboot and rerun;
the installer never reboots automatically or changes firewall rules.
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
  local package=$1 plan action affected
  plan=$(apt-get --simulate install "$package") || fail "APT could not resolve $package."
  while read -r action affected _; do
    affected=${affected%%:*}
    case $action:$affected in
      Remv:nvidia-driver-*|Remv:nvidia-dkms-*|Remv:nvidia-headless-*|Remv:nvidia-open*|\
      Remv:nvidia-kernel-*|Remv:nvidia-utils-*|Remv:nvidia-compute-utils-*|\
      Remv:nvidia-firmware-*|Remv:nvidia-fabricmanager-*|Remv:nvidia-settings|\
      Remv:libnvidia-*|Remv:libcuda*|Remv:cuda-drivers*|Remv:linux-*nvidia*|\
      Remv:xserver-xorg-video-nvidia-*) ;;
      Remv:*) fail "Installing $package would remove non-driver package $affected." ;;
      Purg:*) fail "Installing $package would purge package $affected." ;;
    esac
  done <<< "$plan"
  apt-get install -y "$package"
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
  if metric_sample_present DCGM_FI_DEV_FB_USED "$metrics" &&
     metric_sample_present DCGM_FI_DEV_FB_FREE "$metrics" &&
     metric_sample_present DCGM_FI_DEV_FB_RESERVED "$metrics"; then
    return 0
  fi
  if metric_sample_present DCGM_FI_DEV_FB_USED_BYTES "$metrics" &&
     metric_sample_present DCGM_FI_DEV_FB_CAPACITY_BYTES "$metrics"; then
    return 0
  fi
  return 1
}

# Parse the whole install block before doing any work, including when streamed.
(
upgrade=0
forced_branch=
migrate_dcgm=0
while (( $# )); do
  case $1 in
    --help|-h) usage; exit 0 ;;
    --upgrade) upgrade=1; shift ;;
    --driver-version)
      (( $# >= 2 )) || fail '--driver-version requires a package branch.'
      [[ $2 =~ ^[0-9]+(-server(-open)?|-open)?$ ]] || fail "Invalid NVIDIA driver package branch: $2"
      forced_branch=$2
      upgrade=1
      shift 2
      ;;
    --migrate-dcgm) migrate_dcgm=1; shift ;;
    *) fail "Unknown option: $1 (see --help)." ;;
  esac
done

[[ $(id -u) == 0 ]] || fail 'Run this installer as root (sudo).'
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
  if (( !upgrade )) && { exec 3<>/dev/tty; } 2>/dev/null; then
    printf 'Upgrade to the Ubuntu-recommended NVIDIA driver? [y/N] ' >&3
    if read -r answer <&3; then
      case $answer in y|Y|yes|Yes|YES) upgrade=1 ;; esac
    fi
    exec 3>&-
  fi
else
  printf 'No working NVIDIA driver: %s\n' "${smi_result:-nvidia-smi unavailable or returned no driver version}"
  upgrade=1
fi

if (( upgrade )); then
  if (( !apt_updated )); then
    apt-get update
    apt_updated=1
  fi
  if [[ -n $forced_branch ]]; then
    driver_package=nvidia-driver-$forced_branch
  else
    if ! command -v ubuntu-drivers >/dev/null; then
      apt-get install -y --no-remove ubuntu-drivers-common
    fi
    recommendations=$(ubuntu-drivers devices) || fail 'Ubuntu driver detection failed.'
    driver_package=$(awk '/^[[:space:]]*driver[[:space:]]*:/ && / recommended[[:space:]]*$/ {
      if ($3 ~ /^nvidia-driver-[0-9]+(-server(-open)?|-open)?$/) {print $3; exit}
    }' <<< "$recommendations")
    [[ -n $driver_package ]] || fail 'Ubuntu did not recommend an NVIDIA driver package for this GPU.'
  fi
  requested_branch=${driver_package#nvidia-driver-}
  requested_branch=${requested_branch%%-*}
  if [[ -z $forced_branch && -n $driver_version && ${driver_version%%.*} -gt $requested_branch ]]; then
    fail "Ubuntu recommends older branch $requested_branch; keeping NVIDIA driver $driver_version. Use --driver-version to select a different branch explicitly."
  fi
  candidate=$(candidate_version "$driver_package") || fail "Could not inspect the APT candidate for $driver_package."
  candidate=${candidate#*:}
  [[ $candidate == "$requested_branch".* ]] || fail "No matching APT candidate for $driver_package. Check your enabled repositories."

  printf 'Installing NVIDIA driver package: %s\n' "$driver_package"
  install_driver "$driver_package"
  if ! probe_driver && command -v modprobe >/dev/null; then
    modprobe nvidia || true
    probe_driver || true
  fi
  installed_module=$(modinfo -F version nvidia 2>/dev/null) || installed_module=
  if [[ ! $driver_version =~ ^${requested_branch}\.[0-9]+(\.[0-9]+)*$ ||
        ( -n $installed_module && $installed_module != "$driver_version" ) ]]; then
    if [[ -n $installed_module || -e /run/reboot-required ]]; then
      printf 'NVIDIA driver not ready. Reboot required; reboot and rerun the installer. DCGM was not changed.\n' >&2
      exit 2
    fi
    fail "NVIDIA driver not ready after installing $driver_package: ${smi_result:-nvidia-smi unavailable}. Check the NVIDIA kernel module and Secure Boot. DCGM was not changed."
  fi
  printf 'NVIDIA driver: %s (nvidia-smi works)\n' "$driver_version"
else
  printf 'Keeping working NVIDIA driver %s.\n' "$driver_version"
fi

if ! command -v curl >/dev/null; then
  if (( !apt_updated )); then
    apt-get update
    apt_updated=1
  fi
  apt-get install -y --no-remove curl ca-certificates
fi

if systemctl is-active --quiet nvidia-dcgm.service &&
   systemctl is-active --quiet nvidia-dcgm-exporter.service && metrics_ready; then
  systemctl enable nvidia-dcgm.service nvidia-dcgm-exporter.service
  printf 'DCGM monitoring already works at http://127.0.0.1:9400/metrics.\n'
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
apt-get install -y "${install_options[@]}" "${packages[@]}"

systemctl enable --now nvidia-dcgm.service
systemctl enable --now nvidia-dcgm-exporter.service
for attempt in 1 2 3 4 5; do
  if metrics_ready && systemctl is-active --quiet nvidia-dcgm.service &&
     systemctl is-active --quiet nvidia-dcgm-exporter.service; then
    printf 'DCGM monitoring ready at http://127.0.0.1:9400/metrics.\n'
    exit 0
  fi
  if (( attempt < 5 )); then
    sleep 2
  fi
done
fail 'Required GPU utilization/framebuffer samples missing on port 9400. Check journalctl -u nvidia-dcgm.service -u nvidia-dcgm-exporter.service.'
)
