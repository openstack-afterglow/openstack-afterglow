#!/bin/bash
# Outages of more than 30 minutes on a volume shared by Ubuntu 22.04 and 24.04 machines; see shared_volume_outage.py.
#
#   shared_volume_outage.sh SCRIPTS prepare
#   shared_volume_outage.sh SCRIPTS storage|network|all-storage|window|late|alone RELEASE RELEASE [RELEASE]
#
#   FENCING=off HOLD=0 ... late 24.04 22.04     the control: without protection this damages the volume
#   ... window|late 24.04 22.04                 Afterglow blocks the stalled client
#   FENCING=off ... alone 24.04 22.04           Afterglow is away; the guards of the machines must hold
#
# Machine 2 is the one that stalls. Keep 22.04 there: its kernel (HZ=250) restarts itself after the others have recovered
# its journal, 24.04 (HZ=1000) before that, so only 22.04 shows the damage.
#
# SCRIPTS is a directory that this command, run in backend/, fills with the texts of gpu_shared_volume_guest.py:
#   PYTHONPATH=. uv run python tests/guest/shared_volume_scripts.py SCRIPTS
#
# Needs Docker and a readable /dev/kvm; one run takes about 45 minutes, 8 GB of memory and 15 GB of disk. The cluster file
# system runs only in the kernels of the virtual machines. Ceph runs in the container on 127.0.0.1 with its own keys and
# never talks to another cluster. The container gets no extra capability, no tap device and no bridge, so it neither loads
# a module on the host nor changes its network. It removes itself; CACHE keeps the prepared images.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd) scripts=$(cd "$1" && pwd) cache=${CACHE:-$HOME/.cache/tarsus-shared-volume}
services=$(cd "$here/../../app/services" && pwd)
shift
mkdir -p "$cache"
docker build -q -t tarsus-sharedfence:lab - >/dev/null <<'EOF'
FROM ubuntu:24.04
LABEL purpose=agentos-test
RUN apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends qemu-system-x86 \
    qemu-utils qemu-block-extra openssh-client genisoimage curl ca-certificates ocfs2-tools ceph-mon ceph-osd ceph-mgr \
    ceph-common python3 jq procps && rm -rf /var/lib/apt/lists/*
EOF
exec timeout --signal=TERM "${LIMIT:-7200}" docker run --rm --name "tarsus-outage-$1-$$" --label purpose=agentos-test \
    --label description="Afterglow guest test of shared volume outages; removes itself" \
    --device /dev/kvm -e OUTAGE -e GUARD_LIMIT -e FENCING -e HOLD -v "$here":/guest:ro -v "$scripts":/scripts:ro \
    -v "$services":/services:ro -v "$cache":/cache tarsus-sharedfence:lab bash -c '
        set -euo pipefail
        mkdir -p /lab /py/app/services && cp /scripts/* /lab/
        cp /services/ceph_rbd.py /services/gpu_shared_volume_fence.py /py/app/services/
        if [[ $1 != prepare ]]; then . /guest/ceph_lab.sh; ceph_start 14 >/lab/ceph.log 2>&1 || { tail /lab/ceph.log; exit 1; }; fi
        PYTHONPATH=/py exec python3 -u /guest/shared_volume_outage.py "$@"' bash "$@"
