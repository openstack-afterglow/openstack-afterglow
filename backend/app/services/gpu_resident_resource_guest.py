"""The part of the booking account script that caps CPU, memory and tasks of a booking at its share of the server.

The caps are cgroup v2 properties of ``user-<uid>.slice``. Every login, user service, lingering program and rootless
container of the account is a descendant of that slice, and only root can raise its values. No other slice is changed.
Nothing is ended, restarted or reloaded: ``systemctl set-property --runtime`` changes the live values in place.

``WANTED`` is ``SHARE/TOTAL/CPU/MEMORY/TASKS``: the booked GPUs, all GPUs, the percentage of the CPUs and of the memory
that all bookings together may use, and the tasks for each booked GPU. 0 leaves that property alone. A stricter value of
the administrator stays as it is, and the values from before come back at the end of the booking.

Files on the guest, all gone after the booking (``STATE`` is ``/var/lib/afterglow-resident-access``)::

    STATE/<user>.resources      what was asked for, set, and there before
    /run/systemd/system.control/user-<uid>.slice.d/50-{CPUQuota,MemoryMax,MemorySwapMax,TasksMax}.conf
    /etc/systemd/system/user-<uid>.slice.d/41-afterglow-resources.conf     the same values from the start of the guest
    STATE/<user>.denied         cron and at start jobs outside of the slice; shared with the GPU limit

The result is one line, ``resources USER BOOKING STATE REASON WAYS CPU MEMORY TASKS`` (percent of one CPU, MiB, number).
The disk is not limited here: see ``docs/resident-resource-limits.md``.
"""

import re

from app.services.gpu_resident_limit_guest import ENFORCED, WAYS

REASONS = frozenset(
    {
        "admin",  # the administrator set the same properties with systemctl
        "apply",  # systemd refused the properties
        "bypass",  # the caps are set, but the account has a way around them
        "cgroup",  # not cgroup v2
        "disabled",  # the manager opted out
        "jobs",  # cron or at cannot be refused for the account
        "login",  # logins do not run in the slice of their user
        "memory",  # the booking uses more than its share now; its memory is capped once it uses less
        "outside",  # a program of the account runs outside of its slice
        "systemd",
        "verify",  # the kernel does not show the expected values
    }
)
_LINE = re.compile(
    r"resources ([a-z_][a-z0-9_-]{0,31}) ([a-f0-9-]{36}) (enforced|not_enforced) ([a-z]+|-) ([a-z_,]+|-)"
    r" ([0-9]{1,8}|-) ([0-9]{1,10}|-) ([0-9]{1,10}|-)"
)


def parse(output: bytes) -> dict[tuple[str, str], dict]:
    """Results by (account, booking). The guest is not trusted: anything that is not exactly known is left out."""
    results = {}
    for line in output.decode("ascii", "replace").splitlines():
        if not (match := _LINE.fullmatch(line)):
            continue
        user, booking, state, reason, ways, *caps = match.groups()
        found = [] if ways == "-" else sorted(set(ways.split(",")))
        if (
            not set(found) <= WAYS
            or (reason != "-" and reason not in REASONS)
            or (state == ENFORCED) != (reason == "-")
            or (state == ENFORCED and found)
        ):
            continue
        cpu, memory, tasks = (None if value == "-" else int(value) for value in caps)
        results[user, booking] = {
            "state": state,
            "reason": None if reason == "-" else reason,
            "ways": found,
            "cpu_percent": cpu,
            "memory_mib": memory,
            "tasks": tasks,
        }
    return results


