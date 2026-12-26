#!/bin/bash
# Real virtual machines that share one volume through floating addresses; see shared_volume_cluster.py.
#
#   shared_volume_cluster.sh BACKEND [EARLIER_BACKEND]
#
# BACKEND is the backend directory to test. EARLIER_BACKEND (1.58.17) adds the move of its members to the new list.
# With RELEASE_ONLY=1 only the basic scenario runs, for example to see an earlier release fail; ENFORCE_RULES=0 leaves
# out the security group, so that its own defect does not hide the message of the kernel.
#
# Needs Docker, /dev/kvm and about 6 GB of memory. Everything is inside one container named tarsus-shared-volume-*:
# the machines, their bridge and the router with the floating addresses. It is removed at the end. CACHE keeps the
# cloud image and the prepared disk between runs.
set -euo pipefail
image=tarsus-sharedvol-lab
if [[ ${1:-} != inside ]]; then
    here=$(cd "$(dirname "$0")" && pwd) backend=$(cd "$1" && pwd)
    earlier=${2:+$(cd "$2" && pwd)} cache=${CACHE:-$HOME/.cache/tarsus-shared-volume}
    mkdir -p "$cache"
    docker build -q -t "$image" - >/dev/null <<'EOF'
FROM ghcr.io/astral-sh/uv:python3.12-bookworm
LABEL purpose=agentos-test
RUN apt-get update -q && apt-get install -y -q --no-install-recommends qemu-system-x86 qemu-utils iproute2 nftables \
    openssh-client genisoimage curl procps ocfs2-tools && rm -rf /var/lib/apt/lists/*
EOF
    exec docker run --rm --name "tarsus-shared-volume-$$" --label purpose=agentos-test \
        --label description="Afterglow guest test of shared volumes; removes itself" \
        --device /dev/kvm --device /dev/net/tun --cap-add NET_ADMIN --sysctl net.ipv4.ip_forward=1 \
        --sysctl net.ipv4.conf.all.send_redirects=0 --sysctl net.ipv4.conf.default.send_redirects=0 \
        -e RELEASE_ONLY -e ENFORCE_RULES -e AFTERGLOW_ALLOW_INSECURE=1 -e UV_PROJECT_ENVIRONMENT=/tmp/venv \
        -e PYTHONDONTWRITEBYTECODE=1 -v "$here":/guest:ro -v "$backend":/backend:ro -v "$backend/../services":/services:ro \
        ${earlier:+-v "$earlier":/earlier:ro} \
        -v "$cache":/cache "$image" bash /guest/shared_volume_cluster.sh inside
fi

export LAB=/lab
mkdir -p "$LAB"
cd "$LAB"
ssh-keygen -q -t ed25519 -N '' -f key
mkdir -p /tree/backend
cp -r /services /tree/
cp /backend/pyproject.toml /backend/uv.lock /tree/backend/
uv sync -q --frozen --extra dev --no-install-project --project /tree/backend
machine() { # number, disk, seed, network options...
    local number=$1 disk=$2 seed=$3
    shift 3
    qemu-system-x86_64 -name "tarsus-shared-volume-$number" -enable-kvm -cpu host -smp 2 -m 1536 -display none \
        -serial "file:$LAB/vm$number.log" -qmp "unix:$LAB/vm$number.qmp,server=on,wait=off" -device virtio-rng-pci \
        -drive "file=$disk,if=virtio,cache=unsafe" -drive "file=$seed,if=virtio,format=raw,readonly=on" "$@"
}
seed() { # name, user-data and network-config from the environment
    mkdir -p "seed-$1"
    printf 'instance-id: tarsus-%s-%s\nlocal-hostname: vm%s\n' "$1" "$RANDOM" "$1" > "seed-$1/meta-data"
    printf '%s\n' "$user_data" > "seed-$1/user-data"
    printf '%s\n' "$network_config" > "seed-$1/network-config"
    genisoimage -quiet -output "seed-$1.iso" -volid cidata -joliet -rock "seed-$1"/*
}

if [[ ! -f /cache/prepared.qcow2 ]]; then
    [[ -f /cache/noble.img ]] || curl -sSfL --retry 3 -o /cache/noble.img \
        https://cloud-images.ubuntu.com/minimal/releases/noble/release/ubuntu-24.04-minimal-cloudimg-amd64.img
    qemu-img create -q -f qcow2 -b /cache/noble.img -F qcow2 prepare.qcow2 8G
    # The packages of PREPARE in gpu_shared_volume_guest.py, for the newest kernel, which the next start uses.
    user_data='#cloud-config
package_update: true
packages: [ocfs2-tools, acl, nftables, kmod, python3, linux-image-virtual]
runcmd:
  - [bash, -c, "kernel=$(ls /lib/modules | sort -V | tail -n 1); apt-get install -y -q linux-modules-extra-$kernel && modinfo -k $kernel ocfs2 && touch /prepared; sync"]
power_state: {mode: poweroff, condition: true}'
    network_config='{version: 2, ethernets: {all: {match: {name: "en*"}, dhcp4: true}}}'
    seed 0
    timeout 900 bash -c "$(declare -f machine); LAB=$LAB machine 0 prepare.qcow2 seed-0.iso -nic user,model=virtio-net-pci" ||
        { tail -n 50 vm0.log; exit 1; }
    qemu-img convert -O qcow2 prepare.qcow2 /cache/prepared.new
    mv /cache/prepared.new /cache/prepared.qcow2
fi

# The tenant network and its router. Neutron does the same: a connection to a floating address goes to the router even
# inside one network, and arrives with the floating address of the sender.
ip link add tenant type bridge
ip addr add 192.168.0.1/24 dev tenant
ip link set tenant up
{
    echo 'table ip router {'
    echo 'map in { type ipv4_addr : ipv4_addr; elements = { 172.30.0.11 : 192.168.0.11, 172.30.0.12 : 192.168.0.12, 172.30.0.13 : 192.168.0.13 }; }'
    echo 'map out { type ipv4_addr : ipv4_addr; elements = { 192.168.0.11 : 172.30.0.11, 192.168.0.12 : 172.30.0.12, 192.168.0.13 : 172.30.0.13 }; }'
    echo 'chain pre { type nat hook prerouting priority dstnat; dnat to ip daddr map @in; }'
    echo 'chain post { type nat hook postrouting priority srcnat; ct status dnat snat to ip saddr map @out; }'
    echo '}'
} | nft -f -
for number in 1 2 3; do
    ip tuntap add "tap$number" mode tap
    ip link set "tap$number" master tenant up
done

scenario() { # backend, scenarios...; new machines and an empty journal unless KEEP is set
    local tree=$1 number
    shift
    if [[ ! ${KEEP:-} ]]; then
        pkill -f 'qemu-system-x86_64 -name tarsus' && sleep 2 || :
        rm -f cloud.json journal.sqlite shared.raw vm?.qcow2
        for number in 1 2 3; do
            qemu-img create -q -f qcow2 -b /cache/prepared.qcow2 -F qcow2 "vm$number.qcow2"
            user_data="#cloud-config
users: [{name: ubuntu, sudo: 'ALL=(ALL) NOPASSWD:ALL', shell: /bin/bash, ssh_authorized_keys: ['$(<key.pub)']}]"
            network_config="{version: 2, ethernets: {all: {match: {name: 'en*'}, addresses: [192.168.0.1$number/24], routes: [{to: default, via: 192.168.0.1}]}}}"
            seed "$number"
            machine "$number" "vm$number.qcow2" "seed-$number.iso" \
                -netdev "tap,id=n,ifname=tap$number,script=no,downscript=no" \
                -device "virtio-net-pci,netdev=n,mac=52:54:00:a5:5e:0$number" &
        done
        for number in 1 2 3; do
            for _ in $(seq 120); do
                if ssh -i key -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR \
                    -o ConnectTimeout=3 -o BatchMode=yes "ubuntu@192.168.0.1$number" \
                    'cloud-init status --wait >/dev/null; test -f /prepared' 2>/dev/null; then continue 2; fi
                sleep 2
            done
            echo "FAIL: machine $number did not start"; tail -n 40 "vm$number.log"; exit 1
        done
    fi
    PYTHONPATH=$tree /tmp/venv/bin/python /guest/shared_volume_cluster.py "$@"
}

if [[ ${RELEASE_ONLY:-} ]]; then
    scenario /backend cluster
    exit
fi
scenario /backend cluster one_way different_list check
if [[ -d /earlier ]]; then
    ENFORCE_RULES=0 scenario /earlier earlier
    KEEP=1 scenario /backend upgrade check
fi
echo ALL-SCENARIOS-OK
