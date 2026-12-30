#!/bin/bash
# One throwaway Ceph cluster (monitor, manager, one OSD) inside this container. Only tests source this file.
# Nothing leaves the container: the monitor listens on 127.0.0.1 and the data lives in /ceph.
set -euo pipefail
FSID=5f3c2f0e-7d1b-4c55-9a43-0c1d2e3f4a5b
POOL=volumes

ceph_start() { # size of the OSD in GiB
    mkdir -p /etc/ceph /ceph/{mon,mgr,osd} /var/run/ceph
    cat > /etc/ceph/ceph.conf <<EOF
[global]
fsid = $FSID
mon_initial_members = a
mon_host = [v2:127.0.0.1:3300,v1:127.0.0.1:6789]
public_addr = 127.0.0.1
cluster_addr = 127.0.0.1
osd_pool_default_size = 1
osd_pool_default_min_size = 1
osd_crush_chooseleaf_type = 0
mon_allow_pool_size_one = true
mon_warn_on_pool_no_redundancy = false
osd_memory_target = 2147483648
bluestore_block_size = $(( $1 * 1073741824 ))
mon_data = /ceph/mon
mgr_data = /ceph/mgr
osd_data = /ceph/osd
log_file = /ceph/\$name.log
EOF
    ceph-authtool --create-keyring /etc/ceph/ceph.client.admin.keyring --gen-key -n client.admin \
        --cap mon 'allow *' --cap osd 'allow *' --cap mgr 'allow *' >/dev/null
    ceph-authtool --create-keyring /ceph/mon.keyring --gen-key -n mon. --cap mon 'allow *' >/dev/null
    ceph-authtool /ceph/mon.keyring --import-keyring /etc/ceph/ceph.client.admin.keyring >/dev/null
    monmaptool --create --addv a '[v2:127.0.0.1:3300,v1:127.0.0.1:6789]' --fsid "$FSID" /ceph/monmap >/dev/null
    ceph-mon --mkfs -i a --monmap /ceph/monmap --keyring /ceph/mon.keyring
    ceph-mon -i a
    ceph auth get-or-create mgr.x mon 'allow profile mgr' osd 'allow *' -o /ceph/mgr/keyring
    ceph-mgr -i x
    local uuid
    uuid=$(cat /proc/sys/kernel/random/uuid)
    ceph-authtool --create-keyring /ceph/osd/keyring --gen-key -n osd.0 >/dev/null
    printf '{"cephx_secret": "%s"}' "$(ceph-authtool -p -n osd.0 /ceph/osd/keyring)" | ceph osd new "$uuid" -i - >/dev/null
    ceph auth add osd.0 osd 'allow *' mon 'allow profile osd' mgr 'allow profile osd' -i /ceph/osd/keyring
    ceph-osd -i 0 --mkfs --osd-uuid "$uuid" 2>/dev/null
    ceph-osd -i 0
    ceph osd pool create "$POOL" 32 >/dev/null
    ceph osd pool application enable "$POOL" rbd >/dev/null
    timeout 120 bash -c 'until ceph pg stat | grep -q "32 active+clean\|33 active+clean"; do sleep 1; done'
    # What Nova gives QEMU, and the narrow account that Afterglow gets for fencing.
    ceph auth get-or-create client.nova mon 'profile rbd' osd "profile rbd pool=$POOL" -o /etc/ceph/ceph.client.nova.keyring
    ceph auth get-or-create client.afterglow-fence \
        mon 'allow r, allow command "osd blocklist" with blocklistop=add addr regex "^[^/]+/[1-9][0-9]*$"' \
        osd "profile rbd-read-only pool=$POOL" -o /etc/ceph/ceph.client.afterglow-fence.keyring
}
