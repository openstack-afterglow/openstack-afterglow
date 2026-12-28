#!/bin/bash
# Runs the real script for new volumes against loop devices. Root in a disposable Linux container only; see
# test_reservation_volume_guest.py. $1 = the script that may format, $2 = the script for existing volumes.
set -euo pipefail
init=$1 borrow=$2
export LC_ALL=C
[[ $(findmnt -rn -M /dev -o FSTYPE) == devtmpfs ]] || mount -t devtmpfs devtmpfs /dev
mkdir -p /dev/disk/by-id /var/lib/afterglow-resident-access /mnt/afterglow /w
useradd --create-home --uid 1500 booker
useradd --create-home --uid 1600 neighbour
echo 1500 > /var/lib/afterglow-resident-access/booker.uid
echo 1600 > /var/lib/afterglow-resident-access/neighbour.uid
loops=()
finish() {
    findmnt -rno TARGET | grep '^/mnt/afterglow/' | xargs -r -n1 umount || true
    for l in "${loops[@]}"; do losetup -d "$l" || true; done
}
trap finish EXIT
n=0
disk() { # sets $image $serial $name $leaf; $1 = image to copy
    n=$((n + 1))
    image=/w/$n.img
    serial=$(cat /proc/sys/kernel/random/uuid)
    name=loan-$serial leaf=set-$n
    if [[ ${1:-} ]]; then cp --sparse=always "$1" "$image"; else truncate -s 1G "$image"; fi
}
connect() {
    loop=$(losetup --show -fP "$image")
    loops+=("$loop")
    sleep 0.3
    ln -sfn "$loop" "/dev/disk/by-id/virtio-${serial:0:20}"
}
run() { # expected exit status, script, action, user, size
    local rc=0
    bash -c "$(cat "$2")" bash "$3" "${4:-booker}" "$name" "$serial" "$leaf" "${5:-1}" 2>/w/log || rc=$?
    if [[ $rc != "$1" ]]; then echo "FAIL: $3 returned $rc, wanted $1"; cat /w/log; exit 1; fi
}
refuse() { # label, expected status, size: nothing may be written
    connect
    local before; before=$(sha256sum < "$loop")
    run "$2" "$init" borrow_mount booker "${3:-1}"
    run 0 "$init" borrow_unmount booker "${3:-1}"
    [[ $(sha256sum < "$loop") == "$before" ]]
    echo "ok refused $1"
}

disk; connect
run 0 "$init" borrow_mount
path=/mnt/afterglow/booker/$name/$leaf
[[ $(findmnt -rn -M "$path" -o FSTYPE) == ext4 && $(blkid -p -s UUID -o value "$loop") == "$serial" ]]
runuser -u booker -- bash -c "echo mine > ~/data/$leaf/file"
! runuser -u neighbour -- ls "$path" 2>/dev/null
! runuser -u neighbour -- cat "$path/file" 2>/dev/null
echo "ok formatted, writable by its user only"
run 0 "$init" borrow_mount # A lost answer repeats the step and keeps the data.
[[ $(cat "$path/file") == mine ]]
run 0 "$init" borrow_unmount
run 0 "$init" borrow_mount # Even with the permission to format, a file system is only mounted.
[[ $(cat "$path/file") == mine ]]
run 0 "$init" borrow_unmount
run 0 "$borrow" borrow_mount neighbour # A later booking on another account: the owner is mapped to it.
[[ $(runuser -u neighbour -- cat "/home/neighbour/data/$leaf/file") == mine ]]
run 0 "$borrow" borrow_unmount neighbour
echo "ok repeated, returned and used again without a format"

for at in 0 $((512 * 1048576 + 4096)) $((1073741824 - 512)); do
    disk; printf data | dd of="$image" bs=1 seek="$at" conv=notrunc status=none
    refuse "data at $at" 79
done
disk; mkswap "$image" >/dev/null; refuse swap 79
disk; echo ',,L' | sfdisk -q --label gpt "$image"; refuse "partition table" 79
disk; mkfs.btrfs -q "$image" 2>/dev/null || mkfs.ext2 -q "$image"; refuse "other file system" 79
disk; refuse "wrong size" 79 2
disk; mkfs.xfs -q "$image"; connect
run 0 "$init" borrow_mount
[[ $(findmnt -rn -M "/mnt/afterglow/booker/$name/$leaf" -o FSTYPE) == xfs ]]
echo "ok existing xfs is mounted, not formatted"

# The clone of a mounted XFS volume has the same UUID and must work next to it on the same machine.
sync; source_path=/mnt/afterglow/booker/$name/$leaf
disk "$image"; connect
run 0 "$borrow" borrow_mount
[[ -d $source_path && $(findmnt -rn -M "/mnt/afterglow/booker/$name/$leaf" -o FSTYPE) == xfs ]]
run 0 "$borrow" borrow_unmount
echo "ok clone beside its source"
echo ALL-OK
