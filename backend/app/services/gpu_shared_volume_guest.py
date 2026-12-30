"""Guest side of shared volumes: an OCFS2 file system that several resident instances mount at once.

docs/adr/0002-shared-volume-file-system.md explains the choices and what the lab machines showed.
"""

import shlex
from pathlib import Path
from uuid import UUID, uuid5

from app.services import gpu_access, gpu_resident_capabilities, gpu_resident_ssh, gpu_shared_volume_guard
from app.services.gpu_shared_volume_fence import HOLD_AFTER, MAX_REPORT, Report, parse_report
from app.services.gpu_resident_volume_guest import FIND_DISK, HOME_LINK, LAUNCH

# 901 intervals of 2 s: a member restarts itself only after 30 minutes without storage or contact, and the others
# wait slightly longer before they recover its journal. That order needs the same value on every member.
THRESHOLD = 901
CLUSTER = "afterglow"
MAX_MEMBERS = 8
GUARD_SOURCE = Path(gpu_shared_volume_guard.__file__).read_text(encoding="utf-8")

# Whether the list of members and the firewall table are exactly what Afterglow writes. Releases before the records below
# /var/lib/afterglow-shared-volumes left no other evidence, and neither does an interruption before a record is saved.
# A name alone proves nothing: one more line or another order, and the file or table stays somebody else's.
OWNERSHIP = r"""written_by_us() { # path of a cluster.conf
    local line address='' number='' count=0 text=''
    [[ -f $1 && ! -L $1 && $(stat -c %u -- "$1") == 0 ]] || return 1
    while IFS= read -r line; do
        case $line in
            $'\tip_address = '*) address=${line#*= } ;;
            $'\tnumber = '*)
                number=${line#*= }
                [[ $address =~ ^[0-9.]{7,15}$ && $number =~ ^[0-9]{1,3}$ ]] || return 1
                text+=$(printf 'node:\n\tip_port = 7777\n\tip_address = %s\n\tnumber = %s\n\tname = n%s\n\tcluster = afterglow' "$address" "$number" "$number")$'\n\n'
                count=$((count + 1)) address=''
                ;;
        esac
    done < "$1"
    (( count > 0 )) || return 1
    text+=$(printf 'cluster:\n\tnode_count = %s\n\theartbeat_mode = local\n\tname = afterglow' "$count")$'\n'
    printf %s "$text" | cmp -s - "$1"
}
our_table() { # output of nft -s list table inet afterglow_shared
    local pattern='^table inet afterglow_shared \{[[:space:]]+chain input \{[[:space:]]+type filter hook input priority (filter - 10|-10); policy accept;([[:space:]]+tcp dport 7777 ip saddr (\{ )?[0-9., ]+( \})? accept)?[[:space:]]+tcp dport 7777 drop[[:space:]]+\}[[:space:]]+\}$'
    [[ $1 =~ $pattern ]]
}
"""

