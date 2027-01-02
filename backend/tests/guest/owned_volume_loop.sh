#!/bin/bash
# Runs the real owned-volume script against a loop device; root in a disposable container only. $1 = the script, $2 = the link script.
set -euo pipefail
export LC_ALL=C
[[ $(findmnt -rn -M /dev -o FSTYPE) == devtmpfs ]] || mount -t devtmpfs devtmpfs /dev
mkdir -p /dev/disk/by-id /var/lib/afterglow-resident-access /w
useradd --create-home --uid 1500 booker
echo 1500 > /var/lib/afterglow-resident-access/booker.uid
touch /etc/fstab
serial=$(cat /proc/sys/kernel/random/uuid) fs=$(cat /proc/sys/kernel/random/uuid)
truncate -s 1G /w/a.img
loop=$(losetup --show -f /w/a.img)
trap 'umount /mnt/afterglow/booker/results 2>/dev/null || :; losetup -d "$loop"' EXIT
ln -s "$loop" "/dev/disk/by-id/virtio-${serial:0:20}"
path=/mnt/afterglow/booker/results link=/home/booker/data/results
run() { # expected exit status, action
    local rc=0
    bash -c "$(cat "$script")" bash "$2" booker results "$serial" "$fs" "${3:-1}" 2>/w/log || rc=$?
    if [[ $rc != "$1" ]]; then echo "FAIL: $2 returned $rc, wanted $1"; cat /w/log; exit 1; fi
}
script=$1 link_script=$2
run 0 create
runuser -u booker -- bash -c 'echo kept > ~/data/results/file'
[[ $(stat -c %U /home/booker/data "$link" | sort -u) == booker && $(stat -c %u /mnt/afterglow/booker) == 0 ]]
run 0 create # A lost answer repeats the step and formats nothing.
[[ $(cat "$path/file") == kept ]]
exec 7< "$path/file"; run 75 unmount; exec 7<&-
run 0 unmount
[[ -L $link ]] # An extension keeps the link and mounts again below it.
losetup -d "$loop"; truncate -s 2G /w/a.img; losetup "$loop" /w/a.img
run 0 grow 2
[[ $(runuser -u booker -- cat "$link/file") == kept ]]
echo "ok mount, link, busy, extension"

# The user replaces the link with a directory, a file, then ~/data itself with a link into /etc.
runuser -u booker -- bash -c 'rm ~/data/results; mkdir ~/data/results; echo mine > ~/data/results/note'
run 74 mount 2
[[ $(cat /home/booker/data/results/note) == mine && $(cat "$path/file") == kept ]]
runuser -u booker -- bash -c 'rm -r ~/data; ln -s /etc ~/data'
run 74 mount 2
[[ ! -L /etc/results && ! -e /etc/results ]]
runuser -u booker -- rm /home/booker/data
# A script that swaps ~/data as fast as it can never gets a root-owned object or a link outside.
runuser -u booker -- bash -c 'while :; do mkdir -p ~/data; rm -rf ~/data; ln -s /etc ~/data; rm -f ~/data; done' 2>/dev/null &
racer=$!
for _ in $(seq 20); do rc=0; bash -c "$(cat "$script")" bash mount booker results "$serial" "$fs" 2 2>/dev/null || rc=$?; [[ $rc == 0 || $rc == 74 ]]; done
kill "$racer"; wait "$racer" 2>/dev/null || :
[[ ! -L /etc/results && ! -e /etc/results ]]
[[ ! $(find /home/booker -uid 0) ]]
rm -rf /home/booker/data
echo "ok hostile home directory"

# A link to a volume that is gone gives way to a new volume of that name.
runuser -u booker -- bash -c 'mkdir -p ~/data; ln -s /mnt/afterglow/booker/gone ~/data/results'
run 0 mount 2
[[ $(readlink "$link") == "$path" ]]
# A volume from an earlier release has no link; the worker adds it during a booking, and never over a file.
rm -r /home/booker/data
links() { bash -c "$(cat "$link_script")" bash booker; }
links; links
[[ $(readlink "$link") == "$path" && $(stat -c %U /home/booker/data "$link" | sort -u) == booker ]]
runuser -u booker -- bash -c 'rm ~/data/results; echo mine > ~/data/results'
links
[[ $(cat "$link") == mine && $(cat "$path/file") == kept ]]
rm "$link"; rmdir /home/booker/data; runuser -u booker -- ln -s /etc /home/booker/data
links
[[ ! -e /etc/results && ! -L /etc/results ]]
rm /home/booker/data
echo "ok links for a volume from an earlier release"
# A volume from before there were records of the fstab lines is still taken out.
rm -f /var/lib/afterglow-resident-access/*.fstab
run 0 cleanup 2
[[ ! -L $link && ! -e $path ]]
! grep -q afterglow /etc/fstab
echo ALL-OK
