#!/bin/bash
# Root-only, launched independently of booking and management account provisioning.
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077
state=/var/lib/afterglow-management/guest-tools
bin=/usr/local/bin
version=0.14.0
install -d -m 0700 "$state"
if [[ $# == 0 && $0 == "$state/install.sh" && -f $state/rootless-install.sh ]]; then
    /bin/bash "$0" --rootless || :
    # Every run, so that accounts created later are covered too.
    /bin/bash "$0" --users || :
fi
exec 9>"$state/lock"
flock -n 9 || exit 0
if [[ ${1-} == --users ]]; then
    [[ ! -e $state/rootless-disabled && -f $state/rootless-users.sh ]] || exit 0
    # Only after the engine was verified on this host.
    case $(cat "$state/docker-status" 2>/dev/null) in
    'docker_ready '* | 'docker_gpu_configured '*) exec /bin/bash "$state/rootless-users.sh" 9>&- ;;
    esac
    exit 0
fi
packages=(curl wget ca-certificates)
missing=()

apt_install_missing() {
    local pkg plan name
    missing=()
    export protect_driver=${protect_driver:-0}
    for pkg in "${packages[@]}"; do
        name=${pkg%%=*}
        [[ $(dpkg-query -W -f='${Status}' "$name" 2>/dev/null) == 'install ok installed' ]] || missing+=("$pkg")
    done
    ((${#missing[@]})) || return 0
    export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l NEEDRESTART_SUSPEND=1 APT_LISTCHANGES_FRONTEND=none
    local opts=(--yes --no-upgrade --no-remove --no-install-recommends -o DPkg::Lock::Timeout=0
        -o Acquire::Retries=0 -o Acquire::http::Timeout=15 -o Acquire::https::Timeout=15)
    # Rootless provisioning goes on with the signed lists it already has when an unrelated repository is broken.
    timeout 120 apt-get update -o APT::Update::Error-Mode=any "${opts[@]}" || [[ ${stale_ok:-0} == 1 ]] || return 1
    plan=$(apt-get -s install "${opts[@]}" "${missing[@]}") || return 1
    # uidmap and dbus-user-session can need the matching distribution revision of their own source package (stock
    # images lag behind). Those, and the NVIDIA toolkit family, are the only installed packages that may move.
    local family='login|passwd|uidmap|libsubid[0-9]+|dbus|dbus-[a-z-]+|libdbus-1-3'
    ((! protect_driver)) || family='nvidia-container-toolkit|nvidia-container-toolkit-base|libnvidia-container1|libnvidia-container-tools'
    if grep -E '^(Remv |Inst [^ ]+ \[)' <<< "$plan" | grep -vE "^Inst ($family)(:[a-z0-9]+)? \[" >&2; then
        echo 'Afterglow refused an APT transaction that would remove or upgrade installed packages' >&2
        return 1
    fi
    # Recheck under apt's transaction lock, before dpkg can unpack anything. This also guards against races
    # between the simulation and the actual install. No removals are allowed by --no-remove.
    cat > "$scratch/no-upgrades" <<'HOOK'
#!/bin/bash
set -euo pipefail
while IFS= read -r deb; do
    pkg=$(dpkg-deb -f "$deb" Package)
    if [[ ${protect_driver:-0} == 1 ]]; then
        case $pkg in nvidia-container-toolkit|nvidia-container-toolkit-base|libnvidia-container1|libnvidia-container-tools) ;;
            *) exit 1 ;;
        esac
    fi
    arch=$(dpkg-deb -f "$deb" Architecture)
    read -r current old <<< "$(dpkg-query -W -f='${db:Status-Status} ${Version}' "$pkg:$arch" 2>/dev/null || :)"
    case $current in ''|not-installed|config-files) continue ;; installed) ;; *) exit 1 ;; esac
    [[ ${protect_driver:-0} != 1 ]] || continue
    source=$(dpkg-deb -f "$deb" Source)
    new=$(dpkg-deb -f "$deb" Version)
    # Same upstream release only: a distribution revision, never a new version of the software.
    case ${source%% *} in shadow|dbus) ;; '') [[ $pkg == dbus ]] || exit 1 ;; *) exit 1 ;; esac
    [[ ${new%-*} == "${old%-*}" ]] || exit 1
done
HOOK
    chmod 0700 "$scratch/no-upgrades"
    timeout 180 apt-get install "${opts[@]}" -o "DPkg::Pre-Install-Pkgs::=$scratch/no-upgrades" "${missing[@]}"
}

