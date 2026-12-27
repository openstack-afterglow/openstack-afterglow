#!/bin/bash
# Local opt-in test, run from the repository root: bash backend/tests/guest/reservation_rootless_docker.sh 24.04
# A privileged throwaway container with systemd as PID 1 runs the real bootstrap (timer), the real booking account
# script and a real SSH login: grant -> docker run -> revoke -> grant again. It does not cover NVIDIA hardware, the
# AppArmor userns restriction of a real Ubuntu 24.04 kernel, or the reboot of a server. Needs Docker and network.
set -euo pipefail
version=${1:?Pass Ubuntu 22.04 or 24.04}
python=${PYTHON:-$PWD/backend/.venv/bin/python}
name=tarsus-reservation-rootless-${version//./}-$$
home_volume=$name-home
label="agentos.test=AgentOS test: rootless Docker"
work=$(mktemp -d "${AGENTOS_SCRATCH:-${TMPDIR:-/tmp}}/rootless.XXXXXX")
cleanup() {
    docker rm -f -v "$name" >/dev/null 2>&1 || :
    docker volume rm "$home_volume" >/dev/null 2>&1 || :
    docker rmi -f "$name" >/dev/null 2>&1 || :
    rm -rf -- "$work"
}
trap cleanup EXIT

(cd backend && "$python" - "$work") <<'PY'
import sys
from pathlib import Path

from app.services import reservation_guest_tools as tools
from app.services.gpu_resident_access_guest import ACCESS_SCRIPT

Path(sys.argv[1], "bootstrap.sh").write_text(tools.bootstrap(), encoding="utf-8")
Path(sys.argv[1], "access.sh").write_text(ACCESS_SCRIPT, encoding="utf-8")
PY

# Stock noble images lag behind uidmap's matching shadow packages. Update the *fixture* only; the product installer
# must not upgrade installed packages.
cat > "$work/Dockerfile" <<EOF
FROM ubuntu:$version
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -yqq --no-install-recommends \\
    systemd systemd-sysv dbus dbus-user-session libpam-systemd openssh-server openssh-client sudo cron at procps \\
    python3 ca-certificates tzdata >/dev/null && \\
    if [ "$version" = 24.04 ]; then DEBIAN_FRONTEND=noninteractive apt-get install -yqq --only-upgrade login passwd >/dev/null; fi && \\
    ssh-keygen -A && mkdir /w && systemctl mask systemd-udevd.service systemd-udev-trigger.service getty.target console-getty.service
CMD ["/sbin/init"]
EOF
docker build -q -t "$name" --label "$label" "$work" >/dev/null
docker volume create --label "$label" "$home_volume" >/dev/null
docker run -d --name "$name" --hostname "$name" --label "$label" --privileged \
    --cgroupns private --tmpfs /run --tmpfs /run/lock -v "$home_volume:/home" -v "$work:/t:ro" "$name" >/dev/null
for ((i = 0; i < 90; i++)); do
    case $(docker exec "$name" systemctl is-system-running 2>/dev/null || :) in running | degraded) break ;; esac
    sleep 1
done

docker exec -i "$name" bash -s <<'GUEST'
set -euo pipefail
export LC_ALL=C
state=/var/lib/afterglow-management/guest-tools
access=$(cat /t/access.sh)
A=77badba3-a55d-4209-9055-e5ca55605a81
B=77badba3-a55d-4209-9055-e5ca55605a82
cd /w
fail() {
    echo "FAIL: $*"
    journalctl --no-pager -n 40 -u afterglow-reservation-tools.service || :
    journalctl --no-pager -n 40 _UID="$(id -u alice 2>/dev/null || echo 0)" || :
    exit 1
}
bash /t/bootstrap.sh
for ((i = 0; i < 420; i++)); do
    if grep -q '^docker_ready ' "$state/docker-status" 2>/dev/null; then break; fi
    sleep 1
done
echo "docker-status: $(cat "$state/docker-status")"
grep -q '^docker_ready ' "$state/docker-status" || fail 'the timer did not finish the Docker installation'

systemctl start ssh
ssh-keygen -q -t ed25519 -N '' -C '' -f /w/alice
options=(-F none -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR
    -o ConnectTimeout=5 -o IdentitiesOnly=yes -i /w/alice)
login() { ssh "${options[@]}" alice@127.0.0.1 "bash -lc $(printf '%q' "$1")" </dev/null; }
ready() { login 'for i in $(seq 60); do docker info >/dev/null 2>&1 && exit 0; sleep 1; done; docker info; exit 1'; }
grant() { bash -c "$access" bash grant alice "$1" 20990101000000Z '' '' < /w/alice.pub; }

