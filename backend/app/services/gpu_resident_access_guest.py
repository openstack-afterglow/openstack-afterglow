"""The root script that opens, closes and audits booking accounts on a resident instance.

Root-owned state in /var/lib/afterglow-resident-access binds an account to its UID and a booking to its account.
sshd reads the keys of these accounts only from a root-owned file; nothing below a home directory is a login.

Exit status: 0 done, 64 the sshd layout cannot be secured, 65 (sync, extend) the booking has to be granted again,
66 the sshd configuration is invalid or not effective and the previous files are back, 67 the account cannot be created
or belongs to somebody else, 68 (grant) the previous booking is not withdrawn yet,
69 (grant) a booked GPU is in MIG mode, 70 (grant) the UUID of a booked GPU cannot be read,
71 login before the booking could not be verified, 72 the GPUs could not be taken back while
login stays open, and the account was closed instead, 75 processes remain, anything else: failed. Every action may be
repeated after a failure or an interruption at any point.
an interruption at any point.

``post`` ends the use of the GPUs at the end of a booking and leaves login open until a later time.
``resolve`` prints the Linux login name without enabling access.
``grant`` and ``sync`` print the state of the GPU limit and of the resource caps, see ``gpu_resident_limit_guest`` and
``gpu_resident_resource_guest``. ``check`` only tests whether
the guest supports it, and ``boot`` is what its own service runs after a restart of the guest.
"""

from app.services.gpu_resident_end_guest import END_AUDIT
from app.services.gpu_resident_limit_guest import LIMIT
from app.services.gpu_resident_resource_guest import RESOURCES

# Also used on its own to check a server before it is added.
CONFIG_SUPPORTED = r"""# In sshd the first matching Match block wins, so nothing conditional may be read before our files.
config_supported() {
    local file name
    [ -f "$sshd_config" ] && [ -d "$config_dir" ] || return 1
    awk '
        { line = tolower($0); gsub(/["=\t]/, " ", line); $0 = line }
        $1 == "match" { exit }
        $1 == "include" {
            found = ($2 == "/etc/ssh/sshd_config.d/*.conf" || $2 == "sshd_config.d/*.conf")
            exit
        }
        END { exit !found }
    ' "$sshd_config" || return 1
    for file in "$config_dir"/*.conf; do
        name=${file##*/}
        if [[ $name < 00-afterglow-resident- ]] &&
            grep -Eiqs '^[[:space:]]*"?(match|include)' "$file"; then return 1; fi
    done
}

"""

# Shared with the script that ends the management of a server.
RELOAD_SSHD = r"""reload_sshd() {
    local unit
    sshd -t 2>/dev/null || return 1
    for unit in ssh.service sshd.service; do
        if systemctl --quiet is-active "$unit"; then
            systemctl reload "$unit" >/dev/null 2>&1 || return 1
            # sshd ignores a second signal while it restarts itself for the first one.
            sleep 0.3
            return 0
        fi
    done
    # Socket activation with one sshd for each connection reads the files every time.
    systemctl --quiet is-active ssh.socket || systemctl --quiet is-active sshd.socket
}

"""

# Needs $user, $uid and $gid of an account that was proven before.
PROCESSES = r"""# --- processes ------------------------------------------------------------

# The kernel limits this signal to what the UID itself may signal: its own processes, setuid programs it started and
# everything in user namespaces it owns. No PID is looked up first, so none can be reused in between.
signal_user() {
    timeout -s KILL 5 setpriv --reuid="$uid" --regid="$gid" --clear-groups --inh-caps=-all \
        /bin/bash -c '[[ $1 -ge 1000 && $UID == "$1" && $EUID == "$1" ]] && kill -s "$2" -- -1' \
        bash "$uid" "$1" 9>&- </dev/null >/dev/null 2>&1 || :
}

running() {
    local slice
    # A finished process that only waits for its parent does not count, one with remaining threads does.
    if cat /proc/[0-9]*/status 2>/dev/null | awk -v uid="$uid" '
        $1 == "State:" { state = $2 }
        $1 == "Uid:" { ours = $2 == uid || ($2 != 0 && ($3 == uid || $4 == uid)) }
        $1 == "Threads:" && ours && (state !~ /^[ZX]/ || $2 > 1) { found = 1 }
        END { exit !found }
    '; then return 0; fi
    for slice in /sys/fs/cgroup/{,systemd/}user.slice/"user-$uid.slice"; do
        if [ -d "$slice" ] && [ -n "$(find "$slice" -name cgroup.procs -exec cat {} + 2>/dev/null)" ]; then
            return 0
        fi
    done
    return 1
}

spools() { # find action
    local path
    for path in /var/lib/systemd/linger /var/spool/cron/crontabs /var/spool/cron; do
        if [ -f "$path/$user" ]; then find "$path/$user" -maxdepth 0 "$1"; fi
    done
    for path in /var/spool/cron /var/spool/at; do
        if [ -d "$path" ]; then find "$path" -xdev -type f -uid "$uid" "$1"; fi
    done
}

# Ending the GPU use of an account pauses it for a moment. Whatever was interrupted then must not stay paused.
thaw() {
    local file=/sys/fs/cgroup/user.slice/user-${uid-}.slice/cgroup.freeze
    if [[ ${uid-} && -f $file ]]; then echo 0 2>/dev/null > "$file" || :; fi
}

end_processes() {
    local round quiet=0
    thaw
    if running; then
        signal_user TERM
        for (( round = 0; round < 25; round++ )); do
            running || break
            sleep 0.2
        done
    fi
    for (( round = 0; round < 40; round++ )); do
        spools -delete 2>/dev/null || :
        if running || [ -n "$(spools -print)" ]; then
            quiet=0
            timeout 10 systemctl stop --no-block "user@$uid.service" >/dev/null 2>&1 || :
            timeout 10 systemctl kill --signal=KILL "user-$uid.slice" >/dev/null 2>&1 || :
        else
            quiet=$((quiet + 1))
        fi
        signal_user KILL
        # Stay for a moment: a login accepted just before it was blocked may still be starting its session.
        if (( quiet == 4 )); then return 0; fi
        sleep 0.25
    done
    return 75
}

"""

