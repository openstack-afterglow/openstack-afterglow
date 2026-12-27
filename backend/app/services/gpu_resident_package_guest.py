"""Package work inside a resident guest: one idempotent command over the pinned management SSH.

``SYNC`` creates an operation once, starts it as a named systemd unit, passes a cancellation on and prints its state.
Repeating it is always safe: the operation ID names a root-owned directory and the job refuses to begin twice. The unit
survives a lost connection and an Afterglow restart. Nothing here ever kills apt while dpkg may be running.

Everything printed by the guest is untrusted: ``parse`` accepts known fields with strict patterns only.
"""

import re
import shlex
from collections.abc import Awaitable, Callable
from uuid import UUID

from app.services import gpu_resident_ssh

VERSION = "1"
MAX_OUTPUT = 512 * 1024
MAX_LOG = 16 * 1024
MAX_ROWS = 1000

# An unattended change of one of these can take the GPU away until a reboot, or for good. The same expression is used
# by Python, bash and awk, so it only contains what all three understand.
PROTECTED = (
    r"nvidia|^dgx(-|$)"
    r"|^linux-(image|headers|modules|objects|signatures|buildinfo|tools|cloud-tools|hwe|source|restricted|generic"
    r"|virtual|lowlatency|kvm|oem|aws|azure|gcp|gke|gkeop|ibm|oracle|raspi|realtime|crashdump|compiler|kbuild)(-|$)"
    r"|^(lib)?cuda"
    r"|^libcu(blas|blaslt|dnn|dss|fft|fftw|file|obj|objclient|pti|rand|solver|sparse|tensor|tensornet)[0-9-]*"
    r"(-|$)"
    r"|^libn(pp|vjpeg|vjitlink|vfatbin|vptxcompiler|vrtc|vvm|vcuvid|voptix|vsdm|ccl)"
    r"|^libxnvctrl"
    r"|^(nsight|datacenter-gpu-manager|nvlsm|gds-tools|dkms|containerd-shim-nvidia)"
)
_PROTECTED = re.compile(PROTECTED)

NAME = r"[a-z0-9][a-z0-9+.-]{1,99}"
ARCH = r"[a-z0-9][a-z0-9-]{1,19}"
PACKAGE_VERSION = r"[0-9][A-Za-z0-9.+~:-]{0,99}"
_SPEC = re.compile(rf"({NAME})(?::({ARCH}))?(?:=({PACKAGE_VERSION}))?")
_BINARY = re.compile(rf"{NAME}(?::{ARCH})?")
# Installed versions come from the guest and may be odder than what a manager may ask for.
_VERSION = re.compile(r"[A-Za-z0-9.+~:-]{1,200}")


def protected(name: str) -> bool:
    return _PROTECTED.search(name) is not None


def valid_spec(value: str) -> bool:
    match = _SPEC.fullmatch(value)
    # ``name-`` and ``name+`` ask apt to remove or install ``name``; the guest also requires that the name exists.
    return match is not None and not match[1].endswith((".deb", "-", "."))


def valid_name(value: str) -> bool:
    return _BINARY.fullmatch(value) is not None


# apt runs this directly before dpkg, while it holds the lock. It is the final word on removals and protected
# packages: whatever was planned, dpkg does not start with a change the manager did not agree to.
# It also notes what this operation is about to change. Only that is reported as its work: other programs, such as
# unattended-upgrades, may change packages while the operation waits for the lock.
GUARD = r"""#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
dir=${0%/*}
awk -v with_gpu="$(<"$dir/include")" -v agreed="$dir/agreed" -v ours="$dir/ours" \
    -v native="$(dpkg --print-architecture)" '
    BEGIN { while ((getline line < agreed) > 0) ok[line] = 1 }
    !body { if ($0 == "") body = 1; next }
    NF != 9 { print "Afterglow: unexpected package list"; bad = 1; next }
    {
        seen = 1
        arch = $6 == "-" ? $3 : $7
        name = $1 (arch == native || arch == "all" || arch == "-" ? "" : ":" arch)
        if (!(name in noted)) { noted[name] = 1; notes = notes name " " $2 "\n" }
        if ($9 == "**REMOVE**" && !(name in ok)) { print "Afterglow: removal not agreed: " name; bad = 1 }
        if (with_gpu != 1 && $1 ~ /@PROTECTED@/) { print "Afterglow: protected package: " name; bad = 1 }
    }
    END {
        if (bad || !body || !seen) { print "AFTERGLOW-GUARD-REFUSED"; exit 1 }
        printf "%s", notes >> ours
    }
' >&2
sync "$dir/ours"
""".replace("@PROTECTED@", PROTECTED)

