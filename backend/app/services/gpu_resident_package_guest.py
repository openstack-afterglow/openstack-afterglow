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
# A finished operation also returns the compressed package lists of the guest.
MAX_OUTPUT = 4 * 1024 * 1024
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

# Files of a repository that Afterglow adds are all named after it, and recorded with their digests in SOURCES_DIR.
SOURCE_NAME = r"[a-z0-9][a-z0-9-]{1,59}"
REPOSITORY_URI = r"https://[a-z0-9][a-z0-9.-]{0,252}(/[A-Za-z0-9._~+:@%=-]+)*"
SUITE = r"([A-Za-z0-9][A-Za-z0-9._~+/-]{0,99}|/)"
SUITES = rf"{SUITE}(,{SUITE}){{0,7}}"
ARCHITECTURES = rf"{ARCH}(,{ARCH}){{0,7}}"
RELEASE = r"(ubuntu|debian):[0-9]{1,3}(\.[0-9]{1,3}){0,2}"
CODENAME = r"[a-z][a-z0-9-]{0,29}"
TEMPLATE_VERSION = r"[1-9][0-9]{0,9}"
COMPONENTS = r"([A-Za-z0-9][A-Za-z0-9._/-]{0,49}(,[A-Za-z0-9][A-Za-z0-9._/-]{0,49}){0,15}|-)"
PIN = r"(host|release:[A-Za-z0-9][A-Za-z0-9.+_-]{0,149})"
SOURCES_DIR = "/var/lib/afterglow-resident-sources"
# Below the priority of the distribution (500) and equal to that of an installed version (100): what is installed from
# this repository gets its updates, and nothing else is replaced by it.
LOW, NORMAL = 100, 500
MAX_KEY = 64 * 1024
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
    -v native="$(dpkg --print-architecture)" -v expected="$dir/expected" -v strict="$(cat "$dir/strict" 2>/dev/null || echo 0)" '
    BEGIN {
        while ((getline line < agreed) > 0) ok[line] = 1
        while ((getline line < expected) > 0) { bound = 1; split(line, word, " "); approved[word[2] " " word[4]] = 1 }
    }
    !body { if ($0 == "") body = 1; next }
    NF != 9 { print "Afterglow: unexpected package list"; bad = 1; next }
    {
        seen = 1
        arch = $6 == "-" ? $3 : $7
        name = $1 (arch == native || arch == "all" || arch == "-" ? "" : ":" arch)
        if (!(name in noted)) { noted[name] = 1; notes = notes name " " $2 "\n" }
        if ($9 == "**REMOVE**" && !(name in ok)) { print "Afterglow: removal not agreed: " name; bad = 1 }
        if ((bound || strict == 1) && $9 != "**REMOVE**" && !((name " " $6) in approved)) {
            print "Afterglow: not in the plan: " name
            bad = 1
        }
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
repo= uri= suite= parts= priority= pin= key= action= settled=
architectures=$native template_version= release= codename= architecture= strict=0
sources=@SOURCES@
view=/var/lib/apt/afterglow-view.${dir##*/}
view_options=()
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

upgradable() { # apt options; prints name old new
    apt "$@" list --upgradable 2>/dev/null | awk -v native="$native" '
        match($0, /\[upgradable from: [^]]+\]$/) {
            old = substr($0, RSTART + 18, RLENGTH - 19)
            split($1, parts, "/")
            print parts[1] ($3 == native || $3 == "all" ? "" : ":" $3), old, $2
        }' | sort
}
pending() {
    # name old new security-version hold
    local name old new version best
    upgradable >"$dir/upgradable"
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

# --- repositories ---------------------------------------------------------

source_files() { # name
    printf '%s\n' "/etc/apt/sources.list.d/afterglow-$1.sources" "/etc/apt/preferences.d/afterglow-$1.pref" \
        "/etc/apt/keyrings/afterglow-$1.gpg"
}
render_source() { # keyring
    printf '# Added by Afterglow. Remove it there.\nTypes: deb\nURIs: %s\nSuites: %s\n' "$uri" "${suite//,/ }"
    if [[ $parts != - ]]; then printf 'Components: %s\n' "${parts//,/ }"; fi
    printf 'Architectures: %s\nSigned-By: %s\n' "${architectures//,/ }" "$1"
}
render_pin() { # priority
    local host=${uri#https://}
    printf '# Added by Afterglow. Remove it there.\nPackage: *\n'
    if [[ $pin == host ]]; then printf 'Pin: origin "%s"\n' "${host%%/*}"; else printf 'Pin: release o=%s\n' "${pin#release:}"; fi
    printf 'Pin-Priority: %s\n' "$1"
}
put() { # path; content on stdin
    local tmp
    tmp=$(mktemp -- "${1%/*}/.afterglow.XXXXXXXX") || return 1
    if cat >"$tmp" && chmod 0644 "$tmp" && sync "$tmp" && mv -fT -- "$tmp" "$1"; then return 0; fi
    rm -f -- "$tmp"
    return 1
}
# Of the content as it was added: disabling a source only puts one line into it.
digest() { { if [[ $1 == *.sources ]]; then grep -vx 'Enabled: no' "$1"; else cat -- "$1"; fi; } | sha256sum | cut -d ' ' -f 1; }

# A complete apt configuration beside the one of the system, with the new repository in it. apt drops its privileges to
# fetch, so the directory can be read; it only has public files.
make_view() {
    local file
    rm -rf -- "$view"
    mkdir -m 0755 -- "$view" && mkdir -m 0755 -- "$view"/{parts,prefs,new,lists} || return 1
    for file in /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources; do
        if [[ -f $file && $file != */afterglow-$repo.sources ]]; then cp -L -- "$file" "$view/parts/" || return 1; fi
    done
    for file in /etc/apt/preferences.d/*; do
        if [[ -f $file && $file != */afterglow-$repo.pref ]]; then cp -L -- "$file" "$view/prefs/" || return 1; fi
    done
    # apt replaces these files and never writes into them, so links are enough.
    cp -al -- /var/lib/apt/lists/. "$view/lists/" 2>/dev/null || cp -a -- /var/lib/apt/lists/. "$view/lists/" || return 1
    # The lock of the system is a file too, and must not be shared.
    rm -rf -- "$view/lists/lock" "$view/lists/partial" "$view/lists/auxfiles"
    mkdir -- "$view/lists/partial"
    base64 -d <<<"$key" >"$view/key.gpg" && [[ -s $view/key.gpg ]] || return 1
    render_source "$view/key.gpg" >"$view/new/afterglow-$repo.sources"
    cp -- "$view/new/afterglow-$repo.sources" "$view/parts/"
    render_pin "$priority" >"$view/prefs/afterglow-$repo.pref"
    chmod -R a+rX -- "$view"/{key.gpg,parts,prefs,new}
}
only_new=(
    -o Dir::Etc::sourcelist=/dev/null -o "Dir::Etc::sourceparts=$view/new" -o APT::Get::List-Cleanup=0
    -o APT::Update::Error-Mode=any
)
repository_code() { # exit code of apt-get update
    if (( $1 == 75 )); then echo locked
    elif cancelled || (( $1 == 74 )); then echo cancelled
    elif grep -Eq 'Conflicting values set|Malformed|Unable to parse' "$dir/out"; then echo repository_conflict
    elif grep -Eq "NO_PUBKEY|is not signed|signatures (were|was) invalid|signatures couldn't be verified|(BAD|EXP|EXPKEY|REVKEY|ERR)SIG|OpenPGP signature verification failed" "$dir/out"; then echo repository_unsigned
    elif grep -Eq 'does not have a Release file|404 +Not Found' "$dir/out"; then echo repository_missing
    else echo repository_failed
    fi
}
fetch_new() { # more options; only the new repository is asked
    locked -c apt-get "${apt_options[@]}" "${only_new[@]}" "$@" update || return
    # apt before 2.3 knows no error mode.
    ! grep -Eq '^(W|E): .*(Failed to fetch|Some index files failed|GPG error)' "$dir/out"
}
# The new repository has exactly the wanted priority, and no other one got a different priority through its pin.
pins_ok() { # policy before, policy after
    awk -v uri="$uri" -v suite="$suite" -v want="$priority" '
        $2 !~ /^[a-z+]+:\// { next }
        {
            line = $1 " " $2 " " $3 " " $4
            ours = $2 == uri && (suite ~ /\/$/ || index($3, suite "/") == 1)
            if (FILENAME == ARGV[1]) { if (!ours) old[line] = 1; next }
            now[line] = 1
            if (ours) { found = 1; if ($1 != want) bad = 1 }
        }
        END { for (line in old) if (!(line in now)) bad = 1; exit bad || !found }
    ' "$1" "$2"
}
affected() { # label; installed packages that the new repository would replace
    upgradable "${view_options[@]}" | comm -13 "$dir/upgradable.system" - | sed "s/^/affects $1 /" >>"$dir/report"
}
preview_repository() {
    local rc
    phase repository
    make_view || { step repository failed repository_failed; return; }
    fetch_new -o "Dir::State::lists=$view/lists"; rc=$?
    if (( rc )) || cancelled; then step repository failed "$(repository_code "$rc")"; return; fi
    view_options=(
        -o "Dir::Etc::sourceparts=$view/parts" -o "Dir::Etc::preferencesparts=$view/prefs"
        -o "Dir::State::lists=$view/lists" -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache=
    )
    apt-cache policy >"$dir/policy.before" 2>/dev/null
    if ! apt-cache "${view_options[@]}" policy >"$dir/policy.after"; then step repository failed repository_conflict; return; fi
    if ! pins_ok "$dir/policy.before" "$dir/policy.after"; then step repository failed pin_ambiguous; return; fi
    upgradable >"$dir/upgradable.system"
    affected now
    if (( priority < @NORMAL@ )); then
        render_pin @NORMAL@ >"$view/prefs/afterglow-$repo.pref"
        affected normal
        render_pin "$priority" >"$view/prefs/afterglow-$repo.pref"
    fi
    say 'repository planned'
    step repository planned
}
undo_repository() { # Puts back exactly what was there. Repeatable.
    local name file
    name=$(<"$dir/adding")
    for file in $(source_files "$name") "$sources/$name.source"; do
        if [[ -e $dir/backup/${file##*/} ]]; then cp -p -- "$dir/backup/${file##*/}" "$file"; else rm -f -- "$file"; fi
    done
    if [[ -e $dir/backup/no-keyrings ]]; then rmdir -- /etc/apt/keyrings 2>/dev/null || :; fi
    rmdir -- "$sources" 2>/dev/null || :
    rm -f -- "$dir/adding"
    sync "$dir"
    say 'repository rolled_back'
}
add_repository() {
    local rc file
    phase repository
    make_view || { step repository failed repository_failed; return; }
    if [[ -e $sources/$repo.source ]] && ! source_intact "$sources/$repo.source"; then
        step repository failed source_modified
        return
    fi
    apt-cache policy >"$dir/policy.before" 2>/dev/null
    rm -rf -- "$dir/backup"
    mkdir -- "$dir/backup"
    [[ -d /etc/apt/keyrings ]] || : >"$dir/backup/no-keyrings"
    for file in $(source_files "$repo") "$sources/$repo.source"; do
        if [[ -f $file ]]; then cp -p -- "$file" "$dir/backup/" || { step repository failed repository_failed; return; }; fi
    done
    sync "$dir/backup"
    printf '%s\n' "$repo" >"$dir/adding"
    sync "$dir/adding" "$dir"
    install -d -m 0755 -- /etc/apt/keyrings /etc/apt/preferences.d /etc/apt/sources.list.d
    install -d -m 0700 -- "$sources"
    render_source "/etc/apt/keyrings/afterglow-$repo.gpg" >"$view/new/afterglow-$repo.sources"
    # The record comes first and the source last, so nothing is ever in use without being recorded.
    {
        printf 'afterglow-source 1\nname %s\noperation %s\nadded %s\n' "$repo" "${dir##*/}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        if [[ $template_version ]]; then printf 'template_version %s\n' "$template_version"; fi
        printf 'file %s /etc/apt/sources.list.d/%s\n' "$(digest "$view/new/afterglow-$repo.sources")" "afterglow-$repo.sources"
        printf 'file %s /etc/apt/preferences.d/%s\n' "$(digest "$view/prefs/afterglow-$repo.pref")" "afterglow-$repo.pref"
        printf 'file %s /etc/apt/keyrings/%s\n' "$(digest "$view/key.gpg")" "afterglow-$repo.gpg"
        if [[ -e $dir/backup/no-keyrings ]] || grep -qsx 'directory /etc/apt/keyrings' "$dir/backup/$repo.source"; then
            echo 'directory /etc/apt/keyrings'
        fi
    } | put "$sources/$repo.source" &&
        put "/etc/apt/keyrings/afterglow-$repo.gpg" <"$view/key.gpg" &&
        put "/etc/apt/preferences.d/afterglow-$repo.pref" <"$view/prefs/afterglow-$repo.pref" &&
        put "/etc/apt/sources.list.d/afterglow-$repo.sources" <"$view/new/afterglow-$repo.sources" ||
        { step repository failed repository_failed; undo_repository; return; }
    fetch_new; rc=$?
    if (( rc )) || cancelled; then step repository failed "$(repository_code "$rc")"; undo_repository; return; fi
    if ! apt-cache policy >"$dir/policy.after"; then step repository failed repository_conflict; undo_repository; return; fi
    if ! pins_ok "$dir/policy.before" "$dir/policy.after"; then step repository failed pin_ambiguous; undo_repository; return; fi
    say 'repository added'
    step repository done
}
# Only files that are still exactly what Afterglow wrote. A missing one was removed by an earlier attempt.
source_intact() { # record
    local word sum file
    while read -r word sum file; do
        [[ $word == file ]] || continue
        if [[ -e $file || -L $file ]]; then [[ -f $file && ! -L $file && $(digest "$file") == "$sum" ]] || return 1; fi
    done <"$1"
}
change_source() {
    local record=$sources/$repo.source list=/etc/apt/sources.list.d/afterglow-$repo.sources file
    phase repository
    if [[ ! -f $record || -L $record ]]; then step repository failed source_unknown; return; fi
    if ! source_intact "$record"; then step repository failed source_modified; return; fi
    if [[ $action == disable ]]; then
        [[ -f $list ]] || { step repository failed source_unknown; return; }
        { grep -vx 'Enabled: no' "$list"; echo 'Enabled: no'; } >"$dir/list.new"
        put "$list" <"$dir/list.new" || { step repository failed repository_failed; return; }
        say 'repository disabled'
    else
        for file in $(source_files "$repo"); do rm -f -- "$file" || { step repository failed repository_failed; return; }; done
        if grep -qx 'directory /etc/apt/keyrings' "$record"; then rmdir -- /etc/apt/keyrings 2>/dev/null || :; fi
        rm -f -- "$record"
        rmdir -- "$sources" 2>/dev/null || :
        say 'repository removed'
    fi
    step repository done
}

# --- what the guest has, for the package view -----------------------------

section() { printf 'inv %s ' "$1"; head -c "$2" | gzip -9n | base64 -w 0; echo; }
collect() {
    local file record intact
    ( . /etc/os-release 2>/dev/null; printf '%s %s\n' "$native" "${VERSION_CODENAME:--}" ) | section system 256
    grep -E '^((Hit|Get|Ign|Err):[0-9]+|W:|E:) ' "$dir/update.txt" | section update 65536
    installed | section installed 4194304
    apt-cache dumpavail 2>/dev/null | awk '
        /^Package: / { name = $2 } /^Version: / { version = $2 }
        $0 == "" && name != "" { print name, version; name = "" }' | sort -u | section available 8388608
    apt-cache policy 2>/dev/null | section policy 262144
    cut -d ' ' -f 1 "$dir/upgradable" | xargs -r apt-cache madison 2>/dev/null | section origins 1048576
    section planned 524288 <"$dir/origins"
    section held 65536 <"$dir/held"
    {
        for file in /etc/apt/sources.list /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources; do
            [[ -f $file ]] || continue
            printf 'file %s %s\n' "$(printf %s "$file" | base64 -w 0)" "$(head -c 65536 -- "$file" | base64 -w 0)"
        done
        for file in /etc/apt/trusted.gpg /etc/apt/trusted.gpg.d/* /etc/apt/keyrings/* /usr/share/keyrings/*; do
            [[ -f $file ]] && (( $(stat -L -c %s -- "$file") <= @MAX_KEY@ )) || continue
            if [[ $file != /etc/apt/trusted* ]] && ! grep -rFqs -- "$file" /etc/apt/sources.list /etc/apt/sources.list.d; then
                continue
            fi
            printf 'key %s %s\n' "$(printf %s "$file" | base64 -w 0)" "$(base64 -w 0 -- "$file")"
        done
        for record in "$sources"/*.source; do
            [[ -f $record && ! -L $record ]] || continue
            intact=0
            if source_intact "$record"; then intact=1; fi
            printf 'record %s %s\n' "$intact" "$(head -c 4096 -- "$record" | base64 -w 0)"
        done
    } | section sources 2097152
}

finish() {
    local outcome=$1 state before_state
    phase finish
    if [[ -e $dir/adding ]]; then
        # A new repository stays only when it was all that was asked for, or when something came from it.
        if [[ $settled || -s $dir/ours ]]; then
            rm -f -- "$dir/adding"
        else
            undo_repository
            # Adding it was the only thing that had worked.
            if [[ $outcome == partial ]]; then
                if [[ $code == cancelled ]]; then outcome=cancelled; else outcome=failed; fi
            fi
        fi
    fi
    rm -rf -- "$view"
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
        if [[ -e $dir/update.txt ]]; then
            : >>"$dir/origins"
            collect >"$dir/inventory"
        fi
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
    rm -rf -- "$dir"/{out,status,smi,smi.rc,upgradable,security,held,after,before,ours,pending,changed,sizes} \
        "$dir"/{upgradable.system,policy.before,policy.after,origins,update.txt,backup,list.new}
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
    apt-get "${apt_options[@]}" "${plan_options[@]}" "${view_options[@]}" -s "$@" >"$dir/out" 2>&1; rc=$?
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
    if [[ ! -s $dir/plan ]]; then
        if [[ $kind == run && $label == install && -s $dir/expected ]]; then step "$label" failed plan_changed; return; fi
        step "$label" unchanged
        return
    fi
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
    if [[ $label == install ]]; then
        awk '$1 != "remove" { print $2 }' "$dir/plan" | xargs -r apt-cache "${view_options[@]}" madison 2>/dev/null >"$dir/origins"
    fi
    # What was approved is a list of exact changes. Anything else, also a newer version, needs another look.
    if [[ $kind == run && $label == install && ( $strict == 1 || -s $dir/expected ) ]] && ! cmp -s "$dir/plan" "$dir/expected"; then
        step "$label" failed plan_changed
        return
    fi
    if [[ $refused && ! ( $kind == check && $refused == removal_required ) ]]; then
        step "$label" failed "$refused"
        return
    fi
    download=$(apt-get "${apt_options[@]}" "${plan_options[@]}" "${view_options[@]}" --print-uris "$@" 2>/dev/null |
        awk "/^'/ { sum += \$3 } END { printf \"%d\", sum / 1024 + 1 }")
    new=$(awk '$1 != "remove" { print $2 "=" $4 }' "$dir/plan" | xargs -r apt-cache "${view_options[@]}" show 2>/dev/null |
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
while read -r field value rest; do
    if [[ $field == expect ]]; then
        [[ "$value $rest" =~ ^((install|upgrade)\ @NAME@(:@ARCH@)?\ [A-Za-z0-9.+~:-]{1,200}\ [A-Za-z0-9.+~:-]{1,200}|remove\ @NAME@(:@ARCH@)?)$ ]] || fail request_invalid
        printf '%s\n' "$value $rest" >>"$dir/expected.new"
        continue
    fi
    [[ -z $rest ]] || fail request_invalid
    case $field in
        repository) [[ $value =~ ^@SOURCE_NAME@$ ]] || fail request_invalid; repo=$value ;;
        uri) [[ $value =~ ^@URI@$ ]] || fail request_invalid; uri=$value ;;
        suite) [[ $value =~ ^@SUITES@$ ]] || fail request_invalid; suite=$value ;;
        parts) [[ $value =~ ^@COMPONENTS@$ ]] || fail request_invalid; parts=$value ;;
        priority) [[ $value =~ ^(@LOW@|@NORMAL@)$ ]] || fail request_invalid; priority=$value ;;
        pin) [[ $value =~ ^@PIN@$ ]] || fail request_invalid; pin=$value ;;
        key) [[ $value =~ ^[A-Za-z0-9+/]+=*$ ]] || fail request_invalid; key=$value ;;
        architectures) [[ $value =~ ^@ARCHITECTURES@$ ]] || fail request_invalid; architectures=$value ;;
        architecture) [[ $value =~ ^@ARCH@$ ]] || fail request_invalid; architecture=$value ;;
        release) [[ $value =~ ^@RELEASE@$ ]] || fail request_invalid; release=$value ;;
        codename) [[ $value =~ ^@CODENAME@$ ]] || fail request_invalid; codename=$value ;;
        template_version) [[ $value =~ ^@TEMPLATE_VERSION@$ ]] || fail request_invalid; template_version=$value ;;
        strict) [[ $value == 1 ]] || fail request_invalid; strict=1 ;;
        action) [[ $value =~ ^(disable|remove)$ ]] || fail request_invalid; action=$value ;;
        update) [[ $value =~ ^(none|all|security)$ ]] || fail request_invalid; update=$value ;;
        include) [[ $value =~ ^[01]$ ]] || fail request_invalid; include=$value ;;
        lock_wait) [[ $value =~ ^[0-9]{1,4}$ ]] || fail request_invalid; lock_wait=$value ;;
        install) [[ $value =~ ^@NAME@(:@ARCH@)?(=@VERSION@)?$ ]] || fail request_invalid; specs+=("$value") ;;
        remove) [[ $value =~ ^@NAME@(:@ARCH@)?$ ]] || fail request_invalid; removals+=("$value") ;;
        *) fail request_invalid ;;
    esac
done <"$dir/request"
printf '%s\n' "$include" >"$dir/include"
printf '%s\n' "$strict" >"$dir/strict"
touch "$dir/expected"
: >"$dir/agreed"
if (( ${#removals[@]} )); then printf '%s\n' "${removals[@]}" >"$dir/agreed"; fi
if [[ -s $dir/expected.new ]]; then sort -u "$dir/expected.new" >"$dir/expected"; fi
rm -f -- "$dir/expected.new"
if [[ $kind == source ]]; then [[ $repo && $action ]] || fail request_invalid
elif [[ $repo ]]; then [[ $uri && $suite && $parts && $priority && $pin && $key ]] || fail request_invalid
fi
if [[ $template_version ]]; then
    [[ $kind == check || $kind == run ]] || fail request_invalid
    [[ $repo == tpl-* && $update == none && ${#removals[@]} == 0 && $strict == 1 ]] || fail request_invalid
    actual=$(awk -F= '$1 ~ /^(ID|VERSION_ID|VERSION_CODENAME)$/ {
        gsub(/^["\047]|["\047]$/, "", $2); v[$1] = $2
    } END { print v["ID"] ":" v["VERSION_ID"], v["VERSION_CODENAME"] }' /etc/os-release)
    [[ $actual == "$release $codename" && $native == "$architecture" && ",$architectures," == *",$native,"* ]] || fail unsupported_os
fi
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
if [[ $kind == source ]]; then
    change_source
    if (( failed )); then finish failed; fi
fi
phase refresh
locked -c apt-get "${apt_options[@]}" -o APT::Update::Error-Mode=any update; rc=$?
if (( rc == 75 )); then fail locked; fi
if cancelled && [[ $kind != source ]]; then code=cancelled; finish cancelled; fi
cp -- "$dir/out" "$dir/update.txt"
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

if [[ $kind == source ]]; then
    if (( failed )); then finish partial; else finish succeeded; fi
fi
if [[ $repo ]]; then
    before=$failed failed=0
    if cancelled; then step repository failed cancelled
    elif [[ $kind == check ]]; then preview_repository
    else add_repository
    fi
    # Without the repository the rest would do something else than what was asked for.
    if (( failed )); then
        code=$(awk '$1 == "step" && $2 == "repository" { print $4 }' "$dir/report")
        if [[ $code == cancelled ]]; then finish cancelled; else finish failed; fi
    fi
    failed=$before
    # A repository that could be added is no result when nothing of what was asked for can be installed from it.
    if [[ $kind == check ]]; then worked=0; fi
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
        apt-cache "${view_options[@]}" pkgnames | sort -u >"$dir/names"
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
if ! grep -q '^step install failed' "$dir/report"; then settled=1; fi
if (( ! failed )); then finish succeeded
elif (( worked )) || [[ $code == refresh_incomplete ]]; then finish partial
elif [[ $code == cancelled ]]; then finish cancelled
else finish failed
fi
"""
for _key, _value in {
    "PROTECTED": PROTECTED,
    "SOURCE_NAME": SOURCE_NAME,
    "NAME": NAME,
    "ARCH": ARCH,
    "VERSION": PACKAGE_VERSION,
    "URI": REPOSITORY_URI,
    "SUITES": SUITES,
    "ARCHITECTURES": ARCHITECTURES,
    "RELEASE": RELEASE,
    "CODENAME": CODENAME,
    "TEMPLATE_VERSION": TEMPLATE_VERSION,
    "COMPONENTS": COMPONENTS,
    "PIN": PIN,
    "SOURCES": SOURCES_DIR,
    "MAX_KEY": str(MAX_KEY),
    "LOW": str(LOW),
    "NORMAL": str(NORMAL),
}.items():
    JOB = JOB.replace(f"@{_key}@", _value)

SYNC = r"""set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077
id=$1 kind=$2 cancel=$3 started=$4
[[ $id =~ ^[a-f0-9-]{36}$ && $kind =~ ^(check|run|reboot|source)$ && $cancel =~ ^[01]$ && $started =~ ^[01]$ ]]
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
    head -c 1048576 >"$new/request"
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
    if [[ -e $dir/inventory ]]; then cat -- "$dir/inventory"; fi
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
    "repository",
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
    "pin_ambiguous",
    "plan_changed",
    "protected_dependency",
    "protected_package",
    "reboot_failed",
    "refresh_incomplete",
    "removal_required",
    "repository_conflict",
    "repository_failed",
    "repository_missing",
    "repository_unsigned",
    "request_invalid",
    "source_modified",
    "source_unknown",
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


_REPOSITORY = {
    "name": re.compile(SOURCE_NAME),
    "uri": re.compile(REPOSITORY_URI),
    "suite": re.compile(SUITES),
    "parts": re.compile(COMPONENTS),
    "pin": re.compile(PIN),
}
_CHANGES = ("install", "upgrade", "remove")


def valid_repository(repository: dict) -> bool:
    return (
        all(isinstance(repository.get(key), str) for key in _REPOSITORY)
        and all(pattern.fullmatch(repository[key]) for key, pattern in _REPOSITORY.items())
        and repository.get("priority") in (LOW, NORMAL)
    )


def request_text(request: dict, removals: list[str]) -> str:
    """The request travels over standard input, so package names never become part of a command line."""
    specs = request.get("packages", [])
    if not all(map(valid_spec, specs)) or not all(map(valid_name, removals)):
        raise ValueError("invalid package name")
    if action := request.get("action"):
        name = request.get("source", "")
        if action not in ("disable", "remove") or not _REPOSITORY["name"].fullmatch(name):
            raise ValueError("invalid repository")
        return f"repository {name}\naction {action}\n"
    lines = [f"update {request.get('update', 'none')}", f"include {int(bool(request.get('include_gpu')))}"]
    if request.get("strict"):
        lines.append("strict 1")
    if repository := request.get("repository"):
        key = repository.get("key", "")
        if not valid_repository(repository) or not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", key):
            raise ValueError("invalid repository")
        lines.append(f"repository {repository['name']}")
        lines += [f"{name} {repository[name]}" for name in ("uri", "suite", "parts", "priority", "pin")]
        lines.append(f"key {key}")
        if repository.get("template_id"):
            for field, pattern in (
                ("architectures", ARCHITECTURES),
                ("architecture", ARCH),
                ("release", RELEASE),
                ("codename", CODENAME),
                ("template_version", TEMPLATE_VERSION),
            ):
                value = str(repository.get(field, ""))
                if not re.fullmatch(pattern, value):
                    raise ValueError("invalid template target")
                lines.append(f"{field} {value}")
    lines += [f"install {spec}" for spec in specs]
    lines += [f"remove {name}" for name in removals]
    for row in request.get("expected", []):
        if row["action"] not in _CHANGES or not _package(row["name"], row["old"] or "-", row["new"] or "-"):
            raise ValueError("invalid plan")
        versions = "" if row["action"] == "remove" else f" {row['old'] or '-'} {row['new']}"
        lines.append(f"expect {row['action']} {row['name']}{versions}")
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


_SECTIONS = {"system", "update", "installed", "available", "policy", "origins", "planned", "held", "sources"}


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
        rows = report.setdefault(key, [])
        if len(rows) < MAX_ROWS and value not in rows:
            rows.append(value)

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
            case ["step", ("upgrade" | "install" | "repository") as label, state, code] if state in {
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
            case ["repository", ("planned" | "added" | "disabled" | "removed" | "rolled_back") as value]:
                report["repository"] = value
            case ["affects", ("now" | "normal") as label, name, old, new] if _package(name, old, new):
                totals[f"affects_{label}"] = totals.get(f"affects_{label}", 0) + 1
                add(f"affects_{label}", {"name": name, "old": old, "new": new})
            case ["inv", name, data] if name in _SECTIONS and re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", data):
                # Still compressed and untrusted; ``gpu_resident_package_inventory`` reads it with limits.
                report.setdefault("inventory", {})[name] = data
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