CONFIG_TEXT = r"""config_text() { # devices
    printf '%s\n' "# Written by Afterglow. Keys in the home directory of this account do not work." \
        "Match User $user" \
        "    AuthorizedKeysFile $key_file" \
        "    AuthenticationMethods publickey" \
        "    PubkeyAuthentication yes" \
        "    PasswordAuthentication no" \
        "    KbdInteractiveAuthentication no" \
        "    HostbasedAuthentication no" \
        "    GSSAPIAuthentication no" \
        "    AuthorizedKeysCommand none" \
        "    TrustedUserCAKeys none" \
        "    AuthorizedPrincipalsCommand none" \
        "    AuthorizedPrincipalsFile none"
    # SetEnv applies to all SSH session types, without a user-writable shell profile.
    if [ -n "$1" ]; then
        printf '    SetEnv CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=%s NVIDIA_VISIBLE_DEVICES=%s\n' "$1" "$1"
    fi
}

our_config() { # file: exactly what this release or an earlier one wrote for $user
    [[ ! -L $1 && -f $1 ]] || return 1
    local devices
    devices=$(sed -n 's/^    SetEnv CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=\([A-Za-z0-9,-]*\) NVIDIA_VISIBLE_DEVICES=.*/\1/p' "$1")
    cmp -s "$1" <(config_text "$devices") && return 0
    # The first releases limited only the GPUs.
    [[ $1 == */90-afterglow-resident-$user.conf && $devices ]] && cmp -s "$1" <(
        printf 'Match User %s\n    SetEnv CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=%s NVIDIA_VISIBLE_DEVICES=%s\n' \
            "$user" "$devices" "$devices")
}

"""

