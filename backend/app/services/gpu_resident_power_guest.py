"""Fail-closed guest usage check immediately followed by a normal systemd shutdown."""

# Excluded are only the command's own login (its session scope) and the management account's idle user
# manager. A person is recognised by a login session, an audit login UID (kept through sudo, detaching and
# service units), a UID from the login.defs range, a GPU compute process or a running container.
# This requires systemd/logind, cgroup v2 and working login accounting on the managed image.
SHUTDOWN = r"""
set -eu
unknown() { exit 43; }
busy() { exit 42; }
[[ $(id -u) = 0 && ${SUDO_UID:-} =~ ^[0-9]+$ ]] || unknown
own=${1:-}
[[ -n $own ]] || unknown
login=$(cat /proc/self/loginuid) || unknown
[[ $login = "$SUDO_UID" ]] || unknown
sessions=$(loginctl list-sessions --no-legend --no-pager) || unknown
while read -r session uid _; do
    [[ -n $session ]] || continue
    [[ $uid =~ ^[0-9]+$ ]] || unknown
    [[ $uid = "$SUDO_UID" ]] || busy
    [[ $session = "$own" ]] && continue
    # Newer systemd lists the user manager itself as a session.
    class=$(loginctl show-session "$session" -p Class --value) || unknown
    [[ $class = manager* ]] || busy
done <<< "$sessions"
minimum=$(awk '$1 == "UID_MIN" { print $2 }' /etc/login.defs) || unknown
[[ $minimum =~ ^[0-9]+$ ]] || minimum=1000
processes=$(ps -e -o pid=,uid=,ruid=) || unknown
[[ -n $processes ]] || unknown
while read -r pid uid ruid; do
    [[ $pid =~ ^[0-9]+$ && $uid =~ ^[0-9]+$ && $ruid =~ ^[0-9]+$ ]] || unknown
    # A process that has ended since the list was read is nobody's work.
    if ! cgroup=$(cat "/proc/$pid/cgroup" 2>/dev/null) || ! audit=$(cat "/proc/$pid/loginuid" 2>/dev/null); then
        [[ ! -d /proc/$pid ]] && continue
        unknown
    fi
    [[ $cgroup = */session-"$own".scope* ]] && continue
    [[ $uid = "$SUDO_UID" && $cgroup = */user@"$SUDO_UID".service/init.scope ]] && continue
    [[ $audit =~ ^[0-9]+$ ]] || unknown
    (( audit == 4294967295 )) || busy
    for id in "$uid" "$ruid"; do
        # 65534 is nobody; 61184-65519 are the passing accounts of system services.
        (( id < minimum || id >= 61184 )) || busy
    done
done <<< "$processes"
if command -v nvidia-smi >/dev/null; then
    compute=$(timeout -k 2 10 nvidia-smi --query-compute-apps=pid --format=csv,noheader) || unknown
    while read -r pid; do
        [[ -n $pid ]] || continue
        # Unsupported/error text is not an empty process list.
        [[ $pid =~ ^[1-9][0-9]*$ ]] || unknown
        busy
    done <<< "$compute"
fi
for engine in docker podman; do
    if command -v "$engine" >/dev/null; then
        containers=$("$engine" ps -q) || unknown
        [[ -z $containers ]] || busy
    fi
done
exec systemctl --no-block --check-inhibitors=yes poweroff
"""