PREPARE = r"""set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
umask 022
kernel=$1 # "keep": only the running kernel. "replace": a newer one may be installed for the next boot.
exec 9>/run/afterglow-shared-volumes-prepare.lock
flock -n 9 || exit 78
command -v apt-get >/dev/null || exit 81
state=/var/lib/afterglow-shared-volumes
install -d -m 0700 -- "$state"
running=$(uname -r)
apt=(apt-get -y -q --no-install-recommends -o DPkg::Lock::Timeout=300 -o Dpkg::Options::=--force-confold)
has_module() { modinfo -k "$1" ocfs2 >/dev/null 2>&1 && modinfo -k "$1" ocfs2_stack_o2cb >/dev/null 2>&1; }
available() { [[ $(apt-cache policy "$1" 2>/dev/null | awk '/Candidate:/ {print $2}') =~ ^[0-9] ]]; }
if has_module "$running" && command -v mkfs.ocfs2 debugfs.ocfs2 setfacl nft dmsetup python3 >/dev/null; then
    rm -f -- "$state/boot"
    exit 0
fi
"${apt[@]}" update || exit 82
"${apt[@]}" install ocfs2-tools acl nftables kmod dmsetup python3-minimal || exit 82
if has_module "$running"; then exit 0; fi
if available "linux-modules-extra-$running"; then
    "${apt[@]}" install "linux-modules-extra-$running" || exit 82
    has_module "$running" || exit 84
    exit 0
fi
if [[ -f $state/boot && $(<"$state/boot") != "$(cat /proc/sys/kernel/random/boot_id)" ]]; then
    exit 86 # The machine restarted, but not with the kernel installed for it.
fi
[[ $kernel == replace ]] || exit 83
# The newest kernel of the same series and flavour whose extra modules can be installed.
series=${running%%-*} flavour=${running##*-}
target=
while read -r candidate; do
    if available "linux-modules-extra-$candidate"; then target=$candidate; fi
done < <(apt-cache --names-only search "^linux-modules-extra-$series-[0-9]+-$flavour\$" | awk '{print $1}' | sed 's/^linux-modules-extra-//' | sort -V)
[[ $target && $(printf '%s\n%s\n' "$running" "$target" | sort -V | tail -n 1) == "$target" ]] || exit 84
packages=("linux-image-$target" "linux-modules-extra-$target" "linux-headers-$target")
if modinfo -k "$running" nvidia >/dev/null 2>&1; then # Remains of a removed driver do not matter.
    while read -r package; do
        [[ $package ]] && packages+=("${package%"$running"}$target")
    done < <(dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' "linux-*nvidia*-$running" 2>/dev/null | awk '$1 == "ii" {print $2}')
fi
new=()
for package in "${packages[@]}" "linux-modules-$target"; do
    [[ $(dpkg-query -W -f '${db:Status-Abbrev}' "$package" 2>/dev/null) == ii* ]] || new+=("$package")
done
usable() { # The new kernel has the cluster file system and the very same GPU driver.
    has_module "$target" || return 1
    if modinfo -k "$running" nvidia >/dev/null 2>&1; then
        [[ $(modinfo -k "$running" -F version nvidia) == "$(modinfo -k "$target" -F version nvidia 2>/dev/null)" ]]
    fi
}
if ! "${apt[@]}" install "${packages[@]}" || ! usable; then
    # Never leave a kernel that would start without the GPU driver at the next boot.
    if (( ${#new[@]} )); then apt-get -y -q purge "${new[@]}" || :; fi
    usable || exit 85
fi
cat /proc/sys/kernel/random/boot_id > "$state/boot"
exit 80
"""

# Runs after the job above reported 80, only when the manager agreed to the restart.
REBOOT = r"""set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
[ "$(cat /var/lib/afterglow-shared-volumes/boot 2>/dev/null)" = "$(cat /proc/sys/kernel/random/boot_id)" ] || exit 0
if [ -n "$(findmnt -rn -t ocfs2)" ]; then exit 75; fi
systemd-run --quiet --collect --on-active=2 systemctl reboot
"""

# The guard of a mounted volume; see gpu_shared_volume_guard.py. Everything lives in /run: a restarted machine has neither
# a mount nor a guard. The unit starts again after a crash and is the last program that the kernel kills for memory.
GUARD = r"""guards=/run/afterglow-shared-volumes
start_guard() { # member
    local unit=afterglow-shared-guard-$1
    systemctl is-active --quiet "$unit" && return 0
    systemctl reset-failed "$unit" 2>/dev/null || :
    mapfile -d '' -t words < "$guards/$1.args"
    systemd-run --quiet --collect --unit "$unit" --property=Restart=always --property=RestartSec=1 \
        --property=StartLimitIntervalSec=0 --property=OOMScoreAdjust=-1000 --property=Nice=-10 \
        /usr/bin/python3 -I "$guards/$1.py" "${words[@]}"
}
"""

