"""The root script that takes everything Afterglow made for its management off a server.

It has two stages, because the second one removes the very login that started it:

``start``   creates or observes a job that removes booking accounts, their sshd rules, mounts, holds and state. It runs
            as a transient unit, so a lost connection changes nothing. Repeating the command prints its state.
``finish``  installs ``afterglow-disconnect.service``, which removes sudo, then the login or just our key, then itself.
            The unit is a file with a link in multi-user.target, so a restart in the middle continues it. Only a
            refused login from outside confirms access withdrawal, not the unit's final housekeeping.

``inspect`` changes nothing. ``manual`` runs both stages in the foreground for a server that Afterglow cannot reach.

Only what Afterglow provably made is touched: exact file names, recorded UIDs and the domain's own public key. Every
step may be repeated after an interruption at any point. ``mark`` does nothing; the tests interrupt the script there.
Everything the server prints is untrusted: ``parse`` accepts known fields with strict patterns only.
"""

import re
import shlex

from app.services.gpu_resident_access_guest import CONFIG_TEXT, PROCESSES, RELOAD_SSHD
from app.services.gpu_shared_volume_guest import OWNERSHIP

VERSION = "1"
MAX_OUTPUT = 128 * 1024
MAX_ROWS = 512

_HEAD = r"""set -u
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077
ulimit -u unlimited 2>/dev/null || :
base=/var/lib/afterglow-disconnect
access=/var/lib/afterglow-resident-access
packages=/var/lib/afterglow-resident-packages
shared=/var/lib/afterglow-shared-volumes
markers=/var/lib/afterglow-management
keys=/etc/ssh/afterglow-resident-keys
config_dir=/etc/ssh/sshd_config.d
unit=/etc/systemd/system/afterglow-disconnect.service
wants=/etc/systemd/system/multi-user.target.wants
account='' own=0 homes=0 blob='' login_key='' quiet='' code='' job='' user=''
shopt -s nullglob

mark() { :; }
say() { grep -qxF -- "$*" "$base/report" 2>/dev/null || printf '%s\n' "$*" >> "$base/report"; }
unsay() { # exact line
    [ -f "$base/report" ] || return 0
    grep -vxF -- "$*" "$base/report" | put "$base/report" 0600
}
fail() { code=$1; echo "Afterglow: $1" >&2; exit 1; }
put() { # path mode; content on stdin
    local tmp
    tmp=$(mktemp -- "${1%/*}/.afterglow.XXXXXXXX") || return 1
    if cat > "$tmp" && chmod "$2" "$tmp" && mv -fT -- "$tmp" "$1"; then return 0; fi
    rm -f -- "$tmp"
    return 1
}
root_dir() {
    [[ ! -L $1 && -d $1 && $(stat -c %u -- "$1") == 0 ]] || return 1
    local mode
    mode=$(stat -c %a -- "$1")
    (( (8#$mode & 0022) == 0 ))
}
no_mounts_below() {
    local mounts
    mounts=$(findmnt -rno TARGET) || return 1
    ! awk -v path="$1" '$0 == path || index($0, path "/") == 1 { found = 1 } END { exit !found }' <<< "$mounts"
}
valid_name() { [[ $1 =~ ^[a-z_][a-z0-9_-]{0,31}$ ]]; }
active() {
    [[ $(systemctl list-units --all --plain --no-legend --state=activating,active,deactivating,reloading "$@" 2>/dev/null) ]]
}

"""