dnf_install_missing() {
    local pkg installed
    for pkg in "${packages[@]}"; do rpm -q "$pkg" >/dev/null || missing+=("$pkg"); done
    ((${#missing[@]})) || return 0
    installed=$(rpm -qa --qf '%{NAME}\n' | sort -u | paste -sd, -) || return 1
    # Exclude all already installed names from the available candidates, including dependencies. Do not allow
    # obsoletes, weak dependencies or erasing. If the transaction cannot be resolved, prefer leaving it alone.
    timeout 240 dnf -y --setopt=obsoletes=0 --setopt=install_weak_deps=False --setopt=exit_on_lock=True \
        --setopt=retries=1 --setopt=timeout=15 --exclude="$installed" install "${missing[@]}"
}

hash_file() { sha256sum -- "$1" | cut -d ' ' -f 1; }
owned() {
    [[ -f $bin/$1 && ! -L $bin/$1 && -f $state/$1.sha256 ]] &&
        [[ $(hash_file "$bin/$1") == "$(cat "$state/$1.sha256")" ]]
}

install_uv() {
    local target checksum tool path
    for tool in uv uvx; do
        if [[ -e $bin/$tool || -L $bin/$tool ]] && ! owned "$tool"; then reason=preserved; return; fi
        path=$(command -v "$tool" || :)
        if [[ -n $path && $path != "$bin/$tool" ]]; then reason=preserved; return; fi
    done
    if owned uv && owned uvx; then reason=ready; return; fi
    target=$(uname -m)-unknown-linux-gnu
    if compgen -G '/lib/ld-musl-*.so.1' >/dev/null && ! getconf GNU_LIBC_VERSION >/dev/null 2>&1; then
        target=${target%-gnu}-musl
    fi
    # Official GitHub release asset digests: https://github.com/astral-sh/uv/releases/tag/0.14.0
    case $target in
        x86_64-unknown-linux-gnu) checksum=5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9 ;;
        x86_64-unknown-linux-musl) checksum=faea6f7a44be208b108a0356a889cad02491e558920276c8622cf8c9d2caca08 ;;
        aarch64-unknown-linux-gnu) checksum=8c02faed8eca1fba99194a9ee56c4795ff78d894bb28559cc2898257d7a88fef ;;
        aarch64-unknown-linux-musl) checksum=b2e6fd5c9810c7a510850c23d53b673c46c38cbdf88c20c20a4e2f2fcc6c699c ;;
        *) reason=unsupported; return ;;
    esac
    reason=download
    curl --disable --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
        --connect-timeout 10 --max-time 60 --max-filesize 67108864 \
        "https://github.com/astral-sh/uv/releases/download/$version/uv-$target.tar.gz" -o "$scratch/uv.tar.gz" || return
    reason=checksum
    [[ $(hash_file "$scratch/uv.tar.gz") == "$checksum" ]] || return
    reason=install
    install -d -m 0755 "$bin"
    stage=$(mktemp -d "$bin/.afterglow-uv.XXXXXXXX")
    tar xzf "$scratch/uv.tar.gz" -C "$scratch" "uv-$target/uv" "uv-$target/uvx"
    for tool in uv uvx; do
        owned "$tool" && continue
        install -o root -g root -m 0755 "$scratch/uv-$target/$tool" "$stage/$tool"
        hash_file "$stage/$tool" > "$scratch/$tool.sha256"
        # Atomic publication on the destination filesystem; -T and no force protect any existing file or symlink.
        if ! ln -T -- "$stage/$tool" "$bin/$tool"; then reason=preserved; return; fi
        mv -fT "$scratch/$tool.sha256" "$state/$tool.sha256"
    done
    reason=ready
}

attempt=0 next=0
record=$state/status
prefix=AFTERGLOW-GUEST-TOOLS/1
if [[ ${1-} == --rootless ]]; then
    record=$state/docker-status
    prefix=AFTERGLOW-ROOTLESS-DOCKER/1
    [[ ! -e $state/rootless-disabled ]] || exit 0
    # A newer installer retries every host once, including the ones an older installer declared finished.
    revision=$(cat "$state/revision" 2>/dev/null || :)
    if [[ $(cat "$state/docker-revision" 2>/dev/null || :) != "docker-$revision" ]]; then
        rm -f -- "$record"
        printf 'docker-%s\n' "$revision" > "$state/docker-revision"
    fi
fi
if [[ -f $record ]]; then
    read -r previous attempt next < "$record"
    case $previous in ready|preserved|unsupported|docker_ready|docker_preserved|docker_unsupported) exit 0 ;; esac
fi
now=$(date +%s)
(( now >= next )) || exit 0
attempt=$(( attempt + 1 > 16 ? 16 : attempt + 1 ))
delay=$(( 60 * (1 << (attempt - 1)) ))
(( delay <= 21600 )) || delay=21600
next=$(( now + delay ))
reason=interrupted
[[ ${1-} != --rootless ]] || reason=docker_interrupted
scratch='' stage=''
status() {
    printf '%s %s %s\n' "$reason" "$attempt" "$next" > "$record.tmp"
    mv -fT "$record.tmp" "$record"
    # On-demand VMs have no Afterglow SSH management key. Expose only this advisory enum on their Nova console.
    if [[ -c /dev/console && -f $state/console ]]; then
        timeout 2 bash -c 'printf "\\n%s %s %s %s\\n" "$@" > /dev/console' bash \
            "$prefix" "$reason" "$attempt" "$next" || :
    fi
}
finish() {
    [[ -z $scratch ]] || rm -rf -- "$scratch"
    [[ -z $stage ]] || rm -rf -- "$stage"
    status
}
status
trap finish EXIT
scratch=$(mktemp -d "$state/work.XXXXXXXX")

if [[ ${1-} == --rootless ]]; then
    install -d -m 0700 "$state/rootless-owned"
    if ! command -v curl >/dev/null; then reason=docker_packages; packages=(curl ca-certificates); apt_install_missing || exit 1; fi
    . "$state/rootless-install.sh"
    stale_ok=1
    docker_reason=docker_config
    rootless_install || :
    reason=$docker_reason
    exit 0
fi

reason=packages
if command -v apt-get >/dev/null && command -v dpkg-query >/dev/null; then
    apt_install_missing || exit 1
elif command -v dnf >/dev/null && command -v rpm >/dev/null; then
    dnf_install_missing || exit 1
else
    reason=unsupported
    exit 0
fi
install_uv
