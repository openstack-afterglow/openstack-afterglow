#!/bin/bash
# Afterglow server setup.
#
# It prepares this server for management over SSH: a management account with the public key of one Afterglow domain and
# sudo without a password. Then it tells Afterglow the public SSH host keys of this server, so that Afterglow can check
# the connection by itself. Running it again changes nothing that is in order already.
#
# It installs only packages that are missing. It never restarts this server, updates or removes an installed package,
# touches the kernel or a GPU driver, changes sshd_config, restarts sshd, or changes another account.
#
# What it makes is written down in /var/lib/afterglow-management, so that exactly that can be taken away again.
# Everything below is a function. Only the very last line starts something, so a download that was cut off does nothing.

settings() {
    account=__AFTERGLOW_ACCOUNT__
    public_key=__AFTERGLOW_PUBLIC_KEY__
    # Where the result goes. The code at its end works once and for a short time; it is not a login.
    report_url=__AFTERGLOW_REPORT_URL__
    kind=__AFTERGLOW_KIND__

    markers=/var/lib/afterglow-management
    sudoers=/etc/sudoers.d/afterglow-$account
    blob=${public_key#* }
    blob=${blob%% *}
    changed=() same=() notes=() missing=() packages=()
    apt=0 home='' group='' finished=0
}

say() { printf '%s\n' "$*"; }
step() { printf '\n== %s / %s\n' "$1" "$2"; }
did() { changed+=("$1 / $2"); }
had() { same+=("$1 / $2"); }
note() { notes+=("$1 / $2"); }
stop() {
    finished=1
    printf '\n[중단 / Stopped] %s\n                 %s\n' "$1" "$2" >&2
    exit 1
}
ended() {
    if [[ $1 != 0 && $finished == 0 ]]; then
        printf '\n[중단 / Stopped] 예상하지 못한 오류로 멈췄습니다. 같은 명령을 다시 실행해도 안전합니다.\n' >&2
        printf '                 An unexpected error stopped the setup. The same command can safely run again.\n' >&2
    fi
}

# --- this server -----------------------------------------------------------

needed_tools() { # tool, and the Debian package that has it
    cat <<'TOOLS'
sshd openssh-server
ssh-keygen openssh-client
sudo sudo
visudo sudo
useradd passwd
usermod passwd
flock util-linux
setpriv util-linux
getent libc-bin
awk mawk
timeout coreutils
install coreutils
mktemp coreutils
TOOLS
}

find_missing() {
    local tool package
    missing=() packages=()
    while read -r tool package; do
        if command -v "$tool" >/dev/null; then continue; fi
        missing+=("$tool")
        if [[ " ${packages[*]-} " != *" $package "* ]]; then packages+=("$package"); fi
    done < <(needed_tools)
}

check_system() {
    local id=unknown name=unknown
    if [[ $(id -u) != 0 ]]; then
        stop 'root 권한이 필요합니다. 명령 끝의 "| bash"를 "| sudo bash"로 바꿔 실행하세요.' \
            'Root is needed. Run the command with "| sudo bash" at its end.'
    fi
    step '서버 확인' 'Checking this server'
    if [[ -r /etc/os-release ]]; then
        # shellcheck source=/dev/null
        id=$(. /etc/os-release && printf '%s' "${ID-unknown}")
        # shellcheck source=/dev/null
        name=$(. /etc/os-release && printf '%s' "${PRETTY_NAME-unknown}")
    fi
    say "  ${name//[[:cntrl:]]/}"
    if [[ ! -d /run/systemd/system ]] || ! command -v systemctl >/dev/null; then
        stop 'systemd로 실행되는 서버만 관리할 수 있습니다. 아무것도 바꾸지 않았습니다.' \
            'Only servers that run systemd can be managed. Nothing was changed.'
    fi
    if [[ $id == ubuntu || $id == debian ]] && command -v apt-get >/dev/null; then apt=1; fi
    find_missing
    if [[ $apt == 0 ]]; then
        note 'Ubuntu나 Debian이 아니어서 패키지를 설치하지 않습니다. 계정만 준비하며, Afterglow의 패키지 관리도 쓸 수 없습니다.' \
            'This is not Ubuntu or Debian: no packages are installed, only the account is set up, and Afterglow cannot manage packages here.'
        if (( ${#missing[@]} )); then
            stop "필요한 명령이 없습니다: ${missing[*]}. 이 배포판의 방법으로 설치한 뒤 다시 실행하세요." \
                "These commands are missing: ${missing[*]}. Install them the way this system does it and run this again."
        fi
    fi
}

# --- packages --------------------------------------------------------------

installed() { dpkg-query -W -f '${db:Status-Abbrev} ${Package}:${Architecture} ${Version}\n' | awk '$1 == "ii" { print $2, $3 }' | sort; }

apt_install() {
    apt-get install --yes --no-upgrade --no-remove --no-install-recommends \
        -o DPkg::Lock::Timeout=120 -o Dpkg::Options::=--force-confold -o Dpkg::Options::=--force-confdef "$@"
}

install_missing() {
    local before after plan output refused name version
    if (( ${#packages[@]} == 0 )); then
        had '필요한 프로그램이 모두 있어 패키지를 설치하지 않았습니다' 'All programs were there; no package was installed'
        return 0
    fi
    step "없는 패키지 설치: ${packages[*]}" 'Installing the packages that are missing'
    # Only listing: a hook of needrestart must not restart services.
    export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l NEEDRESTART_SUSPEND=1 APT_LISTCHANGES_FRONTEND=none
    before=$(installed)
    if ! output=$(apt-get update -o DPkg::Lock::Timeout=120 2>&1); then
        say '  패키지 목록을 모두 새로 읽지는 못했습니다 / Not every package list could be refreshed'
    fi
    # --no-upgrade is only about the named packages. What they need is looked at before anything is installed.
    if ! plan=$(apt_install --simulate "${packages[@]}" 2>&1); then
        tail -n 5 <<< "$plan" >&2
        stop "패키지를 설치할 수 없습니다: ${packages[*]}. 아무것도 설치하지 않았습니다." \
            "These packages cannot be installed: ${packages[*]}. Nothing was installed."
    fi
    refused=$(awk '$1 == "Remv" { print $2 } $1 == "Inst" && ($3 ~ /^\[/ || $2 ~ /^(linux-|nvidia|libnvidia|cuda|dgx(-|$))/) { print $2 }' <<< "$plan")
    if [[ $refused ]]; then
        stop "설치하려면 이미 있는 패키지가 바뀌어야 해서 멈췄습니다: ${refused//$'\n'/ }. 직접 확인한 뒤 ${packages[*]} 을(를) 설치하고 다시 실행하세요." \
            "Installing them would change packages that are there: ${refused//$'\n'/ }. Nothing was installed. Install ${packages[*]} yourself and run this again."
    fi
    if ! output=$(apt_install "${packages[@]}" 2>&1); then
        tail -n 15 <<< "$output" >&2
        remember_packages "$before"
        stop '패키지 설치가 실패했습니다.' 'The installation of packages failed.'
    fi
    remember_packages "$before"
    after=$(installed)
    while read -r name version; do
        if ! grep -qxF -- "$name $version" <<< "$after"; then
            note "이미 있던 패키지가 바뀌었습니다: $name" "A package that was there has changed: $name"
        fi
    done <<< "$before"
    find_missing
    if (( ${#missing[@]} )); then
        stop "설치한 뒤에도 필요한 명령이 없습니다: ${missing[*]}" "These commands are still missing: ${missing[*]}"
    fi
}

remember_packages() { # what was installed before
    local name version names=()
    while read -r name version; do
        if [[ ! $name ]] || grep -q "^${name//./\\.} " <<< "$1"; then continue; fi
        names+=("$name")
        remember "package $name $version"
    done < <(installed)
    if (( ${#names[@]} )); then did "설치한 패키지: ${names[*]}" "Installed: ${names[*]}"; fi
}

# --- what this script made -------------------------------------------------

# $markers/ACCOUNT says "created" or "existing". ACCOUNT.keys is the key file as it was before; .nokeys and .nossh say
# that there was none. ACCOUNT.setup has one line for each thing that this script made.
remember() {
    local file=$markers/$account.setup
    install -d -m 0700 -o root -g root -- "$markers"
    if [[ ! -e $file ]]; then ( umask 077 && : > "$file" ); fi
    if ! grep -qxF -- "$1" "$file"; then printf '%s\n' "$1" >> "$file"; fi
}

mark() { # name of the marker
    if [[ ! -e $markers/$1 ]]; then ( umask 077 && : > "$markers/$1" ); fi
}

remember_before() {
    local state=existing
    install -d -m 0700 -o root -g root -- "$markers"
    # A server that was prepared before this record existed has our sudo rule already. What was there first is unknown.
    if [[ -e $markers/$account || -e $sudoers ]]; then return 0; fi
    if ! getent passwd "$account" >/dev/null; then state=created; fi
    ( umask 077 && printf '%s\n' "$state" > "$markers/$account" )
}

# --- the account -----------------------------------------------------------

prepare_account() {
    local uid shell
    step "관리 계정 $account" "The management account $account"
    remember_before
    if getent passwd "$account" >/dev/null; then
        had "계정 $account" "Account $account"
    else
        if ! useradd --create-home --shell /bin/bash -- "$account"; then
            stop "계정 $account 을(를) 만들지 못했습니다." "The account $account could not be created."
        fi
        remember "account $account"
        did "계정 $account 생성" "Account $account created"
    fi
    IFS=: read -r _ _ uid _ _ home shell < <(getent passwd "$account")
    group=$(id -gn -- "$account")
    if [[ $home != /?* || ! -d $home ]]; then
        stop "계정 $account 의 홈 디렉터리가 없습니다: $home" "The home directory of $account does not exist: $home"
    fi
    if [[ $uid == 0 ]]; then
        stop "계정 $account 은(는) UID 0이라 사용할 수 없습니다." "The account $account has UID 0 and cannot be used."
    fi
    if [[ $shell == */nologin || $shell == */false ]]; then
        note "계정 $account 의 로그인 셸이 $shell 이어서 접속할 수 없습니다." "The login shell of $account is $shell, so nobody can log in with it."
    fi
}

correct() { # path owner:group mode
    if [[ $(stat -L -c '%U:%G %a' -- "$1") == "$2 $3" ]]; then return 0; fi
    chown -- "$2" "$1"
    chmod -- "$3" "$1"
    did "소유자와 권한 수정: $1" "Owner and mode corrected: $1"
}

prepare_key() {
    local folder=$home/.ssh file=$home/.ssh/authorized_keys fresh=0
    if [[ ! -d $folder ]]; then
        if [[ -e $markers/$account ]]; then mark "$account.nossh"; fi
        install -d -m 0700 -o "$account" -g "$group" -- "$folder"
        fresh=1
    fi
    if [[ -e $markers/$account ]]; then
        if [[ ! -e $file ]]; then
            mark "$account.nokeys"
        elif [[ ! -e $markers/$account.keys && ! -e $markers/$account.nokeys ]]; then
            cp -p -- "$file" "$markers/$account.keys"
        fi
    fi
    if [[ ! -e $file ]]; then
        ( umask 077 && : > "$file" )
        fresh=1
    fi
    if awk -v blob="$blob" '!/^[[:space:]]*#/ { for (i = 1; i <= NF; i++) if ($i == blob) found = 1 } END { exit !found }' "$file"; then
        had '이 도메인의 공개 키' 'The public key of this domain'
    else
        # A file that does not end with a new line would join both keys.
        if [[ -s $file && $(tail -c 1 -- "$file" | wc -l) == 0 ]]; then echo >> "$file"; fi
        printf '%s\n' "$public_key" >> "$file"
        remember "key $file"
        did '이 도메인의 공개 키 등록 (다른 키는 그대로 둠)' 'Public key of this domain added (other keys stay)'
    fi
    if [[ $fresh == 1 ]]; then
        chown -- "$account:$group" "$file"
        if command -v restorecon >/dev/null; then restorecon -R -- "$folder" || :; fi
    fi
    correct "$folder" "$account:$group" 700
    correct "$file" "$account:$group" 600
}

prepare_sudo() {
    local rule="$account ALL=(ALL) NOPASSWD:ALL" tmp
    if [[ -f $sudoers && ! -L $sudoers && $(< "$sudoers") == "$rule" && $(stat -c '%U:%G %a' -- "$sudoers") == 'root:root 440' ]]; then
        had "sudo 규칙 $sudoers" "The sudo rule $sudoers"
    else
        if [[ ! -d /etc/sudoers.d ]]; then
            stop '/etc/sudoers.d 가 없어 sudo 규칙을 추가할 수 없습니다.' 'There is no /etc/sudoers.d for the sudo rule.'
        fi
        # sudo ignores names with a dot, so an unfinished file is never used.
        tmp=$(mktemp /etc/sudoers.d/.afterglow.XXXXXXXX)
        printf '%s\n' "$rule" > "$tmp"
        chown root:root "$tmp"
        chmod 0440 "$tmp"
        if ! visudo -cqf "$tmp" >/dev/null 2>&1; then
            rm -f -- "$tmp"
            stop 'sudo 규칙이 올바르지 않아 적용하지 않았습니다.' 'The sudo rule is not valid and was not used.'
        fi
        mv -fT -- "$tmp" "$sudoers"
        remember "file $sudoers"
        did "sudo 규칙 $sudoers" "The sudo rule $sudoers"
    fi
    if ! grep -Eq '^[#@]includedir[[:space:]]+/etc/sudoers\.d' /etc/sudoers; then
        note '/etc/sudoers 가 /etc/sudoers.d 를 읽지 않아 규칙이 적용되지 않습니다.' '/etc/sudoers does not include /etc/sudoers.d, so the rule has no effect.'
    fi
}

# --- only looking ----------------------------------------------------------

look_at_gpu() {
    local driver names found='' device
    step 'GPU 확인 (바꾸지 않음)' 'Looking at GPUs (nothing is changed)'
    if command -v nvidia-smi >/dev/null &&
        names=$(timeout 20 nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>/dev/null) && [[ $names ]]; then
        while IFS= read -r device; do say "  ${device//[[:cntrl:]]/}"; done <<< "$names"
        return 0
    fi
    for device in /sys/bus/pci/devices/*; do
        if [[ -r $device/vendor && $(< "$device/vendor") == 0x10de && $(< "$device/class") == 0x03* ]]; then found=1; fi
    done
    if [[ ! $found ]]; then
        say '  NVIDIA GPU가 없습니다 / No NVIDIA GPU'
        return 0
    fi
    driver='알 수 없음 / unknown'
    if [[ -r /proc/driver/nvidia/version ]]; then driver=$(head -n 1 /proc/driver/nvidia/version); fi
    say "  NVIDIA GPU가 있지만 nvidia-smi가 응답하지 않습니다 / There is an NVIDIA GPU, but nvidia-smi does not answer ($driver)"
    note 'GPU 드라이버가 동작하지 않습니다. 이 스크립트는 드라이버를 설치하지 않습니다. 서버를 다시 시작해도 되는 시간에 직접 설치하세요(Ubuntu: ubuntu-drivers list --gpgpu 로 확인). 그 전에는 서버 전체만 예약할 수 있습니다.' \
        'The GPU driver does not work. This script never installs one. Install it yourself when this server may restart (Ubuntu: see ubuntu-drivers list --gpgpu). Until then only the whole server can be booked.'
}

ssh_ports() {
    # sshd -T needs a directory that only a running sshd has on some systems.
    { sshd -T 2>/dev/null || :; } | awk '$1 == "port" && $2 ~ /^[0-9]+$/ { print $2 }' | sort -un | head -n 8
}

host_keys() { # the public files of the keys that sshd uses
    local file
    {
        { sshd -T 2>/dev/null || :; } | awk '$1 == "hostkey" { print $2 ".pub" }'
        printf '%s\n' /etc/ssh/ssh_host_*_key.pub
    } | sort -u | while IFS= read -r file; do if [[ -r $file ]]; then printf '%s\n' "$file"; fi; done | head -n 8
}

look_at_sshd() {
    local unit running=0 file
    step 'SSH 서버 확인 (바꾸지 않음)' 'Looking at the SSH server (nothing is changed)'
    for unit in ssh.service sshd.service ssh.socket sshd.socket; do
        if systemctl --quiet is-active "$unit" 2>/dev/null; then running=1; fi
    done
    if [[ $running == 0 ]]; then
        note 'SSH 서버가 실행 중이 아닙니다. 직접 시작하세요: systemctl enable --now ssh (또는 sshd)' \
            'The SSH server is not running. Start it yourself: systemctl enable --now ssh (or sshd)'
    fi
    say "  포트 / Port: $(ssh_ports | tr '\n' ' ')"
    say '  호스트 키 지문 / Host key fingerprints:'
    while IFS= read -r file; do say "    $(ssh-keygen -lf "$file" | awk '{ print $2, $NF }')"; done < <(host_keys)
}

summary() {
    local line
    step '결과' 'Result'
    say "  관리 계정 / Management account: $account"
    if (( ${#changed[@]} )); then
        say '  바꾼 것 / Changed:'
        for line in "${changed[@]}"; do say "    + $line"; done
    else
        say '  바꾼 것 없음 / Nothing had to be changed'
    fi
    if (( ${#same[@]} )); then
        say '  이미 있던 것 / Already there:'
        for line in "${same[@]}"; do say "    = $line"; done
    fi
    if (( ${#notes[@]} )); then
        say '  확인할 것 / Please note:'
        for line in "${notes[@]}"; do say "    ! $line"; done
    fi
}

# --- Afterglow -------------------------------------------------------------

ask() { # path, more arguments for curl; the address stays out of the list of processes
    local path=$1
    shift
    curl --silent --proto "=${report_url%%:*}" --connect-timeout 10 --max-time 25 --max-filesize 65536 \
        --write-out '\n%{http_code}' --config <(printf 'url = "%s%s"\n' "$report_url" "$path") "$@"
}

only_prepared() {
    finished=1
    printf '\n서버는 준비되었지만 Afterglow에 추가되지는 않았습니다. %s\n' "$1"
    say '  마법사의 "직접 확인하고 추가" 순서로 위의 지문을 비교해 추가할 수 있습니다.'
    printf 'This server is prepared, but it was not added to Afterglow. %s\n' "$2"
    say '  In the wizard, use the manual steps and compare the fingerprints above.'
    exit 1
}

report() {
    local body='' port file type key answer code line number state='' shown=' ' failed=0 word status text
    step 'Afterglow에 연결' 'Connecting to Afterglow'
    if ! command -v curl >/dev/null; then
        only_prepared 'curl이 없어 알리지 못했습니다.' 'There is no curl to report with.'
    fi
    while IFS= read -r port; do body+="port $port"$'\n'; done < <(ssh_ports)
    while IFS= read -r file; do
        read -r type key _ < "$file" || :
        body+="key $type $key"$'\n'
    done < <(host_keys)
    answer=$(ask /report --header 'Content-Type: text/plain' --data-binary "$body") || :
    code=${answer##*$'\n'}
    case $code in
        202) ;;
        404) only_prepared '이 명령은 만료되었거나 이미 사용되었습니다. 마법사에서 새 명령을 만드세요.' 'This command has expired or was used already. Make a new one in the wizard.' ;;
        429) only_prepared '요청이 너무 많습니다. 잠시 뒤 같은 명령을 다시 실행하세요.' 'Too many requests. Run the same command again in a moment.' ;;
        *) only_prepared "Afterglow에 알리지 못했습니다 (응답 ${code:-없음})." "Afterglow could not be told (answer ${code:-none})." ;;
    esac
    SECONDS=0
    while (( SECONDS < 420 )); do
        sleep 2
        answer=$(ask /status) || :
        if [[ ${answer##*$'\n'} != 200 || $answer != 'afterglow-join 1'$'\n'* ]]; then
            failed=$((failed + 1))
            if (( failed >= 15 )); then break; fi
            continue
        fi
        failed=0
        while IFS= read -r line; do
            line=${line//[[:cntrl:]]/}
            read -r word number status text <<< "$line"
            if [[ $word == state ]]; then state=$number; fi
            if [[ $word != stage || $status == running || $status == pending || $shown == *" $number:$status "* ]]; then continue; fi
            shown+="$number:$status "
            case $status in
                done) say "  [완료 / done] $text" ;;
                failed) say "  [실패 / failed] $text" ;;
                *) say "  [건너뜀 / skipped] $text" ;;
            esac
        done <<< "$answer"
        case $state in
            done)
                if [[ $kind == linked ]]; then
                    printf '\n준비를 마쳤습니다. 마법사로 돌아가 연결을 계속하세요.\n'
                    say 'Everything is prepared. Go back to the wizard to link the instance.'
                else
                    printf '\nAfterglow에 추가했습니다. 이 서버에서 더 할 일은 없습니다.\n'
                    say 'The server was added to Afterglow. There is nothing left to do here.'
                fi
                finished=1
                exit 0
                ;;
            failed) only_prepared '위의 문제를 고친 뒤 같은 명령을 다시 실행하세요.' 'Correct the problem above and run the same command again.' ;;
            cancelled | expired) only_prepared '마법사에서 취소했거나 시간이 지났습니다.' 'It was cancelled in the wizard or took too long.' ;;
        esac
    done
    printf '\n아직 확인하고 있습니다. 결과는 마법사에서 볼 수 있습니다.\n'
    say 'Afterglow is still checking. The wizard shows the result.'
}

main() {
    set -euo pipefail
    export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
    umask 022
    settings
    trap 'ended $?' EXIT
    say 'Afterglow 서버 준비 / Afterglow server setup'
    say '  재부팅, 설치된 패키지 업데이트, 커널·GPU 드라이버·sshd 설정 변경은 하지 않습니다.'
    say '  No restart, no update of installed packages, no change of the kernel, GPU driver or sshd settings.'
    case $(uname -m) in
        aarch64|arm64)
            say '  아키텍처 / Architecture: arm64'
            say '  ARM64용 패키지와 이미지를 사용하세요. x86 전용 바이너리와 이미지는 기본 실행할 수 없습니다.'
            say '  Use ARM64 packages and images; x86-only binaries and images do not run natively.' ;;
        x86_64|amd64) say '  아키텍처 / Architecture: amd64' ;;
    esac
    check_system
    if command -v flock >/dev/null; then
        exec 9> /run/afterglow-setup.lock
        if ! flock -w 180 9; then stop '다른 준비 작업이 아직 실행 중입니다.' 'Another setup is still running.'; fi
    fi
    install_missing
    prepare_account
    prepare_key
    prepare_sudo
    look_at_gpu
    look_at_sshd
    summary
    exec 9>&- || :
    queue_guest_tools </dev/null >/dev/null 2>&1 &
    report
    finished=1
}

# Optional tools run in their own unit; do not wait for package installation or downloads.
queue_guest_tools() {
__AFTERGLOW_GUEST_TOOLS__
}

# The braces matter: bash runs a group only after it has read its end.
{ main </dev/null; }
