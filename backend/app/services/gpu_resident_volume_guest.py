"""Pinned management SSH, with short polling of durable-in-guest systemd jobs."""

import shlex
from uuid import UUID

from app.services import gpu_access, gpu_resident_ssh

# Whole disk only. QEMU virtio-blk only exposes the first 20 serial characters;
# reject collisions rather than taking the first matching device or trusting its letter.
SCRIPT = r"""set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077
action=$1 user=$2 name=$3 serial=$4 uuid=$5 size=$6
[[ $user =~ ^[a-z_][a-z0-9_-]{0,31}$ && $name =~ ^[a-z0-9][a-z0-9_-]{0,47}$ ]]
[[ $serial =~ ^[a-f0-9-]{36}$ && $uuid =~ ^[a-f0-9-]{36}$ && $size =~ ^[0-9]+$ ]]
state=/var/lib/afterglow-resident-access
uid=$(id -u -- "$user")
[[ $uid =~ ^[0-9]+$ && $uid -ge 1000 && -f $state/$user.uid && ! -L $state/$user.uid ]]
[[ $(cat -- "$state/$user.uid") == "$uid" ]]
root_dir() {
    [[ ! -L $1 && -d $1 && $(stat -c %u -- "$1") == 0 ]]
    local mode
    mode=$(stat -c %a -- "$1")
    (( (8#$mode & 0022) == 0 ))
}
root_dir /run
exec 9>/run/afterglow-resident-volumes.lock
flock -x 9
parent=/mnt/afterglow/$user
path=$parent/$name
root_dir /mnt
for p in /mnt/afterglow "$parent"; do
    if [[ ! -e $p && ! -L $p ]]; then mkdir -m 0711 -- "$p"; fi
    root_dir "$p"
done
[[ ! -L $path ]]

# /sys gives an unambiguous set, including colliding truncated serials even when
# udev can only create one symlink. by-id aliases are corroborating candidates.
shopt -s nullglob
declare -A disks=()
for sys in /sys/class/block/*; do
    [[ ! -e $sys/partition ]] || continue
    for f in "$sys/serial" "$sys/device/serial"; do
        if [[ -r $f ]]; then
            value=$(<"$f")
            if [[ $value == "$serial" || $value == "${serial:0:20}" ]]; then
                disks[/dev/${sys##*/}]=1
            fi
        fi
    done
done
for alias in /dev/disk/by-id/{virtio-,scsi-0QEMU_QEMU_HARDDISK_}{"$serial","${serial:0:20}"}; do
    if [[ -L $alias ]]; then
        disk=$(readlink -e -- "$alias")
        [[ $disk == /dev/* && ! -e /sys/class/block/${disk##*/}/partition ]]
        disks[$disk]=1
    fi
done
if (( ${#disks[@]} == 0 )); then exit 76; fi
[[ ${#disks[@]} == 1 ]] || exit 77
for disk in "${!disks[@]}"; do [[ -b $disk ]]; done
dev=$(lsblk -dnro MAJ:MIN -- "$disk")
[[ $dev =~ ^[0-9]+:[0-9]+$ ]]
mounts=$(findmnt -rno MAJ:MIN,TARGET)
actual=$(awk -v p="$path" '$2==p {print $1}' <<<"$mounts")
[[ ! $actual || $actual == "$dev" ]]
# Never manipulate a disk currently mounted anywhere else.
awk -v d="$dev" -v p="$path" '$1==d && $2!=p {exit 1}' <<<"$mounts"
if [[ -d $path && ! $actual ]]; then root_dir "$path"; fi

fstab=/etc/fstab
source=UUID=$uuid
line="$source $path ext4 defaults,nofail,nosuid,nodev 0 2"
edit_fstab() {
    [[ -f $fstab && ! -L $fstab && $(stat -c %u -- "$fstab") == 0 ]]
    tmp=$(mktemp /etc/.afterglow-fstab.XXXXXXXX)
    trap 'rm -f -- "$tmp"' EXIT
    # Refuse entries owned by another workflow; replace/remove only our exact line.
    awk -v p="$path" -v s="$source" -v l="$line" '
        $0 == l { next }
        $1 == s || $2 == p { exit 1 }
        { print }
    ' "$fstab" > "$tmp"
    if [[ $1 == add ]]; then printf '%s\n' "$line" >> "$tmp"; fi
    if ! cmp -s "$tmp" "$fstab"; then
        chmod --reference="$fstab" "$tmp"
        chown --reference="$fstab" "$tmp"
        sync -f "$tmp"
        mv -fT -- "$tmp" "$fstab"
        sync -f /etc
        systemctl daemon-reload 2>/dev/null || true
    fi
}
if [[ $action == unmount || $action == cleanup ]]; then
    if [[ $actual ]]; then
        [[ $(blkid -p -s UUID -o value -- "$disk") == "$uuid" ]]
        if ! umount -- "$path"; then
            if findmnt -rn -M "$path" >/dev/null; then exit 75; fi
            exit 77
        fi
    fi
    # Also suspend automatic mounting while an extension is in flight.
    edit_fstab remove
    if [[ $action == cleanup && -d $path ]]; then rmdir -- "$path"; fi
    exit 0
fi

# With neither partitions nor signatures, and only for a new volume, make ext4.
# A different filesystem or UUID is never adopted or overwritten.
[[ $(lsblk -nr -o TYPE -- "$disk") == disk || $(lsblk -nr -o TYPE -- "$disk") == loop ]]
signatures=$(wipefs --noheadings --output TYPE -- "$disk")
if info=$(blkid -p -o export -- "$disk"); then
    grep -qx 'TYPE=ext4' <<<"$info"
    grep -qx "UUID=$uuid" <<<"$info"
    ! grep -q '^PTTYPE=' <<<"$info"
    [[ $signatures == ext4 ]]
else
    rc=$?
    [[ $rc == 2 && $action == create && ! $signatures && ! $actual ]]
    mkfs.ext4 -U "$uuid" -E nodiscard -- "$disk"
fi
[[ $(blockdev --getsize64 "$disk") -eq $((size * 1073741824)) ]]
if [[ $action == grow && ! $actual ]]; then
    rc=0
    e2fsck -f -p -- "$disk" || rc=$?
    (( rc <= 1 ))
    resize2fs -- "$disk"
fi
read -r blocks blocksize < <(tune2fs -l "$disk" | awk '/^Block count:/ {n=$3} /^Block size:/ {b=$3} END {print n,b}')
[[ $blocks =~ ^[0-9]+$ && $blocksize =~ ^[0-9]+$ ]]
# ext4 rounds down to a filesystem block.
(( blocks * blocksize == size * 1073741824 / blocksize * blocksize ))
if [[ ! $actual ]]; then
    if [[ ! -e $path ]]; then mkdir -m 0700 -- "$path"; fi
    root_dir "$path"
    by_uuid=$(blkid -c /dev/null -t "$source" -o device)
    [[ $by_uuid == "$disk" ]]
    mount -t ext4 -o nosuid,nodev -- "$source" "$path"
fi
[[ $(findmnt -rn -M "$path" -o MAJ:MIN,FSTYPE) == "$dev ext4" ]]
chmod 0700 -- "$path"
chown -- "$uid" "$path"
edit_fstab add
"""

