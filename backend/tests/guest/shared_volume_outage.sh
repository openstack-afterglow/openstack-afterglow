#!/bin/bash
# Outages of more than 30 minutes on a volume shared by Ubuntu 22.04 and 24.04 machines; see shared_volume_outage.py.
#
#   shared_volume_outage.sh SCRIPTS prepare
#   shared_volume_outage.sh SCRIPTS storage|network|all-storage|window|late RELEASE RELEASE [RELEASE]
#
# SCRIPTS is a directory with script.sh and prepare.sh: SCRIPT and PREPARE of gpu_shared_volume_guest.py, for example
#   uv run python -c 'from app.services import gpu_shared_volume_guest as g; open("/tmp/s/script.sh", "w").write(g.SCRIPT); open("/tmp/s/prepare.sh", "w").write(g.PREPARE)'
#
# Needs Docker and a readable /dev/kvm; one run takes about 45 minutes and 5 GB of memory. The cluster file system runs
# only in the kernels of the virtual machines. The container gets no extra capability, no tap device and no bridge, so
# it neither loads a module on the host nor changes its network. It removes itself; CACHE keeps the prepared images.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd) scripts=$(cd "$1" && pwd) cache=${CACHE:-$HOME/.cache/tarsus-shared-volume}
shift
mkdir -p "$cache"
docker build -q -t tarsus-sharedvol-outage - >/dev/null <<'EOF'
FROM python:3.12-slim-bookworm
LABEL purpose=agentos-test
RUN apt-get update -q && apt-get install -y -q --no-install-recommends qemu-system-x86 qemu-utils openssh-client \
    genisoimage curl ca-certificates ocfs2-tools && rm -rf /var/lib/apt/lists/*
EOF
exec docker run --rm --name "tarsus-outage-$1-$$" --label purpose=agentos-test \
    --label description="Afterglow guest test of shared volume outages; removes itself" \
    --device /dev/kvm -e OUTAGE -e GUARD_LIMIT -v "$here":/guest:ro -v "$scripts":/scripts:ro -v "$cache":/cache \
    tarsus-sharedvol-outage bash -c 'mkdir /lab && cp /scripts/*.sh /lab/ && exec python -u /guest/shared_volume_outage.py "$@"' bash "$@"
