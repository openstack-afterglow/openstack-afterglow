#!/bin/bash
# Runs the real borrow script against loop devices. Root in a disposable Linux
# container only; see test_gpu_resident_volume_loan_guest.py. $1 = the script.
set -euo pipefail
script=$1
export LC_ALL=C
[[ $(findmnt -rn -M /dev -o FSTYPE) == devtmpfs ]] || mount -t devtmpfs devtmpfs /dev
mkdir -p /dev/disk/by-id /var/lib/afterglow-resident-access /mnt/afterglow /w
useradd --create-home --uid 1500 booker
echo 1500 > /var/lib/afterglow-resident-access/booker.uid
loops=()
finish() {
    findmnt -rno TARGET | grep '^/mnt/afterglow/' | xargs -r -n1 umount || true
    for l in "${loops[@]}"; do losetup -d "$l" || true; done
}
trap finish EXIT
n=0
disk() { # sets $image $loop $serial $name $path
    n=$((n + 1))
    image=/w/$n.img
    serial=$(cat /proc/sys/kernel/random/uuid)
    name=loan-$serial
    leaf=set-$n
    path=/mnt/afterglow/booker/$name/$leaf
    truncate -s 1G "$image"
}
connect() {
    loop=$(losetup --show -fP "$image")
    loops+=("$loop")
    # udev may hold the new device while losetup reads its partitions; then they are missing until read again.
    local wanted
    wanted=$({ partx --show --noheadings --output NR "$image" 2>/dev/null || :; } | wc -l)
    for _ in $(seq 50); do
        [[ $(lsblk -nro TYPE "$loop" | grep -c part) != "$wanted" ]] || break
        partx --update "$loop" 2>/dev/null || :
        sleep 0.1
    done
    ln -sfn "$loop" "/dev/disk/by-id/virtio-${serial:0:20}"
}
run() { # expected exit status, action
    local rc=0
    bash -c "$(cat "$script")" bash "$2" booker "$name" "$serial" "$leaf" "${3:-1}" 2>/w/log || rc=$?
    if [[ $rc != "$1" ]]; then echo "FAIL: $2 returned $rc, wanted $1"; cat /w/log; exit 1; fi
}
sum() { sha256sum < "$loop"; }
# Content and ownership as the source project would see them again.
listing() {
    local at; at=$(mktemp -d)
    mount -o ro "$1" "$at"
    (cd "$at" && find . -printf '%p %U:%G %m %y %s\n' | sort)
    umount "$at"; rmdir "$at"
}
seed() { # device, uid:gid of the content, uid:gid of the root directory
    local at; at=$(mktemp -d)
    mount "$1" "$at"
    mkdir "$at/project"
    echo data > "$at/project/file"
    chown -R "$2" "$at/project"
    chmod 0700 "$at/project"
    chown "$3" "$at"
    umount "$at"; rmdir "$at"
}

for fs in ext4 xfs; do
    for layout in disk gpt dos; do
        disk
        if [[ $layout != disk ]]; then
            label=$layout
            echo ',,L' | sfdisk -q --label "$label" "$image"
        fi
        connect
        device=$loop
        if [[ $layout != disk ]]; then device=${loop}p1; fi
        mkfs.$fs -q "$device"
        seed "$device" 1000:1000 0:0
        before=$(listing "$device")
        run 0 borrow_mount
        opts=,$(findmnt -rn -M "$path" -o OPTIONS),
        [[ $opts == *,nosuid,* && $opts == *,nodev,* ]]
        run 0 borrow_mount # A lost answer repeats the step.
        # The only non-root owner is presented as the reservation user.
        [[ $(runuser -u booker -- cat "/home/booker/data/$leaf/project/file") == data ]]
        [[ $(stat -c %U "/home/booker/data" "/home/booker/data/$leaf" | sort -u) == booker ]]
        runuser -u booker -- bash -c 'echo new > "$1/project/new"' _ "$path"
        ! runuser -u nobody -- ls "$path" 2>/dev/null
        run 0 borrow_unmount
        run 0 borrow_unmount
        [[ ! -e /mnt/afterglow/booker/$name && ! -L /home/booker/data/$leaf ]]
        after=$(listing "$device")
        [[ $(grep -v project/new <<< "$after" | sed -E 's#(\./project) (.*) d [0-9]+$#\1 \2 d#') == \
            $(sed -E 's#(\./project) (.*) d [0-9]+$#\1 \2 d#' <<< "$before") ]]
        grep -q '^./project/new 1000:1000 ' <<< "$after"
        ! grep -q afterglow /etc/fstab
        echo "ok $fs $layout"
    done
done

