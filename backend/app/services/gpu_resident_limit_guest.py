"""The part of the booking account script that lets an account use only the GPUs of its booking.

The limit is the device policy of ``user-<uid>.slice``, which holds every login, user service and lingering program of
the account. A persistent deny baseline and ``systemctl set-property --runtime`` change only this slice. Never use
``daemon-reload`` here. It makes systemd apply the device rules of every unit again, and containers that got their GPU
from a hook lose it. Cron and at start jobs outside of the slice, so they are refused for the account meanwhile.

Only a small allowlist of ordinary devices is added to systemd’s closed baseline. GPU numbers are resolved from PCI and
written as numbers, because a slice may start before the nodes exist and systemd skips paths that are missing.

Files on the guest, all gone after the last booking (``STATE`` is ``/var/lib/afterglow-resident-access``)::

    /etc/systemd/system/user-<uid>.slice.d/40-afterglow-gpu-limit.conf    deny GPUs until the boot check
    /run/systemd/system.control/user-<uid>.slice.d/50-DevicePolicy.conf, 50-DeviceAllow.conf   runtime allowlist
    /etc/systemd/system/afterglow-gpu-limit.service and its link in multi-user.target.wants    resolves again at boot
    STATE/gpu-limit.sh                      this script, for that service
    STATE/<user>.gpu-limit, .gpu-state      the booked PCI addresses; the last result
    STATE/<user>.denied, STATE/*.created    what was added to /etc/cron.deny and /etc/at.deny

The result is one line, ``limit USER BOOKING STATE REASON WAYS``. It says ``enforced`` only after a program inside of the
slice was refused, and only while no known way around the limit is open.
"""

import re

ENFORCED, NOT_ENFORCED, UNKNOWN = "enforced", "not_enforced", "unknown"
REASONS = frozenset(
    {
        "apply",  # systemd refused the properties
        "bypass",  # the limit is set, but the account has a way around it
        "cgroup",  # not cgroup v2
        "disabled",  # the manager opted out
        "driver",  # no NVIDIA driver that answers
        "jobs",  # cron or at cannot be refused for the account
        "login",  # logins do not run in the slice of their user
        "mapping",  # the index of a GPU does not lead to one device
        "outside",  # a program of the account runs outside of its slice
        "systemd",
        "verify",  # the test from inside of the slice did not give the expected answer
    }
)
WAYS = frozenset({"container_socket", "disk", "docker", "libvirt", "lxd", "mail", "slurm", "sudo"})
_LINE = re.compile(r"limit ([a-z_][a-z0-9_-]{0,31}) ([a-f0-9-]{36}) (enforced|not_enforced) ([a-z]+|-) ([a-z_,]+|-)")
_CHECK = re.compile(r"check (enforced|not_enforced) ([a-z]+|-) ([a-z_,]+|-)")


def _result(state: str, reason: str, ways: str) -> dict | None:
    found = [] if ways == "-" else sorted(set(ways.split(",")))
    if (
        not set(found) <= WAYS
        or (reason != "-" and reason not in REASONS)
        or (state == ENFORCED) != (reason == "-")
        or (state == ENFORCED and found)
    ):
        return None
    return {"state": state, "reason": None if reason == "-" else reason, "ways": found}


def parse(output: bytes) -> dict[tuple[str, str], dict]:
    """Results by (account, booking). The guest is not trusted: anything that is not exactly known is left out."""
    results = {}
    for line in output.decode("ascii", "replace").splitlines():
        if (match := _LINE.fullmatch(line)) and (result := _result(*match.group(3, 4, 5))):
            results[match.group(1), match.group(2)] = result
    return results


def parse_check(output: bytes) -> dict | None:
    for line in output.decode("ascii", "replace").splitlines():
        if match := _CHECK.fullmatch(line):
            return _result(*match.groups())
    return None