_ACCOUNTS = r"""# --- booking accounts -----------------------------------------------------

# Sets uid, gid and home. 0: the account that root recorded, 1: somebody else's, 2: there is none.
ours() {
    local entry name
    entry=$(getent passwd "$user") || return 2
    IFS=: read -r name _ uid gid _ home _ <<< "$entry"
    [[ $name == "$user" && $user != "$account" && $uid =~ ^[0-9]+$ && $gid =~ ^[0-9]+$ ]] || return 1
    (( uid >= 1000 && uid < 65534 )) || return 1
    [[ -f $access/$user.uid && ! -L $access/$user.uid && $(<"$access/$user.uid") == "$uid" ]] || return 1
    [[ -f $access/$user.identity && ! -L $access/$user.identity &&
        $(cut -d: -f5 <<< "$entry") == "$(<"$access/$user.identity")" ]] || return 1
    [[ $(getent passwd | awk -F: -v uid="$uid" '$3 == uid { n++ } END { print n + 0 }') == 1 ]]
}

alone() { # path; nobody has it, or something in it, as a home directory
    ! getent passwd | awk -F: -v path="$1" '$6 == path || index($6, path "/") == 1 { found = 1 } END { exit !found }'
}

delete_kept() { # user path below afterglow-kept
    [[ $2 == */afterglow-kept/* && -d $2 && ! -L $2 ]] || return 0
    root_dir "${2%/*}" && alone "$2" && no_mounts_below "$2" || return 0
    [[ -f $base/home-identities/$1 && $(stat -c '%d:%i' -- "$2") == "$(<"$base/home-identities/$1")" ]] || return 0
    rm -rf --one-file-system -- "$2" || fail home_failed
    [ ! -e "$2" ] || fail home_failed
    unsay "kept home $1 $2"
    say "removed home $1"
    local parent=${2%/*}
    if [[ -f $base/kept-dirs/$(stat -c '%d:%i' -- "$parent") ]]; then
        rmdir -- "$parent" 2>/dev/null || :
    fi
}

# The files belong to a person. They move next to the other homes, on the same file system, below a directory that only
# root can enter. Their owner stays a number, so that a later account with this number cannot reach them.
keep_home() {
    local real parent dest n=0
    if [[ -f $record.kept ]]; then
        dest=$(<"$record.kept")
    else
        [[ -e $home || -L $home ]] || return 0
        if [[ ! -f $access/$user.home || $(stat -c '%d:%i' -- "$home") != "$(<"$access/$user.home")" ]]; then
            say "kept home_left $user"
            return 0
        fi
        real=$(readlink -e -- "$home") || real=
        if [[ -L $home || ! -d $home || ! $real =~ ^(/[A-Za-z0-9._-]+){2,}$ || $(stat -c %u -- "$home") != "$uid" ]] ||
            ! alone "$home" || ! alone "$real"; then
            # Not the home that useradd made, or somebody else's too.
            say "kept home_left $user"
            return 0
        fi
        home=$real parent=${real%/*}
        if ! no_mounts_below "$home" || ! root_dir "$parent"; then say "kept home_left $user"; return 0; fi
        if [[ ! -e $parent/afterglow-kept && ! -L $parent/afterglow-kept ]]; then
            mkdir -m 0700 -- "$parent/afterglow-kept" || fail home_failed
            local identity
            identity=$(stat -c '%d:%i' -- "$parent/afterglow-kept") || fail home_failed
            : > "$base/kept-dirs/$identity" || fail home_failed
        fi
        if ! root_dir "$parent/afterglow-kept"; then say "kept home_left $user"; return 0; fi
        dest=$parent/afterglow-kept/$user.$uid
        while [[ -e $dest || -L $dest ]]; do n=$((n + 1)); dest=$parent/afterglow-kept/$user.$uid.$n; done
        stat -c '%d:%i' -- "$home" | put "$base/home-identities/$user" 0600 || fail home_failed
        printf '%s\n' "$uid $gid $home" | put "$record" 0600 && printf '%s\n' "$dest" | put "$record.kept" 0600 ||
            fail home_failed
    fi
    mark
    if [[ ! -e $dest ]]; then mv -T -- "$home" "$dest" || fail home_failed; fi
    [[ -d $dest && ! -L $dest && -f $base/home-identities/$user &&
        $(stat -c '%d:%i' -- "$dest") == "$(<"$base/home-identities/$user")" ]] || fail home_failed
    mark
    chown root:root -- "$dest" && chmod 0700 -- "$dest" || fail home_failed
    if command -v setfacl >/dev/null; then setfacl -b -- "$dest" 2>/dev/null || :; fi
    say "kept home $user $dest"
}

remove_account() {
    local uid='' gid='' home='' rc=0 try record=$base/accounts/$user
    if [[ ! -f $access/$user.uid && -f $access/$user.creating ]] && getent passwd "$user" >/dev/null; then
        local token
        token=$(getent passwd "$user" | cut -d: -f5)
        if [[ $token =~ ^afterglow-[0-9a-f-]{36}$ && $token == "$(<"$access/$user.creating")" ]]; then
            printf '%s\n' "$token" | put "$access/$user.identity" 0600 &&
                id -u -- "$user" | put "$access/$user.uid" 0600 || fail state_failed
        else
            say "kept account $user"
        fi
    fi
    ours || rc=$?
    if [[ $rc == 1 ]]; then
        # Replaced by an administrator. Only our files about this name go.
        say "kept account $user"
    elif [[ $rc == 0 ]]; then
        printf '%s %s %s\n' "$uid" "$gid" "$home" | put "$record" 0600 || fail state_failed
        mark
        usermod --lock --expiredate 1 -- "$user" >/dev/null 2>&1 || fail account_failed
        mark
        end_processes || fail processes_remain
        mark
        # A process that is being reaped still counts for userdel. The home is never its business.
        for (( try = 0; try < 20; try++ )); do
            if userdel -- "$user" >/dev/null 2>&1 || ! getent passwd "$user" >/dev/null; then break; fi
            sleep 0.5
        done
        if getent passwd "$user" >/dev/null; then fail account_failed; fi
        mark
    fi
    [[ $rc != 1 && -f $record ]] || return 0
    read -r uid gid home < "$record"
    mark
    keep_home
    say "removed account $user"
    rm -f -- "$record.kept" "$record"
    mark
}

# What a booking that is still open leaves behind: the limits of its account and its entries in the job deny lists.
# The accounts and their processes are gone by now. The live unit of a number that means somebody else is not touched.
clean_limits() {
    local file name target tmp number owner directory
    for file in "$access"/*.denied; do
        name=${file##*/} name=${name%.denied}
        [[ -f $file && ! -L $file ]] && valid_name "$name" || continue
        while IFS= read -r target; do
            case $target in /etc/cron.deny | /etc/at.deny) ;; *) continue ;; esac
            if [[ -f $target && ! -L $target ]] && grep -qxF -- "$name" "$target"; then
                tmp=$(mktemp -- /etc/.afterglow-deny.XXXXXXXX) && cp -p -- "$target" "$tmp" || fail state_failed
                grep -vxF -- "$name" "$target" > "$tmp" || :
                mv -fT -- "$tmp" "$target" || fail state_failed
            fi
            if [[ -f $access/${target##*/}.created && ! -s $target ]]; then
                rm -f -- "$target" "$access/${target##*/}.created" || fail state_failed
            fi
        done < "$file"
        rm -f -- "$file" || fail state_failed
        mark
    done
    for file in "$access"/*.gpu-limit; do
        name=${file##*/} name=${name%.gpu-limit}
        [[ -f $file && ! -L $file ]] && valid_name "$name" || continue
        number=$(sed -n 's/^uid //p' "$file")
        if [[ $number =~ ^[0-9]{4,10}$ ]]; then
            directory=user-$number.slice.d
            owner=$(getent passwd "$number" | cut -d: -f1)
            if [[ ! $owner || $owner == "$name" ]]; then
                # A slice in use keeps its last rules when the files only go away, so allow everything first.
                timeout 25 systemctl --runtime set-property "user-$number.slice" DevicePolicy=auto DeviceAllow= \
                    'DeviceAllow=char-* rwm' 'DeviceAllow=block-* rwm' >/dev/null 2>&1 ||
                    ! active "user-$number.slice" || fail state_failed
                rm -f -- "/run/systemd/system.control/$directory"/50-Device{Policy,Allow}.conf || fail state_failed
                rmdir -- "/run/systemd/system.control/$directory" 2>/dev/null || :
            fi
            rm -f -- "/etc/systemd/system/$directory/40-afterglow-gpu-limit.conf" || fail state_failed
            rmdir -- "/etc/systemd/system/$directory" 2>/dev/null || :
        fi
        rm -f -- "$file" || fail state_failed
        mark
    done
    # The CPU, memory and task caps of an open booking: the slice gets back what it had before them.
    local property value before props
    for file in "$access"/*.resources; do
        name=${file##*/} name=${name%.resources}
        [[ -f $file && ! -L $file ]] && valid_name "$name" || continue
        number=$(sed -n 's/^uid //p' "$file")
        if [[ $number =~ ^[0-9]{4,10}$ ]]; then
            directory=user-$number.slice.d props=()
            rm -f -- "/etc/systemd/system/$directory/41-afterglow-resources.conf" || fail state_failed
            while read -r _ property value before; do
                [[ $before =~ ^[0-9]+$ ]] || continue
                case $property:$before in
                CPUQuota:18446744073709551615) props+=(CPUQuota=) ;;
                CPUQuota:*) props+=("$(printf 'CPUQuota=%d.%02d%%' $((before / 10000)) $((before / 100 % 100)))") ;;
                MemoryMax:18446744073709551615 | MemorySwapMax:18446744073709551615 | TasksMax:18446744073709551615)
                    props+=("$property=infinity") ;;
                MemoryMax:* | MemorySwapMax:* | TasksMax:*) props+=("$property=$before") ;;
                esac
            done < <(grep '^set ' "$file")
            if (( ${#props[@]} )); then
                timeout 25 systemctl --runtime set-property "user-$number.slice" "${props[@]}" >/dev/null 2>&1 ||
                    ! active "user-$number.slice" || fail state_failed
                rm -f -- "/run/systemd/system.control/$directory"/50-{CPUQuota,MemoryMax,MemorySwapMax,TasksMax}.conf ||
                    fail state_failed
            fi
            rmdir -- "/run/systemd/system.control/$directory" 2>/dev/null || :
            rmdir -- "/etc/systemd/system/$directory" 2>/dev/null || :
        fi
        rm -f -- "$file" || fail state_failed
        mark
    done
    local boot=/etc/systemd/system/afterglow-gpu-limit.service
    if [[ -f $boot && ! -L $boot ]] && grep -q '^# Written by Afterglow' "$boot"; then
        rm -f -- "/etc/systemd/system/multi-user.target.wants/${boot##*/}" "$boot" /dev/afterglow-gpu-limit-test ||
            fail state_failed
    fi
}

clean_accounts() {
    local file name kind path
    install -d -m 0700 -- "$base/accounts" "$base/home-identities" "$base/kept-dirs" || fail state_failed
    for file in "$base/accounts"/* "$access"/*.uid "$access"/*.creating; do
        user=${file##*/}
        case $user in *.kept) continue ;; *.uid) user=${user%.uid} ;; *.creating) user=${user%.creating} ;; esac
        if valid_name "$user" && [[ -e $file ]]; then remove_account; fi
    done
    if [[ $homes == 1 && -f $base/report ]]; then
        while read -r _ kind name path; do
            if [[ $kind == home ]]; then delete_kept "$name" "$path"; fi
        done < <(grep '^kept home ' "$base/report")
    fi
}

"""

