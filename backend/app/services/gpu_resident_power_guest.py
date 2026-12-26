"""Fail-closed guest usage check immediately followed by a normal systemd shutdown."""

# The command's own login session is the only one excluded. Linux loginuid stays with
# a person's processes even when they use sudo, detach or move into a service unit.
# This requires systemd/logind and working login accounting on the managed image.
SHUTDOWN = r'''
set -eu
unknown() { exit 43; }
busy() { exit 42; }
[[ $(id -u) = 0 && ${SUDO_UID:-} =~ ^[0-9]+$ ]] || unknown
sessions=$(loginctl list-sessions --no-legend --no-pager) || unknown
own=$1
while read -r session uid _; do
    [[ -n $session ]] || continue
    [[ $uid =~ ^[0-9]+$ ]] || unknown
    [[ $session = "$own" && $uid = "$SUDO_UID" ]] || busy
done <<< "$sessions"
# Inspect both real/effective UID and audit login UID. Ignore only the SSH command's
# ancestry/children that belong to this short-lived management login.
login=$(cat /proc/self/loginuid) || unknown
[[ $login = "$SUDO_UID" && -n $own ]] || unknown
processes=$(ps -e -o pid=,uid=,ruid=,sid=,tty=) || unknown
self_sid=$(ps -p $$ -o sid=) || unknown
self_sid=${self_sid//[[:space:]]/}
[[ $self_sid =~ ^[0-9]+$ && -n $processes ]] || unknown
while read -r pid uid ruid sid tty; do
    [[ $pid =~ ^[0-9]+$ && $uid =~ ^[0-9]+$ && $ruid =~ ^[0-9]+$ ]] || unknown
    [[ $sid = "$self_sid" ]] && continue
    [[ $tty = '?' ]] || busy
    if ! audit=$(cat "/proc/$pid/loginuid" 2>/dev/null); then
        [[ ! -d /proc/$pid ]] && continue
        unknown
    fi
    [[ $audit =~ ^[0-9]+$ ]] || unknown
    # Use the conservative lower end of conventional human UID ranges.
    (( uid < 500 && ruid < 500 && audit == 4294967295 )) || busy
done <<< "$processes"
exec systemctl --no-block --check-inhibitors=yes poweroff
'''