# Start without waiting for fsck/resize, then poll the exit status. systemd owns
# the process across an SSH/worker crash. /run loss on reboot simply replays the
# idempotent guest operation. One result file per row, not one per retry.
LAUNCH = r"""set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
dir=/run/afterglow-resident-volume-jobs
install -d -m 0700 -- "$dir"
id=$1 revision=$2
shift 2
state=$dir/$id
unit=afterglow-resident-volume-$id
exec 8>"$dir/$id.lock"
flock -x 8
if [ -f "$state" ]; then
    read -r generation result < "$state"
    if [ "$generation" = "$revision" ]; then exit "$result"; fi
fi
case $(systemctl show --property=ActiveState --value "$unit" 2>/dev/null) in
    activating|active|deactivating|reloading|refreshing) exit 78 ;;
esac
systemd-run --quiet --collect --no-block --unit "$unit" --property=Type=oneshot \
    --property=StandardOutput=null --property=StandardError=null --property=TimeoutStartSec=30min \
    /bin/bash -c 'state=$1 revision=$2; shift 2; rc=0; "$@" || rc=$?;
        if [ "$rc" -ne 76 ]; then
            printf "%s %s\n" "$revision" "$rc" > "$state.new"; mv -fT -- "$state.new" "$state";
        fi' bash "$state" "$revision" "$@"
exit 78
"""


async def run(resident, row, volume_id: str, action: str, size: int) -> int:
    if gpu_access.is_protected_linux_username(row.access_user) or row.access_user == resident.ssh_user:
        raise gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
    command = shlex.join(
        [
            "sudo",
            "-n",
            "/bin/bash",
            "-c",
            LAUNCH,
            "bash",
            str(UUID(row.id)),
            str(row.revision),
            "/bin/bash",
            "-c",
            SCRIPT,
            "bash",
            action,
            row.access_user,
            row.name,
            str(UUID(volume_id)),
            str(UUID(row.fs_uuid)),
            str(size),
        ]
    )
    return await gpu_resident_ssh.run_status(resident, resident.floating_ip, command)
