#!/bin/bash
# Runs the real shared-volume script with the kernel's OCFS2 on a loop device. Root in a disposable virtual machine
# only: it needs the ocfs2 module (see PREPARE), and a mounted OCFS2 volume may restart the machine. $1 = the script.
set -euo pipefail
export LC_ALL=C
[[ $(systemd-detect-virt --vm) != none ]]
install -d -m 0700 /var/lib/afterglow-resident-access
id booker >/dev/null 2>&1 || useradd --create-home --uid 1600 booker
id -u booker > /var/lib/afterglow-resident-access/booker.uid
id stranger >/dev/null 2>&1 || useradd --create-home --uid 1700 stranger
work=$(mktemp -d /root/shared-volume.XXXX)
script=$1 member=$(cat /proc/sys/kernel/random/uuid) uuid=$(cat /proc/sys/kernel/random/uuid)
serial=$(cat /proc/sys/kernel/random/uuid) loop=
address=$(ip -4 -o route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')
one=1=$address two=1=$address,2=192.0.2.2
parent=/mnt/afterglow/booker wrapper=$parent/shared-$member
path=$wrapper/sets link=/home/booker/data/sets config=/sys/kernel/config/cluster/afterglow
finish() {
    umount "$path" 2>/dev/null || :
    if [[ $loop ]]; then losetup -d "$loop"; fi
    rm -f "/dev/disk/by-id/virtio-${serial:0:20}" /run/afterglow-shared-volumes.generation
    rm -rf "$work"
}
trap finish EXIT
rm -f /run/afterglow-shared-volumes.generation
disk() { # A disk of 2 GiB with nothing on it.
    if [[ $loop ]]; then losetup -d "$loop"; fi
    rm -f "$work/disk"; truncate -s 2G "$work/disk"
    loop=$(losetup --show -f "$work/disk")
    mkdir -p /dev/disk/by-id
    ln -sfn "$loop" "/dev/disk/by-id/virtio-${serial:0:20}"
}
run() { # expected exit status, action, generation:members
    local rc=0
    bash -c "$(cat "$script")" bash "$2" "$3" 1 booker "$member" sets "$serial" "$uuid" 2 2>"$work/log" || rc=$?
    if [[ $rc != "$1" ]]; then echo "FAIL: $2 returned $rc, wanted $1"; cat "$work/log"; exit 1; fi
}

for contents in ext4 xfs partition data-start data-middle data-end; do
    disk
    case $contents in
        ext4) mkfs.ext4 -q "$loop" ;;
        xfs) mkfs.xfs -q "$loop" ;;
        partition) printf 'label: gpt\n,1G\n' | sfdisk -q "$loop" ;;
        data-start) echo x | dd of="$loop" bs=1 seek=5000000 status=none ;;
        data-middle) echo x | dd of="$loop" bs=1 seek=1073741900 status=none ;;
        data-end) echo x | dd of="$loop" bs=1 seek=2147483000 status=none ;;
    esac
    sync; before=$(sha256sum < "$loop")
    run 79 format "1:$one"
    run 79 mount "1:$one"
    [[ $(sha256sum < "$loop") == "$before" ]]
done
echo "ok a disk with any contents is neither formatted nor mounted"

disk
run 0 format "1:$one"
before=$(sha256sum < "$loop")
run 0 format "1:$one" # A lost answer repeats the step.
[[ $(sha256sum < "$loop") == "$before" ]]
[[ $(blkid -p -s TYPE -o value "$loop") == ocfs2 && $(<"$config/heartbeat/dead_threshold") == 901 ]]
run 0 mount "1:$one"
run 0 status "1:$one"
runuser -u booker -- bash -c 'echo kept > ~/data/sets/file; mkdir ~/data/sets/dir; echo x > ~/data/sets/dir/inner'
[[ $(readlink "$link") == "$path" && $(stat -c %U "$link") == booker ]]
! runuser -u stranger -- cat "$path/file" 2>/dev/null
# The same person has another UID on every instance, so the files themselves are open to whoever gets this far.
[[ $(stat -c %a "$path/dir") == 777 && $(stat -c %a "$path/dir/inner") == 666 ]]
[[ $(findmnt -rn -M "$path" -o OPTIONS) == *nosuid*nodev* ]]
echo "ok format once, mount, access"

run 0 nodes "2:$two"
[[ -d $config/node/n2 && $(<"$config/node/n2/ipv4_address") == 192.0.2.2 ]]
[[ $(nft list table inet afterglow_shared) == *'ip saddr 192.0.2.2'* ]]
run 76 nodes "1:$one" # A job that comes late does not bring the old list back.
[[ -d $config/node/n2 ]]
# The address of a known member never changes below a mounted volume, not even its own.
run 93 nodes "3:1=$address,2=192.0.2.3"
run 93 nodes "3:1=192.0.2.9,2=192.0.2.2"
[[ $(<"$config/node/n2/ipv4_address") == 192.0.2.2 && $(<"$config/node/n1/ipv4_address") == "$address" ]]
[[ $(nft list table inet afterglow_shared) == *'ip saddr 192.0.2.2'* ]]
run 0 nodes "3:$one"
[[ ! -d $config/node/n2 && $(nft list table inet afterglow_shared) != *saddr* ]]
findmnt -rn -M "$path" >/dev/null
echo "ok member list"

exec 7< "$path/file"; run 75 unmount "3:$one"; exec 7<&-
run 0 unmount "3:$one"
run 0 unmount "3:$one"
run 70 status "3:$one"
[[ ! -e $wrapper && ! -L $link ]]
! grep -q afterglow /etc/fstab
[[ ! $(find "$config/heartbeat" -mindepth 1 -maxdepth 1 -type d) ]] # Without a mount nothing can restart the machine.
echo "ok busy, unmount"

runuser -u booker -- bash -c 'mkdir -p ~/data/sets; echo mine > ~/data/sets/note'
run 74 mount "3:$one"
[[ $(cat /home/booker/data/sets/note) == mine && $(cat "$path/file") == kept ]]
runuser -u booker -- bash -c 'rm -r ~/data; ln -s /etc ~/data'
run 74 mount "3:$one"
[[ ! -e /etc/sets && ! -L /etc/sets ]]
runuser -u booker -- rm /home/booker/data
run 0 unmount "3:$one"
echo "ok hostile home directory"

run 92 nodes "4:1=192.0.2.9" # The address that everybody else would use is not on this machine.
[[ $(<"$config/node/n1/ipv4_address") == "$address" ]]
run 0 nodes "4:1=$address,2=192.0.2.2,3=192.0.2.3"
run 0 nodes "5:1=$address,2=192.0.2.3,4=192.0.2.2" # The kernel knows an address only once; both have moved.
[[ $(<"$config/node/n2/ipv4_address") == 192.0.2.3 && $(<"$config/node/n4/ipv4_address") == 192.0.2.2 && ! -d $config/node/n3 ]]
grep -q 'ip_address = 192.0.2.3' /etc/ocfs2/cluster.conf
echo "ok addresses change without a mounted volume"
echo ALL-OK
