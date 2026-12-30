#!/bin/bash
# Local opt-in test, run from the repository root: bash backend/tests/guest/reservation_rootless_docker.sh 24.04
# With a second argument "docker.io" the guest already runs Ubuntu's docker.io with a container, has its own Docker and
# NVIDIA apt entries (other Signed-By paths), one unreachable repository, a record left by the previous installer and a
# fake nvidia-smi; the GPU part then uses the real toolkit package and a fake CDI generator.
# A privileged throwaway container with systemd as PID 1 runs the real bootstrap (timer), the real booking account
# script and a real SSH login: grant -> docker run -> revoke -> grant again. Accounts that existed before (in the
# docker.io case with a running rootful container) and one created later get the opt-in "rootless" context. It does not cover NVIDIA hardware, the
# AppArmor userns restriction of a real Ubuntu 24.04 kernel, or the reboot of a server. Needs Docker and network.
set -euo pipefail
version=${1:?Pass Ubuntu 22.04 or 24.04}
case_name=${2:-stock}
[[ $case_name == stock || $case_name == docker.io ]]
extra=''
[[ $case_name == stock ]] || extra='docker.io curl gnupg'
python=${PYTHON:-$PWD/backend/.venv/bin/python}
name=tarsus-reservation-rootless-${version//./}-${case_name//./}-$$
home_volume=$name-home
docker_volume=$name-docker
containerd_volume=$name-containerd
label="agentos.test=AgentOS test: rootless Docker"
work=$(mktemp -d "${AGENTOS_SCRATCH:-${TMPDIR:-/tmp}}/rootless.XXXXXX")
cleanup() {
    docker rm -f -v "$name" >/dev/null 2>&1 || :
    docker volume rm "$home_volume" "$docker_volume" "$containerd_volume" >/dev/null 2>&1 || :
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
program = tools._SOURCE.with_name("reservation-rootless-withdraw.sh").read_text(encoding="utf-8")
Path(sys.argv[1], "withdraw.sh").write_text(program, encoding="utf-8")
PY

# Stock images can lag behind uidmap's matching shadow packages, exactly like real servers: leave them that way.
cat > "$work/Dockerfile" <<EOF
FROM ubuntu:$version
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -yqq --no-install-recommends \\
    systemd systemd-sysv dbus dbus-user-session libpam-systemd openssh-server openssh-client sudo cron at procps \\
    python3 ca-certificates tzdata $extra >/dev/null && \\
    ssh-keygen -A && mkdir /w && systemctl mask systemd-udevd.service systemd-udev-trigger.service getty.target console-getty.service
CMD ["/sbin/init"]
EOF
docker build -q -t "$name" --label "$label" "$work" >/dev/null
# AFTERGLOW_TEST_VOLUMES=tmpfs keeps images and layers off the disk of the test host.
options=()
[[ ${AFTERGLOW_TEST_VOLUMES-} != tmpfs ]] || options=(--opt type=tmpfs --opt device=tmpfs --opt o=size=6g)
for volume in "$home_volume" "$docker_volume" "$containerd_volume"; do
    docker volume create --label "$label" "${options[@]}" "$volume" >/dev/null
done
docker run -d --name "$name" --hostname "$name" --label "$label" --privileged \
    --cgroupns private --tmpfs /run --tmpfs /run/lock -v "$home_volume:/home" \
    -v "$docker_volume:/var/lib/docker" -v "$containerd_volume:/var/lib/containerd" -v "$work:/t:ro" "$name" >/dev/null
for ((i = 0; i < 90; i++)); do
    case $(docker exec "$name" systemctl is-system-running 2>/dev/null || :) in running | degraded) break ;; esac
    sleep 1
done

docker exec -i "$name" bash -s -- "$case_name" <<'GUEST'
set -euo pipefail
export LC_ALL=C
state=/var/lib/afterglow-management/guest-tools
access=$(cat /t/access.sh)
A=77badba3-a55d-4209-9055-e5ca55605a81
B=77badba3-a55d-4209-9055-e5ca55605a82
cd /w
case_name=$1
fail() {
    echo "FAIL: $*"
    journalctl --no-pager -n 40 -u afterglow-reservation-tools.service || :
    journalctl --no-pager -n 40 _UID="$(id -u alice 2>/dev/null || echo 0)" || :
    exit 1
}
wait_status() {
    for ((i = 0; i < 420; i++)); do
        if grep -q "^$1 " "$state/docker-status" 2>/dev/null; then break; fi
        sleep 1
    done
    echo "docker-status: $(cat "$state/docker-status")"
    grep -q "^$1 " "$state/docker-status" || fail "expected $1"
}
# Login accounts that are there before Afterglow: bob has subordinate ranges, dana has none; svc is not a login.
ssh-keygen -q -t ed25519 -N '' -C '' -f /w/bob
for user in bob dana; do
    useradd -m -s /bin/bash "$user"
    install -d -m 0700 -o "$user" -g "$user" "/home/$user/.ssh"
    install -m 0600 -o "$user" -g "$user" /w/bob.pub "/home/$user/.ssh/authorized_keys"
    usermod -p '*' "$user"
done
# carol has no ranges either and never uses it: what is added for her can be taken back completely.
useradd -m -s /bin/bash carol
sed -i '/^\(dana\|carol\):/d' /etc/subuid /etc/subgid
useradd -m -s /usr/sbin/nologin svc
systemctl start ssh
# dana stays logged in while Afterglow arrives.
ssh -F none -f -N -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o IdentitiesOnly=yes \
    -i /w/bob dana@127.0.0.1
# Shell defaults and logins of the existing users (a login itself may add files such as ~/.cache/motd.legal-displayed).
homes() { sha256sum /home/{bob,dana}/{.profile,.bashrc,.bash_logout,.ssh/authorized_keys} /etc/profile /etc/bash.bashrc /etc/environment; }
homes > /w/homes
cp /etc/subuid /w/subuid
cp /etc/subgid /w/subgid
if [[ $case_name == docker.io ]]; then
    . /etc/os-release
    arch=$(dpkg --print-architecture)
    install -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/site-docker.asc
    echo "deb [arch=$arch signed-by=/etc/apt/keyrings/site-docker.asc] https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" \
        > /etc/apt/sources.list.d/site-docker.list
    curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey -o /etc/apt/keyrings/site-nvidia.asc
    echo 'deb [signed-by=/etc/apt/keyrings/site-nvidia.asc] https://nvidia.github.io/libnvidia-container/stable/deb/$(ARCH) /' \
        > /etc/apt/sources.list.d/site-nvidia.list
    echo 'deb http://127.0.0.1:9 broken main' > /etc/apt/sources.list.d/site-broken.list
    printf '#!/bin/sh\necho "GPU 0: Test GPU"\n' > /usr/local/bin/nvidia-smi
    chmod 755 /usr/local/bin/nvidia-smi
    systemctl start docker
    usermod -aG docker bob
    runuser -u bob -- docker run -d --name tarsus-rootful --label "agentos.test=AgentOS-test-rootless-Docker" alpine:3.22 sleep 2900 >/dev/null
    rootful() {
        echo "$(systemctl show -p MainPID --value docker) $(docker inspect -f '{{.State.StartedAt}} {{.State.Running}}' tarsus-rootful)"
        dpkg-query -W -f='${Version}\n' docker.io
        sha256sum /etc/apt/sources.list.d/site-*.list
    }
    rootful > /w/rootful
    # What the previous release left behind on these servers.
    install -d -m 0700 "$state"
    echo 'docker_preserved 1 0' > "$state/docker-status"
    bash /t/bootstrap.sh
    # The real toolkit package installs; without a driver it cannot describe a GPU, so the host is not "ready".
    wait_status docker_gpu
    command -v nvidia-ctk >/dev/null || fail 'the toolkit was not installed'
    cat > /usr/local/sbin/nvidia-ctk <<'CTK'
#!/bin/sh
printf '%s\n' 'cdiVersion: "0.5.0"' 'kind: nvidia.com/gpu' 'devices:' '  - name: all' '    containerEdits:' \
    '      env: ["AFTERGLOW_TEST_GPU=1"]'
CTK
    chmod 755 /usr/local/sbin/nvidia-ctk
    sed -i 's/ [0-9]*$/ 0/' "$state/docker-status"
    wait_status docker_gpu_configured
    rootful | cmp - /w/rootful || fail 'the rootful engine, its container or the site repositories changed'
    apt-cache policy >/dev/null || fail 'apt sources conflict'
    ! compgen -G '/etc/apt/sources.list.d/afterglow-*' >/dev/null || fail 'a duplicate repository was added'
    echo 'ok   docker.io kept running; toolkit and rootless tools added'
else
    bash /t/bootstrap.sh
    wait_status docker_ready
fi
! getent passwd afterglow-check >/dev/null || fail 'the check account survived'
[[ -s $state/rootless-verified ]] || fail 'readiness was not verified with a user daemon'

as() { # user command: a real SSH login of an existing account
    ssh -F none -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR \
        -o IdentitiesOnly=yes -i /w/bob "$1@127.0.0.1" "bash -lc $(printf '%q' "$2")" </dev/null
}
enrolled() {
    for ((i = 0; i < 240; i++)); do
        compgen -G "/etc/afterglow-rootless/users/$1-*" >/dev/null && return 0
        sleep 1
    done
    fail "$1 was not enrolled"
}
ssh-keygen -q -t ed25519 -N '' -C '' -f /w/alice
options=(-F none -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR
    -o ConnectTimeout=5 -o IdentitiesOnly=yes -i /w/alice)
login() { ssh "${options[@]}" alice@127.0.0.1 "bash -lc $(printf '%q' "$1")" </dev/null; }
ready() { login 'for i in $(seq 60); do docker info >/dev/null 2>&1 && exit 0; sleep 1; done; docker info; exit 1'; }
grant() { bash -c "$access" bash grant alice "$1" 20990101000000Z '' '' < /w/alice.pub; }

enrolled bob
enrolled dana
enrolled carol
! compgen -G '/etc/afterglow-rootless/users/svc-*' >/dev/null || fail 'a non-login account was enrolled'
bob=$(id -u bob)
[[ ! -e /var/lib/systemd/linger/bob ]] || fail 'linger was enabled for bob'
if pgrep -u bob -f 'rootlesskit|dockerd' >/dev/null; then fail 'a daemon was started for bob'; fi
# Existing ranges stay byte for byte; the only additions are for dana, and nothing overlaps.
for kind in uid gid; do
    [[ -z $(comm -23 <(sort /w/sub$kind) <(sort /etc/sub$kind)) ]] || fail "an existing sub$kind range changed"
    awk -F: '{print $2, $2 + $3}' /etc/sub$kind | sort -n | awk '$1 < end {exit 1} {end = $2}' || fail "sub$kind overlaps"
    grep -q '^dana:' /etc/sub$kind || fail "no sub$kind range for dana"
    grep -q "^sub$kind " "$state"/users/dana-* || fail "the sub$kind range of dana was not recorded"
done
homes | cmp - /w/homes || fail 'files of existing users changed'
[[ $(as bob 'echo ${DOCKER_HOST:-unset} ${DOCKER_CONTEXT:-unset}; docker context show') == $'unset unset\ndefault' ]] ||
    fail 'the default docker of bob changed'
if [[ $case_name == docker.io ]]; then
    [[ $(as bob 'docker ps --format {{.Names}}') == tarsus-rootful ]] || fail 'bob lost sight of the rootful container'
fi
as bob 'docker context inspect rootless >/dev/null' || fail 'no rootless context'
as bob 'docker --context rootless info --format "{{json .SecurityOptions}}"' | grep -q rootless ||
    fail 'the socket did not start a rootless daemon on first use'
as bob 'docker --context rootless run --rm alpine:3.22 true' >/dev/null || fail 'bob cannot run'
if [[ $case_name == docker.io ]]; then
    as bob 'docker --context rootless run --rm --device nvidia.com/gpu=all alpine:3.22 env' |
        grep -q '^AFTERGLOW_TEST_GPU=1$' || fail 'no CDI device for an existing user'
    rootful | cmp - /w/rootful || fail 'the rootful engine or its container changed'
    [[ $(as bob 'docker ps --format {{.Names}}') == tarsus-rootful ]] || fail 'the default context moved'
fi
[[ ! -e /var/lib/systemd/linger/bob ]] || fail 'linger was enabled for bob'
# Without lingering the daemon ends with the last login, and the next first command starts it again.
for ((i = 0; i < 60; i++)); do pgrep -u bob -f 'rootlesskit|dockerd' >/dev/null || break; sleep 1; done
! pgrep -u bob -f 'rootlesskit|dockerd' >/dev/null || fail 'the daemon of bob outlived his sessions'
as bob 'docker --context rootless image inspect alpine:3.22 >/dev/null' || fail 'no daemon at the next login'
as dana 'docker --context rootless info --format "{{json .SecurityOptions}}"' | grep -q rootless ||
    fail 'a user who was logged in during the installation cannot use it without a step'
echo 'ok   existing users: opt-in rootless context, default docker untouched'

useradd -m -s /bin/bash erin
systemctl start afterglow-reservation-tools.service
enrolled erin
grep -q '^context created ' "$state"/users/erin-* || fail 'erin has no recorded context'
echo 'ok   an account created later is covered by the next run'

# Run the production grace grant over a managed SSH session so the real cgroup/PAM check runs.
useradd -m -s /bin/bash agm_test
usermod --lock --expiredate '' agm_test
ssh-keygen -q -t ed25519 -N '' -C '' -f /w/manager
install -d -m 0700 -o agm_test -g agm_test /home/agm_test/.ssh
install -m 0600 -o agm_test -g agm_test /w/manager.pub /home/agm_test/.ssh/authorized_keys
printf 'agm_test ALL=(root) NOPASSWD: /bin/bash\n' >/etc/sudoers.d/90-agentos-test
chmod 0440 /etc/sudoers.d/90-agentos-test
manage() {
    ssh "${options[@]:0:${#options[@]}-2}" -i /w/manager agm_test@127.0.0.1 \
        "$(printf '%q ' sudo -n /bin/bash -c "$access" bash "$@")"
}
mknod -m 666 /dev/nvidia0 c 195 0
mknod -m 666 /dev/nvidia1 c 195 1
if [[ $case_name == docker.io ]]; then
    # Apply a CDI mount of the same device node. CDI may expose a path, but it cannot grant permission to open it.
    cat >/etc/afterglow-rootless/cdi/agentos-grace.yaml <<'CDI'
cdiVersion: "0.5.0"
kind: afterglow.test/gpu
devices:
  - name: zero
    containerEdits:
      mounts:
        - hostPath: /dev/nvidia0
          containerPath: /dev/from-cdi
          options: [bind]
CDI
fi
pre_end=$(date -ud '+15 min' +%Y%m%d%H%M%SZ)
pre_result=$(manage grant alice "$A" "$pre_end" '' none </w/alice.pub) || fail "grace grant: $pre_result"
grep -Fqx "limit alice $A enforced - -" <<< "$pre_result" || fail "unverified grace: $pre_result"
ready || fail 'rootless daemon not ready in grace'
probe='cat /dev/first; cat /dev/second; true'
seen=$(login "docker run --rm --name tarsus-rootless-grace --label agentos.test=rootless-grace --privileged -v /dev/nvidia0:/dev/first -v /dev/nvidia1:/dev/second alpine:3.22 sh -c '$probe' 2>&1") || fail "grace rootless container: $seen"
grep -qE 'first.*not permitted' <<< "$seen" && grep -qE 'second.*not permitted' <<< "$seen" || fail "grace GPU access: $seen"
if [[ $case_name == docker.io ]]; then
    seen=$(login 'docker run --rm --name tarsus-rootless-grace-cdi --label agentos.test=rootless-grace --device afterglow.test/gpu=zero alpine:3.22 sh -c "cat /dev/from-cdi; true" 2>&1') || fail "grace CDI failed: $seen"
    grep -qE 'from-cdi.*not permitted' <<< "$seen" || fail "grace CDI GPU access: $seen"
fi
rm -- /dev/nvidia0 /dev/nvidia1
echo 'ok   grace grant blocks fake GPU devices in rootless containers'

grant "$A" >/dev/null || fail 'grant'
! compgen -G '/etc/afterglow-rootless/users/alice-*' >/dev/null || fail 'a booking account got the opt-in enrollment'
uid=$(id -u alice)
socket=/run/user/$uid/afterglow-docker/docker.sock
[[ -f /etc/afterglow-rootless/accounts/alice-$uid ]] || fail 'the account was not enrolled'
if id -nG alice | tr ' ' '\n' | grep -qx docker; then fail 'alice is in the docker group'; fi
ready || fail 'the rootless daemon did not start at login'
login 'docker info --format "{{json .SecurityOptions}}"' | grep -q rootless || fail 'the daemon is not rootless'
if [[ $case_name == docker.io ]]; then
    login 'docker run --rm --name tarsus-rootless-cdi --label "agentos.test=AgentOS-test-rootless-Docker" --device nvidia.com/gpu=all alpine:3.22 env' |
        grep -q '^AFTERGLOW_TEST_GPU=1$' || fail 'the CDI device is not usable'
    echo 'ok   CDI device in the user daemon'
fi
if login 'docker --host unix:///run/docker.sock info' >/dev/null 2>&1; then fail 'alice can use the rootful daemon'; fi
login 'docker run -d --restart=always --name tarsus-rootless-payload --label "agentos.test=AgentOS-test-rootless-Docker" alpine:3.22 sleep 3000' >/dev/null || fail 'run'
[[ $(login 'docker inspect -f "{{.State.Running}}" tarsus-rootless-payload') == true ]] || fail 'payload is not running'
login 'cat /proc/self/cgroup' | grep -q "user-$uid.slice" || fail 'the login is not in the user slice'
for pid in $(pgrep -f 'sleep 3000'); do
    grep -q "user-$uid.slice" "/proc/$pid/cgroup" || fail 'the container is outside the user slice'
done
[[ ! -e /var/lib/systemd/linger/alice ]] || fail 'linger is enabled'
echo 'ok   grant, rootless container in the user slice, no rootful access'

# The caps of the booking hold for the daemon and all containers together, whatever a container asks for itself.
cpus=$(getconf _NPROCESSORS_ONLN)
group=/sys/fs/cgroup/user.slice/user-$uid.slice
before=$(cat "$group"/{memory.max,pids.max})
caps() { manage grant alice "$A" 20990101000000Z '' off "$1" </w/alice.pub | grep '^resources'; }
seen=$(caps "1/$cpus/100/1/900") || fail "caps: $seen"
[[ $seen == "resources alice $A enforced - - 100 1024 900" ]] || fail "caps: $seen"
[[ $(login 'docker inspect -f "{{.State.Running}}" tarsus-rootless-payload') == true ]] || fail 'the caps ended a container'
run='docker run --label agentos.test=AgentOS-test-rootless-Docker'
login "$run -d --rm --privileged --cpus $cpus --name tarsus-rootless-cpu alpine:3.22 sh -c 'for i in 1 2 3 4; do timeout 20 sh -c \"while :; do :; done\" & done; wait'" >/dev/null || fail 'CPU container'
sleep 2
used() { awk '$1 == "usage_usec" { print $2 }' "$group/cpu.stat"; }
first=$(used); sleep 4; percent=$((($(used) - first) / 40000))
echo "rootless containers got $percent% of one CPU"
(( percent > 50 && percent <= 115 )) || fail 'the containers got past the CPU cap'
login 'docker rm -f tarsus-rootless-cpu' >/dev/null
# tail keeps the whole line in memory.
hog='head -c 1400m /dev/zero | tail | wc -c'
if login "$run --rm --privileged --memory 3g --name tarsus-rootless-memory alpine:3.22 sh -c 'set -o pipefail; $hog'"; then
    fail 'a container got more memory than the booking has'
fi
grep -q '^oom_kill [1-9]' "$group/memory.events" || fail 'nothing was ended for its memory'
for parent in / /system.slice; do
    path=$(login "$run --rm --privileged --cgroupns host --cgroup-parent $parent --name tarsus-rootless-parent alpine:3.22 cat /proc/self/cgroup" 2>&1) || :
    ! grep '^0::' <<< "$path" | grep -v "/user-$uid.slice/" | grep . || fail "a container with the parent $parent left the slice"
done
login 'docker info >/dev/null' || fail 'the daemon did not survive a container at the cap'
[[ $(login 'docker inspect -f "{{.State.Running}}" tarsus-rootless-payload') == true ]] || fail 'another container was ended'
seen=$(caps off)
[[ $seen == "resources alice $A not_enforced disabled - - - -" && $(cat "$group"/{memory.max,pids.max}) == "$before" ]] ||
    fail "caps off: $seen"
echo 'ok   CPU and memory caps hold for privileged rootless containers and can be taken back'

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
# A slice in use keeps its last rules when the policy is only taken back.
systemctl set-property --runtime "user-$uid.slice" DevicePolicy=auto DeviceAllow= 'DeviceAllow=char-* rwm' 'DeviceAllow=block-* rwm'
# The fixture nodes have no driver and must not reach the real GPU cleanup audit.
rm -- /dev/nvidia0 /dev/nvidia1
echo 'ok   the slice device filter holds for a privileged rootless container'

# The end of the booking with login going on. /dev/nvidia0 is the FUSE device here, because a program can really hold it.
mknod -m 666 /dev/nvidia0 c 10 229
printf '#!/bin/sh\ncase "$*" in *compute-apps*) ;; *index,pci*) echo "0, 00000000:01:00.0" ;; *) echo "GPU 0: Test GPU" ;; esac\n' \
    > /usr/bin/nvidia-smi  # The audit does not look in /usr/local.
chmod 755 /usr/bin/nvidia-smi
mkdir -p /w/driver/nvidia/gpus/0000:01:00.0
printf 'Device Minor: \t 0\n' > /w/driver/nvidia/gpus/0000:01:00.0/information
mount --bind /w/driver /proc/driver
run='docker run -d --restart=always --label agentos.test=AgentOS-test-rootless-Docker --name'
login "$run tarsus-gpu-busy -v /dev/nvidia0:/dev/renamed alpine:3.22 sh -c 'exec 3<>/dev/renamed; trap : TERM; while :; do sleep 1; done'" >/dev/null ||
    fail 'GPU container'
login "$run tarsus-gpu-idle -v /dev/nvidia0:/dev/nvidia0 alpine:3.22 sleep 3100" >/dev/null || fail 'idle GPU container'
sleep 2
busy=$(login 'docker inspect -f "{{.State.Pid}}" tarsus-gpu-busy')
ls -l "/proc/$busy/fd" | grep renamed >/dev/null || fail 'the container does not hold the device'
payload=$(login 'docker inspect -f "{{.State.Pid}}" tarsus-rootless-payload')
daemon=$(systemctl --user --machine=alice@.host show -p MainPID --value afterglow-docker 2>/dev/null || pgrep -u "$uid" -o rootlesskit)
seen=$(manage post alice "$A" "$(date -ud '+15 min' +%Y%m%d%H%M%SZ)" 0 </w/alice.pub) || fail "post: $? $seen"
grep -Fqx "limit alice $A enforced - -" <<< "$seen" || fail "unverified end: $seen"
sleep 3
[[ ! -d /proc/$busy ]] || fail 'the container that held the GPU goes on'
for name in tarsus-gpu-busy tarsus-gpu-idle; do
    [[ $(login "docker inspect -f '{{.State.Running}}' $name") == false ]] || fail "$name runs again"
done
[[ $(login 'docker inspect -f "{{.State.Pid}} {{.State.Running}}" tarsus-rootless-payload') == "$payload true" ]] ||
    fail 'the container without a GPU was ended'
[[ -d /proc/$daemon ]] || fail 'the daemon was ended'
seen=$(login 'docker run --rm --name tarsus-gpu-again --privileged -v /dev/nvidia0:/dev/again alpine:3.22 sh -c "cat /dev/again; true" 2>&1') ||
    fail "container after the end: $seen"
grep -q 'again.*not permitted' <<< "$seen" || fail "GPU access after the end: $seen"
echo 'ok   the end of a booking stops GPU containers only, and new ones get no GPU'
umount /proc/driver
rm -- /dev/nvidia0 /usr/bin/nvidia-smi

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
systemctl start afterglow-reservation-tools.service
! compgen -G '/etc/afterglow-rootless/users/alice-*' >/dev/null || fail 'a closed booking account was enrolled'

# Take-back: unused additions go away completely, what is in use stays and stays recorded.
cp /etc/subuid /w/enrolled-subuid
bash "$state/rootless-users.sh" remove erin
! compgen -G "$state/users/erin-*" >/dev/null || fail 'the record of erin stayed'
! compgen -G '/etc/afterglow-rootless/users/erin-*' >/dev/null || fail 'erin stayed enrolled'
[[ ! -e /home/erin/.docker/contexts/meta/$(printf rootless | sha256sum | cut -d' ' -f1) ]] || fail 'the context of erin stayed'
[[ ! -e /home/erin/.docker ]] || fail 'the empty configuration directory of erin stayed'
systemctl start afterglow-reservation-tools.service
! compgen -G '/etc/afterglow-rootless/users/erin-*' >/dev/null || fail 'a removed account was enrolled again'
# What a user put into the configuration directory afterwards keeps it.
as dana 'echo "{}" > ~/.docker/config.json'
withdraw=$(cat /t/withdraw.sh)
bash -c "$withdraw"
! compgen -G '/etc/afterglow-rootless/users/*' >/dev/null || fail 'withdraw left enrollments'
[[ ! -e /etc/systemd/user/afterglow-user-docker.socket && ! -L /etc/systemd/user/sockets.target.wants/afterglow-user-docker.socket ]] ||
    fail 'withdraw left the units'
for kind in uid gid; do
    [[ -z $(comm -23 <(sort /w/sub$kind) <(sort /etc/sub$kind)) ]] || fail "withdraw changed an existing sub$kind range"
done
grep -q '^carol:' /etc/subuid /etc/subgid && fail 'the unused range of carol stayed'
! compgen -G "$state/users/carol-*" >/dev/null || fail 'the record of carol stayed'
[[ ! -e /home/carol/.docker ]] || fail 'the empty configuration directory of carol stayed'
[[ -f /home/dana/.docker/config.json ]] || fail 'the own configuration of dana is gone'
grep -q '^dana:' /etc/subuid || fail 'the range under the rootless data of dana was taken away'
grep -q '^subuid ' "$state"/users/dana-* || fail 'the kept range of dana is no longer recorded'
grep -q '^subuid ' "$state"/users/bob-* 2>/dev/null && fail 'bob had a range of his own'
if [[ $case_name == docker.io ]]; then
    rootful | cmp - /w/rootful || fail 'the rootful engine or its container changed by withdraw'
    [[ $(as bob 'docker ps --format {{.Names}}') == tarsus-rootful ]] || fail 'bob lost the rootful container'
fi
echo 'ok   the additions can be taken back'
echo ALL-OK
GUEST