JOB = r"""#!/bin/bash
# Runs as a systemd unit. Deliberately without ``set -e``: every path must end in a result.
set -uo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C LANG=C HOME=/root
export DEBIAN_FRONTEND=noninteractive DEBIAN_PRIORITY=critical APT_LISTCHANGES_FRONTEND=none
export NEEDRESTART_MODE=l UCF_FORCE_CONFFOLD=1
umask 022
cd /
dir=$1 mode=$2
exec >>"$dir/log" 2>&1 </dev/null
# systemd sends TERM to this shell only (KillMode=mixed). It ends the work at the next safe point.
trap ': >"$dir/cancel"' TERM INT HUP
protected='@PROTECTED@'
kind=$(<"$dir/kind")
native=$(dpkg --print-architecture)
update=none include=0 lock_wait=900
specs=() removals=()
failed=0 worked=0 code=
SECONDS=0
: >"$dir/report"

phase() { printf '%s\n' "$1" >"$dir/phase.new"; mv -fT -- "$dir/phase.new" "$dir/phase"; }
say() { printf '%s\n' "$*" >>"$dir/report"; }
cancelled() { [[ -e $dir/cancel ]]; }
installed() {
    # "name version", with the architecture only where it is not the native one.
    dpkg-query -W -f '${db:Status-Status} ${binary:Package} ${Version}\n' 2>/dev/null |
        awk -v native=":$native" '$1 == "installed" { sub(native "$", "", $2); print $2, $3 }' | sort
}
damaged() {
    compgen -G '/var/lib/dpkg/updates/[0-9]*' >/dev/null && return 0
    dpkg-query -W -f '${db:Status-Status} ${db:Status-Eflag}\n' 2>/dev/null |
        grep -Eq '^(half-installed|unpacked|half-configured|triggers-awaited|triggers-pending) |reinstreq'
}
lock_error() {
    grep -Eq 'Could not get lock|Unable to (acquire the dpkg frontend lock|lock directory|lock the)|is locked by another process|was locked by another process' "$1"
}

# Runs a command that takes the package locks first, and waits for them for a bounded time in total. Its own output
# ends up in $dir/out. With -c it may be ended by a cancellation; never use that for anything that runs dpkg.
locked() {
    local soft=0 start rc pid now
    if [[ $1 == -c ]]; then soft=1; shift; fi
    now=$(<"$dir/phase")
    while :; do
        start=$(stat -c %s "$dir/log")
        if (( soft )); then
            "$@" 8>&- &
            pid=$!
            while kill -0 "$pid" 2>/dev/null; do
                if cancelled; then kill -TERM "$pid" 2>/dev/null; fi
                sleep 1
            done
            wait "$pid"; rc=$?
        else
            "$@"; rc=$?
        fi
        tail -c "+$((start + 1))" "$dir/log" >"$dir/out"
        if (( rc == 0 )) || ! lock_error "$dir/out"; then return "$rc"; fi
        if (( lock_wait <= 0 )); then return 75; fi
        if cancelled && [[ $1 != apt-mark ]]; then return 74; fi
        phase waiting_lock
        sleep 5
        lock_wait=$((lock_wait - 5))
        phase "$now"
    done
}
apt_options=(
    -q -y -o Dpkg::Use-Pty=0 -o APT::Get::AutomaticRemove=false -o APT::Get::AllowUnauthenticated=false
    -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold
    -o Acquire::Retries=3 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30
)
guard_options=(-o "DPkg::Pre-Install-Pkgs::=$dir/guard" -o "DPkg::Tools::Options::$dir/guard::Version=3")

classify() {
    local rc=$1
    if (( rc == 75 )); then echo locked
    elif (( rc == 74 )); then echo cancelled
    elif grep -q 'AFTERGLOW-GUARD-REFUSED' "$dir/out"; then echo plan_changed
    elif grep -q 'dpkg was interrupted' "$dir/out"; then echo dpkg_interrupted
    elif grep -Eq 'returned an error code|Errors were encountered while processing' "$dir/out"; then echo dpkg_failed
    elif grep -Eq "Version '.*' for '.*' was not found" "$dir/out"; then echo version_unknown
    elif grep -Eq 'Unable to locate package|has no installation candidate|virtual package' "$dir/out"; then echo package_unknown
    elif grep -Eq "enough free space|No space left" "$dir/out"; then echo disk_space
    elif grep -Eq 'Held packages were changed' "$dir/out"; then echo held_changed
    elif grep -Eq 'Packages were downgraded' "$dir/out"; then echo downgrade
    elif grep -Eq 'could not be authenticated|unauthenticated packages' "$dir/out"; then echo unauthenticated
    elif grep -Eq 'unmet dependencies|held broken packages|Unable to correct problems' "$dir/out"; then echo dependencies
    elif grep -Eq 'Failed to fetch|Unable to fetch' "$dir/out"; then echo download_failed
    else echo apt_failed
    fi
}

# A copy of the package database in which protected packages are on hold: used to plan without changing the guest.
plan_status() {
    awk -v with_gpu="$include" '
        /^Package: / { name = $2 }
        /^Status: / && with_gpu != 1 && name ~ /@PROTECTED@/ { sub(/^Status: install /, "Status: hold ") }
        { print }
    ' /var/lib/dpkg/status >"$dir/status"
}
plan_options=(-o "Dir::State::status=$dir/status" -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache=)

pending() {
    # name old new security-version hold
    local name old new version best
    apt list --upgradable 2>/dev/null | awk -v native="$native" '
        match($0, /\[upgradable from: [^]]+\]$/) {
            old = substr($0, RSTART + 18, RLENGTH - 19)
            split($1, parts, "/")
            print parts[1] ($3 == native || $3 == "all" ? "" : ":" $3), old, $2
        }' | sort >"$dir/upgradable"
    cut -d ' ' -f 1 "$dir/upgradable" | xargs -r apt-cache madison 2>/dev/null | awk -F ' *[|] *' '
        { gsub(/^ +| +$/, "", $1); gsub(/ +$/, "", $2) }
        $3 ~ /(-security|\/updates)\// && $3 !~ / Sources$/ { print $1, $2 }' | sort -u >"$dir/security"
    apt-mark showhold 2>/dev/null | sort >"$dir/held"
    if [[ -s $dir/holds ]]; then
        # Holds of this operation are not the administrator's.
        grep -Fvx -f "$dir/holds" "$dir/held" >"$dir/held.new" || :
        mv -fT -- "$dir/held.new" "$dir/held"
    fi
    while read -r name old new; do
        best=-
        while read -r version; do
            if dpkg --compare-versions "$version" gt "$old" &&
                { [[ $best == - ]] || dpkg --compare-versions "$version" gt "$best"; }; then best=$version; fi
        done < <(awk -v name="${name%%:*}" '$1 == name { print $2 }' "$dir/security")
        hold=-
        if grep -Fqx -- "$name" "$dir/held"; then hold=system
        elif [[ $include != 1 && $name =~ $protected ]]; then hold=protected
        fi
        printf '%s %s %s %s %s\n' "$name" "$old" "$new" "$best" "$hold"
    done <"$dir/upgradable" >"$dir/pending"
}

gpu() {
    local rc=124 kernel=- library=- devices=0 state i
    if ! command -v nvidia-smi >/dev/null; then echo 'absent - - 0'; return; fi
    rm -f -- "$dir/smi.rc"
    # A process stuck in the driver cannot be killed, so do not wait for it.
    ( nvidia-smi --query-gpu=driver_version --format=csv,noheader >"$dir/smi" 2>&1; echo $? >"$dir/smi.rc" ) &
    for (( i = 0; i < 60; i++ )); do
        if [[ -s $dir/smi.rc ]]; then rc=$(<"$dir/smi.rc"); break; fi
        sleep 1
    done
    if [[ -r /sys/module/nvidia/version ]]; then kernel=$(tr -cd '0-9.' </sys/module/nvidia/version); fi
    if (( rc == 0 )); then
        devices=$(grep -Ec '^[0-9]+[0-9.]*$' "$dir/smi")
        library=$(grep -Em1 '^[0-9]+[0-9.]*$' "$dir/smi")
    else
        library=$(sed -n 's/.*library version: *\([0-9][0-9.]*\).*/\1/p' "$dir/smi" | head -n 1)
    fi
    if (( rc == 0 && devices > 0 )); then state=ok
    elif grep -qi 'version mismatch' "$dir/smi"; then state=mismatch
    elif (( rc == 124 )); then state=timeout
    else state=failed
    fi
    printf '%s %s %s %s\n' "$state" "${kernel:--}" "${library:--}" "$devices"
}

reboot_required() {
    local running newest
    if [[ -e /run/reboot-required || -e /var/run/reboot-required || $1 == mismatch ]]; then echo 1; return; fi
    running=$(uname -r)
    newest=$(dpkg-query -W -f '${db:Status-Status} ${Package}\n' 'linux-image-[0-9]*' 2>/dev/null |
        awk '$1 == "installed" { sub(/^linux-image-/, "", $2); print $2 }' | sort -V)
    if grep -Fqx -- "$running" <<<"$newest" && [[ $(tail -n 1 <<<"$newest") != "$running" ]]; then echo 1; else echo 0; fi
}

release_holds() {
    [[ -s $dir/holds ]] || return 0
    mapfile -t names <"$dir/holds"
    lock_wait=$((lock_wait < 300 ? 300 : lock_wait))
    if locked apt-mark unhold "${names[@]}"; then rm -f -- "$dir/holds"; else say 'warning holds_left'; fi
}

finish() {
    local outcome=$1 state before_state
    phase finish
    release_holds
    if [[ -s $dir/ours ]]; then
        installed >"$dir/after"
        # The first note of a package has the version from before this operation.
        awk '
            NR == FNR { if (!($1 in old)) old[$1] = $2; next }
            { now[$1] = 1 }
            !($1 in old) { next }
            old[$1] == "-" { print "changed installed", $1, "-", $2; next }
            old[$1] != $2 { print "changed upgraded", $1, old[$1], $2 }
            END { for (name in old) if (old[name] != "-" && !(name in now)) print "changed removed", name, old[name], "-" }
        ' "$dir/ours" "$dir/after" | sort >"$dir/changed"
        cat "$dir/changed" >>"$dir/report"
        if [[ -s $dir/changed && $outcome != succeeded ]]; then outcome=partial; fi
    fi
    if damaged; then
        say 'warning dpkg_interrupted'
        if [[ $outcome == succeeded ]]; then outcome=partial; code=dpkg_interrupted; fi
    else
        pending
        sed 's/^/pending /' "$dir/pending" >>"$dir/report"
    fi
    state=$(gpu)
    if [[ $mode == rebooted ]]; then
        # The driver and the fabric manager can need a while after a boot.
        for _ in 1 2 3 4 5 6; do
            [[ ${state%% *} == ok || ${state%% *} == absent || ${state%% *} == mismatch ]] && break
            sleep 20
            state=$(gpu)
        done
    fi
    say "gpu $state"
    if [[ -s $dir/gpu.before ]]; then
        before_state=$(<"$dir/gpu.before")
        say "gpu_before $before_state"
        if [[ ${before_state%% *} == ok && ${state%% *} != ok ]]; then
            say 'warning gpu_broken'
            if [[ $outcome == succeeded ]]; then outcome=partial; code=gpu_broken; fi
        fi
    fi
    say "reboot $(reboot_required "${state%% *}")"
    {
        echo "outcome $outcome"
        if [[ $code ]]; then echo "code $code"; fi
        cat "$dir/report"
    } >"$dir/result.new"
    sync "$dir/result.new"
    mv -fT -- "$dir/result.new" "$dir/result"
    sync "$dir"
    rm -f -- "$dir"/{out,status,smi,smi.rc,upgradable,security,held,after,before,ours,pending,changed,sizes}
    if (( $(stat -c %s "$dir/log") > 1048576 )); then
        tail -c 1048576 "$dir/log" >"$dir/log.new" && mv -fT -- "$dir/log.new" "$dir/log"
    fi
    exit 0
}
fail() { code=$1; finish failed; }
step() { say "step $1 $2 ${3:--}"; if [[ $2 == failed ]]; then failed=1; code=${code:-$3}; else worked=1; fi; }

free_kib() { df -Pk -- "$1" 2>/dev/null | awk 'NR == 2 { print $4 }'; }
space() {
    # Needed KiB for downloads and for installed files, on top of a reserve that keeps the guest usable.
    local download=$1 grow=$2 boot=$3 reserve=262144 archives usr
    archives=$(free_kib /var/cache/apt/archives) usr=$(free_kib /usr)
    [[ $archives =~ ^[0-9]+$ && $usr =~ ^[0-9]+$ ]] || return 1
    if [[ $(stat -c %d /var/cache/apt/archives) == $(stat -c %d /usr) ]]; then
        (( usr >= download + grow + reserve )) || return 1
    else
        (( usr >= grow + reserve && archives >= download + reserve )) || return 1
    fi
    for path in / /var/lib/dpkg /tmp; do (( $(free_kib "$path") >= 65536 )) || return 1; done
    if (( boot )) && [[ -d /boot ]] && (( $(free_kib /boot) < 204800 )); then return 1; fi
}

# transaction <upgrade|install> <apt-get arguments...>: plan, check, download, then change.
transaction() {
    local label=$1 rc sizes download new old
    shift
    phase plan
    plan_status || fail apt_failed
    apt-get "${apt_options[@]}" "${plan_options[@]}" -s "$@" >"$dir/out" 2>&1; rc=$?
    if (( rc )); then
        cat "$dir/out"
        if (( ${#removals[@]} == 0 )) && [[ $(classify "$rc") == apt_failed ]] && grep -q '^Remv ' "$dir/out"; then
            step "$label" failed removal_required
        else
            step "$label" failed "$(classify "$rc")"
        fi
        return
    fi
    awk -v native="$native" -v label="$label" '
        $1 == "Remv" { print "remove", $2; next }
        $1 != "Inst" { next }
        {
            old = $3 ~ /^\[/ ? substr($3, 2, length($3) - 2) : "-"
            rest = $0
            sub(/^[^(]*\(/, "", rest)
            split(rest, parts, " ")
            print old == "-" ? "install" : "upgrade", $2, old, parts[1]
        }' "$dir/out" | awk -v native=":$native" '{ sub(native "$", "", $2); print }' | sort -u >"$dir/plan"
    if [[ ! -s $dir/plan ]]; then step "$label" unchanged; return; fi
    local refused=
    while read -r action name _; do
        if [[ $action == remove ]] && ! grep -Fqx -- "$name" "$dir/agreed"; then
            say "removal $label $name"
            refused=${refused:-removal_required}
        fi
        if [[ $include != 1 && $name =~ $protected ]]; then
            say "blocked $label $name"
            refused=protected_dependency
        fi
    done <"$dir/plan"
    if [[ $kind == check ]]; then sed "s/^/plan $label /" "$dir/plan" >>"$dir/report"; fi
    if [[ $refused && ! ( $kind == check && $refused == removal_required ) ]]; then
        step "$label" failed "$refused"
        return
    fi
    download=$(apt-get "${apt_options[@]}" "${plan_options[@]}" --print-uris "$@" 2>/dev/null |
        awk "/^'/ { sum += \$3 } END { printf \"%d\", sum / 1024 + 1 }")
    new=$(awk '$1 != "remove" { print $2 "=" $4 }' "$dir/plan" | xargs -r apt-cache show 2>/dev/null |
        awk '/^Package: / { p = $2 } /^Architecture: / { p = p ":" $2 } /^Installed-Size: / { size[p] = $2 }
            END { for (p in size) sum += size[p]; printf "%d", sum }')
    old=$(awk '$1 == "upgrade" { print $2 }' "$dir/plan" | xargs -r dpkg-query -W -f '${Installed-Size}\n' 2>/dev/null |
        awk '{ sum += $1 } END { printf "%d", sum }')
    say "space $label $download $((new > old ? new - old : 0))"
    # Unpacking keeps the old and new files of a package next to each other for a moment; the reserve covers that.
    if ! space "$download" "$((new > old ? new - old : 0))" "$(grep -Ec ' (linux-image|linux-modules|nvidia|initramfs)' "$dir/plan")"; then
        step "$label" failed disk_space
        return
    fi
    if [[ $kind == check ]]; then step "$label" planned "${refused:--}"; return; fi
    phase download
    if cancelled; then step "$label" failed cancelled; return; fi
    locked -c apt-get "${apt_options[@]}" --download-only "$@"; rc=$?
    if cancelled; then step "$label" failed cancelled; return; fi
    if (( rc )); then step "$label" failed "$(classify "$rc")"; return; fi
    phase "$label"
    # Without an agreed list apt itself refuses every removal; with one, the guard holds it to exactly that list.
    local keep=(--no-remove)
    if (( ${#removals[@]} )); then keep=(); fi
    # From here on nothing is ended early: dpkg finishes, whatever happens to the connection or to a cancellation.
    locked apt-get "${apt_options[@]}" "${guard_options[@]}" "${keep[@]}" "$@"; rc=$?
    if (( rc )); then step "$label" failed "$(classify "$rc")"; else step "$label" done; fi
}

if [[ $mode == recover ]]; then
    # The unit ended without a result, for example because the guest lost power.
    fail interrupted
fi
if [[ $mode == rebooted ]]; then
    finish succeeded
fi
# Once only, whoever starts this unit again.
if ! ( set -C; : >"$dir/began" ) 2>/dev/null; then exit 0; fi
phase prepare
while read -r key value rest; do
    [[ -z $rest ]] || fail request_invalid
    case $key in
        update) [[ $value =~ ^(none|all|security)$ ]] || fail request_invalid; update=$value ;;
        include) [[ $value =~ ^[01]$ ]] || fail request_invalid; include=$value ;;
        lock_wait) [[ $value =~ ^[0-9]{1,4}$ ]] || fail request_invalid; lock_wait=$value ;;
        install) [[ $value =~ ^@NAME@(:@ARCH@)?(=@VERSION@)?$ ]] || fail request_invalid; specs+=("$value") ;;
        remove) [[ $value =~ ^@NAME@(:@ARCH@)?$ ]] || fail request_invalid; removals+=("$value") ;;
        *) fail request_invalid ;;
    esac
done <"$dir/request"
printf '%s\n' "$include" >"$dir/include"
: >"$dir/agreed"
if (( ${#removals[@]} )); then printf '%s\n' "${removals[@]}" >"$dir/agreed"; fi
if damaged; then code=dpkg_interrupted; finish failed; fi

if [[ $kind == reboot ]]; then
    # Never pull the system away from under a package manager that is at work.
    locked apt-get "${apt_options[@]}" --no-remove install; rc=$?
    if (( rc )); then fail "$(classify "$rc")"; fi
    if cancelled; then code=cancelled; finish cancelled; fi
    phase reboot
    : >"$dir/rebooting"
    sync "$dir" "$dir/rebooting"
    systemctl --no-block reboot || { rm -f -- "$dir/rebooting"; fail reboot_failed; }
    exit 0
fi

if ! space 0 0 0; then fail disk_space; fi
installed >"$dir/before"
if [[ $kind == run ]]; then gpu >"$dir/gpu.before"; fi
phase refresh
locked -c apt-get "${apt_options[@]}" -o APT::Update::Error-Mode=any update; rc=$?
if (( rc == 75 )); then fail locked; fi
if cancelled; then code=cancelled; finish cancelled; fi
if (( rc )) || grep -Eq '^(W|E): (Failed to fetch|Some index files failed)' "$dir/out"; then
    # A broken third-party repository must not block the others, but it must be visible.
    say 'warning refresh_incomplete'
    failed=1 code=refresh_incomplete
fi
if [[ $kind == run && $include != 1 ]]; then
    awk '{ print $1 }' "$dir/before" | grep -E -- "$protected" >"$dir/protected" || :
    apt-mark showhold | sort >"$dir/held"
    grep -Fvx -f "$dir/held" "$dir/protected" >"$dir/holds.new" || :
    sync "$dir/holds.new"
    mv -fT -- "$dir/holds.new" "$dir/holds"
    if [[ -s $dir/holds ]]; then
        mapfile -t names <"$dir/holds"
        locked apt-mark hold "${names[@]}"; rc=$?
        if (( rc )); then fail "$(classify "$rc")"; fi
    fi
fi

if [[ $update == all ]]; then
    if (( ${#removals[@]} )); then
        transaction upgrade dist-upgrade
    else
        transaction upgrade --with-new-pkgs upgrade
        if [[ $kind == check ]]; then
            # What a full upgrade would remove, so that the manager can agree to exactly that.
            plan_status || fail apt_failed
            apt-get "${apt_options[@]}" "${plan_options[@]}" -s dist-upgrade 2>/dev/null |
                awk -v native=":$native" '$1 == "Remv" { sub(native "$", "", $2); print "removal upgrade", $2 }' |
                sort -u >>"$dir/report"
        fi
    fi
elif [[ $update == security ]]; then
    pending
    mapfile -t names < <(awk '$4 != "-" && $5 == "-" { print $1 "=" $4 }' "$dir/pending")
    if (( ${#names[@]} )); then transaction upgrade --only-upgrade install "${names[@]}"; else step upgrade unchanged; fi
fi
if (( ${#specs[@]} )); then
    if cancelled; then
        step install failed cancelled
    else
        phase plan
        missing=
        apt-cache pkgnames | sort -u >"$dir/names"
        for spec in "${specs[@]}"; do
            name=${spec%%=*}
            # apt would take an unknown name as a regular expression, or a trailing "-" as a removal.
            if ! grep -Fqx -- "${name%%:*}" "$dir/names"; then say "unknown $name"; missing=1; fi
            if [[ $include != 1 && $name =~ $protected ]]; then say "blocked install $name"; missing=2; fi
        done
        rm -f -- "$dir/names"
        case $missing in
            1) step install failed package_unknown ;;
            2) step install failed protected_package ;;
            *) transaction install install "${specs[@]}" ;;
        esac
    fi
fi
if (( ! failed )); then finish succeeded
elif (( worked )) || [[ $code == refresh_incomplete ]]; then finish partial
elif [[ $code == cancelled ]]; then finish cancelled
else finish failed
fi
"""
for _key, _value in {"PROTECTED": PROTECTED, "NAME": NAME, "ARCH": ARCH, "VERSION": PACKAGE_VERSION}.items():
    JOB = JOB.replace(f"@{_key}@", _value)

