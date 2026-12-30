#!/bin/bash
# The caps of a booking against a real rootless Docker of the booking account. Run from the repository root; needs Docker
# and network: bash backend/tests/guest/resident_resource_rootless.sh 24.04
# The engine comes from Docker's own rootless setup, not from the Afterglow bootstrap, so this also runs on a host with
# GPUs. Images and layers live in memory (tmpfs).
set -euo pipefail
version=${1:?Pass Ubuntu 22.04 or 24.04}
name=tarsus-resource-rootless-${version//./}-$$
label=purpose=agentos-test
python=${PYTHON:-$PWD/backend/.venv/bin/python}
work=$(mktemp -d)
cleanup() {
    docker rm -f -v "$name" >/dev/null 2>&1 || :
    docker rmi -f "$name" >/dev/null 2>&1 || :
    rm -rf -- "$work"
}
trap cleanup EXIT
(cd backend && "$python" -c 'from app.services.gpu_resident_access_guest import ACCESS_SCRIPT; print(ACCESS_SCRIPT, end="")') \
    > "$work/access.sh"
cat > "$work/Dockerfile" <<EOF
FROM ubuntu:$version
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -yqq --no-install-recommends \\
    systemd systemd-sysv dbus dbus-user-session libpam-systemd openssh-server openssh-client sudo cron procps uidmap \\
    slirp4netns iproute2 iptables ca-certificates curl python3 tzdata >/dev/null && \\
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/trusted.gpg.d/docker.asc && \\
    . /etc/os-release && \\
    echo "deb https://download.docker.com/linux/ubuntu \$VERSION_CODENAME stable" > /etc/apt/sources.list.d/docker.list && \\
    apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -yqq --no-install-recommends \\
    docker-ce docker-ce-cli containerd.io docker-ce-rootless-extras >/dev/null && ssh-keygen -A && mkdir /w && \\
    systemctl mask docker.service docker.socket containerd.service systemd-udevd.service getty.target console-getty.service
CMD ["/sbin/init"]
EOF
docker build -q -t "$name" --label "$label" "$work" >/dev/null
docker run -d --name "$name" --hostname "$name" --label "$label" --privileged --cgroupns private \
    --tmpfs /run --tmpfs /run/lock --tmpfs /home:size=4g,exec -v "$work:/t:ro" "$name" >/dev/null
for ((i = 0; i < 90; i++)); do
    case $(docker exec "$name" systemctl is-system-running 2>/dev/null || :) in running | degraded) break ;; esac
    sleep 1
done
docker exec -i "$name" bash -s <<'GUEST'
set -euo pipefail
export LC_ALL=C
cd /w
access=$(cat /t/access.sh)
A=77badba3-a55d-4209-9055-e5ca55605a81
fail() { echo "FAIL: $*"; exit 1; }
for key in alice manager; do ssh-keygen -q -t ed25519 -N '' -C '' -f "/w/$key"; done
useradd -m -s /bin/bash agm_test
install -d -m 0700 -o agm_test /home/agm_test/.ssh
install -m 0600 -o agm_test /w/manager.pub /home/agm_test/.ssh/authorized_keys
echo 'agm_test ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/agm
systemctl start ssh
options=(-F none -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR
    -o IdentitiesOnly=yes)
manage() { ssh "${options[@]}" -i /w/manager agm_test@127.0.0.1 "$(printf '%q ' sudo -n /bin/bash -c "$access" bash "$@")"; }
login() {
    ssh "${options[@]}" -i /w/alice alice@127.0.0.1 "export DOCKER_HOST=unix:///run/user/\$(id -u)/docker.sock; $1" </dev/null
}
caps() { manage grant alice "$A" 20990101000000Z '' off "$1" < /w/alice.pub | grep '^resources'; }