REPORT = (
    r"""set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077
member=$1 uuid=$2 path=$3 confirmed=$4
[[ $member =~ ^[a-f0-9-]{36}$ && $uuid =~ ^[a-f0-9-]{36}$ && $confirmed =~ ^[0-9a-f:,*-]{1,4096}$ ]]
"""
    + GUARD
    + r"""
# Only memory is read here: with the storage away this must still answer.
region=$(find /sys/kernel/config/cluster/afterglow/heartbeat -mindepth 1 -maxdepth 1 -type d -iname "${uuid//-/}" -print -quit 2>/dev/null || :)
if ! awk -v p="$path" '$5==p {found=1} END {exit !found}' /proc/self/mountinfo && [[ ! $region ]]; then
    echo '{"mounted": false}'
    exit 0
fi
guard=null
if [[ -f $guards/$member.args ]]; then
    printf %s "$confirmed" > "$guards/$member.confirmed.new"
    mv -fT -- "$guards/$member.confirmed.new" "$guards/$member.confirmed"
    if start_guard "$member" && [[ -s $guards/$member.json ]]; then guard=$(<"$guards/$member.json"); fi
fi
printf '{"mounted": true, "now": %s, "guard": %s}\n' "$(python3 -Ic 'import time; print(time.monotonic())')" "$guard"
"""
)