SYNC = r"""set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077
id=$1 kind=$2 cancel=$3 started=$4
[[ $id =~ ^[a-f0-9-]{36}$ && $kind =~ ^(check|run|reboot)$ && $cancel =~ ^[01]$ && $started =~ ^[01]$ ]]
os=$(awk -F= '$1 == "ID" || $1 == "VERSION_ID" { gsub(/[^a-z0-9._-]/, "", $2); v[$1] = $2 }
    END { print (v["ID"] ? v["ID"] : "-"), (v["VERSION_ID"] ? v["VERSION_ID"] : "-") }' /etc/os-release 2>/dev/null || echo '- -')
printf 'packages @VERSION@\nos %s\nkernel %s\n' "$os" "$(uname -r)"
over() { printf 'outcome %s\ncode %s\nphase done\n' "$1" "$2"; exit 0; }
root=/var/lib/afterglow-resident-packages
dir=$root/$id
if [[ ! -d $dir ]]; then
    case $os in 'ubuntu '*|'debian '*) ;; *) over failed unsupported_os ;; esac
    for tool in apt-get apt-mark apt-cache dpkg-query systemd-run systemctl flock; do
        command -v "$tool" >/dev/null || over failed unsupported_guest
    done
    [[ -d /run/systemd/system ]] || over failed unsupported_guest
fi
[[ ! -L $root ]]
install -d -m 0700 -o root -g root -- "$root"
exec 8>"$root/lock"
flock -w 5 8
unit=afterglow-resident-packages-$id
boot=$(</proc/sys/kernel/random/boot_id)
active() { systemctl list-units --all --plain --no-legend --state=activating,active,deactivating,reloading "$1" | grep -q .; }
if [[ ! -d $dir ]]; then
    # Known to have started here, so its state was lost, for example with a restored disk. Never start it again.
    if [[ $started == 1 ]]; then over failed state_lost; fi
    if [[ $cancel == 1 ]]; then
        :
    elif active 'afterglow-resident-packages-*'; then
        echo 'phase queued'
        exit 0
    fi
    new=$(mktemp -d -- "$root/.new.XXXXXXXX")
    trap 'rm -rf -- "$new"' EXIT
    head -c 65536 >"$new/request"
    printf '%s\n' "$kind" >"$new/kind"
    printf '%s\n' "$boot" >"$new/boot"
    echo queued >"$new/phase"
    : >"$new/log"
    printf '%s' "$5" >"$new/job"
    printf '%s' "$6" >"$new/guard"
    chmod 0700 "$new/job" "$new/guard"
    # A tombstone: a start that is still on its way can no longer begin.
    if [[ $cancel == 1 ]]; then printf 'outcome cancelled\ncode cancelled\n' >"$new/result"; fi
    # Keep the state of the last operations only.
    find "$root" -mindepth 1 -maxdepth 1 -type d -name '????????-*' -printf '%T@ %p\n' | sort -rn | tail -n +10 |
        while read -r _ old; do if [[ -e $old/result ]]; then rm -rf -- "$old"; fi; done
    sync "$new"/*
    mv -T -- "$new" "$dir"
    trap - EXIT
    sync "$root"
fi
if [[ $cancel == 1 && ! -e $dir/result ]]; then : >"$dir/cancel"; fi
launch() {
    systemd-run --quiet --collect --no-block --unit "$unit" --property=Type=oneshot \
        --property=TimeoutStartSec=infinity --property=TimeoutStopSec=30min --property=KillMode=mixed \
        --property=SendSIGKILL=no --property=Nice=5 --property=StandardOutput=null --property=StandardError=null \
        /bin/bash "$dir/job" "$dir" "$1" 8>&- >/dev/null 2>&1 || active "$unit.service"
}
if [[ ! -e $dir/result ]] && ! active "$unit.service" && [[ ! -e $dir/result ]]; then
    if [[ ! -e $dir/began ]]; then
        launch main
    elif [[ $kind != reboot ]]; then
        launch recover
    elif [[ $(<"$dir/boot") != "$boot" ]]; then
        launch rebooted
    elif [[ ! -e $dir/rebooting ]]; then
        launch recover
    elif (( $(date +%s) - $(stat -c %Y "$dir/rebooting") > 600 )); then
        printf 'outcome failed\ncode reboot_failed\n' >"$dir/result.new"
        mv -fT -- "$dir/result.new" "$dir/result"
    fi
fi
if [[ -e $dir/result ]]; then
    cat -- "$dir/result"
    echo 'phase done'
else
    printf 'phase %s\n' "$(<"$dir/phase")"
fi
echo log
tail -c @LOG@ -- "$dir/log"
""".replace("@VERSION@", VERSION).replace("@LOG@", str(MAX_LOG))