_SSHD = r"""# --- sshd -----------------------------------------------------------------

# What sshd does with every account of this machine, but the ones whose own rule goes: a booking account that stays,
# because nothing proves that Afterglow made it, gets its earlier settings back.
effective_all() { # ' name name ' to leave out
    local all
    all=$(getent passwd | awk -F: '$3 == 0 || ($3 >= 1000 && $3 < 65534) { print $1 }' | head -n 200 |
        while IFS= read -r name; do
            [[ $1 != *" $name "* ]] || continue
            printf '# %s\n' "$name"
            sshd -T -C "user=$name,host=localhost,addr=127.0.0.1" 2>/dev/null || echo '# broken'
        done)
    [[ $all && $all != *'# broken'* ]] || return 1
    sha256sum <<< "$all"
}

clean_sshd() {
    local stage=$base/sshd file others='' skip=' ' ours=()
    local files=("$config_dir"/00-afterglow-resident-*.conf "$config_dir"/90-afterglow-resident-*.conf
) pending=("$access"/*.sshd-pending)
    if (( ${#files[@]} + ${#pending[@]} )) || [[ -d $stage ]]; then
        install -d -m 0700 -- "$stage"
        for file in "${files[@]}"; do
            [[ -f $file && ! -L $file ]] || continue
            user=${file##*afterglow-resident-} user=${user%.conf}
            valid_name "$user" && [[ -f $access/$user.uid ]] || continue
            local key_file=$keys/$user
            our_config "$file" || continue
            ours+=("$file")
            skip+="$user "
        done
        # Those that an interrupted run already moved away count the same.
        for file in "$stage"/*.conf; do
            user=${file##*afterglow-resident-} user=${user%.conf}
            skip+="$user "
        done
        if [[ ! -s $stage/others ]]; then
            sshd -t 2>/dev/null && others=$(effective_all "$skip") || fail sshd_broken
            printf '%s\n' "$others" | put "$stage/others" 0600 || fail state_failed
        fi
        for file in "${ours[@]}"; do
            mv -fT -- "$file" "$stage/${file##*/}" || fail sshd_broken
            mark
        done
        if ! { sshd -t 2>/dev/null && others=$(effective_all "$skip") && [[ $others == "$(<"$stage/others")" ]] && reload_sshd; }; then
            for file in "$stage"/*.conf; do
                [[ ! -e $config_dir/${file##*/} && ! -L $config_dir/${file##*/} ]] || fail sshd_invalid
                mv -T -- "$file" "$config_dir/${file##*/}" || fail sshd_invalid
            done
            reload_sshd || :
            rm -rf -- "$stage"
            fail sshd_invalid
        fi
        mark
        if compgen -G "$stage/*.conf" >/dev/null; then say 'removed sshd_config -'; fi
        rm -rf -- "$stage" || fail state_failed
    fi
    if [[ ! -L $keys && -d $keys ]]; then
        for file in "$keys"/*; do
            user=${file##*/}
            valid_name "$user" && [[ -f $access/$user.uid && -f $file && ! -L $file ]] || continue
            [[ -s $file ]] && ! grep -qvE '^expiry-time="[0-9]{14}Z?" (ssh-|ecdsa-|sk-)[^ ]+ [A-Za-z0-9+/=]+( .*)?$' "$file" || continue
            rm -f -- "$file" || fail state_failed
        done
        if rmdir -- "$keys" 2>/dev/null; then say 'removed sshd_keys -'; else say 'kept sshd_keys -'; fi
    fi
    mark
}

"""