ACCESS_SCRIPT = (
    r"""set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export LC_ALL=C
umask 077
# A user at their process limit must not keep the helper that ends their processes from starting.
ulimit -u unlimited 2>/dev/null || :
action=$1
shift
state=/var/lib/afterglow-resident-access
sshd_config=/etc/ssh/sshd_config
config_dir=/etc/ssh/sshd_config.d
keys=/etc/ssh/afterglow-resident-keys
if [ -L "$state" ] || [ -L "$keys" ]; then exit 1; fi
install -d -m 0700 -- "$state"
exec 9>"$state/lock"
flock -w 30 9

put() { # path mode; content on stdin
    local tmp
    tmp=$(mktemp -- "${1%/*}/.afterglow.XXXXXXXX") || return 1
    if cat > "$tmp" && chmod "$2" "$tmp" && mv -fT -- "$tmp" "$1"; then return 0; fi
    rm -f -- "$tmp"
    return 1
}

select_user() {
    user=$1
    [[ $user =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] || exit 1
    managed=$state/$user.uid
    active=$state/$user.reservation
    ends=$state/$user.expires
    grace=$state/$user.grace
    post=$state/$user.post
    owner=$state/$user.owner
    creating=$state/$user.creating

    pending=$state/$user.sshd-pending
    key_file=$keys/$user
    config=$config_dir/00-afterglow-resident-$user.conf
    legacy=$config_dir/90-afterglow-resident-$user.conf
}

claim_created() {
    local entry uid token home
    [[ -f $creating && ! -L $creating ]] || return 1
    entry=$(getent passwd "$user") || return 1
    IFS=: read -r _ _ uid _ token home _ <<< "$entry"
    [[ $token =~ ^afterglow-[0-9a-f-]{36}$ && $token == "$(<"$creating")" ]] || return 1
    printf '%s\n' "$token" | put "$state/$user.identity" 0600 || return 1
    if [[ -f $state/$user.new-home && $home == "$(<"$state/$user.new-home")" &&
        -d $home && ! -L $home && $(stat -c %u -- "$home") == "$uid" ]]; then
        stat -c '%d:%i' -- "$home" | put "$state/$user.home" 0600 || return 1
    fi
    printf '%s\n' "$uid" | put "$managed" 0600 && rm -f -- "$creating"
}

# Root may change the comment of an account while its booking runs. Until that booking is withdrawn, the home directory
# recorded with the UID proves the account too. A later home on a reused inode, or a password, means a new account.
same_home() { # home
    local born
    [[ -f $active && ! -L $active && -f $state/$user.home && ! -L $state/$user.home &&
        -f $state/$user.new-home && ! -L $state/$user.new-home ]] || return 1
    [[ $1 == "$(<"$state/$user.new-home")" && -d $1 && ! -L $1 ]] || return 1
    [[ $(stat -c '%u %d:%i' -- "$1") == "$uid $(<"$state/$user.home")" ]] || return 1
    [[ $(getent shadow "$user" | cut -d: -f2) == [*!]* ]] || return 1
    born=$(stat -c %W -- "$1")
    [[ $born =~ ^[1-9][0-9]*$ ]] && (( born <= $(stat -c %Y -- "$state/$user.home") ))
}

# Only the UID that root recorded when it created the account, and only while nothing else uses it.
bind_account() { # 1: not an account of ours, 2: no such account
    local entry name
    entry=$(getent passwd "$user") || return 2
    IFS=: read -r name _ uid gid _ <<< "$entry"
    [[ $name == "$user" && $uid =~ ^[0-9]+$ && $gid =~ ^[0-9]+$ ]] || return 1
    (( uid >= 1000 && uid < 65534 )) || return 1
    [[ -f $managed && ! -L $managed && $(cat -- "$managed") == "$uid" ]] || return 1
    if [[ -f $state/$user.identity ]]; then
        [[ $(cut -d: -f5 <<< "$entry") == "$(<"$state/$user.identity")" ]] ||
            same_home "$(cut -d: -f6 <<< "$entry")" || return 1
    fi
    [[ $user != "${SUDO_USER:-root}" && $uid != "${SUDO_UID:-0}" ]] || return 1
    [[ $(getent passwd | awk -F: -v uid="$uid" '$3 == uid { n++ } END { print n + 0 }') == 1 ]]
}

# A name is free only when no account, group or home directory has it.
free_name() {
    local directory
    directory=$(useradd -D | sed -n 's/^HOME=//p') || return 1
    [[ $directory == /* ]] || return 1
    account_dir=${directory%/}/$user
    ! getent passwd "$user" >/dev/null && ! getent group "$user" >/dev/null &&
        [[ ! -e $account_dir && ! -L $account_dir ]]
}

# Record a random identity before useradd; retries may claim only that identity.
new_account() {
    local token home
    free_name || return 67
    if [ "${1-}" ]; then
        [[ ! -e $active ]] || return 75
        rm -f -- "$ends" "$key_file" "$state/$user.identity" "$state/$user.home" || return 1
    fi
    token=afterglow-$(cat /proc/sys/kernel/random/uuid)
    home=$account_dir
    printf '%s\n' "$token" | put "$creating" 0600 || return 1
    printf '%s\n' "$home" | put "$state/$user.new-home" 0600 || return 1
    useradd --create-home --home-dir "$home" --comment "$token" --shell /bin/bash --expiredate 1 -- "$user" || return 67
    claim_created && bind_account || return 67
}

resolve_account() { # preferred, fallback, full owner digest, eligible legacy name, management user
    local wanted=$1 fallback=$2 identity=$3 legacy_user=$4 admin=$5 file found= candidate entry
    [[ $identity =~ ^[a-f0-9]{64}$ ]] || return 1
    config_supported || return 64
    # Per-guest identity index, protected by the same lock as grant/extend/revoke/sync.
    for file in "$state"/*.owner; do
        [[ -f $file && ! -L $file ]] || continue
        [[ $(cat -- "$file") == "$identity" ]] || continue
        [[ ! $found ]] || return 67
        found=${file##*/}
    done
    if [[ $found ]]; then
        select_user "${found%.owner}"
        [[ $user != "$admin" ]] || return 67
        if ! entry=$(getent passwd "$user"); then
            # Deleted by an administrator. It comes back under the same name only if nothing is left of it.
            new_account stale || return $?
        elif [[ -f $managed && $(cut -d: -f3 <<< "$entry") != "$(cat -- "$managed")" ]]; then
            # Replaced by somebody else's account, which stays as it is. Another name is chosen below.
            rm -f -- "$owner" || return 1
            found=
        else
            bind_account || return 67
        fi
        if [[ $found ]]; then
            prepare_closed_account
            printf 'account %s\n' "$user"
            return
        fi
    fi
    for candidate in "$wanted" "$fallback"; do
        select_user "$candidate"
        [[ $user != "$admin" && $user != "${SUDO_USER:-root}" && ! -e $owner ]] || continue
        if getent passwd "$user" >/dev/null; then
            # Legacy UID records had no Keystone identity. Only use one with unambiguous booking history.
            [[ $user == "$legacy_user" ]] && bind_account || continue
        else
            free_name || continue
            new_account stale || return $?
        fi
        printf '%s\n' "$identity" | put "$owner" 0600 || return 1
        prepare_closed_account
        printf 'account %s\n' "$user"
        return
    done
    return 67
}

# --- sshd -----------------------------------------------------------------

"""
    + CONFIG_SUPPORTED
    + r"""# The device limit hides the other GPUs, and CUDA numbers the rest from 0: a host index then names another GPU or
# none. A UUID names the same GPU with and without the limit. Root reads them here, outside of the limit.
gpu_list='' gpu_list_failed=''
select_gpus() { # host indices in the order of nvidia-smi; sets $visible to their UUIDs
    local wanted line matches found
    visible=''
    [ "$1" ] || return 0
    if [ ! "$gpu_list" ]; then
        # A hanging driver is asked only once, so that one run stays within the time of its SSH command.
        [ ! "$gpu_list_failed" ] || return 70
        gpu_list=$(timeout -s KILL 30 nvidia-smi --query-gpu=index,uuid,mig.mode.current --format=csv,noheader \
            9>&- 2>/dev/null </dev/null) && [ "$gpu_list" ] || { gpu_list='' gpu_list_failed=1; return 70; }
    fi
    # Only the lines of the booked GPUs have to be readable.
    for wanted in ${1//,/ }; do
        matches=0 found=''
        while IFS= read -r line; do
            [[ $line == "$wanted, "* ]] || continue
            matches=$((matches + 1)) found=$line
        done <<< "$gpu_list"
        [[ $matches == 1 && $found =~ ^[0-9]+,\ (GPU-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}),\ (.+)$ ]] ||
            return 70
        found=${BASH_REMATCH[1]}
        case ${BASH_REMATCH[2]} in
        Disabled | N/A | '[N/A]' | 'Not Supported' | '[Not Supported]') ;;
        # CUDA sees only the MIG devices of such a GPU, never the GPU by its own UUID.
        Enabled) return 69 ;;
        *) return 70 ;;
        esac
        [[ ,$visible, != *",$found,"* ]] || return 70
        visible+=${visible:+,}$found
    done
}

"""
    + CONFIG_TEXT
    + r"""# Before OpenSSH 9.1 a key with a UTC time is refused outright; the time has to be in the time zone of the guest.
key_expiry() {
    local version
    version=$(sshd -V 2>&1 | sed -n 's/.*OpenSSH_\([0-9]*\)\.\([0-9]*\).*/\1 \2/p' | head -n 1)
    [[ $version =~ ^([0-9]+)\ ([0-9]+)$ ]] || return 1
    if (( BASH_REMATCH[1] > 9 || (BASH_REMATCH[1] == 9 && BASH_REMATCH[2] >= 1) )); then
        printf '%s' "$1"
    else
        date -d "${1:0:8} ${1:8:2}:${1:10:2}:${1:12:2} UTC" +%Y%m%d%H%M%S
    fi
}

effective() { sshd -T -C "user=$1,host=localhost,addr=127.0.0.1" 2>/dev/null; }

config_effective() { # devices
    effective "$user" | awk -v keys="$key_file" -v devices="$1" '
        { name = tolower($1); $1 = ""; sub(/^ /, ""); got[name] = got[name] $0 ";" }
        END {
            want["authorizedkeysfile"] = keys
            want["authenticationmethods"] = "publickey"
            want["pubkeyauthentication"] = "yes"
            want["passwordauthentication"] = want["kbdinteractiveauthentication"] = "no"
            want["hostbasedauthentication"] = "no"
            want["authorizedkeyscommand"] = want["trustedusercakeys"] = "none"
            want["authorizedprincipalscommand"] = want["authorizedprincipalsfile"] = "none"
            for (name in want) if (got[name] != want[name] ";") exit 1
            if (devices != "") {
                env = " " got["setenv"]
                gsub(/;/, " ", env)
                if (!index(env, " CUDA_DEVICE_ORDER=PCI_BUS_ID ") || !index(env, " CUDA_VISIBLE_DEVICES=" devices " ") ||
                    !index(env, " NVIDIA_VISIBLE_DEVICES=" devices " ")) exit 1
            }
        }'
}

other_accounts() { effective root && effective "${SUDO_USER:-root}"; }

"""
    + RELOAD_SSHD
    + r"""install_config() { # devices
    local others file staged
    config_supported || return 64
    if [[ ! -e $pending && ! -e $legacy && ! -e $state/$user.env-removed && -f $config ]] &&
        [[ $(cat -- "$config") == "$(config_text "$1")" ]]; then
        config_effective "$1" || return 66
        return 0
    fi
    others=$(other_accounts) || return 66
    # Parse the new block with the current file first: what is installed below is always a file sshd accepts.
    for file in "$config" "$legacy"; do
        if [[ -e $file || -L $file ]]; then
            our_config "$file" || return 66
        fi
    done
    staged=$(mktemp -- "$state/.config.XXXXXXXX") || return 1
    if ! { cat -- "$sshd_config" && echo && config_text "$1"; } > "$staged" || ! sshd -t -f "$staged" 2>/dev/null; then
        rm -f -- "$staged"
        return 66
    fi
    rm -f -- "$staged"
    # Remains until sshd has loaded the files, so that a retry after an interruption reloads.
    : > "$pending" || return 1
    for file in "$config" "$legacy"; do
        rm -f -- "$state/${file##*/}.old" || return 1
        if [ -f "$file" ]; then cp -p -- "$file" "$state/${file##*/}.old" || return 1; fi
    done
    if config_text "$1" | put "$config" 0600 && rm -f -- "$legacy" && config_effective "$1" &&
        [[ $(other_accounts) == "$others" ]] && reload_sshd; then
        rm -f -- "$state/${config##*/}.old" "$state/${legacy##*/}.old" "$state/$user.env-removed" "$pending"
        return 0
    fi
    for file in "$config" "$legacy"; do
        if [ -f "$state/${file##*/}.old" ]; then
            put "$file" 0600 < "$state/${file##*/}.old" || :
        else
            rm -f -- "$file"
        fi
    done
    reload_sshd || :
    return 66
}

"""
    + PROCESSES
    + r"""rootless_disarm() {
    local marker=/etc/afterglow-rootless/accounts/$user-$uid
    if [[ -f $marker && ! -L $marker ]]; then
        rm -f -- "$marker" || :
        timeout 5 loginctl disable-linger "$user" 9>&- >/dev/null 2>&1 || :
        timeout 5 loginctl terminate-user "$user" 9>&- >/dev/null 2>&1 || :
    fi
}

rootless_enroll() {
    local tools=/var/lib/afterglow-management/guest-tools
    [[ -d /etc/afterglow-rootless/accounts && -f $tools/rootless-account.sh && ! -e $tools/rootless-disabled ]] || return 0
    timeout 8 /bin/bash "$tools/rootless-account.sh" "$user" "$uid" 9>&- </dev/null >&2
}

# --- accounts -------------------------------------------------------------

# Whether the installed GPU selection is the one a grant would write now. Releases that wrote host indices do not match.
selection_current() { # host indices, or all
    local indices=$1
    [[ $indices != all ]] || indices=''
    select_gpus "$indices" && [[ -f $config && $(cat -- "$config") == "$(config_text "$visible")" ]] &&
        config_effective "$visible"
}

expired() { [[ $(getent shadow "$user" | cut -d: -f8) == 1 ]]; }

is_closed() {
    [[ ! -e $key_file && ! -e $pending && ! -e $legacy && -f $config ]] && expired &&
        [[ $(cat -- "$config") == "$(config_text "")" ]] && config_effective "" &&
        [[ -z $(spools -print) ]] && ! running
}

# Staging SSH configuration never publishes keys or changes an account serving another booking.
prepare_closed_account() {
    if [[ ! -e $active && ! -e $key_file ]] && expired; then
        install_config "" >&2 || :
    fi
}

is_open() {
    [[ -f $key_file && ! -e $pending && ! -e $legacy && -f $config && -f $ends ]] && ! expired &&
        [[ $(grep -v '^    SetEnv ' "$config") == "$(config_text "")" ]] && config_effective ""
}

# First no new login, then the end of everything that runs. Each step is tried even when an earlier one failed.
close_account() {
    local rc=0 observation=0
    # An expired account is refused by sshd itself as well as by PAM, for cron, at and the user manager too.
    usermod --lock --expiredate 1 -- "$user" >/dev/null 2>&1 && expired || rc=1
    rm -f -- "$key_file" || rc=1
    install_config "" || rc=$?
    if [ "$#" != 0 ]; then end_audit before "$1" "$2" 0 || observation=$?; fi
    if [ "$rc" = 0 ]; then rc=$observation; fi
    rootless_disarm
    end_processes || { [ "$rc" != 0 ] || rc=75; }
    return "$rc"
}

# A request that waited may carry the end from before an extension; the end of a booking only moves to later.
last_end() { # expires
    local before=
    if [ -f "$ends" ]; then before=$(cat -- "$ends"); fi
    if [[ $before =~ ^[0-9]{14}Z$ && $before > $1 ]]; then printf '%s' "$before"; else printf '%s' "$1"; fi
}

write_keys_text() { # expires; public keys in $public_keys
    local until key
    until=$(key_expiry "$1") || return 1
    while IFS= read -r key; do printf 'expiry-time="%s" %s\n' "$until" "$key"; done <<< "$public_keys"
}

write_keys() { write_keys_text "$1" | put "$key_file" 0644; }

"""
    + END_AUDIT
    + LIMIT
    + RESOURCES
    + r"""forget_booking() {
    clear_limit || return 1
    clear_resources || return 1
    rm -f -- "$ends" "$active" "$grace" "$post" "$state/$user.ending"
}

# Cgroup device filters do not revoke an already-open file descriptor. limit_account ends the programs of this booking
# account after its first policy or a changed allocation holds, and never for a limit that could not be set.
reconcile_limit() { # booking indices, or off
    local booking_id=$1 indices=$2
    if [[ $indices == off ]]; then
        # An existing booking with no limit must not acquire or modify any GPU policy files on upgrade.
        if [[ -f $state/$user.gpu-limit || -f $state/$user.denied || -f $state/$user.gpu-state ]]; then
            clear_limit || return 1
        fi
        printf 'limit %s %s not_enforced disabled -\n' "$user" "$booking_id"
        return 0
    elif [[ $(record_of booking) == "$booking_id" && $(record_of indices) == "$indices" && -f $state/$user.gpu-state ]] && limit_current; then
        watch_limit >/dev/null || return 1
    elif limit_supported && map_gpus "$indices"; then
        if ! expired; then
            # Preserve only root-owned access. An interrupted transition is repaired by grant.
            usermod --lock --expiredate 1 -- "$user" || return 75
        fi
        limit_account "$booking_id" "$indices" || return $?
    else
        ways=''; write_state "$booking_id" || return 1
    fi
    print_state
}

# off, or booked GPUs/all GPUs/percent of the CPUs/percent of the memory/tasks for each GPU
resource_format='^(off|[1-9][0-9]{0,2}/[1-9][0-9]{0,2}/(0|[1-9][0-9]?|100)/(0|[1-9][0-9]?|100)/(0|[1-9][0-9]{2,5}))$'

case $action in
resolve) resolve_account "$@" ;;
grant)
    select_user "$1"
    reservation=$2 expires=$3 devices=${4-} gpus=${5-} resources=${6-}
    public_keys=$(cat)  # one on each line
    [[ $reservation =~ ^[a-f0-9-]{36}$ && $expires =~ ^[0-9]{14}Z$ && $public_keys ]] || exit 1
    [[ $devices =~ ^([0-9]+(,[0-9]+)*)?$ && $gpus =~ ^(none|off|[0-9]+(,[0-9]+)*)?$ ]] || exit 1
    [[ ! $resources || $resources =~ $resource_format ]] || exit 1
    if [[ -f $active && $(cat -- "$active") == "$reservation" ]]; then
        # Never treat a live compute grant as safe just because future device opens would be denied.
        if [[ $gpus == none && $(cat -- "$grace" 2>/dev/null) != "$reservation" ]]; then exit 75; fi
        # The GPUs of an ended booking may belong to somebody else by now.
        if [[ -f $post || -f $state/$user.ending ]]; then exit 75; fi
    fi
    config_supported || exit 64
    if [[ $gpus == none ]]; then
        # Never reopen an already revoked grace grant, including a command delayed by the per-guest lock.
        [[ $expires > $(date -u +%Y%m%d%H%M%SZ) ]] || exit 71
        [[ ! -f $state/$reservation.grace-closed ]] || exit 71
    fi
    selection=0
    select_gpus "$devices" || selection=$?
    created=
    if [ -f "$creating" ] && getent passwd "$user" >/dev/null; then
        claim_created || exit 67
        created=1
    elif [[ ! -e $managed && ! -e $owner ]] && ! getent passwd "$user" >/dev/null; then
        new_account || exit $?
        created=1
    fi
    # An account of the same name that is not ours, such as one of the administrator of the server, stays untouched.
    bind_account || exit 67
    if [[ -f $active && $(cat -- "$active") != "$reservation" ]]; then
        previous=$(cat -- "$active")
        # Recover only an expired, already-audited and closed account. Never replace a live marker.
        [[ $previous =~ ^[a-f0-9-]{36}$ && -f $ends && -f $state/$previous.end.json ]] || exit 68
        previous_end=$(cat -- "$ends")
        [[ $previous_end =~ ^[0-9]{14}Z$ && $previous_end < $(date -u +%Y%m%d%H%M%SZ) ]] || exit 68
        is_closed && end_audit replay "$previous" "" 0 >/dev/null && forget_booking || exit 68
    fi
    open_before=
    if [ -f "$active" ] && ! expired; then open_before=1; fi
    if [ ! -f "$active" ]; then
        # Nothing an earlier booking left behind may run on in this one.
        if [ "$created" ]; then usermod --lock --expiredate 1 -- "$user"; elif ! is_closed; then close_account; fi
        printf '%s\n' "$expires" | put "$ends" 0600
        rm -f -- "$grace" "$post" "$state/$user.ending" "$state/$reservation.end.json" "$state/$reservation.before.json"
        if [[ $gpus == none ]]; then printf '%s\n' "$reservation" | put "$grace" 0600; fi
        printf '%s\n' "$reservation" | put "$active" 0600
    fi
    expires=$(last_end "$expires")
    if [[ $(cat -- "$ends" 2>/dev/null) != "$expires" ]]; then printf '%s\n' "$expires" | put "$ends" 0600; fi
    install -d -m 0711 -o root -g root -- "$keys"
    if [[ $gpus == none ]]; then
        if ! install_config "" || ! effective "$user" | grep -Fxq 'usepam yes' || ! deny_all_gpus "$reservation"; then
            close_account || exit $?
            exit 71
        fi
        if [[ ! $expires > $(date -u +%Y%m%d%H%M%SZ) ]]; then
            close_account || exit $?
            exit 71
        fi
    else
        # A connection opened before the booking must not become a compute connection in place.
        if [[ -f $grace ]]; then close_account || exit $?; fi
        # Revoke the proof of non-exposure before a compute grant can touch a device policy.
        rm -f -- "$grace"
        if [ "$gpus" ]; then reconcile_limit "$reservation" "$gpus"; fi
    fi
    if [ "$resources" ]; then reconcile_resources "$reservation" "$resources" || :; fi
    if [[ ! -f $key_file || $(write_keys_text "$expires") != "$(cat -- "$key_file")" ]]; then write_keys "$expires"; fi
    # Without the UUIDs nothing is written: a wrong selection is worse than the one that is already there.
    rc=$selection
    if [ "$rc" = 0 ]; then install_config "$visible" || rc=$?; fi
    if [ "$rc" != 0 ]; then
        # A booking that was already open keeps its access; a new one stays closed. A new device limit locks the
        # account while it is applied; without the selection nothing else was changed, so it is opened again.
        if [ "$selection" != 0 ] && [ "$open_before" ] && expired; then
            usermod --lock --expiredate '' -- "$user"
            is_open || usermod --lock --expiredate 1 -- "$user"
        fi
        if expired; then rm -f -- "$key_file"; fi
        exit "$rc"
    fi
    usermod --lock --expiredate '' -- "$user"
    if expired; then exit 1; fi
    rootless_enroll || echo "Afterglow Rootless Docker account setup failed: $user" >&2
    ;;
extend)
    # Only the time in the key file changes. sshd reads that file for every login, so nothing is reloaded, and every open
    # session and program stays. An account that is not open for exactly this booking is never opened here.
    select_user "$1"
    reservation=$2 expires=$3 gpus=${4-}
    [[ $gpus =~ ^(off|[0-9]+(,[0-9]+)*)?$ ]] || exit 1
    public_keys=$(cat)
    [[ $reservation =~ ^[a-f0-9-]{36}$ && $expires =~ ^[0-9]{14}Z$ && $public_keys ]] || exit 1
    [[ -f $active && $(cat -- "$active") == "$reservation" ]] || exit 65
    bind_account && is_open && [[ ! -f $grace && ! -f $post && ! -f $state/$user.ending ]] || exit 65
    expires=$(last_end "$expires")
    if [ "$gpus" ]; then reconcile_limit "$reservation" "$gpus"; fi
    # The keys first: the recorded end must never be later than what the keys allow.
    write_keys "$expires"
    printf '%s\n' "$expires" | put "$ends" 0600
    if expired; then usermod --lock --expiredate '' -- "$user"; fi
    ;;
post)
    # The booking is over. Login goes on without GPUs, or the account is closed as at any other end.
    select_user "$1"
    reservation=$2 expires=$3 gpus=${4-}
    public_keys=$(cat)
    [[ $reservation =~ ^[a-f0-9-]{36}$ && $expires =~ ^[0-9]{14}Z$ && $gpus =~ ^(all|[0-9]+(,[0-9]+)*)?$ ]] || exit 1
    [[ $public_keys && -f $active && $(cat -- "$active") == "$reservation" && ! -f $grace ]] && bind_account || exit 72
    trap thaw EXIT
    rm -f -- "$post"
    # From here on this booking never gets compute access again, whatever is interrupted.
    printf '%s\n' "$reservation" | put "$state/$user.ending" 0600
    # No new login first, then no new open of a GPU, then the end of what is open. Open sessions without a GPU stay.
    if usermod --lock --expiredate 1 -- "$user" >/dev/null 2>&1 && expired && rm -f -- "$key_file" &&
        install_config "" && effective "$user" | grep -Fxq 'usepam yes' && deny_all_gpus "$reservation" &&
        end_audit release "$reservation" "$gpus" 0 && [[ $expires > $(date -u +%Y%m%d%H%M%SZ) ]] &&
        printf '%s\n' "$expires" | put "$ends" 0600 && write_keys "$expires" &&
        printf '%s\n' "$reservation" | put "$post" 0600 && usermod --lock --expiredate '' -- "$user" && ! expired; then
        exit 0
    fi
    rm -f -- "$post"
    close_account "$reservation" "$gpus" || :
    exit 72
    ;;
revoke)
    select_user "$1"
    reservation=$2 gpus=${3-}
    pre_only=${4-}
    [[ -z $pre_only || $pre_only == pre ]] || exit 1
    [[ $reservation =~ ^[a-f0-9-]{36}$ && $gpus =~ ^(all|[0-9]+(,[0-9]+)*)?$ ]] || exit 1
    if [[ $pre_only == pre ]]; then
        # An ancient withdrawal cannot race an old grace key: no pre key lasts more than 120 minutes.
        find "$state" -maxdepth 1 -type f -name '*.grace-closed' -mmin +180 -delete || exit 75
        printf '\n' | put "$state/$reservation.grace-closed" 0600
    fi
    if [ -f "$active" ]; then
        # Another booking of the same account is not ours to end.
        if [ "$(cat -- "$active")" != "$reservation" ]; then
            if [ -f "$state/$reservation.end.json" ]; then end_audit replay "$reservation" "$gpus" 0; fi
            exit
        fi
    elif [ -f "$state/$reservation.end.json" ]; then
        end_audit replay "$reservation" "$gpus" 0
        exit
    elif [ ! -f "$managed" ]; then
        # A stale or wrong name must not return a clean result for a booking still tied to another account.
        for marker in "$state"/*.reservation; do
            [[ -f $marker && $(cat -- "$marker") == "$reservation" ]] && exit 75
        done
        end_audit absent "$reservation" "$gpus" 0
        exit
    fi
    if [[ $pre_only == pre ]]; then
        [[ ! -f $active || $(cat -- "$grace" 2>/dev/null) == "$reservation" ]] || exit 75
    fi
    rc=0
    bind_account || rc=$?
    if [ "$rc" = 0 ]; then
        # Do not make an unavailable inventory prevent login closure or the existing UID cleanup.
        cleanup=0
        close_account "$reservation" "$gpus" || cleanup=$?
        end_audit after "$reservation" "$gpus" "$cleanup" || { [ "$cleanup" = 0 ] && exit 75; exit "$cleanup"; }
    elif [ -f "$active" ]; then
        # The UID disappeared or changed. Do not signal or report the new identity as ours.
        rm -f -- "$key_file"
        exit 75
    else
        rm -f -- "$key_file"
    fi
    forget_booking
    ;;
sync)
    # Arguments: active:USER:BOOKING, post:USER:BOOKING or held:USER:BOOKING for every booking whose access is not withdrawn yet.
    result=0 again=0
    config_supported || result=64
    now=$(date -u +%Y%m%d%H%M%SZ)
    for file in "$state"/*.uid; do
        [ -e "$file" ] || continue
        file=${file##*/}
        select_user "${file%.uid}"
        if ! bind_account; then
            # Deleted or replaced by an administrator: no longer an account of ours.
            rm -f -- "$key_file"
            # Drop files belonging to the old UID, never change the replacement account.
            clear_limit || result=1
            clear_resources || result=1
            continue
        fi
        if [ -f "$active" ]; then
            booking=$user:$(cat -- "$active")
            for entry; do
                case $entry in
                "active:$booking:"*)
                    IFS=: read -r _ _ _ gpus devices resources <<< "$entry"
                    [[ $gpus =~ ^(off|[0-9]+(,[0-9]+)*)$ && $devices =~ ^(all|[0-9]+(,[0-9]+)*)?$ ]] || exit 1
                    [[ ! $resources || $resources =~ $resource_format ]] || exit 1
                    # A stale GPU selection gets no limit result here, so that the service grants the booking again.
                    if [[ ! -f $grace ]] && is_open && { [ ! "$devices" ] || selection_current "$devices"; } &&
                        reconcile_limit "$(cat -- "$active")" "$gpus"; then
                        if expired; then usermod --lock --expiredate '' -- "$user"; fi
                        if [ "$resources" ]; then reconcile_resources "$(cat -- "$active")" "$resources" || :; fi
                    else
                        again=1
                    fi
                    continue 2 ;;
                esac
            done
            case " $* " in
            *" active:$booking "*)
                is_open && watch_limit || again=1
                continue
                ;;
            *" post:$booking "*)
                # Also after a restart of the guest: no login without a deny policy that was seen to work.
                orphan=$(cat -- "$active")
                if ! { [[ $(cat -- "$post" 2>/dev/null) == "$orphan" ]] && is_open && deny_all_gpus "$orphan"; }; then
                    close_account "$orphan" "" || :
                fi
                continue
                ;;
            *" held:$booking "*) continue ;;
            esac
            # A booking the service does not know. Before its recorded end it may belong to a newer worker.
            if [ -f "$ends" ] && [[ ! $(cat -- "$ends") < $now ]]; then continue; fi
        fi
        rc=0
        if [ -f "$active" ]; then
            orphan=$(cat -- "$active")
            [[ $orphan =~ ^[a-f0-9-]{36}$ ]] || exit 1
            # Unknown (old worker or interrupted write): never silently drop the local marker.
            # Explicit revoke carries the allocation and will remove it after a successful audit.
            close_account "$orphan" "" || rc=$?
        else
            is_closed || close_account || rc=$?
            if [ "$rc" = 0 ]; then forget_booking; fi
        fi
        if [ "$rc" != 0 ] && [ "$result" = 0 ]; then result=$rc; fi
    done
    for booking; do
        [[ $booking == active:* ]] || continue
        IFS=: read -r _ name reservation _ <<< "$booking"
        select_user "$name"
        [[ -f $active && $(cat -- "$active") == "$reservation" ]] || again=1
    done
    if [ "$again" = 1 ] && { [ "$result" = 0 ] || [ "$result" = 75 ]; }; then exit 65; fi
    exit "$result"
    ;;
check) check_limit ;;
boot)
    flock -u 9
    boot_limits
    ;;
*) exit 1 ;;
esac
"""
)