SCRIPT = (
    r"""set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077
action=$1 table=$2 self=$3 user=$4 member=$5 leaf=$6 serial=$7 uuid=$8 size=$9
confirmed=${10:--} hold=${11:-0} guard_source=${12:-}
[[ $action =~ ^(nodes|format|mount|unmount|status)$ && $self =~ ^[0-9]{1,3}$ ]]
[[ $table =~ ^[0-9]{1,9}:[0-9]{1,3}=[0-9.]{7,15}(,[0-9]{1,3}=[0-9.]{7,15})*$ ]]
generation=${table%%:*} table=${table#*:}
[[ ,$table == *",$self="* ]]
"""
    + f"cluster={CLUSTER} threshold={THRESHOLD} slots={MAX_MEMBERS}\n"
    + r"""root_dir() {
    [[ ! -L $1 && -d $1 && $(stat -c %u -- "$1") == 0 ]]
    local mode
    mode=$(stat -c %a -- "$1")
    (( (8#$mode & 0022) == 0 ))
}
root_dir /run
exec 9>/run/afterglow-resident-volumes.lock
flock -x 9
config=/sys/kernel/config/cluster
"""
    + OWNERSHIP
    + r"""
IFS=, read -r -a peers <<< "$table"

apply_nodes() {
    # A job that started late must not bring back an older list and drop a member that has joined since.
    local seen=/run/afterglow-shared-volumes.generation
    if [[ -f $seen ]] && (( $(<"$seen") > generation )); then exit 76; fi
    modinfo ocfs2 >/dev/null 2>&1 && command -v mkfs.ocfs2 debugfs.ocfs2 setfacl nft dmsetup python3 >/dev/null || exit 89
    modprobe -a configfs ocfs2_nodemanager ocfs2_stack_o2cb ocfs2 || exit 89
    mountpoint -q /sys/kernel/config || mount -t configfs configfs /sys/kernel/config
    [[ $(</sys/fs/ocfs2/cluster_stack) == o2cb ]] || echo o2cb > /sys/fs/ocfs2/cluster_stack
    # The kernel supports one cluster per machine. Never touch one that somebody else set up.
    local other
    other=$(find "$config" -mindepth 1 -maxdepth 1 -type d ! -name "$cluster" -print -quit)
    [[ ! $other ]] || exit 87
    # The kernel compares the whole list (number, address, port) with the other members and refuses a member whose
    # list differs, so nobody may write another address than the one it was given, not even its own.
    local allowed='' peer number address dir entry used='' stale=''
    if [[ $(findmnt -rn -t ocfs2) || -d $config/$cluster/heartbeat && \
        $(find "$config/$cluster/heartbeat" -mindepth 1 -maxdepth 1 -type d -print -quit) ]]; then used=1; fi
    for peer in "${peers[@]}"; do
        number=${peer%%=*} address=${peer#*=} entry=$config/$cluster/node/n$number
        if [[ $number == "$self" ]] &&
            ! ip -4 -o addr show | awk '{sub("/.*", "", $4); print $4}' | grep -xF -- "$address" >/dev/null; then
            [[ $used ]] || exit 92
            stale=1
        fi
        # An entry without its number was interrupted; the kernel does not know it yet.
        if [[ -d $entry && $(<"$entry/num") == "$number" && $(<"$entry/ipv4_address") != "$address" ]]; then stale=1; fi
    done
    # Entries may come and go while a volume is mounted here, but the address of a known member never changes.
    if [[ $used && $stale ]]; then exit 93; fi
    local ownership=/var/lib/afterglow-shared-volumes current='' conf=/etc/ocfs2/cluster.conf scratch
    [[ ! -L $ownership ]]
    install -d -m 0700 -- "$ownership"
    root_dir "$ownership"
    if current=$(nft -s list table inet afterglow_shared 2>/dev/null); then
        [[ -f $ownership/firewall && $current == "$(<"$ownership/firewall")" ]] || our_table "$current" || exit 87
    fi
    if [[ -e $conf || -L $conf ]]; then
        [[ ! -L $conf && -f $ownership/cluster.conf ]] && cmp -s "$conf" "$ownership/cluster.conf" ||
            written_by_us "$conf" || exit 87
    fi
    if [[ -d $config/$cluster ]]; then
        # A table that passed the check above is ours; it is made before the cluster.
        [[ -f $ownership/cluster-id && $(stat -c '%d:%i' "$config/$cluster") == "$(<"$ownership/cluster-id")" ]] ||
            written_by_us "$conf" || [[ $current ]] || exit 87
    fi
    # Open the port for the other members only, before anything listens on it.
    for peer in "${peers[@]}"; do
        if [[ ${peer%%=*} != "$self" ]]; then allowed+=${allowed:+, }${peer#*=}; fi
    done
    {
        echo 'table inet afterglow_shared'
        echo 'delete table inet afterglow_shared'
        echo 'table inet afterglow_shared { chain input { type filter hook input priority -10; policy accept;'
        if [[ $allowed ]]; then echo "tcp dport 7777 ip saddr { $allowed } accept"; fi
        echo 'tcp dport 7777 drop'
        printf '}\n}\n'
    } | nft -f -
    nft -s list table inet afterglow_shared > "$ownership/firewall"
    [[ -d $config/$cluster ]] || mkdir -- "$config/$cluster"
    stat -c '%d:%i' "$config/$cluster" > "$ownership/cluster-id"
    dir=$config/$cluster/heartbeat/dead_threshold
    [[ $(<"$dir") == "$threshold" ]] || echo "$threshold" > "$dir"
    [[ $(<"$dir") == "$threshold" ]] || exit 87
    [[ -d /etc/ocfs2 ]] || install -d -m 0755 /etc/ocfs2
    root_dir /etc/ocfs2
    scratch=$(mktemp /etc/ocfs2/.afterglow.XXXXXXXX)
    {
        for peer in "${peers[@]}"; do
            number=${peer%%=*} address=${peer#*=}
            printf 'node:\n\tip_port = 7777\n\tip_address = %s\n\tnumber = %s\n\tname = n%s\n\tcluster = %s\n\n' "$address" "$number" "$number" "$cluster"
        done
        printf 'cluster:\n\tnode_count = %s\n\theartbeat_mode = local\n\tname = %s\n' "${#peers[@]}" "$cluster"
    } > "$scratch"
    chmod 0644 "$scratch"
    mv -fT -- "$scratch" "$conf"
    cp -- "$conf" "$ownership/cluster.conf"
    for entry in "$config/$cluster/node"/*; do
        [[ -d $entry ]] || continue
        # An instance that was removed or has another address now. It has no mount, so nothing in the file system
        # refers to it. All of them go before anything is added, because an address can have moved to another number.
        if [[ ,$table, != *",$(<"$entry/num")=$(<"$entry/ipv4_address"),"* ]]; then rmdir -- "$entry"; fi
    done
    for peer in "${peers[@]}"; do
        number=${peer%%=*} address=${peer#*=} entry=$config/$cluster/node/n$number
        if [[ ! -d $entry ]]; then
            mkdir -- "$entry"
            # The kernel can look a node up by its number at once, so the number comes last.
            echo 7777 > "$entry/ipv4_port"
            echo "$address" > "$entry/ipv4_address"
            echo "$number" > "$entry/num"
        fi
        if [[ $number == "$self" && $(<"$entry/local") != 1 ]]; then echo 1 > "$entry/local"; fi
    done
    echo "$generation" > "$seen"
}
if [[ $action == nodes ]]; then
    apply_nodes
    exit 0
fi

[[ $serial =~ ^[a-f0-9-]{36}$ && $uuid =~ ^[a-f0-9-]{36}$ && $size =~ ^[0-9]+$ ]]
[[ $user =~ ^[a-z_][a-z0-9_-]{0,31}$ && $member =~ ^[a-f0-9-]{36}$ && $leaf =~ ^[a-z0-9][a-z0-9_-]{0,47}$ ]]
parent=/mnt/afterglow/$user
wrapper=$parent/shared-$member
path=$wrapper/$leaf
"""
    + HOME_LINK
    + FIND_DISK
    + GUARD
    + r"""
# The file system sits on a linear device over the disk, so that the guard can stop it without touching the disk.
name=afterglow-shared-$member
[[ $confirmed =~ ^[0-9a-f:,*-]{1,4096}$ && $hold =~ ^[0-9]{1,5}$ ]]
mounts=$(findmnt -rno MAJ:MIN,TARGET)
actual=$(awk -v p="$path" '$2==p {print $1}' <<<"$mounts")
if [[ $action == status ]]; then
    [[ $actual ]] || exit 70
    exit 0
fi
if [[ $action == unmount ]]; then
    root_dir /mnt
    if [[ $actual ]]; then
        # Plain unmount only. An open file keeps the volume mounted and the member in the cluster.
        if ! umount -- "$path"; then
            if findmnt -rn -M "$path" >/dev/null; then exit 75; fi
            exit 77
        fi
    fi
    systemctl stop "afterglow-shared-guard-$member" 2>/dev/null || :
    rm -f -- "$guards/$member".*
    if [[ -b /dev/mapper/$name ]]; then
        dmsetup resume "$name"
        dmsetup remove --retry "$name"
    fi
    if [[ -d $path && ! -L $path ]]; then rmdir -- "$path"; fi
    if [[ -d $wrapper && ! -L $wrapper ]]; then rmdir -- "$wrapper"; fi
    if id -u -- "$user" >/dev/null 2>&1; then home_link remove "$leaf" "$path" || :; fi
    exit 0
fi
if (( ${#disks[@]} == 0 )); then exit 76; fi
[[ ${#disks[@]} == 1 ]] || exit 77
for disk in "${!disks[@]}"; do [[ -b $disk ]]; done
dev=$(lsblk -dnro MAJ:MIN -- "$disk")
mapped=''
if [[ -b /dev/mapper/$name ]]; then mapped=$(lsblk -dnro MAJ:MIN -- "/dev/mapper/$name"); fi
[[ $dev =~ ^[0-9]+:[0-9]+$ && ( ! $actual || $actual == "$dev" || $actual == "$mapped" ) ]]
awk -v d="$dev" -v p="$path" '$1==d && $2!=p {exit 1}' <<<"$mounts" || exit 77
ours() { # The whole disk is the one file system that Afterglow made for this volume.
    local info
    info=$(blkid -p -o export -- "$disk") && grep -qx 'TYPE=ocfs2' <<<"$info" && grep -qx "UUID=$uuid" <<<"$info"
}

if [[ $action == format ]]; then
    if ours; then exit 0; fi # A repeated step finds the finished file system and formats nothing.
    [[ ! $actual && $(lsblk -nr -o TYPE -- "$disk") =~ ^(disk|loop)$ ]] || exit 79
    [[ $(blockdev --getsize64 "$disk") -eq $((size * 1073741824)) ]] || exit 79
    rc=0
    blkid -p -- "$disk" >/dev/null || rc=$?
    [[ $rc == 2 && ! $(wipefs --noheadings --output TYPE -- "$disk") ]] || exit 79
    # Contents without a signature are data too, for example an interrupted format. Read both ends
    # and 256 places between them; a new volume reads as zeros.
    blank() { cmp -s -n "$2" <(dd if="$disk" bs=1M skip="$1" count="$(( $2 / 1048576 ))" iflag=fullblock status=none) /dev/zero; }
    end=$((size * 1024))
    blank 0 $((64 * 1048576)) && blank $((end - 64)) $((64 * 1048576)) || exit 79
    for i in {1..255}; do blank $((end * i / 256)) 1048576 || exit 79; done
    apply_nodes
    mkfs.ocfs2 -q -N "$slots" -L afterglow -U "${uuid//-/}" --cluster-stack=o2cb --cluster-name="$cluster" -- "$disk" </dev/null
    sync
    ours
    exit 0
fi

[[ $action == mount ]]
ours || exit 79
uid=$(id -u -- "$user")
marker=/var/lib/afterglow-resident-access/$user.uid
[[ $uid =~ ^[0-9]+$ && $uid -ge 1000 && -f $marker && ! -L $marker && $(cat -- "$marker") == "$uid" ]]
apply_nodes
root_dir /mnt
for p in /mnt/afterglow "$parent"; do
    if [[ ! -e $p && ! -L $p ]]; then mkdir -m 0711 -- "$p"; fi
    root_dir "$p"
done
if [[ ! -e $wrapper && ! -L $wrapper ]]; then mkdir -m 0700 -- "$wrapper"; fi
root_dir "$wrapper"
if [[ ! $actual ]]; then
    if [[ ! -e $path && ! -L $path ]]; then mkdir -m 0755 -- "$path"; fi
    root_dir "$path"
    # The kernel silently ignores a node that it does not know. Mounting next to one would recover a journal
    # that is in use. Compare two readings of the on-disk heartbeat and refuse any unknown live node, and our own number.
    beats() { debugfs.ocfs2 -n -R hb -- "$disk" 2>/dev/null | awk '$1 ~ /^[0-9]+:$/ {print $2, $3, $4}'; }
    active=$(find "$config/$cluster/heartbeat" -mindepth 1 -maxdepth 1 -type d -iname "${uuid//-/}" -print -quit)
    if [[ ! $active ]]; then
        before=$(beats)
        sleep 5
        # Mounting recovers the journals of silent members at once. One that nobody confirmed may still write.
        while read -r number _ generation; do
            [[ $number && $number != "$self" && ! $generation =~ ^0*$ ]] || continue
            [[ ,$confirmed, == *",$number:${generation,,},"* || ,$confirmed, == *",$number:*,"* ]] || exit 95
        done < <(comm -12 <(sort <<<"$before") <(beats | sort))
        while read -r number _; do
            [[ $number ]] || continue
            [[ $number != "$self" && ,$table == *",$number="* ]] || exit 90
            # A member that writes the heartbeat but cannot talk to the others makes them wait and restarts itself
            # after half an hour. Find a closed port before the mount. The kernel closes this test connection.
            address=,$table address=${address#*",$number="} address=${address%%,*}
            timeout 5 /bin/bash -c ': < "/dev/tcp/$1/7777"' bash "$address" 2>/dev/null || exit 91
        done < <(comm -13 <(sort <<<"$before") <(beats | sort))
    fi
    note="afterglow-shared-volumes: mount $member $$-$RANDOM"
    echo "$note" > /dev/kmsg
    if [[ $mapped ]]; then dmsetup remove --retry "$name"; fi # Left by an interrupted mount.
    dmsetup create "$name" --table "0 $(blockdev --getsz "$disk") linear $disk 0"
    mapped=$(lsblk -dnro MAJ:MIN -- "/dev/mapper/$name")
    if ! mount -t ocfs2 -o nosuid,nodev,noatime,acl -- "/dev/mapper/$name" "$path"; then
        dmsetup remove --retry "$name" || :
        # Only the kernel knows why. Its messages stay on this machine; the exit status names the cause.
        messages=$(dmesg | sed "1,/$note/d")
        if grep -Eq 'node mismatch|registered in (joining|local) node' <<<"$messages"; then exit 94; fi
        if grep -Eq 'No connection established with node|Connect attempt to .* failed|bind failed with' <<<"$messages"; then exit 91; fi
        exit 32
    fi
fi
[[ $(findmnt -rn -M "$path" -o MAJ:MIN,FSTYPE) == "${mapped:-$dev} ocfs2" ]]
if [[ $mapped ]]; then # A volume that an earlier release mounted has no such device and stays without a guard.
    install -d -m 0700 -- "$guards"
    region=$(find "$config/$cluster/heartbeat" -mindepth 1 -maxdepth 1 -type d -iname "${uuid//-/}" -print -quit)
    printf %s "$confirmed" > "$guards/$member.confirmed"
    printf %s "$guard_source" > "$guards/$member.py"
    printf '%s\0' "$name" "$disk" "$region" "$self" "$hold" "$guards/$member.json" "$guards/$member.confirmed" > "$guards/$member.args"
    start_guard "$member" || :
    for _ in {1..20}; do [[ ! -s $guards/$member.json ]] || break; sleep 1; done
    if [[ ! -s $guards/$member.json ]]; then # Nobody uses the volume yet, so it can go again.
        systemctl stop "afterglow-shared-guard-$member" 2>/dev/null || :
        umount -- "$path" && rm -f -- "$guards/$member".* && dmsetup remove --retry "$name"
        exit 96
    fi
fi
# One person has a different UID on every member, and this file system has no idmapped mounts. The wrapper
# lets only the reservation user of this instance in; inside, new files are open to whoever got that far.
if [[ $(stat -c %u:%a -- "$path") == 0:755 ]]; then
    setfacl -m d:u::rwx,d:g::rwx,d:o::rwx -- "$path"
    chmod 0777 -- "$path"
fi
setfacl -b -m "u:$uid:--x" -- "$wrapper"
home_link add "$leaf" "$path" || exit 74
"""
)