_VOLUMES = r"""# --- volumes, packages ----------------------------------------------------

mounted() { findmnt -rno TARGET | grep -E '^/mnt/afterglow(/|$)' >/dev/null; }

check_idle() {
    systemctl list-units --no-legend >/dev/null 2>&1 || fail state_failed
    if active 'afterglow-resident-packages-*'; then fail package_running; fi
    if active 'afterglow-resident-volume-*'; then fail volume_running; fi
    if mounted || [[ $(find /sys/kernel/config/cluster/afterglow/heartbeat -mindepth 1 -maxdepth 1 -type d 2>/dev/null) ]]; then
        fail data_attached
    fi
}

# The one line that Afterglow writes for a data volume.
fstab_line='^UUID=[a-f0-9-]{36} /mnt/afterglow/[a-z0-9_-]+/[a-z0-9_-]+ ext4 defaults,nofail,nosuid,nodev 0 2$'

clean_volumes() {
    local tmp file line
    for file in "$access"/*.fstab; do
        [[ ${file##*/} =~ ^[0-9a-f-]{36}\.fstab$ && -f $file && ! -L $file ]] || continue
        line=$(<"$file")
        [[ $line =~ $fstab_line ]] || continue
        if [[ -f /etc/fstab && ! -L /etc/fstab ]] && grep -qxF -- "$line" /etc/fstab; then
            tmp=$(mktemp /etc/.afterglow-fstab.XXXXXXXX) || fail fstab_failed
            if ! { { grep -vxF -- "$line" /etc/fstab || [[ $? == 1 ]]; } > "$tmp" &&
                chmod --reference=/etc/fstab "$tmp" && chown --reference=/etc/fstab "$tmp" && sync -f "$tmp" &&
                mv -fT -- "$tmp" /etc/fstab; }; then
                rm -f -- "$tmp"
                fail fstab_failed
            fi
            say 'removed fstab -'
        fi
        rm -f -- "$file" || fail fstab_failed
    done
    if [[ -d /mnt/afterglow ]]; then say 'kept mount_files /mnt/afterglow'; fi
    mark
}

cluster_nodes_match() { # live cluster, known config
    local entry number address port
    written_by_us "$2" || return 1
    for entry in "$1"/node/*; do
        [[ -d $entry && ! -L $entry && -r $entry/num && -r $entry/ipv4_address && -r $entry/ipv4_port ]] || return 1
        number=$(<"$entry/num") address=$(<"$entry/ipv4_address") port=$(<"$entry/ipv4_port")
        [[ $number =~ ^[0-9]{1,3}$ && ${entry##*/} == "n$number" && $port == 7777 ]] || return 1
        awk -v address="$address" -v number="$number" '
            /^node:$/ { ip = "" }
            $1 == "ip_address" { ip = $3 }
            $1 == "number" && $3 == number && ip == address { found = 1 }
            END { exit !found }
        ' "$2" || return 1
    done
}

clean_shared() {
    local cluster=/sys/kernel/config/cluster/afterglow conf=/etc/ocfs2/cluster.conf entry names current prepared=''
    if [[ -d $shared && ! -L $shared ]] && root_dir "$shared"; then prepared=1; fi
    if [[ -d $cluster ]]; then
        if [[ $prepared ]] && root_dir /etc/ocfs2 && cluster_nodes_match "$cluster" "$conf" &&
            { [[ ! -e $shared/cluster-id ]] ||
                [[ ! -L $shared/cluster-id && $(stat -c '%d:%i' "$cluster") == "$(<"$shared/cluster-id")" ]]; }; then
            for entry in "$cluster"/node/*; do [[ ! -d $entry ]] || rmdir -- "$entry" || fail data_attached; done
            rmdir -- "$cluster" || fail data_attached
            say 'removed cluster -'
        else
            say 'kept cluster -'
            return 0
        fi
    fi
    mark
    if [[ -e $conf || -L $conf ]]; then
        if root_dir /etc/ocfs2 && [[ ! -L $conf ]] &&
            { { [[ -f $shared/cluster.conf ]] && cmp -s "$conf" "$shared/cluster.conf"; } ||
                { [[ $prepared ]] && written_by_us "$conf"; }; }; then
            rm -f -- "$conf" || fail state_failed
            say 'removed cluster_config -'
        else
            say 'kept cluster -'
        fi
    fi
    mark
    if command -v nft >/dev/null && current=$(nft -s list table inet afterglow_shared 2>/dev/null); then
        if [[ -f $shared/firewall && $current == "$(<"$shared/firewall")" ]] ||
            { [[ $prepared ]] && our_table "$current"; }; then
            nft delete table inet afterglow_shared || fail firewall_failed
            say 'removed firewall -'
        else
            say 'kept cluster -'
        fi
    fi
    mark
    if [[ -d $shared && ! -L $shared ]]; then
        # Installed packages or kernel modules can now be needed by other services.
        names=$(dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' ocfs2-tools acl nftables 'linux-modules-extra-*' 2>/dev/null |
            awk '$1 == "ii" { printf "%s%s", sep, $2; sep = "," }')
        [[ ! $names ]] || say "kept shared_packages $names"
        rm -f -- "$shared"/{boot,cluster-id,cluster.conf,firewall} || fail state_failed
        if rmdir -- "$shared" 2>/dev/null; then say 'removed shared_state -'; fi
    fi
    mark
}

clean_packages() {
    local dir file names current previous
    [[ -d $packages && ! -L $packages ]] || return 0
    for dir in "$packages"/*; do
        [[ ${dir##*/} =~ ^[a-f0-9-]{36}$ ]] && root_dir "$dir" || continue
        [[ -f $dir/job && ! -L $dir/job ]] &&
            grep -qxF '# Runs as a systemd unit. Deliberately without ``set -e``: every path must end in a result.' "$dir/job" || continue
        file=$dir/holds
        if [[ -f $file && ! -L $file && -f $dir/held && ! -L $dir/held ]]; then
            current=$(apt-mark showhold 2>/dev/null) || fail apt_locked
            previous=$(<"$dir/held")
            mapfile -t names < <(grep -E '^[a-z0-9][a-z0-9+.:-]+$' "$file" | grep -Fxf <(printf '%s\n' "$current") |
                grep -Fvxf <(printf '%s\n' "$previous"))
            if (( ${#names[@]} )); then
                apt-mark unhold "${names[@]}" >/dev/null 2>&1 || fail apt_locked
                say 'removed package_holds -'
            fi
            rm -f -- "$file" || fail state_failed
        fi
        rm -f -- "$dir"/{after,agreed,before,began,boot,cancel,changed,gpu.before,guard,held,held.new,holds.new,include,kind,log,log.new,names,ours,out,pending,phase,phase.new,plan,protected,rebooting,report,request,result,result.new,security,smi,smi.rc,status,upgradable} || fail state_failed
        rm -f -- "$dir/job" || fail state_failed
        rmdir -- "$dir" 2>/dev/null || :
        mark
    done
    [[ ! -f $packages/lock || -L $packages/lock ]] || rm -f -- "$packages/lock" || fail state_failed
    if rmdir -- "$packages" 2>/dev/null; then say 'removed package_state -'; fi
    say 'kept packages -'
    mark
}

"""