PHASES = {
    "queued",
    "prepare",
    "refresh",
    "waiting_lock",
    "plan",
    "download",
    "upgrade",
    "install",
    "finish",
    "reboot",
    "done",
}
OUTCOMES = {"succeeded", "partial", "failed", "cancelled"}
WARNINGS = {"refresh_incomplete", "dpkg_interrupted", "gpu_broken", "holds_left"}
CODES = {
    "apt_failed",
    "cancelled",
    "dependencies",
    "disk_space",
    "download_failed",
    "downgrade",
    "dpkg_failed",
    "dpkg_interrupted",
    "gpu_broken",
    "held_changed",
    "interrupted",
    "locked",
    "package_unknown",
    "plan_changed",
    "protected_dependency",
    "protected_package",
    "reboot_failed",
    "refresh_incomplete",
    "removal_required",
    "request_invalid",
    "state_lost",
    "unauthenticated",
    "unsupported_guest",
    "unsupported_os",
    "version_unknown",
}


class NotPermitted(Exception):
    """The manager forbade restarts of this server before the command was sent."""


class GuestReplyInvalid(Exception):
    """The guest printed something that is not this protocol; the text itself is never kept or logged."""


def request_text(request: dict, removals: list[str]) -> str:
    """The request travels over standard input, so package names never become part of a command line."""
    specs = request.get("packages", [])
    if not all(map(valid_spec, specs)) or not all(map(valid_name, removals)):
        raise ValueError("invalid package name")
    lines = [f"update {request.get('update', 'none')}", f"include {int(bool(request.get('include_gpu')))}"]
    lines += [f"install {spec}" for spec in specs]
    lines += [f"remove {name}" for name in removals]
    return "\n".join(lines) + "\n"