# Needs the functions of the GPU limit.
RESOURCES = r"""# --- CPU, memory and tasks -------------------------------------------------

resource_names=(CPUQuota MemoryMax MemorySwapMax TasksMax)
unlimited=18446744073709551615

resource_of() { sed -n "s/^$1 //p" "$state/$user.resources" 2>/dev/null; }

machine_size() { # CPUs and MiB
    echo "$(getconf _NPROCESSORS_ONLN) $(awk '$1 == "MemTotal:" { print int($2 / 1024) }' /proc/meminfo)"
}

slice_value() { # property, uid; as systemd has it: microseconds in each second, bytes or a number
    local name=$1 answer
    if [[ $name == CPUQuota ]]; then name=CPUQuotaPerSecUSec; fi
    answer=$(timeout 10 busctl get-property org.freedesktop.systemd1 \
        "/org/freedesktop/systemd1/unit/user_2d$2_2eslice" org.freedesktop.systemd1.Slice "$name" 9>&- 2>/dev/null) &&
        [[ $answer =~ ^t\ ([0-9]+)$ ]] && echo "${BASH_REMATCH[1]}"
}

resource_text() { # property and its value as slice_value gives it; the assignment that means the same
    case $1:$2 in
    "CPUQuota:$unlimited") echo CPUQuota= ;;
    CPUQuota:*) printf 'CPUQuota=%d.%02d%%\n' $(($2 / 10000)) $(($2 / 100 % 100)) ;;
    *":$unlimited") echo "$1=infinity" ;;
    *) echo "$1=$2" ;;
    esac
}

# Page cache is dropped when the cap comes, so it does not count. Anything else over the cap would be killed.
memory_fits() { # bytes
    local group=/sys/fs/cgroup/user.slice/user-$uid.slice used swap=0 cache
    [ -f "$group/memory.current" ] || return 0
    used=$(cat "$group/memory.current") || return 1
    if [ -f "$group/memory.swap.current" ]; then swap=$(cat "$group/memory.swap.current") || return 1; fi
    cache=$(awk '$1 == "inactive_file" || $1 == "active_file" { n += $2 } END { print n + 0 }' "$group/memory.stat") || return 1
    (( (used - cache + swap) / 9 < $1 / 10 ))
}

verify_resources() { # against what the kernel shows to a program of the account inside of its slice
    local answer name value before want
    answer=$(in_slice /bin/bash -c 'cat /proc/self/cgroup; cd "/sys/fs/cgroup/user.slice/user-$UID.slice" &&
        for file in cpu.max memory.max memory.swap.max pids.max; do echo "$file $(cat "$file" 2>/dev/null)"; done') || return 1
    grep -q "^0::/user.slice/user-$uid\.slice/" <<< "$answer" || return 1
    while read -r name value before; do
        case $name in
        CPUQuota) want="cpu.max $((value / 10)) 100000" ;;
        MemoryMax) want="memory.max $value" ;;
        MemorySwapMax)
            want="memory.swap.max $value"
            # A kernel that does not count swap has nothing to limit as long as there is none.
            if awk '$1 == "SwapTotal:" { exit ($2 != 0) }' /proc/meminfo && grep -qx 'memory.swap.max ' <<< "$answer"; then continue; fi
            ;;
        TasksMax) want="pids.max $value" ;;
        esac
        grep -qxF -- "$want" <<< "$answer" || return 1
    done < <(resource_of set)
}

# Gives the slice back what it had. Also for a number that means somebody else by now: these are only our own caps.
free_resources() {
    local old name value before directory props=()
    [ -f "$state/$user.resources" ] || return 0
    old=$(resource_of uid)
    if [[ $old =~ ^[0-9]{4,10}$ ]]; then
        while read -r name value before; do
            # Another value by now is a decision of the administrator during the booking.
            [[ $(slice_value "$name" "$old") != "$value" ]] || props+=("$(resource_text "$name" "$before")")
        done < <(resource_of set)
        directory=user-$old.slice.d
        rm -f -- "$boot_slices/$directory/41-afterglow-resources.conf" || return 1
        if (( ${#props[@]} )); then
            timeout 25 systemctl --runtime set-property "user-$old.slice" "${props[@]}" 9>&- >/dev/null 2>&1 ||
                ! systemctl --quiet is-active "user-$old.slice" || return 1
        fi
        while read -r name _; do rm -f -- "$control/$directory/50-$name.conf" || return 1; done < <(resource_of set)
        rmdir -- "$boot_slices/$directory" 2>/dev/null || :
        rmdir -- "$control/$directory" "$control" 2>/dev/null || :
    fi
    rm -f -- "$state/$user.resources"
}

clear_resources() {
    free_resources || return 1
    # The GPU limit needs the same entries in the deny lists.
    [ -f "$state/$user.gpu-limit" ] || allow_jobs
}

apply_resources() { # booking wanted; for an account without a record
    local share total cpu memory tasks cpus mib name value before lines=() props=() shown=() busy='' capped='' size
    IFS=/ read -r share total cpu memory tasks <<< "$2"
    size=$(machine_size)
    [[ $size =~ ^([1-9][0-9]*)\ ([1-9][0-9]*)$ ]] || return 1
    cpus=${BASH_REMATCH[1]} mib=${BASH_REMATCH[2]}
    limit_reason=admin
    for name in "${resource_names[@]}"; do
        [[ ! -e $control/user-$uid.slice.d/50-$name.conf && ! -e /etc/systemd/system.control/user-$uid.slice.d/50-$name.conf ]] ||
            return 1
    done
    limit_reason=systemd
    # Never less than one CPU and 1 GiB: a login has to work.
    cpu=$((cpus * cpu * share / total)) memory=$((mib * memory / 100 * share / total)) tasks=$((tasks * share))
    if (( cpu && cpu < 100 )); then cpu=100; fi
    if (( memory && memory < 1024 )); then memory=1024; fi
    for name in "${resource_names[@]}"; do
        case $name in
        CPUQuota) value=$((cpu * 10000)) ;;
        MemoryMax) value=$((memory * 1048576)) ;;
        MemorySwapMax) value=0 ;; # Over the cap a program ends, instead of slowing the disk down for everybody.
        TasksMax) value=$tasks ;;
        esac
        before=$(slice_value "$name" "$uid") || return 1
        if [[ $name == MemorySwapMax ]]; then
            if [[ ! $capped || $before == 0 ]]; then continue; fi
        elif (( value == 0 )) || { [[ $before != "$unlimited" ]] && (( before <= value )); }; then
            # Not asked for, or the administrator is stricter: shown, and left alone.
            case $name:$before in
            *":$unlimited") shown+=(-) ;;
            CPUQuota:*) shown+=($((before / 10000))) ;;
            MemoryMax:*) shown+=($((before / 1048576))) ;;
            TasksMax:*) shown+=("$before") ;;
            esac
            continue
        elif [[ $name == MemoryMax ]] && ! memory_fits "$value"; then
            busy=1
            shown+=(-)
            continue
        fi
        case $name in CPUQuota) shown+=("$cpu") ;; MemoryMax) shown+=("$memory") capped=1 ;; TasksMax) shown+=("$tasks") ;; esac
        lines+=("set $name $value $before") props+=("$(resource_text "$name" "$value")")
    done
    limit_reason=apply
    # The record comes first: whatever is interrupted after it can be found and taken back.
    printf '%s\n' "uid $uid" "booking $1" "wanted $2" "machine $size" "caps ${shown[*]}" "${lines[@]}" |
        put "$state/$user.resources" 0600 || return 1
    if (( ${#props[@]} )); then
        # Read at the next start of the guest, before the first login; until then it says what is set anyway.
        install -d -m 0755 -- "$boot_slices/user-$uid.slice.d" &&
            printf '%s\n' '# Written by Afterglow. Removed at the end of the booking.' '[Slice]' "${props[@]}" |
            put "$boot_slices/user-$uid.slice.d/41-afterglow-resources.conf" 0644 &&
            timeout 25 systemctl --runtime set-property "user-$uid.slice" "${props[@]}" 9>&- >/dev/null 2>&1 || return 1
        limit_reason=verify
        verify_resources || return 1
    fi
    limit_reason=''
    if [[ $busy ]]; then limit_reason=memory; else echo ok >> "$state/$user.resources"; fi
}

resources_current() { # booking wanted
    local name value before
    grep -qx ok "$state/$user.resources" 2>/dev/null && [[ $(resource_of uid) == "$uid" && $(resource_of booking) == "$1" &&
        $(resource_of wanted) == "$2" && $(resource_of machine) == "$(machine_size)" ]] || return 1
    while read -r name value before; do
        [[ $(slice_value "$name" "$uid") == "$value" && -f $boot_slices/user-$uid.slice.d/41-afterglow-resources.conf ]] || return 1
    done < <(resource_of set)
}

# Never decides about access: without the caps the booking works as before, and the line says so. Ends nothing.
reconcile_resources() { # booking, wanted or off
    local caps='' jobs=''
    ways='' limit_reason=''
    if [[ $2 == off ]]; then
        limit_reason=disabled
        if [ -f "$state/$user.resources" ]; then clear_resources || limit_reason=apply; fi
    elif limit_supported none; then
        deny_jobs || jobs=1
        if ! resources_current "$1" "$2"; then
            if ! free_resources; then limit_reason=apply
            elif ! apply_resources "$1" "$2"; then clear_resources || :; fi
        fi
        if [ -f "$state/$user.resources" ]; then
            caps=$(resource_of caps)
            sudo_way
            account_ways
            host_ways
            if [[ $limit_reason ]]; then :
            elif [[ $jobs || $(spools -print | grep -v '^/var/lib/systemd/linger/') ]]; then limit_reason=jobs
            elif outside; then limit_reason=outside
            elif [[ $ways ]]; then limit_reason=bypass; fi
        fi
    fi
    printf 'resources %s %s %s %s %s %s\n' "$user" "$1" "$([ "$limit_reason" ] && echo not_enforced || echo enforced)" \
        "${limit_reason:--}" "${ways:--}" "${caps:-- - -}"
}

"""