_LOGINS = r"""# --- who else can log in --------------------------------------------------

key_files() { # user home
    local name
    { sshd -T -C "user=$1,host=localhost,addr=127.0.0.1" 2>/dev/null | sed -n 's/^authorizedkeysfile //p' | tr ' ' '\n'
        echo .ssh/authorized_keys; } | sort -u | while IFS= read -r name; do
        name=${name//%h/$2} name=${name//%u/$1} name=${name//%%/%}
        case $name in none|'') continue ;; /*) ;; *) name=$2/$name ;; esac
        if [ -f "$name" ]; then printf '%s\n' "$name"; fi
    done
}

# Whether a file has a key besides ours. Cloud images put a forced command in front of the key they refuse for root.
other_key() { grep -Ev '^[[:space:]]*(#|$)' "$1" | grep -vF -- "$blob" | awk '!/command=/ { n++ } END { exit !n }'; }

allowed() { # user, sshd's configuration for it
    local names pattern
    names=$(sed -n 's/^allowusers //p' <<< "$2")
    [[ $names ]] || return 0
    while IFS= read -r pattern; do
        # sshd takes these as patterns too.
        # shellcheck disable=SC2053
        if [[ $1 == ${pattern%%@*} ]]; then return 0; fi
    done < <(tr ' ' '\n' <<< "$names")
    return 1
}

can_log_in() { # user id home
    local conf hash expiry file
    IFS=: read -r _ hash _ _ _ _ _ expiry _ < <(getent shadow "$1")
    if [[ ${expiry-} =~ ^[0-9]+$ ]] && (( expiry <= $(date +%s) / 86400 )); then return 1; fi
    conf=$(sshd -T -C "user=$1,host=localhost,addr=127.0.0.1" 2>/dev/null) && allowed "$1" "$conf" || return 1
    if [[ $2 == 0 ]] && grep -qx 'permitrootlogin no' <<< "$conf"; then return 1; fi
    if grep -qx 'pubkeyauthentication yes' <<< "$conf"; then
        while IFS= read -r file; do if other_key "$file"; then return 0; fi; done < <(key_files "$1" "$3")
    fi
    [[ ${hash-} == '$'* ]] && grep -Eqx '(password|kbdinteractive)authentication yes' <<< "$conf" &&
        { [[ $2 != 0 ]] || grep -qx 'permitrootlogin yes' <<< "$conf"; }
}

logins() { # accounts that somebody else can use, one on each line
    local name id folder shell
    getent passwd | awk -F: '$3 == 0 || ($3 >= 1000 && $3 < 65534)' | head -n 200 |
        while IFS=: read -r name _ id _ _ folder shell; do
            [[ $name != "$account" && ! -e $access/$name.uid && $shell != */nologin && $shell != */false ]] || continue
            if valid_name "$name" && can_log_in "$name" "$id" "$folder" </dev/null; then echo "$name"; fi
        done
}

default_user() { # The account that the image gives to its owner.
    local name found
    found=$(awk '/^system_info:/ { s = 1; next } /^[^ #]/ { s = 0 }
        s && /default_user:/ { d = 1; next } s && d && $1 == "name:" { print $2; exit }' /etc/cloud/cloud.cfg 2>/dev/null)
    for name in $found ubuntu debian rocky almalinux cloud-user centos fedora ec2-user; do
        if valid_name "$name" && [[ $name != "$account" && ! -e $access/$name.uid ]] && id -u -- "$name" >/dev/null 2>&1 &&
            (( $(id -u -- "$name") >= 1000 )); then
            echo "$name"
            return 0
        fi
    done
    return 1
}

add_login() {
    local name folder
    [[ $login_key ]] || return 0
    ssh-keygen -lf - <<< "$login_key" >/dev/null 2>&1 || fail login_refused
    name=$(default_user) || fail login_refused
    folder=$(getent passwd "$name" | cut -d: -f6)
    # As that account: a path below its home directory is under its control.
    runuser -u "$name" -- /bin/bash -c '
        umask 077
        cd -- "$1" && mkdir -p .ssh && touch .ssh/authorized_keys || exit 1
        if grep -qxF -- "$2" .ssh/authorized_keys; then exit 0; fi
        if [ -s .ssh/authorized_keys ]; then sed -i -e "\$a\\" .ssh/authorized_keys || exit 1; fi
        printf "%s\n" "$2" >> .ssh/authorized_keys
    ' bash "$folder" "$login_key" </dev/null || fail login_refused
    say "kept login_key $name"
    mark
}

"""

