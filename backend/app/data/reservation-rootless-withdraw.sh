# Withdraw only the rootless integration from a disconnected managed host.
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
state=/var/lib/afterglow-management/guest-tools
[[ -d $state && ! -L $state ]] || exit 0
exec 8>>"$state/bootstrap.lock"
flock -n 8 || exit 75
exec 9>>"$state/lock"
flock -n 9 || exit 75
[[ -f $state/rootless-install.sh ]] || exit 0
touch "$state/rootless-disabled"
rm -f -- "$state/rootless-verified"
remove_owned() {
    local path=$1 marker=$state/rootless-owned/${1//\//_} actual
    [[ -f $marker && ! -L $marker && -f $path && ! -L $path ]] || return 0
    actual=$(sha256sum -- "$path" | cut -d ' ' -f 1)
    [[ $actual == "$(cat "$marker")" ]] || return 0
    if [[ $path == /etc/apparmor.d/afterglow-rootlesskit && -d /sys/kernel/security/apparmor ]]; then
        apparmor_parser -R "$path" || return 1
    fi
    rm -f -- "$path" "$marker"
}
# Existing login accounts first. Their running daemons and data are not stopped or removed.
if [[ -f $state/rootless-users.sh ]]; then
    /bin/bash "$state/rootless-users.sh" remove-all
    link=/etc/systemd/user/sockets.target.wants/afterglow-user-docker.socket
    if [[ -L $link && $(readlink "$link") == ../afterglow-user-docker.socket ]]; then rm -f -- "$link"; fi
fi
for path in /etc/systemd/user/afterglow-user-docker.service.d/10-cdi.conf /etc/systemd/user/afterglow-user-docker.service \
    /etc/systemd/user/afterglow-user-docker.socket /etc/afterglow-rootless/README \
    /etc/systemd/user/afterglow-docker.service.d/10-cdi.conf /etc/systemd/user/afterglow-docker.service \
    /etc/profile.d/afterglow-rootless.sh /etc/afterglow-rootless/cdi/nvidia.yaml /etc/apparmor.d/afterglow-rootlesskit \
    /etc/apt/sources.list.d/afterglow-{docker,nvidia}.list /etc/apt/keyrings/afterglow-{docker,nvidia}.asc; do
    remove_owned "$path"
done
# Enrollments are disarmed by the account shutdown before this step. Do not remove unfamiliar files or directories.
