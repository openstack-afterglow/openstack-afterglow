#!/bin/bash
# Root only, run by the guest tools installer: offers rootless Docker to the login accounts that were already there (or
# were created later) without booking. It adds subordinate ID ranges, a docker context named "rootless" that is not
# selected, and an enrollment marker for the opt-in socket. It never touches the system engine, its containers, groups,
# existing ranges, contexts or shell files, starts no daemon and enables no lingering.
#
#   (no argument)      enroll every eligible account; repeatable
#   remove USER        take back what was added and leave this account alone from now on
#   remove-all         take back what was added for every account
#
# What was added is recorded in STATE/users/USER-UID.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077
state=/var/lib/afterglow-management/guest-tools
access=/var/lib/afterglow-resident-access
markers=/etc/afterglow-rootless/users
records=$state/users
install -d -m 0700 "$records" "$state/users-optout"

# Booking accounts are opened and closed under this lock; do not look at them halfway.
[[ ! -L $access ]]
install -d -m 0700 "$access"
exec 7>>"$access/lock"
flock -w 30 7

# Nothing of root's environment or terminal (an administrator may run this by hand), and root never follows a path
# inside a home.
as_user() { # uid gid home command...
    local uid=$1 gid=$2 home=$3
    shift 3
    timeout 20 setsid -w setpriv --reuid="$uid" --regid="$gid" --init-groups --inh-caps=-all \
        env -i -C / HOME="$home" PATH=/usr/bin:/bin LC_ALL=C "$@" </dev/null 7>&-
}

context_hash() { # uid gid home
    # shellcheck disable=SC2016
    as_user "$1" "$2" "$3" sh -c \
        'sha256sum "$HOME/.docker/contexts/meta/$(printf rootless | sha256sum | cut -d" " -f1)/meta.json"' 2>/dev/null |
        cut -d ' ' -f 1
}

user_systemd() { # uid gid home arguments...; only when the systemd of the account is already running
    local uid=$1 gid=$2 home=$3
    shift 3
    [[ -S /run/user/$uid/bus ]] || return 1
    as_user "$uid" "$gid" "$home" env XDG_RUNTIME_DIR="/run/user/$uid" \
        DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" systemctl --user "$@" >/dev/null 2>&1
}

booking_account() { # user uid
    local file
    [[ -f $state/rootless-cloud-user && $(cat "$state/rootless-cloud-user") == "$1" ]] && return 0
    for file in "$access"/*.uid; do
        [[ -f $file ]] || continue
        [[ ${file##*/} == "$1.uid" || $(cat "$file") == "$2" ]] && return 0
    done
    return 1
}

login_account() { # user uid shell home
    local expires
    [[ $1 =~ ^[A-Za-z_][A-Za-z0-9_.-]{0,31}$ ]] || return 1
    (( $2 >= uid_min && $2 <= uid_max && $2 >= 1000 && $2 < 65534 )) || return 1
    case $3 in */nologin | */false | */sync | */halt | */shutdown) return 1 ;; esac
    grep -qxF -- "$3" /etc/shells || return 1
    [[ $4 == /?* && -d $4 && $(stat -c %u -- "$4") == "$2" ]] || return 1
    expires=$(getent shadow "$1" | cut -d: -f8) || :
    [[ -z $expires ]] || (( expires > $(date +%s) / 86400 )) || return 1
}

enroll() { # user uid gid home
    local user=$1 uid=$2 gid=$3 home=$4 record=$records/$1-$2 added kind fresh=''
    if [[ ! -f $record ]]; then
        printf 'user %s\nuid %s\nadded %s\n' "$user" "$uid" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$record"
        fresh=1
    fi
    # A partly successful allocation is recorded before the failure is reported.
    local failed=0
    added=$(/bin/bash "$state/rootless-account.sh" "$user" "$uid" ids 7>&-) || failed=1
    [[ -z $added ]] || printf '%s\n' "$added" >> "$record"
    (( ! failed )) || return 1
    if ! grep -q '^context ' "$record"; then
        if as_user "$uid" "$gid" "$home" docker context inspect rootless >/dev/null 2>&1; then
            echo 'context kept' >> "$record"
        else
            [[ -e $home/.docker ]] || echo 'directory .docker' >> "$record"
            as_user "$uid" "$gid" "$home" docker context create rootless \
                --description 'Your own rootless Docker, see /etc/afterglow-rootless/README' \
                --docker "host=unix:///run/user/$uid/afterglow-user-docker.sock" >/dev/null || return 1
            printf 'context created %s\n' "$(context_hash "$uid" "$gid" "$home")" >> "$record"
        fi
    fi
    if [[ ! -f $markers/$user-$uid ]]; then
        install -m 0644 /dev/null "$markers/$user-$uid" || return 1
        # Someone who is logged in right now can use it at once: only the idle socket starts, never the daemon.
        if user_systemd "$uid" "$gid" "$home" daemon-reload; then
            user_systemd "$uid" "$gid" "$home" start afterglow-user-docker.socket || :
        fi
    fi
    [[ -z $fresh ]] || echo "Afterglow: rootless Docker offered to $user ($(grep -E '^(sub|context)' "$record" | tr '\n' ' '))"
}