_MANAGEMENT = r"""# --- the management login -------------------------------------------------

# "delete -", or "keep REASON" when the account is not provably ours alone.
management_identity() { # Only the account created during setup (not a later user with the same name).
    local entry token
    entry=$(getent passwd "$account") || return 1
    token=$(cut -d: -f5 <<< "$entry")
    if [[ -f $markers/$account && ! -L $markers/$account && $token =~ ^afterglow-[a-f0-9-]{36}$ ]]; then
        [[ $token == "$(<"$markers/$account")" ]]
    else
        # Native creation supplied the login to cloud-init; linked/external machines never get this fallback.
        [[ $own == 2 && $token == 'Afterglow GPU reservation' && ! -e $markers/$account && -f /etc/sudoers.d/90-cloud-init-users &&
            ! -L /etc/sudoers.d/90-cloud-init-users ]] &&
            grep -qxF -- "$account ALL=(ALL) NOPASSWD:ALL" /etc/sudoers.d/90-cloud-init-users
    fi
}

# A server that an earlier release set up has no record. That release added one line with the domain's key and one file
# with this text, and its own clean-up command removed both. The account stays: nothing says who made it.
earlier() { [[ -f $base/origin && $(<"$base/origin") == earlier ]]; }

remove_earlier_key() {
    local home
    home=$(getent passwd "$account" | cut -d: -f6)
    [[ $home && -d $home ]] || return 0 # Without a home there is no key file.
    runuser -u "$account" -- /bin/bash -euc '
        umask 077
        cd -- "$1"
        file=.ssh/authorized_keys
        [[ ! -L .ssh && ! -L $file ]]
        [[ -f $file ]] || exit 0
        grep -qxF -- "$2" "$file" || exit 0
        filtered=$(mktemp -- .ssh/.afterglow.XXXXXXXX)
        trap "rm -f -- \"$filtered\"" EXIT
        grep -vxF -- "$2" "$file" > "$filtered" || [[ $? == 1 ]]
        chmod --reference="$file" "$filtered"
        chgrp --reference="$file" "$filtered"
        mv -fT -- "$filtered" "$file"
    ' bash "$home" "ssh-ed25519 $blob" || fail account_failed
}

plan_management() {
    local entry uid home files=()
    entry=$(getent passwd "$account") || { echo 'gone -'; return; }
    IFS=: read -r _ _ uid _ _ home _ <<< "$entry"
    mapfile -t files < <(key_files "$account" "$home")
    if [[ $own == 0 ]]; then echo 'keep named'
    elif (( uid < 1000 || uid >= 65534 )) ||
        [[ $(getent passwd | awk -F: -v uid="$uid" '$3 == uid { n++ } END { print n + 0 }') != 1 ]]; then echo 'keep shared'
    elif ! management_identity; then echo 'keep existing'
    elif (( ${#files[@]} )) && [[ $(grep -hEv '^[[:space:]]*(#|$)' "${files[@]}" | awk -v key="$blob" '$2 != key') ]]; then
        echo 'keep other_keys'
    else echo 'delete -'
    fi
}

remove_sudo() { # delete, keep or gone
    local file=/etc/sudoers.d/90-cloud-init-users tmp rule=/etc/sudoers.d/afterglow-$account
    if [[ ! -L $rule && -f $rule ]] &&
        { { [[ -f $markers/$account.sudo ]] && cmp -s "$rule" "$markers/$account.sudo"; } ||
            { earlier && cmp -s "$rule" <(printf '%s ALL=(ALL) NOPASSWD:ALL\n' "$account"); }; }; then
        rm -f -- "$rule" || fail account_failed
    fi
    # The native image's original rules remain. sudo does not read a name with a dot.
    if [[ $own == 2 && -f $base/management && $1 != keep && -f $file && ! -L $file ]] && grep -qxF -- "$account ALL=(ALL) NOPASSWD:ALL" "$file"; then
        tmp=$(mktemp /etc/sudoers.d/.afterglow.XXXXXXXX) || fail account_failed
        grep -vxF -e "$account ALL=(ALL) NOPASSWD:ALL" -e "# User rules for $account" "$file" > "$tmp"
        visudo -cqf "$tmp" >/dev/null 2>&1 && chmod --reference="$file" "$tmp" && chown --reference="$file" "$tmp" &&
            mv -fT -- "$tmp" "$file" || { rm -f -- "$tmp"; fail account_failed; }
    fi
}

remove_key() { # Only the recorded line, and only in the file that setup edited.
    local home found=$markers/$account.keys key=$markers/$account.key
    if earlier; then remove_earlier_key; return 0; fi
    [[ -f $key && ! -L $key && $(cut -d' ' -f2 < "$key") == "$blob" ]] || return 0
    home=$(getent passwd "$account" | cut -d: -f6)
    [[ $home == /* ]] || fail account_failed
    { if [[ -f $found ]]; then cat -- "$found"; fi; } | runuser -u "$account" -- /bin/bash -euc '
        umask 077
        cd -- "$1"
        file=.ssh/authorized_keys
        [[ ! -L .ssh && ! -L $file ]]
        [[ -f $file ]] || exit 0
        if ! grep -qxF -- "$2" "$file"; then exit 0; fi
        previous=$(mktemp)
        filtered=$(mktemp -- .ssh/.afterglow.XXXXXXXX)
        cleanup_temps() { rm -f -- "$previous" "$filtered"; }
        trap cleanup_temps EXIT
        cat > "$previous"
        grep -vxF -- "$2" "$file" > "$filtered" || [[ $? == 1 ]]
        if [[ $3 == 1 && ! -s $filtered ]]; then
            rm -f -- "$file"
        else
            if cmp -s "$filtered" <(grep "" "$previous"); then cat -- "$previous" > "$filtered"; fi
            chmod --reference="$file" "$filtered"
            chgrp --reference="$file" "$filtered"
            mv -fT -- "$filtered" "$file"
        fi
        rm -f -- "$filtered"
        if [[ $4 == 1 && ! -e $file ]]; then rmdir -- .ssh 2>/dev/null || :; fi
    ' bash "$home" "$(<"$key")" "$(test -f "$markers/$account.nokeys" && echo 1 || echo 0)" \
        "$(test -f "$markers/$account.nossh" && echo 1 || echo 0)" || fail account_failed
}

delete_management() {
    local record=$base/management uid='' gid='' home='' try entry
    user=$account
    if entry=$(getent passwd "$user"); then
        IFS=: read -r _ _ uid gid _ home _ <<< "$entry"
        printf '%s %s %s\n' "$uid" "$gid" "$home" | put "$record" 0600 || fail state_failed
        # No new login first, as for a booking account: one that comes in between would hold up the rest. From here on
        # the key is refused, and this unit goes on until everything is done.
        usermod --lock --expiredate 1 -- "$user" >/dev/null 2>&1 || fail account_failed
        mark
        # Our own connection has ended or ends now. Nobody else has this login.
        for (( try = 0; try < 20; try++ )); do running || break; sleep 0.5; done
        end_processes || fail processes_remain
        mark
        for (( try = 0; try < 20; try++ )); do
            if userdel -- "$user" >/dev/null 2>&1 || ! getent passwd "$user" >/dev/null; then break; fi
            sleep 0.5
        done
        if getent passwd "$user" >/dev/null; then fail account_failed; fi
        mark
    fi
    [[ -f $record ]] || return 0
    read -r uid gid home < "$record"
    if [[ $home == "/home/$user" && -d $home && ! -L $home && $(stat -c %u -- "$home") == "$uid" ]] &&
        root_dir /home && alone "$home" && no_mounts_below "$home"; then
        if root_dir "$markers" && [[ -f $markers/$account.home && ! -L $markers/$account.home &&
            $(stat -c '%d:%i' -- "$home") == "$(<"$markers/$account.home")" ]]; then
            rm -rf --one-file-system -- "$home" || fail account_failed
        fi
    fi
}

"""

