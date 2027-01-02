#!/bin/bash
set -euo pipefail
id=00000000-0000-4000-8000-000000000123
other=00000000-0000-4000-8000-000000000124
core=datacenter-gpu-manager-4-core
exporter=datacenter-gpu-manager-exporter
state=/var/lib/afterglow-external-dcgm
mkdir -p /etc/systemd/system /run/lock /etc/dcgm-exporter
cat >/usr/local/bin/fake-dcgm-test <<'FAKE'
#!/bin/bash
set -euo pipefail
core=datacenter-gpu-manager-4-core
exporter=datacenter-gpu-manager-exporter
case ${0##*/} in
    nvidia-smi) [[ "$*" == '-L' ]] ;;
    pgrep) exit 1 ;;
    apt-cache) echo "  Candidate: ${FAKE_CANDIDATE:-4.8.0}" ;;
    apt-get)
        if [[ $1 == --simulate ]]; then
            printf 'Inst %s (4.8.0 NVIDIA [arm64])\n' "$core" "$exporter"
            if [[ ${FAKE_PLAN:-} == driver ]]; then echo 'Inst nvidia-driver-580 (580.20 Ubuntu [arm64])'; fi
        else
            [[ $1 == install && "$*" == *--no-upgrade* && "$*" == *--no-remove* ]]
            [[ -L /etc/systemd/system/nvidia-dcgm.service && -L /etc/systemd/system/nvidia-dcgm-exporter.service ]]
            for arg in "$@"; do
                case $arg in DPkg::Pre-Install-Pkgs::=*) guard=${arg#*=};; esac
            done
            if [[ ${FAKE_RACE:-} == yes ]]; then touch "/run/$core"; fi
            printf '%s\n' "$core" "${FAKE_ARCHIVE:-$exporter}" | "$guard"
            touch "/run/$core" "/run/$exporter" /run/apt-mutated
            touch "/var/lib/dpkg/info/$core.list" "/var/lib/dpkg/info/$exporter.list"
            printf 'DCGM_FI_DEV_GPU_UTIL, gauge, Utilization.\n' >/etc/dcgm-exporter/default-counters.csv
            printf '#!/bin/bash\n' >/usr/bin/dcgm-exporter
            chmod +x /usr/bin/dcgm-exporter
        fi ;;
    dpkg) case "$1" in
        --audit) ;;
        --print-architecture) /usr/bin/dpkg --print-architecture ;;
        --no-act) [[ $2 == --purge && ${FAKE_REVERSE_DEP:-} != yes ]] ;;
        --purge)
            shift
            for p; do
                [[ $p == "$core" || $p == "$exporter" ]]
                rm "/run/$p" "/var/lib/dpkg/info/$p.list"
            done ;;
        *) exit 1 ;;
    esac ;;
    dpkg-query)
        [[ -f /run/${@: -1} ]] || exit 1
        if [[ $* == *binary:Package* ]]; then echo "${@: -1}"; else printf 'installed 4.8.0\n'; fi ;;
    dpkg-deb) case $3 in Package) echo "$2";; Version) echo 4.8.0;; *) exit 1;; esac ;;
    ss)
        if [[ -f /run/exporter-listening ]]; then
            echo "LISTEN 0 1 ${FAKE_BIND:-127.0.0.1}:9400 0.0.0.0:*"
        fi ;;
    curl) echo 'DCGM_FI_DEV_GPU_UTIL{gpu="0"} 0' ;;
    sleep) : ;;
    systemctl) case "$1" in
        is-active) [[ ${@: -1} == afterglow-external-dcgm.service && -f /run/exporter-listening ]] ;;
        enable|restart)
            grep -q 'ExecStart=/usr/bin/dcgm-exporter -a 127.0.0.1:9400 -f ' /etc/systemd/system/afterglow-external-dcgm.service
            touch /run/exporter-listening ;;
        daemon-reload) : ;;
        stop|disable) rm -f /run/exporter-listening ;;
        *) exit 1 ;;
    esac ;;
    *) exit 1 ;;
esac
FAKE
chmod +x /usr/local/bin/fake-dcgm-test
for tool in nvidia-smi pgrep apt-cache apt-get dpkg-query dpkg-deb ss curl sleep systemctl; do
    ln -sf /usr/local/bin/fake-dcgm-test /usr/bin/"$tool"
done
# Keep real dpkg for its native architecture.
mv /usr/bin/dpkg /usr/bin/dpkg-dcgm-test
sed -i 's@/usr/bin/dpkg --print-architecture@/usr/bin/dpkg-dcgm-test --print-architecture@' /usr/local/bin/fake-dcgm-test
ln -s /usr/local/bin/fake-dcgm-test /usr/sbin/dpkg
expect() {
    local expected=$1 expected_rc=$2 output rc=0
    shift 2
    output=$(bash /installer "$@") || rc=$?
    [[ "$output:$rc" == "$expected:$expected_rc" ]] || { echo "expected $expected:$expected_rc, got $output:$rc" >&2; exit 1; }
    echo "PASS $* -> $expected"
}
FAKE_CANDIDATE='(none)' expect repo_missing 1 install "$id"
FAKE_PLAN=driver expect package_conflict 1 install "$id"
[[ ! -e $state && ! -e /run/apt-mutated ]]
FAKE_ARCHIVE=nvidia-driver-580 expect apt_failed 1 install "$id"
expect removed 0 remove "$id"
FAKE_RACE=yes expect apt_failed 1 install "$id"
expect removed 0 remove "$id"
[[ -e /run/$core && ! -e /run/apt-mutated ]]
rm "/run/$core"
expect installed 0 install "$id"
grep -q 'DCGM_FI_DEV_POWER_MGMT_LIMIT' "$state/counters.csv"
! grep -q 'DCGM_FI_DEV_POWER_MGMT_LIMIT' /etc/dcgm-exporter/default-counters.csv
expect installed 0 install "$id"
expect ownership_conflict 1 remove "$other"
FAKE_REVERSE_DEP=yes expect package_conflict 1 remove "$id"
[[ -e /run/exporter-listening ]]
expect removed 0 remove "$id"
[[ ! -e $state && ! -e /run/$core && ! -e /run/$exporter && ! -L /etc/systemd/system/nvidia-dcgm.service ]]
FAKE_BIND=0.0.0.0 expect metrics_unavailable 1 install "$id"
[[ ! -e /run/exporter-listening ]]
expect removed 0 remove "$id"
expect installed 0 install "$id"
mv "/var/lib/dpkg/info/$core.list" /run/dcgm-prior.list
touch "/var/lib/dpkg/info/$core.list"
expect ownership_conflict 1 remove "$id"
[[ -e /run/exporter-listening ]]
mv /run/dcgm-prior.list "/var/lib/dpkg/info/$core.list"
expect removed 0 remove "$id"