# Subordinate ranges are taken back only while nothing can own files under them; otherwise they stay recorded.
remove() { # record
    local record=$1 user uid gid home entry hash kind range keep=0
    user=$(sed -n 's/^user //p' "$record")
    uid=$(sed -n 's/^uid //p' "$record")
    rm -f -- "$markers/$user-$uid"
    entry=$(getent passwd "$user") || { mv -f -- "$record" "$record.gone"; return 0; }
    [[ $(cut -d: -f3 <<< "$entry") == "$uid" ]] || { mv -f -- "$record" "$record.gone"; return 0; }
    gid=$(cut -d: -f4 <<< "$entry")
    home=$(cut -d: -f6 <<< "$entry")
    # A running daemon is left alone; an idle socket goes away with the enrollment.
    if ! user_systemd "$uid" "$gid" "$home" is-active afterglow-user-docker.service; then
        user_systemd "$uid" "$gid" "$home" stop afterglow-user-docker.socket || :
    fi
    hash=$(sed -n 's/^context created //p' "$record")
    if [[ -n $hash && $(context_hash "$uid" "$gid" "$home") == "$hash" ]]; then
        # "rm" without force refuses the selected context: a user who switched to it keeps a working CLI.
        if as_user "$uid" "$gid" "$home" docker context rm rootless >/dev/null 2>&1; then
            sed -i '/^context /d' "$record"
        else
            keep=1
        fi
    fi
    # The configuration directory that the context brought with it, and only while nothing else is in it.
    if ! grep -q '^context ' "$record" && grep -qxF 'directory .docker' "$record"; then
        # shellcheck disable=SC2016
        as_user "$uid" "$gid" "$home" sh -c \
            'rmdir "$HOME/.docker/contexts/meta" "$HOME/.docker/contexts" "$HOME/.docker"' >/dev/null 2>&1 || :
        sed -i '/^directory /d' "$record"
    fi
    if [[ -e $home/.local/share/afterglow-docker || -e $home/.local/share/containers || -e $home/.local/share/docker ]] ||
        pgrep -u "$uid" -f 'rootlesskit|dockerd|podman' >/dev/null; then
        if grep -qE '^sub[ug]id ' "$record"; then keep=1; fi
    else
        for kind in uid gid; do
            for range in $(sed -n "s/^sub$kind //p" "$record"); do
                if usermod "--del-sub${kind}s" "$range" -- "$user"; then
                    sed -i "/^sub$kind $range\$/d" "$record"
                else
                    keep=1
                fi
            done
        done
    fi
    if (( keep )); then
        echo "Afterglow: kept for $user because it may be in use: $(grep -E '^(sub|context)' "$record" | tr '\n' ' ')"
    else
        rm -f -- "$record"
    fi
}

case ${1-} in
remove)
    [[ ${2-} =~ ^[A-Za-z_][A-Za-z0-9_.-]{0,31}$ ]] || exit 64
    touch "$state/users-optout/$2"
    for record in "$records/$2"-*; do
        [[ -f $record && $record != *.gone && $(sed -n 's/^user //p' "$record") == "$2" ]] || continue
        remove "$record"
    done
    exit 0
    ;;
remove-all)
    for record in "$records"/*; do
        [[ -f $record && $record != *.gone ]] || continue
        remove "$record"
    done
    exit 0
    ;;
'') ;;
*) exit 64 ;;
esac

# Checked under the lock: a withdrawal may have started while this run was waiting for it.
[[ -d $markers && ! -L $markers && ! -e $state/rootless-disabled ]] || exit 0
uid_min=$(awk '$1 == "UID_MIN" {v = $2} END {print v ? v : 1000}' /etc/login.defs)
uid_max=$(awk '$1 == "UID_MAX" {v = $2} END {print v ? v : 60000}' /etc/login.defs)
failed=0 seen=' '
while IFS=: read -r user _ uid gid _ home shell; do
    [[ $uid =~ ^[0-9]+$ && $gid =~ ^[0-9]+$ ]] || continue
    if [[ $seen == *" $uid "* ]] || ! login_account "$user" "$uid" "${shell:-/bin/sh}" "$home" ||
        booking_account "$user" "$uid" || [[ -e $state/users-optout/$user ]]; then
        rm -f -- "$markers/$user-$uid"
        continue
    fi
    seen+="$uid "
    # One broken account must not keep the others out.
    enroll "$user" "$uid" "$gid" "$home" || { echo "Afterglow: rootless Docker setup failed for $user" >&2; failed=1; }
done < <(getent passwd)
exit "$failed"