_STAGES = r"""# --- stages ---------------------------------------------------------------

read_request() {
    local key value
    while read -r key value; do
        case $key in
            account) account=$value ;;
            own) own=$value ;;
            homes) homes=$value ;;
            blob) blob=$value ;;
            login) login_key=$value ;;
        esac
    done < "$base/request"
    valid_name "$account" && [[ $own =~ ^[012]$ && $homes =~ ^[01]$ && $blob =~ ^[A-Za-z0-9+/=]{40,}$ ]] || fail request_invalid
}

clean() {
    local file name
    for file in "$access" "$keys" "$packages" "$shared" "$markers"; do
        if [[ -e $file || -L $file ]]; then root_dir "$file" && no_mounts_below "$file" || fail state_failed; fi
    done
    check_idle
    if [[ -d $access ]]; then
        [[ ! -L $access/lock ]] || fail state_failed
        exec 9>>"$access/lock"
        flock -w 60 9 || fail account_busy
    fi
    if [[ -e /run/afterglow-resident-volumes.lock ]]; then
        [[ ! -L /run/afterglow-resident-volumes.lock ]] || fail state_failed
        exec 7>>/run/afterglow-resident-volumes.lock
        flock -w 60 7 || fail volume_running
        check_idle
    fi
    mark
    # First, so that nothing is gone yet when the key cannot be used.
    add_login
    clean_accounts
    clean_limits
    clean_sshd
    clean_volumes
    clean_shared
    clean_packages
    if [[ -d $access ]]; then
        rm -f -- "$access"/*.{uid,identity,home,new-home,creating,reservation,expires,sshd-pending,env-removed} \
            "$access"/*.{gpu-state,grace,post,ending,grace-closed,end.json,before.json} "$access/gpu-limit.sh" \
            "$access"/*.conf.old "$access/lock" || fail state_failed
        if rmdir -- "$access" 2>/dev/null; then say 'removed access_state -'; fi
    fi
    mark
    local run_jobs=/run/afterglow-resident-volume-jobs
    if root_dir "$run_jobs" && no_mounts_below "$run_jobs"; then
        local path
        for path in "$run_jobs"/*; do
            [[ ${path##*/} =~ ^[a-f0-9-]{36}(\.(job|lock|new|job\.new))?$ ]] || continue
            rm -f -- "$path" || fail state_failed
        done
        rmdir -- "$run_jobs" 2>/dev/null || :
    fi
    if [[ -e /proc/$$/fd/7 ]]; then rm -f -- /run/afterglow-resident-volumes.lock || fail state_failed; fi
    # What can be said now about the next stage, and about the time after it.
    if [ -f "$base/report" ]; then
        grep -Ev '^(login|management|kept sudoers_rule) ' "$base/report" | put "$base/report" 0600
    fi
    say "management $(plan_management)"
    for file in /etc/sudoers /etc/sudoers.d/*; do
        [[ -f $file && ${file##*/} != "afterglow-$account" && ${file##*/} != 90-cloud-init-users ]] || continue
        if grep -Eq "^[[:space:]]*$account[[:space:]]" "$file"; then say "kept sudoers_rule $file"; fi
    done
    while IFS= read -r name; do say "login $name"; done < <(logins)
    mark
}

final() {
    local plan made=''
    root_dir "$base" && no_mounts_below "$base" || fail state_failed
    if [[ -e $markers || -L $markers ]]; then root_dir "$markers" && no_mounts_below "$markers" || fail state_failed; fi
    read_request
    [[ $quiet ]] || sleep 2 # The answer to the command that started this still has to get out.
    # Decided once, before anything goes: a repeated run must not take removed records for an earlier release.
    if [[ ! -f $base/origin ]]; then
        if [[ -e $markers/$account || -L $markers/$account ]]; then echo recorded; else echo earlier; fi |
            put "$base/origin" 0600 || fail state_failed
    fi
    read -r plan _ < <(plan_management)
    if [[ $plan == keep ]]; then
        remove_key
    else
        delete_management
    fi
    mark
    remove_sudo "$plan"
    mark
    if root_dir "$markers" && [[ -f $markers/$account || ($own == 2 && -f $base/management && -f $markers/$account.home) ]]; then
        rm -f -- "$markers/$account".{keys,nokeys,nossh,key,key-kept,sudo,home} "$markers/$account" || fail state_failed
        if [[ -z $(find "$markers" -mindepth 1 -maxdepth 1 ! -name lock -print -quit) ]]; then
            rm -f -- "$markers/lock" && rmdir -- "$markers" || fail state_failed
        fi
    fi
    mark
    if [[ ! $quiet ]]; then
        { echo "The management of this server by Afterglow has ended (account $account: $plan)."; report; } |
            logger -t afterglow-disconnect 2>/dev/null || :
        if [[ -e $base/made-wants ]]; then made=1; fi
        rm -rf --one-file-system -- "$base"
        mark
        rm -f -- "$wants/${unit##*/}" "$unit"
        [[ ! $made ]] || rmdir -- "$wants" 2>/dev/null || :
        systemctl daemon-reload 2>/dev/null || :
    fi
    exit 0
}

prepare_base() {
    [[ $(id -u) == 0 ]] || fail state_failed
    if [[ ! -e $base && ! -L $base ]]; then
        [[ ! -e $unit && ! -L $unit && ! -e $wants/${unit##*/} && ! -L $wants/${unit##*/} ]] || fail state_failed
        mkdir -m 0700 -- "$base" || fail state_failed
        : > "$base/owned" || fail state_failed
    fi
    root_dir "$base" && no_mounts_below "$base" && [[ -f $base/owned && ! -L $base/owned ]] || fail state_failed
}

report() { if [ -f "$base/report" ]; then cat -- "$base/report"; fi; }

result() { # sets entry and code from the last run
    entry='' code=''
    if [ -f "$base/result" ]; then read -r entry code < "$base/result"; fi
}

inspect() {
    local file name
    echo 'disconnect @VERSION@'
    for file in "$access"/*.uid "$access"/*.creating; do
        user=${file##*/} user=${user%.*}
        if ! valid_name "$user"; then continue; fi
        if [[ $file == *.uid ]] && ours; then echo "account $user"; fi
    done
    if active 'afterglow-resident-packages-*'; then echo 'busy package_running'; fi
    if active 'afterglow-resident-volume-*'; then echo 'busy volume_running'; fi
    if mounted; then echo 'busy data_attached'; fi
    if [[ -d $shared ]]; then echo 'shared -'; fi
    if [[ -d $packages ]]; then echo 'packages -'; fi
    echo "management $(plan_management)"
    if name=$(default_user); then echo "default $name"; fi
    logins | sed 's/^/login /'
    echo 'phase inspected'
}

start() { # request-id attempt account own homes blob login-key
    [[ $1 =~ ^[a-f0-9-]{36}$ && $2 =~ ^[0-9]{1,6}$ ]] || exit 1
    echo 'disconnect @VERSION@'
    prepare_base
    if [[ -e $unit || -L $unit ]]; then
        [[ ! -L $unit ]] && cmp -s "$unit" "$base/unit" || fail state_failed
        echo 'phase finishing'; exit 0
    fi
    exec 8>"$base/lock"
    flock -w 5 8 || exit 1
    if active afterglow-disconnect-clean.service; then echo 'phase running'; exit 0; fi
    printf 'account %s\nown %s\nhomes %s\nblob %s\nlogin %s\n' "$3" "$4" "$5" "$6" "${7-}" > "$base/request.new" || exit 1
    result
    if [[ $entry == "$1:$2" ]] && cmp -s "$base/request.new" "$base/request"; then
        rm -f -- "$base/request.new"
        report
        if [[ $code == ok ]]; then echo 'phase cleaned'; else printf 'code %s\nphase failed\n' "$code"; fi
        exit 0
    fi
    mv -fT -- "$base/request.new" "$base/request" || exit 1
    read_request
    rm -f -- "$base/result"
    # This very text, which bash was given on its command line.
    printf '%s\n' "$BASH_EXECUTION_STRING" | put "$base/script" 0600 || exit 1
    systemd-run --quiet --collect --no-block --unit afterglow-disconnect-clean --property=Type=oneshot \
        --property=TimeoutStartSec=infinity --property=StandardOutput=null --property=StandardError=journal \
        /bin/bash "$base/script" clean "$1:$2" 8>&- >/dev/null 2>&1 || exit 1
    echo 'phase running'
}

finish() { # request-id
    echo 'disconnect @VERSION@'
    prepare_base
    if [[ -e $unit || -L $unit ]]; then
        [[ ! -L $unit ]] && cmp -s "$unit" "$base/unit" || fail state_failed
    else
        result
        if [[ ${entry%:*} != "$1" || $code != ok ]]; then echo 'phase unprepared'; exit 0; fi
        if [[ ! -d $wants ]]; then : > "$base/made-wants"; install -d -m 0755 -- "$wants"; fi
        # A script that is gone means that only this file and its link are left.
        put "$base/unit" 0644 <<UNIT || exit 1
[Unit]
Description=End the management of this server by Afterglow
StartLimitIntervalSec=0
[Service]
Type=exec
ExecStart=/bin/bash -c 'if [ -f $base/script ]; then exec /bin/bash $base/script final; fi; rm -f $wants/${unit##*/} $unit; systemctl daemon-reload'
Restart=on-failure
RestartSec=10
[Install]
WantedBy=multi-user.target
UNIT
        ln -- "$base/unit" "$unit" 2>/dev/null || (set -o noclobber; cat -- "$base/unit" > "$unit") || exit 1
    fi
    root_dir "$wants" || fail state_failed
    if [[ -e $wants/${unit##*/} || -L $wants/${unit##*/} ]]; then
        [[ $(readlink -- "$wants/${unit##*/}") == "$unit" ]] || fail state_failed
    else
        ln -s -- "$unit" "$wants/${unit##*/}" || exit 1
    fi
    sync -f "$unit" || exit 1
    systemctl daemon-reload && systemctl start --no-block "${unit##*/}" || exit 1
    echo 'phase finishing'
}

manual() { # account own homes blob
    if [[ ${SUDO_USER-} == "$1" ]]; then
        echo "Use another account with sudo than $1: this command takes its login away." >&2
        exit 1
    fi
    prepare_base
    if [[ -e $unit || -L $unit ]]; then
        [[ ! -L $unit ]] && cmp -s "$unit" "$base/unit" || fail state_failed
        echo 'Afterglow already finishes this by itself.'; exit 0
    fi
    exec 8>"$base/lock"
    flock -w 5 8 || fail account_busy
    if active afterglow-disconnect-clean.service; then echo 'Afterglow is at work here. Try again later.' >&2; exit 1; fi
    printf 'account %s\nown %s\nhomes %s\nblob %s\nlogin \n' "$1" "$2" "$3" "$4" > "$base/request"
    quiet=1
    read_request
    clean
    report
    ( final ) || exit 1
    rm -rf --one-file-system -- "$base"
    echo 'Done.'
}

entry=''
main() {
    local action=${1-}
    [[ ! $action ]] || shift
    case $action in
    inspect)
        account=$1 own=$2 blob=$3
        valid_name "$account" || exit 1
        inspect
        ;;
    start) start "$@" ;;
    clean) # in its unit
        job=$1 code=failed
        trap 'printf "%s %s\n" "$job" "$code" | put "$base/result" 0600' EXIT
        read_request
        clean
        code=ok
        ;;
    finish) finish "$1" ;;
    final) final ;;
    manual) manual "$@" ;;
    *) exit 1 ;;
    esac
    exit 0
}
main "$@" </dev/null
"""