def command(operation_id: str, kind: str, *, cancel: bool, started: bool) -> str:
    return shlex.join(
        [
            "sudo",
            "-n",
            "/bin/bash",
            "-c",
            SYNC,
            "bash",
            str(UUID(operation_id)),
            kind,
            str(int(cancel)),
            str(int(started)),
            JOB,
            GUARD,
        ]
    )


_ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])")
_CREDENTIALS = re.compile(r"(?<=://)[^/\s@]+@")


def clean_log(raw: bytes) -> str:
    """Plain text without terminal, bidirectional or other control characters, and without repository logins."""
    text = _ESCAPES.sub("", raw.decode("utf-8", "replace")).replace("\r\n", "\n").replace("\r", "\n")
    # Line and column rules of the database may be three-byte UTF-8, so characters beyond the BMP are replaced too.
    kept = (
        char if char in "\n\t" or (char.isprintable() and ord(char) <= 0xFFFF) else ("�" if ord(char) > 0xFFFF else "")
        for char in text
    )
    return _CREDENTIALS.sub("***@", "".join(kept))[-MAX_LOG:]


def _package(name: str, *versions: str) -> bool:
    return valid_name(name) and all(_VERSION.fullmatch(item) for item in versions)


def parse(output: bytes) -> tuple[str, dict, str]:
    """(phase, report, log) from the untrusted output of ``SYNC``."""
    head, marker, log = output.partition(b"\nlog\n")
    try:
        lines = head.decode("ascii").splitlines()
    except UnicodeDecodeError:
        raise GuestReplyInvalid from None
    if not lines or lines[0] != f"packages {VERSION}":
        raise GuestReplyInvalid
    phase = ""
    report: dict = {
        "warnings": [],
        "steps": {},
        "pending": [],
        "changed": [],
        "plan": [],
        "removals": [],
        "blocked": [],
        "unknown": [],
        "totals": {"pending": 0, "security": 0, "held": 0, "changed": 0},
    }
    totals = report["totals"]

    def add(key, value):
        if value not in report[key] and len(report[key]) < MAX_ROWS:
            report[key].append(value)

    for line in lines[1:]:
        match line.split(" "):
            case ["phase", value] if value in PHASES:
                phase = value
            case ["outcome", value] if value in OUTCOMES:
                report["outcome"] = value
            case ["code", value] if value in CODES:
                report["code"] = value
            case ["warning", value] if value in WARNINGS:
                add("warnings", value)
            case ["os", name, version] if re.fullmatch(r"[a-z0-9._-]{1,32} [a-z0-9._-]{1,32}", f"{name} {version}"):
                report["os"] = {"id": name, "version": version}
            case ["kernel", value] if re.fullmatch(r"[A-Za-z0-9._+~-]{1,100}", value):
                report["kernel"] = value
            case ["reboot", ("0" | "1") as value]:
                report["reboot_required"] = value == "1"
            case [("gpu" | "gpu_before") as key, state, kernel, library, count] if state in {
                "ok",
                "absent",
                "mismatch",
                "failed",
                "timeout",
            } and re.fullmatch(r"[0-9.-]{1,32} [0-9.-]{1,32} [0-9]{1,3}", f"{kernel} {library} {count}"):
                report[key] = {
                    "state": state,
                    "kernel_version": None if kernel == "-" else kernel,
                    "library_version": None if library == "-" else library,
                    "devices": int(count),
                }
            case ["step", ("upgrade" | "install") as label, state, code] if state in {
                "done",
                "planned",
                "unchanged",
                "failed",
            } and (code == "-" or code in CODES):
                report["steps"][label] = {"state": state, "code": None if code == "-" else code}
            case ["pending", name, old, new, security, hold] if _package(name, old, new, security) and hold in {
                "-",
                "protected",
                "system",
            }:
                totals["pending"] += 1
                totals["security"] += security != "-"
                totals["held"] += hold != "-"
                add(
                    "pending",
                    {
                        "name": name,
                        "old": old,
                        "new": new,
                        "security": security != "-",
                        "hold": None if hold == "-" else hold,
                    },
                )
            case ["changed", action, name, old, new] if action in {"installed", "upgraded", "removed"} and _package(
                name, old, new
            ):
                totals["changed"] += 1
                add(
                    "changed",
                    {
                        "action": action,
                        "name": name,
                        "old": None if old == "-" else old,
                        "new": None if new == "-" else new,
                    },
                )
            case ["plan", ("upgrade" | "install") as label, ("upgrade" | "install") as action, name, old, new] if (
                _package(name, old, new)
            ):
                add(
                    "plan",
                    {"step": label, "action": action, "name": name, "old": None if old == "-" else old, "new": new},
                )
            case ["plan", ("upgrade" | "install"), "remove", name] if valid_name(name):
                pass  # The same package is reported as a removal.
            case ["removal", ("upgrade" | "install") as label, name] if valid_name(name):
                add("removals", {"step": label, "name": name})
            case ["blocked", ("upgrade" | "install"), name] if valid_name(name):
                add("blocked", name)
            case ["unknown", name] if valid_name(name):
                add("unknown", name)
            case ["space", ("upgrade" | "install") as label, download, grow] if re.fullmatch(
                r"[0-9]{1,12} [0-9]{1,12}", f"{download} {grow}"
            ):
                report.setdefault("space_kib", {})[label] = {"download": int(download), "installed": int(grow)}
            case _:
                raise GuestReplyInvalid
    if not phase or (phase == "done") != ("outcome" in report):
        raise GuestReplyInvalid
    return phase, report, clean_log(log) if marker else ""


async def sync(
    resident, row, *, cancel: bool, started: bool, permitted: Callable[[], Awaitable[bool]] | None = None
) -> tuple[str, dict, str]:
    """Create or observe the operation. Safe to repeat after a lost reply.

    ``permitted`` is asked on the open connection, directly before the command. A cancellation is always sent: it
    never starts anything.
    """

    async def before() -> None:
        if permitted is not None and not cancel and not await permitted():
            raise NotPermitted

    status, output = await gpu_resident_ssh.run_output(
        resident,
        resident.floating_ip,
        command(row.id, row.kind, cancel=cancel, started=started),
        stdin=request_text(row.request, row.request.get("removals", [])),
        limit=MAX_OUTPUT,
        before=before,
    )
    if status != 0:
        raise GuestReplyInvalid
    return parse(output)