def table(nodes) -> tuple[int, str]:
    """The members' list with a generation that only grows, so that an older list never replaces a newer one."""
    generation = sum(node.changes for node in nodes)
    # Every member gets exactly this text: a member whose list differs in one address cannot join (o2dlm).
    listed = sorted((node.number, node.address) for node in nodes if node.enrolled and not node.retired)
    return generation, f"{generation}:" + ",".join(f"{number}={address}" for number, address in listed)


async def _job(resident, job_id: str, revision: int | str, script: str, *args: str) -> int:
    command = ["sudo", "-n", "/bin/bash", "-c", LAUNCH, "bash", str(UUID(job_id)), str(revision)]
    command += ["/bin/bash", "-c", script, "bash", *args]
    return await gpu_resident_ssh.run_status(resident, resident.floating_ip, shlex.join(command))


async def prepare(resident, node, *, replace_kernel: bool) -> int:
    return await _job(resident, node.id, node.revision, PREPARE, "replace" if replace_kernel else "keep")


async def reboot(resident) -> int:
    can = gpu_resident_capabilities.capabilities(resident)
    if not (can["shared_volumes"] and can["reboot"]):
        return 75  # Like the script: not restarted.
    command = shlex.join(["sudo", "-n", "/bin/bash", "-c", REBOOT])
    return await gpu_resident_ssh.run_status(resident, resident.floating_ip, command)