LIMIT = r"""# --- GPU limit ------------------------------------------------------------

nvidia=/proc/driver/nvidia
control=/run/systemd/system.control
boot_slices=/etc/systemd/system
boot_unit=/etc/systemd/system/afterglow-gpu-limit.service
boot_link=/etc/systemd/system/multi-user.target.wants/afterglow-gpu-limit.service
test_node=/dev/afterglow-gpu-limit-test
limit_reason='' ways='' booked=() props=()

gpu_minor() { # PCI address
    awk -F: 'tolower($1) ~ /^device minor/ { gsub(/[ \t]/, "", $2); if ($2 ~ /^[0-9]+$/) { print $2; found = 1; exit } }
        END { exit !found }' "$nvidia/gpus/$1/information" 2>/dev/null
}

# The index of a booking is the order of nvidia-smi, which must be the PCI order that CUDA_DEVICE_ORDER asks for.
map_gpus() { # indices; sets $booked to "index address"
    local list line index pci last='' wanted known=' ' minors=' ' minor
    list=$(timeout -s KILL 30 nvidia-smi --query-gpu=index,pci.bus_id --format=csv,noheader 9>&- 2>/dev/null </dev/null) &&
        [ "$list" ] || { limit_reason=driver; return 1; }
    limit_reason=mapping booked=()
    while IFS= read -r line; do
        line=${line,,}
        [[ $line =~ ^([0-9]+),\ *0{0,4}([0-9a-f]{4,8}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7])$ ]] || return 1
        index=${BASH_REMATCH[1]} pci=${BASH_REMATCH[2]}
        [[ ! $last || $last < $pci ]] && minor=$(gpu_minor "$pci") && [[ $minors != *" $minor "* ]] || return 1
        last=$pci minors+="$minor "
        if [[ ",$1," == *",$index,"* ]]; then booked+=("$index $pci") known+="$index "; fi
    done <<< "$list"
    for wanted in ${1//,/ }; do [[ $known == *" $wanted "* ]] || return 1; done
    limit_reason=''
}

# What the limit was resolved from. If this changes, the limit has to be applied again.
devices_seen() {
    local entry minor
    for entry in "${booked[@]}"; do
        minor=$(gpu_minor "${entry#* }") || minor=none
        echo "$entry $minor"
    done
    awk '$2 == "nvidia-uvm" { print }' /proc/devices
}

limit_properties() { # allocation selector; for $booked; no wholesale character or block access
    local entry minor
    # Keep the standard pseudo-devices (systemd's closed baseline), PTYs and TUN.
    # Never grant DRM, modeset, MIG capability nodes or arbitrary device classes.
    props=(DevicePolicy=closed DeviceAllow= 'DeviceAllow=char-pts rw' 'DeviceAllow=/dev/char/10:200 rw')
    [ "${1-}" != none ] || return 0
    props+=('DeviceAllow=/dev/char/195:255 rw' 'DeviceAllow=char-nvidia-uvm rw')
    # Do not declare support if UVM could not be initialized.
    [ -c /dev/nvidia-uvm ] && [ -c /dev/nvidiactl ] && grep -q ' nvidia-uvm$' /proc/devices || return 1
    for entry in "${booked[@]}"; do
        minor=$(gpu_minor "${entry#* }") || return 1
        [[ $minor =~ ^(0|[1-9][0-9]?)$|^1[0-9][0-9]$|^2[0-4][0-9]$|^25[0-2]$ ]] || return 1
        props+=("DeviceAllow=/dev/char/195:$minor rw")
    done
}

# Only root can create nodes: in the slice nvidia-modprobe may not.
make_nodes() {
    local file minor
    if ! grep -q ' nvidia-uvm$' /proc/devices || [ ! -e /dev/nvidia-uvm ]; then
        timeout 20 nvidia-modprobe -u -c=0 9>&- >/dev/null 2>&1 || timeout 20 modprobe nvidia-uvm 9>&- >/dev/null 2>&1 || :
    fi
    for file in "$nvidia"/gpus/*; do
        minor=$(gpu_minor "${file##*/}") || continue
        [ -e "/dev/nvidia$minor" ] || timeout 20 nvidia-modprobe "-c=$minor" 9>&- >/dev/null 2>&1 || :
    done
}

in_slice() { # command...; as the account, inside of its slice
    timeout 40 systemd-run --quiet --pipe --wait --collect --slice="user-$uid.slice" --uid="$uid" --gid="$gid" \
        --property=RuntimeMaxSec=30 --setenv=LC_ALL=C -- "$@" 9>&- </dev/null 2>/dev/null
}

# "refused" can only come from the device policy; file permissions give another answer.
probe='for path; do
    if message=$( { exec 3<>"$path"; } 2>&1 ); then echo "open $path"; else
        case $message in
        *"Operation not permitted"*) echo "refused $path" ;;
        *"Permission denied"*) echo "closed $path" ;;
        *) echo "passed $path" ;;
        esac
    fi
done
cat /proc/self/cgroup'

verify_limit() { # allocation selector; for $uid and $booked
    local file minor answer entry open=() closed=("$test_node")
    # A number of the driver without a device: refused with the limit, and only with it.
    rm -f -- "$test_node"
    mknod -m 0666 "$test_node" c 195 253 2>/dev/null || return 1
    if [[ ${1-} == none ]]; then
        for file in /dev/nvidia* /dev/nvidia-caps/* /dev/dri/* /dev/kfd /dev/vfio/*; do
            if [ -c "$file" ]; then closed+=("$file"); fi
        done
    else
        for file in "$nvidia"/gpus/*; do
            minor=$(gpu_minor "${file##*/}") || { rm -f -- "$test_node"; return 1; }
            case " ${booked[*]} " in
            *" ${file##*/} "*) open+=("/dev/nvidia$minor") ;;
            *) closed+=("/dev/nvidia$minor") ;;
            esac
        done
        for file in /dev/nvidiactl /dev/nvidia-uvm; do if [ -c "$file" ]; then open+=("$file"); fi; done
    fi
    answer=$(in_slice /bin/bash -c "$probe" bash "${open[@]}" "${closed[@]}") || answer=''
    rm -f -- "$test_node"
    grep -q "/user-$uid\.slice/" <<< "$answer" || return 1
    for entry in "${open[@]}"; do [ -c "$entry" ] && grep -Eqx "(open|passed) $entry" <<< "$answer" || return 1; done
    # The node made above (0666) proves that the policy itself refuses. A real node (dri, nvidia-caps) may already be
    # shut by its file mode, which answers before the policy does.
    for entry in "${closed[@]}"; do
        if [ "$entry" = "$test_node" ]; then grep -qxF "refused $entry" <<< "$answer" || return 1
        else grep -Eqx "(refused|closed) $entry" <<< "$answer" || return 1; fi
    done
}

set_limit() { # options of systemctl
    timeout 25 systemctl "$@" set-property "user-$uid.slice" "${props[@]}" 9>&- >/dev/null 2>&1
}

# A slice in use keeps its last rules when the policy is only taken back, so allow everything first.
free_slice() { # uid, directory, options of systemctl
    local directory=$2/user-$1.slice.d
    timeout 25 systemctl "${@:3}" set-property "user-$1.slice" DevicePolicy=auto DeviceAllow= \
        'DeviceAllow=char-* rwm' 'DeviceAllow=block-* rwm' 9>&- >/dev/null 2>&1 || {
            # A missing/inactive slice has no kernel rules left to relax.
            if systemctl --quiet is-active "user-$1.slice"; then return 1; fi
        }
    rm -f -- "$directory/50-DevicePolicy.conf" "$directory/50-DeviceAllow.conf" || return 1
    rmdir -- "$directory" "$2" 2>/dev/null || :
}

# This very program came through sshd and PAM as the management account; a booking account comes the same way.
limit_supported() {
    limit_reason=systemd
    [ -d /run/systemd/system ] && command -v systemd-run >/dev/null || return 1
    limit_reason=cgroup
    [ "$(stat -fc %T /sys/fs/cgroup)" = cgroup2fs ] || return 1
    limit_reason=driver
    [[ ${1-} == none || -d $nvidia/gpus ]] || return 1
    limit_reason=login
    grep -q "/user-${SUDO_UID:-none}\.slice/" /proc/self/cgroup || return 1
    limit_reason=''
}

# --- cron and at

as_account() { setpriv --reuid="$uid" --regid="$gid" --init-groups --inh-caps=-all "$@" 9>&- </dev/null; }

job_refused() { # crontab or at
    command -v "$1" >/dev/null || return 0
    case $(as_account "$1" -l 2>&1) in
    *pam*) return 1 ;; # Only while the account is expired.
    *"not allowed"* | *"not have permission"*) return 0 ;;
    *) return 1 ;;
    esac
}

deny_jobs() {
    local command file tmp
    for command in crontab at; do
        if job_refused "$command"; then continue; fi
        file=/etc/${command%tab}
        # A list of who may use it decides alone, and it belongs to the administrator.
        [[ ! -e $file.allow && ! -L $file.deny ]] || return 1
        file+=.deny
        printf '%s\n' "$file" >> "$state/$user.denied"
        tmp=$(mktemp -- /etc/.afterglow-deny.XXXXXXXX) || return 1
        if [ -e "$file" ]; then
            cp -p -- "$file" "$tmp" || return 1
            if [ -s "$tmp" ] && [ "$(tail -c 1 -- "$tmp" | wc -l)" = 0 ]; then echo >> "$tmp"; fi
        else
            : > "$state/${file##*/}.created"
            chmod 0644 -- "$tmp" || return 1
        fi
        printf '%s\n' "$user" >> "$tmp" && mv -fT -- "$tmp" "$file" && job_refused "$command" || return 1
    done
}

allow_jobs() {
    local file tmp
    rm -f -- /etc/.afterglow-deny.????????
    [ -f "$state/$user.denied" ] || return 0
    while IFS= read -r file; do
        case $file in /etc/cron.deny | /etc/at.deny) ;; *) continue ;; esac
        if [[ -f $file && ! -L $file ]] && grep -qxF -- "$user" "$file"; then
            tmp=$(mktemp -- /etc/.afterglow-deny.XXXXXXXX) && cp -p -- "$file" "$tmp" || return 1
            grep -vxF -- "$user" "$file" > "$tmp" || :
            mv -fT -- "$tmp" "$file" || return 1
        fi
        if [ -f "$state/${file##*/}.created" ] && [ ! -s "$file" ]; then rm -f -- "$file" "$state/${file##*/}.created"; fi
    done < "$state/$user.denied"
    rm -f -- "$state/$user.denied"
}

# --- ways around the limit; they are reported and never changed

add_way() { case ,$ways, in *",$1,"*) ;; *) ways=${ways:+$ways,}$1 ;; esac; }

host_ways() {
    local unit
    # A mail server runs programs named in ~/.forward, and Slurm runs jobs, both outside of the slice.
    for unit in postfix exim4 sendmail opensmtpd; do
        if systemctl --quiet is-active "$unit" 2>/dev/null; then add_way mail; fi
    done
    if systemctl --quiet is-active slurmd 2>/dev/null; then add_way slurm; fi
}

account_ways() {
    local group path
    for group in $(id -nG -- "$user" 2>/dev/null); do
        case $group in
        docker | podman) add_way docker ;;
        lxd | incus | incus-admin) add_way lxd ;;
        sudo | wheel | admin | root) add_way sudo ;;
        disk | libvirt) add_way "$group" ;;
        esac
    done
    for path in /run/docker.sock /run/podman/podman.sock /run/containerd/containerd.sock /run/crio/crio.sock \
        /var/snap/lxd/common/lxd/unix.socket /var/lib/lxd/unix.socket /var/lib/incus/unix.socket; do
        if [ -S "$path" ] && as_account test -w "$path"; then add_way container_socket; fi
    done
    if [ -d /run/docker ] && timeout 2 bash -c ': < /dev/tcp/127.0.0.1/2375' 2>/dev/null; then add_way container_socket; fi
}

sudo_way() {
    local answer
    answer=$(timeout 10 sudo -n -l -U "$user" 2>/dev/null </dev/null) || :
    case $answer in '' | *"not allowed to run sudo"*) ;; *) add_way sudo ;; esac
}

grace_has_no_sudo() {
    local answer rc=0
    answer=$(timeout 10 sudo -n -l -U "$user" 2>&1 </dev/null) || rc=$?
    # A timeout, missing command, broken sudoers or unknown response is not proof of a safe grant.
    if [[ $rc == 0 || $rc == 1 ]]; then
        case $answer in *"User $user is not allowed to run sudo on "*) return 0 ;; esac
    fi
    return 1
}

outside() { # a program of the account runs outside of its slice
    local pid
    for pid in $(cat /proc/[0-9]*/status 2>/dev/null | awk -v uid="$uid" '
        $1 == "State:" { state = $2 }
        $1 == "Pid:" { pid = $2 }
        $1 == "Uid:" && state !~ /^[ZX]/ && ($2 == uid || $3 == uid) { print pid }'); do
        if [ -s "/proc/$pid/cgroup" ] || [ -r "/proc/$pid/cgroup" ]; then
            case $(cat -- "/proc/$pid/cgroup" 2>/dev/null) in
            '' | "0::/user.slice/user-$uid.slice" | "0::/user.slice/user-$uid.slice/"*) ;;
            *) return 0 ;;
            esac
        fi
    done
    return 1
}

# --- the limit of a booking

record_of() { sed -n "s/^$1 //p" "$state/$user.gpu-limit" 2>/dev/null; }

write_state() { # booking
    local line
    if [[ ! $limit_reason && $ways ]]; then limit_reason=bypass; fi
    line="$1 $([ "$limit_reason" ] && echo not_enforced || echo enforced) ${limit_reason:--} ${ways:--}"
    [[ $(cat -- "$state/$user.gpu-state" 2>/dev/null) == "$line" ]] ||
        printf '%s\n' "$line" | put "$state/$user.gpu-state" 0600
}

print_state() {
    if [ -f "$state/$user.gpu-state" ]; then printf 'limit %s %s\n' "$user" "$(cat -- "$state/$user.gpu-state")"; fi
}

install_boot() {
    # A new unit file needs no reload: systemd reads it at the next start of the guest, which is when it is needed.
    printf '%s\n' "$BASH_EXECUTION_STRING" | put "$state/gpu-limit.sh" 0600 &&
        printf '%s\n' '# Written by Afterglow. Removed after the last booking with a GPU limit.' '[Unit]' \
            'Description=GPU limits of Afterglow bookings after a restart' "ConditionPathExists=$state/gpu-limit.sh" \
            '[Service]' "ExecStart=/bin/bash $state/gpu-limit.sh boot" '[Install]' 'WantedBy=multi-user.target' |
        put "$boot_unit" 0644 && install -d -m 0755 -- "${boot_link%/*}" && ln -sfn -- "$boot_unit" "$boot_link"
}

remove_boot() {
    local file
    for file in "$state"/*.gpu-limit; do if [ -e "$file" ]; then return 0; fi; done
    rm -f -- "$boot_link" "$boot_unit" "$state/gpu-limit.sh" "$test_node"
}

record_limit() { # booking indices
    local entry
    printf 'uid %s\nbooking %s\nindices %s\n' "$uid" "$1" "$2"
    for entry in "${booked[@]}"; do printf 'gpu %s\n' "$entry"; done
}

apply_limit() { # booking indices; for $booked
    limit_reason=mapping
    { [[ $2 == none ]] || (( ${#booked[@]} > 0 )); } && limit_properties "$2" || return 1
    limit_reason=apply
    # The record comes first: whatever is interrupted after it can be found and taken back.
    local directory=$boot_slices/user-$uid.slice.d
    record_limit "$1" "$2" | put "$state/$user.gpu-limit" 0600 &&
        install -d -m 0755 -- "$directory" &&
        printf '%s\n' '# Written by Afterglow' '[Slice]' 'DevicePolicy=closed' 'DeviceAllow=' 'DeviceAllow=char-pts rw' |
        put "$directory/40-afterglow-gpu-limit.conf" 0644 && set_limit --runtime || return 1
    limit_reason=verify
    verify_limit "$2" || return 1
    { record_limit "$1" "$2" && printf 'seen %s\n' "$(devices_seen | sha256sum)"; } |
        put "$state/$user.gpu-limit" 0600 || return 1
    limit_reason=''
}

limit_current() {
    local path=$control/user-$uid.slice.d
    [[ $(record_of uid) == "$uid" && -f $path/50-DevicePolicy.conf && -f $path/50-DeviceAllow.conf &&
        -f $boot_slices/user-$uid.slice.d/40-afterglow-gpu-limit.conf ]] || return 1
    mapfile -t booked < <(record_of gpu)
    [[ $(record_of seen) == "$(devices_seen | sha256sum)" ]] &&
        [[ $(systemctl show -p DevicePolicy --value "user-$uid.slice" 2>/dev/null) == closed ]]
}

clear_limit() {
    local old
    if [ -f "$state/$user.gpu-limit" ]; then
        old=$(record_of uid)
        if [[ $old =~ ^[0-9]{4,10}$ ]]; then
            # A recycled UID could now be an unrelated account. Never change its live unit.
            if ! bind_account && getent passwd "$old" >/dev/null; then return 1; fi
            free_slice "$old" "$control" --runtime || return 1
            rm -f -- "$boot_slices/user-$old.slice.d/40-afterglow-gpu-limit.conf" || return 1
            rmdir -- "$boot_slices/user-$old.slice.d" 2>/dev/null || :
        fi
    fi
    # The resource caps need the same entries in the deny lists.
    if [ ! -f "$state/$user.resources" ]; then allow_jobs || return 1; fi
    rm -f -- "$state/$user.gpu-limit" "$state/$user.gpu-state"
    remove_boot
}

# Updating the device policy does not revoke open files or contexts. The account must not have had compute access for the
# marked booking, or the caller ends every holder afterwards (``end_audit release``). The caller closes the account on any
# failure, without clearing the deny policy.
deny_all_gpus() { # booking
    local booking_id=$1
    booked=() ways='' limit_reason=''
    if limit_supported none; then
        limit_reason=jobs
        if deny_jobs; then
            if [[ $(record_of booking) == "$booking_id" && $(record_of indices) == none ]] && limit_current; then
                limit_reason=verify
                if verify_limit none; then limit_reason=''; fi
            elif apply_limit "$booking_id" none; then
                limit_reason=apply
                if install_boot; then limit_reason=''; fi
            fi
            if [[ ! $limit_reason ]]; then
                if ! grace_has_no_sudo; then add_way sudo; fi
                if ! id -nG -- "$user" >/dev/null 2>&1; then limit_reason=verify; fi
                account_ways
                host_ways
                if outside; then limit_reason=outside; fi
            fi
        fi
    fi
    write_state "$booking_id" || return 1
    print_state
    [[ ! $limit_reason && ! $ways ]]
}

# Without the limit the booking works as before, and the state says so.
limit_account() { # booking indices
    local before=''
    ways=''
    if [ "$(record_of booking)" = "$1" ] && [ "$(record_of indices)" = "$2" ]; then
        before=1
        if [ -f "$state/$user.gpu-state" ] && limit_current; then watch_limit >/dev/null; return $?; fi
    else
        clear_limit
    fi
    # Until the new result is written an interrupted change has to be done again.
    rm -f -- "$state/$user.gpu-state"
    if limit_supported && make_nodes && map_gpus "$2" && { limit_reason=jobs; deny_jobs; } &&
        apply_limit "$1" "$2" && { limit_reason=apply; install_boot; }; then
        limit_reason=''
        # A device that is already open stays usable. Only a limit that holds is worth the programs of the account.
        end_processes || return 75
        account_ways
        sudo_way
        host_ways
        if outside; then limit_reason=outside; fi
    elif [ ! "$before" ]; then
        clear_limit
    fi
    write_state "$1"
}

# From the regular check: nothing here changes the limit. 1: it has to be applied again.
watch_limit() {
    local old
    [ -f "$state/$user.gpu-limit" ] || { print_state; return 0; }
    [ -f "$state/$user.gpu-state" ] && limit_current || return 1
    read -r _ _ old _ < "$state/$user.gpu-state" || return 1
    case $old in - | bypass | outside) ;; *) print_state; return 0 ;; esac
    limit_reason='' ways=''
    sudo_way
    account_ways
    host_ways
    if ! job_refused crontab || ! job_refused at || [ -n "$(spools -print | grep -v '^/var/lib/systemd/linger/')" ]; then
        limit_reason=jobs
    elif outside; then limit_reason=outside; fi
    write_state "$(record_of booking)"
    print_state
}

# After a start of the guest: the driver may come late, and numbers may have changed.
boot_limits() {
    local round file left entry
    for (( round = 0; round < 120; round++ )); do
        left=''
        flock 9
        make_nodes
        for file in "$state"/*.gpu-limit; do
            [ -e "$file" ] || continue
            file=${file##*/}
            select_user "${file%.gpu-limit}"
            bind_account || continue
            if limit_current; then continue; fi
            if [[ $(record_of indices) != none ]] && ! grep -q ' nvidia-uvm$' /proc/devices; then left=1; continue; fi
            entry=$(record_of booking)
            mapfile -t booked < <(record_of gpu)
            if ! apply_limit "$entry" "$(record_of indices)"; then
                left=1
                ways=''; write_state "$entry"
            fi
        done
        flock -u 9
        [ "$left" ] || return 0
        sleep 5
    done
}

# Tries the limit on the slice of a number that nobody has. No account, booking or program is touched.
check_limit() {
    if limit_supported && make_nodes && map_gpus 0; then
        limit_reason=verify
        for (( uid = 59000; uid < 60000; uid++ )); do
            if ! getent passwd "$uid" >/dev/null && [ ! -e "/sys/fs/cgroup/user.slice/user-$uid.slice" ]; then break; fi
        done
        gid=$uid
        if (( uid < 60000 )); then
            if limit_properties && set_limit --runtime && verify_limit; then limit_reason=''; fi
            free_slice "$uid" /run/systemd/system.control --runtime
        fi
    fi
    host_ways
    if [[ ! $limit_reason && $ways ]]; then limit_reason=bypass; fi
    printf 'check %s %s %s\n' "$([ "$limit_reason" ] && echo not_enforced || echo enforced)" "${limit_reason:--}" "${ways:--}"
}

"""
