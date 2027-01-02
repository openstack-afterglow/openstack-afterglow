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

"""

FIND_DISK = r"""# /sys gives an unambiguous set, including colliding truncated serials even when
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
"""

# The volume stays mounted below /mnt/afterglow, where only root can change a path
# component. The home directory belongs to the user, who can swap any component at
# any time, so root never mounts, creates or removes anything there: the user's own
# account makes and removes a link, and an existing file is never replaced.
HOME_LINK = r"""home_link() { # action, link name, target; 74 = the name is taken in the home directory
    local home
    home=$(getent passwd "$user" | cut -d: -f6)
    [[ $home == /* ]] || return 74
    runuser -u "$user" -- timeout -k 5 20 /bin/bash -c '
        set -eu
        umask 077
        cd -- "$1"
        if [ "$2" = remove ]; then
            if [ -L data ] || [ ! -d data ]; then exit 0; fi
            cd -- data
            if [ -L "$3" ] && [ "$(readlink -- "$3")" = "$4" ]; then rm -f -- "$3"; fi
            exit 0
        fi
        [ ! -L data ]
        mkdir -p -- data
        cd -- data
        if [ -L "$3" ]; then
            # Only a link that Afterglow made for this account may be replaced.
            old=$(readlink -- "$3")
            [ "$old" != "$4" ] || exit 0
            case $old in "/mnt/afterglow/$5/"*) rm -f -- "$3" ;; esac
        fi
        ln -sT -- "$4" "$3"
    ' bash "$home" "$1" "$2" "$3" "$user" </dev/null || return 74
}
"""

# Volumes made before ~/data existed get their links during a booking; nothing is mounted or changed.
LINK_SCRIPT = (
    r"""set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
user=$1
[[ $user =~ ^[a-z_][a-z0-9_-]{0,31}$ ]]
marker=/var/lib/afterglow-resident-access/$user.uid
[[ -f $marker && ! -L $marker && $(cat -- "$marker") == "$(id -u -- "$user")" ]]
exec 9>/run/afterglow-resident-volumes.lock
flock -w 5 9
"""
    + HOME_LINK
    + r"""
for path in "/mnt/afterglow/$user"/*; do
    if [[ ! -L $path ]] && mountpoint -q -- "$path"; then home_link add "${path##*/}" "$path" || :; fi
done
"""
)

SCRIPT += (
    HOME_LINK
    + FIND_DISK
    + r"""if (( ${#disks[@]} == 0 )); then exit 76; fi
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
    witness=$state/$uuid.fstab
    # The record tells the end of the management which line to take out. The line itself names the UUID of this volume
    # and Afterglow's mount point, so an identical one from before there were records is ours too.
    if [[ $1 == add ]]; then printf '%s\n' "$line" > "$witness"; fi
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
    if [[ $1 == remove ]]; then rm -f -- "$witness"; fi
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
    if [[ $action == cleanup ]]; then
        if [[ -d $path ]]; then rmdir -- "$path"; fi
        home_link remove "$name" "$path" || :
    fi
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
home_link add "$name" "$path" || exit 74
"""
)

_BORROW_FIND = (
    r"""set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077
action=$1 user=$2 name=$3 serial=$4 leaf=$5 size=$6
[[ $user =~ ^[a-z_][a-z0-9_-]{0,31}$ && $name =~ ^loan-[a-f0-9-]{36}$ ]]
[[ $serial =~ ^[a-f0-9-]{36}$ && $size =~ ^[0-9]+$ ]]
[[ $leaf =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,37}$ ]]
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
wrapper=$parent/$name
path=$wrapper/$leaf
root_dir /mnt
for p in /mnt/afterglow "$parent"; do
    if [[ ! -e $p && ! -L $p ]]; then mkdir -m 0711 -- "$p"; fi
    root_dir "$p"
done
mounts=$(findmnt -rno MAJ:MIN,TARGET)
# Do not follow a symlink or apply permissions to any mounted filesystem.
[[ ! -L $wrapper && ! -L $path ]]
! awk -v p="$wrapper" '$2==p {found=1} END {exit !found}' <<<"$mounts" || exit 77
if [[ -e $wrapper ]]; then root_dir "$wrapper"; fi
actual=$(awk -v p="$path" '$2==p {print $1}' <<<"$mounts")
cleanup() {
    # Only empty, unmounted directories go. Files written here while nothing was
    # mounted (after a guest reboot) stay, and must not hold the volume back.
    if [[ -d $path ]]; then rmdir -- "$path" || :; fi
    if [[ -d $wrapper ]]; then rmdir -- "$wrapper" || :; fi
    home_link remove "$leaf" "$path" || :
}
"""
    + HOME_LINK
    + FIND_DISK
    + r"""
if (( ${#disks[@]} == 0 )); then
    if [[ $action == borrow_unmount && ! $actual ]]; then cleanup; exit 0; fi
    exit 76
fi
[[ ${#disks[@]} == 1 ]] || exit 77
for disk in "${!disks[@]}"; do [[ -b $disk ]]; done
tree=$(lsblk -nrpo NAME,TYPE,MAJ:MIN -- "$disk")
read -r whole kind dev <<< "$tree"
[[ $whole == "$disk" && ( $kind == disk || $kind == loop ) && $dev =~ ^[0-9]+:[0-9]+$ ]]
# Never detach a disk that is mounted anywhere except our single mountpoint.
awk -v tree="$tree" -v p="$path" '
    BEGIN {n=split(tree, rows, "\n"); for (i=1; i<=n; i++) { split(rows[i], f); devices[f[3]]=1 }}
    $1 in devices && $2!=p { exit 1 }
' <<< "$mounts"
if [[ $actual ]]; then
    awk -v dev="$actual" '$3==dev {n++} END {exit n!=1}' <<< "$tree" || exit 77
fi
if [[ $action == borrow_unmount ]]; then
    if [[ $actual ]]; then
        if ! umount -- "$path"; then exit 75; fi
        if findmnt -rn -M "$path" >/dev/null; then exit 75; fi
    fi
    cleanup
    exit 0
fi
[[ $action == borrow_mount ]]
"""
)

# Only for a volume that Afterglow created for this loan and never mounted. A disk with any signature is left to the
# checks after this block, which mount one ext4 or XFS file system and refuse everything else. A disk without one must
# have the created size and be all zero at both ends and in the middle, or it is not formatted either.
_INITIALIZE = r"""
if [[ ! $actual && $(wc -l <<< "$tree") -eq 1 && ! $(wipefs --noheadings --output TYPE -- "$disk") ]]; then
    rc=0
    blkid -p -- "$disk" >/dev/null || rc=$?
    [[ $rc == 2 ]] || exit 79
    bytes=$(blockdev --getsize64 "$disk")
    [[ $bytes -eq $((size * 1073741824)) ]] || exit 79
    span=$((16 * 1048576))
    for offset in 0 $((bytes / 2)) $((bytes - span)); do
        cmp -s -n "$span" -i "$offset:0" -- "$disk" /dev/zero || exit 79
    done
    uid=$(id -u -- "$user")
    [[ $uid =~ ^[0-9]+$ && $uid -ge 1000 ]]
    mkfs.ext4 -q -U "${name#loan-}" -E "nodiscard,root_owner=$uid:$(id -g -- "$user")" -- "$disk"
fi
"""

_BORROW_MOUNT = r"""
# The disk and optionally exactly one direct partition. Reject signatures
# coexisting with the filesystem, holders, RAID, LVM, swap and unknown content.
mapfile -t nodes <<< "$tree"
signatures=$(wipefs --noheadings --output TYPE -- "$disk" | sort -u)
if (( ${#nodes[@]} == 2 )); then
    [[ $signatures == dos || $signatures == gpt || $signatures == $'PMBR\ngpt' ]] || exit 79
    read -r device kind dev <<< "${nodes[1]}"
    [[ $kind == part && $dev =~ ^[0-9]+:[0-9]+$ && -b $device ]] || exit 79
    signatures=$(wipefs --noheadings --output TYPE -- "$device" | sort -u)
elif (( ${#nodes[@]} == 1 )); then
    device=$disk
else
    exit 79
fi
[[ $signatures == ext4 || $signatures == xfs ]] || exit 79
fs=$(blkid -p -s TYPE -o value -- "$device") || exit 79
[[ $fs == "$signatures" ]] || exit 79
if [[ $actual ]]; then
    [[ $actual == "$dev" && $(findmnt -rn -M "$path" -o FSTYPE) == "$fs" ]]
    opts=,$(findmnt -rn -M "$path" -o OPTIONS),
    [[ $opts == *,nosuid,* && $opts == *,nodev,* ]]
fi
uid=$(id -u -- "$user")
marker=/var/lib/afterglow-resident-access/$user.uid
[[ $uid =~ ^[0-9]+$ && $uid -ge 1000 && -f $marker && ! -L $marker && $(cat -- "$marker") == "$uid" ]]
grant() {
    # Traverse on the host wrapper only, after the mount is final. Never
    # chmod/chown the mountpoint after mounting: that would change the volume.
    if command -v setfacl >/dev/null; then
        setfacl -m "u:$uid:--x" -- "$wrapper"
    else
        chgrp -- "$(id -g -- "$user")" "$wrapper"
        chmod 0710 -- "$wrapper"
    fi
}
if [[ $actual ]]; then
    grant
    home_link add "$leaf" "$path" || exit 74
    exit 0
fi
[[ $(blockdev --getsize64 "$disk") -eq $((size * 1073741824)) ]]
if [[ ! -e $wrapper ]]; then mkdir -m 0700 -- "$wrapper"; fi
root_dir "$wrapper"
if [[ ! -e $path ]]; then mkdir -m 0755 -- "$path"; fi
root_dir "$path"
options=nosuid,nodev
# A clone has the UUID of its original, and XFS refuses to mount both on one machine.
if [[ $fs == xfs ]]; then options+=,nouuid; fi
mount -t "$fs" -o "$options" -- "$device" "$path"
# Files keep their stored IDs. If they belong to one non-root account, swap that
# account with the reservation user in this mount only (idmapped mount): the user
# can use them and new files are stored under the previous owner. Never map root.
owner=$(stat -c %u:%g -- "$path")
if [[ $owner == 0:* ]]; then
    owner=$(find "$path" -xdev -mindepth 1 -maxdepth 1 ! -uid 0 -printf '%U:%G\n' | sort -u | head -n 2)
fi
swap_ids() {
    local kind=$1 a=$2 b=$3 lo hi
    lo=$((a < b ? a : b)) hi=$((a < b ? b : a))
    if (( a == b || lo == 0 )); then echo "$kind:0:0:4294967295"; return; fi
    printf '%s' "$kind:0:0:$lo $kind:$lo:$hi:1 "
    if (( hi - lo > 1 )); then printf '%s' "$kind:$((lo + 1)):$((lo + 1)):$((hi - lo - 1)) "; fi
    echo "$kind:$hi:$lo:1 $kind:$((hi + 1)):$((hi + 1)):$((4294967294 - hi))"
}
if [[ $owner =~ ^([0-9]+):([0-9]+)$ && ${BASH_REMATCH[1]} != 0 && ${BASH_REMATCH[1]} != "$uid" ]]; then
    map="$(swap_ids u "${BASH_REMATCH[1]}" "$uid") $(swap_ids g "${BASH_REMATCH[2]}" "$(id -g -- "$user")")"
    umount -- "$path"
    # Old util-linux ignores X-mount.*; an old kernel rejects it. Both keep plain IDs.
    if ! mount -t "$fs" -o "$options,X-mount.idmap=$map" -- "$device" "$path"; then
        if ! findmnt -rn -M "$path" >/dev/null; then mount -t "$fs" -o "$options" -- "$device" "$path"; fi
    fi
fi
[[ $(findmnt -rn -M "$path" -o MAJ:MIN,FSTYPE) == "$dev $fs" ]]
grant
home_link add "$leaf" "$path" || exit 74
"""

BORROW_SCRIPT = _BORROW_FIND + _BORROW_MOUNT
INITIALIZE_SCRIPT = _BORROW_FIND + _INITIALIZE + _BORROW_MOUNT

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
# systemd expands $NAME and ${NAME} in a unit's command line, which would destroy
# the scripts below. So the unit only gets a path; bash quotes the command itself.
job=$dir/$id.job
{ printf 'revision=%q state=%q\nset --' "$revision" "$state"; printf ' %q' "$@"; cat <<'JOB'; } > "$job.new"

rc=0; "$@" || rc=$?
if [ "$rc" -ne 76 ]; then
    printf "%s %s\n" "$revision" "$rc" > "$state.new"; mv -fT -- "$state.new" "$state"
fi
JOB
mv -fT -- "$job.new" "$job"
systemd-run --quiet --collect --no-block --unit "$unit" --property=Type=oneshot \
    --property=StandardOutput=null --property=StandardError=null --property=TimeoutStartSec=30min \
    /bin/bash "$job"
exit 78
"""


async def run(resident, row, volume_id: str, action: str, size: int) -> int:
    if gpu_access.is_protected_linux_username(row.access_user) or row.access_user == resident.ssh_user:
        raise gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
    borrowed = action in {"borrow_init", "borrow_mount", "borrow_unmount"}
    script = INITIALIZE_SCRIPT if action == "borrow_init" else BORROW_SCRIPT if borrowed else SCRIPT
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
            script,
            "bash",
            "borrow_mount" if action == "borrow_init" else action,
            row.access_user,
            f"loan-{row.id}" if borrowed else row.name,
            str(UUID(volume_id)),
            row.mount_path.rsplit("/", 1)[1] if borrowed else str(UUID(row.fs_uuid)),
            str(size),
        ]
    )
    return await gpu_resident_ssh.run_status(resident, resident.floating_ip, command)


async def link_home(resident, user: str) -> int:
    if gpu_access.is_protected_linux_username(user) or user == resident.ssh_user:
        raise gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
    command = shlex.join(["sudo", "-n", "/bin/bash", "-c", LINK_SCRIPT, "bash", user])
    return await gpu_resident_ssh.run_status(resident, resident.floating_ip, command)