SCRIPT = (
    _HEAD
    + RELOAD_SSHD
    + PROCESSES
    + CONFIG_TEXT
    + OWNERSHIP
    + _ACCOUNTS
    + _SSHD
    + _VOLUMES
    + _LOGINS
    + _MANAGEMENT
    + _STAGES
).replace("@VERSION@", VERSION)

PHASES = {"inspected", "running", "cleaned", "failed", "finishing", "unprepared"}
CODES = {
    "account_busy",
    "account_failed",
    "apt_locked",
    "data_attached",
    "failed",
    "firewall_failed",
    "fstab_failed",
    "home_failed",
    "login_refused",
    "package_running",
    "processes_remain",
    "request_invalid",
    "sshd_broken",
    "sshd_invalid",
    "state_failed",
    "volume_running",
}
REMOVED = {
    "access_state",
    "account",
    "cluster",
    "cluster_config",
    "firewall",
    "fstab",
    "home",
    "mount_directories",
    "package_holds",
    "package_state",
    "shared_state",
    "sshd_config",
    "sshd_keys",
}
KEPT = {
    "account",
    "cluster",
    "home_left",
    "login_key",
    "mount_files",
    "packages",
    "shared_packages",
    "sshd_keys",
    "sudoers_rule",
}
MANAGEMENT = {"delete", "keep", "gone"}
REASONS = {"-", "named", "existing", "shared", "other_keys"}
_VALUE = re.compile(r"[A-Za-z0-9_./,+:-]{1,512}")
_USER = re.compile(r"[a-z_][a-z0-9_-]{0,31}")


class ReplyInvalid(Exception):
    """The server did not answer like the script; its text is never kept or logged."""


def key_blob(public_key: str) -> str:
    return public_key.split(" ")[1]


def manual_command(account: str, *, own: int, public_key: str, delete_homes: bool = False) -> str:
    """The same script, for a person to paste into another account with sudo. Homes are kept unless asked otherwise."""
    arguments = shlex.join([account, str(int(own)), str(int(delete_homes)), key_blob(public_key)])
    return f"sudo bash -s -- manual {arguments} <<'AFTERGLOW_CLEANUP'\n{SCRIPT}AFTERGLOW_CLEANUP"


def parse(output: bytes) -> dict:
    """The phase and the facts from the untrusted output."""
    try:
        lines = output.decode("ascii").splitlines()
    except UnicodeDecodeError:
        raise ReplyInvalid from None
    if not lines or lines[0] != f"disconnect {VERSION}" or len(lines) > MAX_ROWS:
        raise ReplyInvalid
    result: dict = {
        "phase": None,
        "code": None,
        "accounts": [],
        "busy": [],
        "logins": [],
        "default_user": None,
        "management": None,
        "reason": None,
        "shared": False,
        "packages": False,
        "removed": [],
        "kept": [],
    }
    for line in lines[1:]:
        match line.split(" "):
            case ["phase", value] if value in PHASES:
                result["phase"] = value
            case ["code", value] if value in CODES:
                result["code"] = value
            case ["busy", value] if value in CODES:
                result["busy"].append(value)
            case ["default", name] if _USER.fullmatch(name):
                result["default_user"] = name
            case [("account" | "login") as key, name] if _USER.fullmatch(name):
                result[f"{key}s"].append(name)
            case [("shared" | "packages") as key, "-"]:
                result[key] = True
            case ["management", plan, reason] if plan in MANAGEMENT and reason in REASONS:
                result["management"], result["reason"] = plan, None if reason == "-" else reason
            case ["removed", what, value] if what in REMOVED and _VALUE.fullmatch(value):
                result["removed"].append({"what": what, "name": None if value == "-" else value})
            case ["kept", "home", name, path] if _USER.fullmatch(name) and _VALUE.fullmatch(path):
                result["kept"].append({"what": "home", "name": name, "path": path})
            case ["kept", what, value] if what in KEPT and _VALUE.fullmatch(value):
                result["kept"].append({"what": what, "name": None if value == "-" else value})
            case _:
                raise ReplyInvalid
    if result["phase"] is None or (result["phase"] == "failed") != (result["code"] is not None):
        raise ReplyInvalid
    return result
