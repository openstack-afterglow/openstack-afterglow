#!/bin/bash
# Called only by root, with the resident access lock held (or during cloud-init).
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
# With "ids" as the third argument only the missing subordinate ranges are added (existing login accounts) and each
# added range is printed, so that the caller can record it.
user=$1 uid=$2 mode=${3-}
[[ $user =~ ^[A-Za-z_][A-Za-z0-9_.-]{0,31}$ && $uid =~ ^[0-9]+$ && $uid -ge 1000 && $uid -lt 65534 ]]
[[ $(id -u -- "$user") == "$uid" ]]
dir=/etc/afterglow-rootless/accounts
[[ $mode == ids || ( -d $dir && ! -L $dir ) ]]
# Normally useradd already allocated both ranges; use the system allocator when it did not.
# libsubid's FILE backend is required for the fallback; do not override an administrator's NSS policy.
for kind in uid gid; do
    file=/etc/sub$kind
    if awk -F: -v u="$user" -v id="$uid" '($1==u || $1==id) && $3>=65536 {ok=1} END {exit !ok}' "$file"; then
        continue
    fi
    if grep -E '^subid:' /etc/nsswitch.conf | grep -qvE '^subid:[[:space:]]+files[[:space:]]*(#.*)?$'; then exit 1; fi
    # Select above the automatic useradd range, avoiding every existing mapping and local account ID.
    start=$(awk -v key="SUB_${kind^^}_MAX" '$1==key && $2~/^[0-9]+$/ {max=$2} END {print (max ? max : 600100000)+1}' /etc/login.defs)
    start=$(awk -F: -v start="$start" '($2+$3)>start {start=$2+$3} END {printf "%.0f\n",start}' "$file")
    max=$(getent "$([[ $kind == uid ]] && echo passwd || echo group)" | awk -F: '$3<2147483647 && $3>max {max=$3} END {printf "%.0f\n",max+1}')
    if (( max > start )); then start=$max; fi
    (( start + 65535 < 2147483647 ))
    usermod "--add-sub${kind}s" "$start-$((start + 65535))" -- "$user"
    if [[ $mode == ids ]]; then echo "sub$kind $start-$((start + 65535))"; fi
done
[[ $mode != ids ]] || exit 0
if [[ -e /var/lib/systemd/linger/$user ]]; then loginctl disable-linger "$user"; fi
# A booking account is never also an existing-user enrollment (a reused name and UID).
rm -f -- "/etc/afterglow-rootless/users/$user-$uid"
install -m 0644 /dev/null "$dir/$user-$uid"