grant "$A" >/dev/null || fail 'grant'
uid=$(id -u alice)
socket=/run/user/$uid/afterglow-docker/docker.sock
[[ -f /etc/afterglow-rootless/accounts/alice-$uid ]] || fail 'the account was not enrolled'
if id -nG alice | tr ' ' '\n' | grep -qx docker; then fail 'alice is in the docker group'; fi
ready || fail 'the rootless daemon did not start at login'
login 'docker info --format "{{json .SecurityOptions}}"' | grep -q rootless || fail 'the daemon is not rootless'
if login 'docker --host unix:///run/docker.sock info' >/dev/null 2>&1; then fail 'alice can use the rootful daemon'; fi
login 'docker run -d --restart=always --name tarsus-rootless-payload --label "agentos.test=AgentOS-test-rootless-Docker" alpine:3.22 sleep 3000' >/dev/null || fail 'run'
[[ $(login 'docker inspect -f "{{.State.Running}}" tarsus-rootless-payload') == true ]] || fail 'payload is not running'
login 'cat /proc/self/cgroup' | grep -q "user-$uid.slice" || fail 'the login is not in the user slice'
for pid in $(pgrep -f 'sleep 3000'); do
    grep -q "user-$uid.slice" "/proc/$pid/cgroup" || fail 'the container is outside the user slice'
done
[[ ! -e /var/lib/systemd/linger/alice ]] || fail 'linger is enabled'
echo 'ok   grant, rootless container in the user slice, no rootful access'

# The booking GPU limit is a device filter on user-<uid>.slice (set here the way the limit helper sets it, with two
# made-up device nodes). Even a --privileged rootless container must not get past it. "not permitted" is the filter;
# "No such device" means the filter let the call through and there is no driver behind the node.
mknod -m 666 /dev/nvidia0 c 195 0
mknod -m 666 /dev/nvidia1 c 195 1
systemctl set-property --runtime "user-$uid.slice" DevicePolicy=closed 'DeviceAllow=char-pts rw' \
    'DeviceAllow=/dev/char/10:200 rw' 'DeviceAllow=/dev/nvidia0 rw'
seen=$(login 'docker run --rm --name tarsus-rootless-device-check --label "agentos.test=AgentOS-test-rootless-Docker" --privileged -v /dev/nvidia0:/dev/booked -v /dev/nvidia1:/dev/other alpine:3.22 sh -c "cat /dev/booked; cat /dev/other; true" 2>&1') || fail "limited run: $seen"
echo "$seen" | grep -E 'booked.*(No such device|such device)' >/dev/null || fail "the booked device was not passed: $seen"
echo "$seen" | grep -E 'other.*not permitted' >/dev/null || fail "the other device was not refused: $seen"
systemctl set-property --runtime "user-$uid.slice" DevicePolicy=auto DeviceAllow=
# The fixture nodes have no driver and must not reach the real GPU cleanup audit.
rm -- /dev/nvidia0 /dev/nvidia1
echo 'ok   the slice device filter holds for a privileged rootless container'

report=$(bash -c "$access" bash revoke alice "$A" all </dev/null) || { echo "$report"; fail 'revoke'; }
echo "$report" | grep '^end ' || fail 'no end report'
echo "$report" | grep -q '"rootless":"stopped"' || fail 'rootless teardown not confirmed'
echo "$report" | grep -q '"clean":true' || fail 'end report is not clean'
if pgrep -u "$uid" >/dev/null || pgrep -f 'sleep 3000' >/dev/null; then fail 'processes survived the booking'; fi
if grep -q " $socket\$" /proc/net/unix; then fail 'the socket survived the booking'; fi
[[ ! -f /etc/afterglow-rootless/accounts/alice-$uid ]] || fail 'the enrollment survived'
echo 'ok   revoke stops daemon and containers and reports it'

grant "$B" >/dev/null || fail 'grant again'
ready || fail 'no daemon in the next booking'
login 'docker image inspect alpine:3.22' >/dev/null || fail 'the images of the user were lost'
echo "payload after the next grant: $(login 'docker inspect -f "{{.State.Running}}" tarsus-rootless-payload')"
bash -c "$access" bash revoke alice "$B" all </dev/null | grep -q '"rootless":"stopped"' || fail 'second revoke'
echo 'ok   the next booking keeps images in the home directory'
echo ALL-OK
GUEST