async def apply_nodes(resident, node, nodes: str) -> int:
    # Its own job: a running preparation or mount must not hide the result.
    job, revision = str(uuid5(UUID(node.id), "nodes")), f"{nodes.split(':')[0]}-{node.revision}"
    return await _job(resident, job, revision, SCRIPT, "nodes", nodes, str(node.number), *[""] * 6)


async def report(resident, member, volume, confirmed: str) -> Report:
    """What the guard sees, and the confirmations for it. Never waits for a disk or for a running job."""
    command = gpu_resident_ssh.root_script(
        REPORT, str(UUID(member.id)), str(UUID(volume.id)), member.mount_path, confirmed
    )
    status, output = await gpu_resident_ssh.run_output(
        resident, resident.floating_ip, command, stdin="", limit=MAX_REPORT
    )
    if status:
        raise gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
    return parse_report(output)


async def run(
    resident, node, nodes: str, member, volume, action: str, *, check: str = "", confirmed: str = "-"
) -> int:
    if gpu_access.is_protected_linux_username(member.access_user) or member.access_user == resident.ssh_user:
        raise gpu_resident_ssh.ManagementSshError(gpu_resident_ssh.UNAVAILABLE)
    return await _job(
        resident,
        str(uuid5(UUID(member.id), "status")) if check else member.id,
        check or member.revision,
        SCRIPT,
        action,
        nodes,
        str(node.number),
        member.access_user,
        member.id,
        volume.name,
        str(UUID(volume.volume_id)),
        str(UUID(volume.id)),
        str(volume.size_gb),
        *((confirmed, str(HOLD_AFTER), GUARD_SOURCE) if action == "mount" else ()),
    )