# Root-owned or mixed content is not remapped.
disk; mkfs.ext4 -q "$image"; connect; seed "$loop" 0:0 0:0
run 0 borrow_mount
! runuser -u booker -- cat "$path/project/file" 2>/dev/null
run 0 borrow_unmount
disk; mkfs.ext4 -q "$image"; connect; seed "$loop" 1000:1000 0:0
at=$(mktemp -d); mount "$loop" "$at"; install -d -o 1001 -m 0700 "$at/other"; umount "$at"
run 0 borrow_mount
! runuser -u booker -- cat "$path/project/file" 2>/dev/null
run 0 borrow_unmount
echo "ok root and mixed owners are left alone"

# Anything else is refused and not one byte changes.
refuse() {
    connect
    local before; before=$(sum)
    run 79 borrow_mount
    run 0 borrow_unmount
    [[ $(sum) == "$before" && ! -e /mnt/afterglow/booker/$name ]]
    echo "ok refused $1"
}
disk; refuse blank
disk; head -c 1M /dev/urandom | dd of="$image" conv=notrunc status=none; refuse random
disk; mkswap -q "$image" >/dev/null 2>&1 || mkswap "$image" >/dev/null; refuse swap
disk; mkfs.ext2 -q "$image"; refuse ext2
disk; printf ',100M,L\n,,L\n' | sfdisk -q --label gpt "$image"; refuse two-partitions
disk; echo ',,L' | sfdisk -q --label gpt "$image"; refuse empty-partition
# A valid XFS superblock in the area ext4 leaves free: both signatures are real.
disk; mkfs.xfs -q "$image"; head -c 512 "$image" > /w/xfs-superblock
disk; mkfs.ext4 -q "$image"; dd if=/w/xfs-superblock of="$image" conv=notrunc status=none
[[ $(wipefs --noheadings --output TYPE "$image" | sort -u | wc -l) == 2 ]]
connect; before=$(sum); rc=0
bash -c "$(cat "$script")" bash borrow_mount booker "$name" "$serial" "$leaf" 1 2>/dev/null || rc=$?
[[ $rc != 0 && $(sum) == "$before" ]]; run 0 borrow_unmount
echo "ok refused ambiguous signatures"

# Wrong size, missing disk, busy files.
disk; mkfs.ext4 -q "$image"; connect
run 1 borrow_mount 2; run 0 borrow_unmount 2
disk; run 76 borrow_mount; run 0 borrow_unmount
disk; mkfs.ext4 -q "$image"; connect; seed "$loop" 1500:1500 1500:1500
run 0 borrow_mount
exec 7< "$path/project/file"
run 75 borrow_unmount
[[ $(cat "$path/project/file") == data ]]
exec 7<&-
run 0 borrow_unmount
echo "ok size, missing disk, busy"

# After a guest reboot nothing is mounted; stray files on the root disk must not
# block the return, and must not be deleted either.
disk; mkfs.ext4 -q "$image"; connect; seed "$loop" 1500:1500 1500:1500
run 0 borrow_mount
umount "$path"
echo stray > "$path/stray"
run 0 borrow_unmount
[[ $(cat "$path/stray") == stray ]]
rm -r "/mnt/afterglow/booker/$name"
echo "ok stray files after a reboot"

# Without setfacl the wrapper falls back to the user's group. A new Ubuntu machine has none, so there everything
# above already ran this way; with the acl package it ran with an access list.
disk; mkfs.ext4 -q "$image"; connect; seed "$loop" 1500:1500 1500:1500
setfacl=$(command -v setfacl || :)
if [[ $setfacl ]]; then mv "$setfacl" /w/setfacl; fi
run 0 borrow_mount
[[ $(runuser -u booker -- cat "$path/project/file") == data ]]
run 0 borrow_unmount
if [[ $setfacl ]]; then mv /w/setfacl "$setfacl"; fi
echo "ok without setfacl (installed: ${setfacl:-no})"
# The user owns the home directory: a taken name or a planted link never makes root write there.
disk; mkfs.ext4 -q "$image"; connect; seed "$loop" 1500:1500 1500:1500
runuser -u booker -- bash -c 'echo mine > ~/data/'"$leaf"
run 74 borrow_mount
[[ $(cat "/home/booker/data/$leaf") == mine && $(cat "$path/project/file") == data ]]
run 0 borrow_unmount
[[ $(cat "/home/booker/data/$leaf") == mine ]]
runuser -u booker -- bash -c 'mv ~/data ~/kept; ln -s /etc ~/data'
run 74 borrow_mount
run 0 borrow_unmount
[[ ! -e /etc/$leaf && ! -L /etc/$leaf ]]
echo "ok hostile home directory"
echo ALL-OK