caps off >/dev/null || fail 'grant'
# A second login keeps the user manager and its daemon running, as an open session of the user does.
ssh "${options[@]}" -f -N -i /w/alice alice@127.0.0.1 </dev/null >/dev/null 2>&1
login 'dockerd-rootless-setuptool.sh install --skip-iptables' >/w/setup 2>&1 || {
    tail -n 5 /w/setup
    journalctl --no-pager -n 25 -o cat _UID="$(id -u alice)"
    fail 'rootless setup'
}
login 'for i in $(seq 60); do docker info >/dev/null 2>&1 && exit 0; sleep 1; done; exit 1' || {
    journalctl --no-pager -n 20 _UID="$(id -u alice)"
    fail 'no rootless daemon'
}
login 'docker info --format "{{json .SecurityOptions}} {{.CgroupDriver}}"'
uid=$(id -u alice)
group=/sys/fs/cgroup/user.slice/user-$uid.slice
values() { cat "$group"/{memory.max,memory.swap.max,pids.max}; }
before=$(values)
payload() {
    login 'docker rm -f payload >/dev/null 2>&1; docker run -d --name payload alpine:3.22 sleep 3000' >/dev/null || fail 'payload'
    pid=$(login 'docker inspect -f "{{.State.Pid}}" payload')
    grep "/user-$uid.slice/" "/proc/$pid/cgroup" || fail 'the container is outside of the slice'
}
payload
# Programs of somebody else on the same server.
ssh "${options[@]}" -i /w/manager agm_test@127.0.0.1 'setsid -f sleep 3001 >/dev/null 2>&1' </dev/null
bystander=$(pgrep -u agm_test -f 'sleep 3001') || fail 'no bystander'
alive() { [[ $(login 'docker inspect -f "{{.State.Pid}} {{.State.Running}}" payload') == "$pid true" ]]; }

cpus=$(getconf _NPROCESSORS_ONLN)
seen=$(caps "1/$cpus/100/1/900")
[[ $seen == "resources alice $A enforced - - 100 1024 900" ]] || fail "caps: $seen"
alive || fail 'the caps ended a container'
echo 'ok   caps while a container runs'

login 'docker run -d --rm --privileged --name cpu alpine:3.22 sh -c "for i in 1 2 3 4; do timeout 30 sh -c \"while :; do :; done\" & done; wait"' \
    >/dev/null || fail 'CPU container'
sleep 2
used() { awk '$1 == "usage_usec" { print $2 }' "$group/cpu.stat"; }
first=$(used)
sleep 5
percent=$((($(used) - first) / 50000))
login 'docker rm -f cpu' >/dev/null
echo "four busy loops in a privileged container got $percent% of one CPU"
(( percent > 50 && percent <= 115 )) || fail 'the CPU cap does not hold'

oom() { awk '$1 == "oom_kill" { print $2 }' "${1:-$group}/memory.events"; }
killed=$(oom)
# tail keeps the whole line in memory.
if login 'docker run --rm --privileged --memory 3g --name memory alpine:3.22 sh -c "set -o pipefail; head -c 1400m /dev/zero | tail | wc -c"'; then
    fail 'a container got more memory than the booking has'
fi
(( $(oom) > killed )) || fail 'nothing was ended for its memory'
# While the first program still gives its memory back, the kernel may end the next largest one of the same booking.
# That can be the daemon, and its containers with it. systemd starts the daemon again. Nobody else may notice.
[[ $(oom /sys/fs/cgroup/user.slice) == "$(oom)" ]] || fail 'the kernel ended something outside of the slice'
kill -0 "$bystander" || fail 'a program of somebody else was ended'
if login 'docker info >/dev/null 2>&1' && alive; then
    echo 'ok   memory cap; the daemon and the other container go on'
else
    login 'for i in $(seq 60); do docker info >/dev/null 2>&1 && exit 0; sleep 1; done; exit 1' || fail 'the daemon did not come back'
    payload
    echo 'ok   memory cap; the kernel ended the daemon of the booking too, and it came back'
fi

for parent in / /system.slice system.slice; do
    found=$(login "docker run -d --privileged --cgroupns host --cgroup-parent $parent --name parent alpine:3.22 sleep 60 >/dev/null 2>&1 &&
        docker inspect -f '{{.State.Pid}}' parent") || found=''
    if [[ $found =~ ^[1-9][0-9]*$ ]]; then
        grep -q "/user-$uid.slice/" "/proc/$found/cgroup" || fail "--cgroup-parent $parent: $(cat "/proc/$found/cgroup")"
        echo "ok   --cgroup-parent $parent stays inside"
    else
        echo "ok   --cgroup-parent $parent does not start"
    fi
    login 'docker rm -f parent' >/dev/null 2>&1 || :
done

seen=$(caps off)
[[ $seen == "resources alice $A not_enforced disabled - - - -" && $(values) == "$before" ]] || fail "off: $seen"
alive || fail 'turning off ended a container'
caps "1/$cpus/100/1/900" >/dev/null
manage revoke alice "$A" '' </dev/null >/w/report || { cat /w/report; fail 'revoke'; }
if pgrep -u alice >/dev/null || [[ -d /proc/$pid ]]; then fail 'processes remain'; fi
if find /etc /run /var/lib \( -name '*afterglow-resources*' -o -name '*.resources' -o -name '50-MemoryMax.conf' \) | grep .; then
    fail 'files remain'
fi
kill -0 "$bystander" || fail 'a program of somebody else was ended'
echo 'ok   taken back at the end'
echo ALL-OK
GUEST
