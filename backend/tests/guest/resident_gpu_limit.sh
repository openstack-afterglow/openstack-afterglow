#!/bin/bash
# Runs the real booking account script against real SSH logins, with made-up GPUs. Root in a disposable container that
# has systemd as PID 1; see test_gpu_resident_limit_guest.py. $1 = the script, $2 = the part to run: setup, main, reboot.
# The numbers of the GPUs differ from their indices on purpose, and the nodes have no driver: "passed" means that the
# device policy let the call through and there was no device behind it.
set -uo pipefail
script=$(cat "$1")
failed=0
A=77badba3-a55d-4209-9055-e5ca55605a81
B=77badba3-a55d-4209-9055-e5ca55605a82
C=77badba3-a55d-4209-9055-e5ca55605a83
D=77badba3-a55d-4209-9055-e5ca55605a84
later=20990101000000Z
state=/var/lib/afterglow-resident-access
control=/run/systemd/system.control
cd /w || exit 1

check() { # name, command...
    local name=$1
    shift
    if "$@" >/w/log 2>&1; then echo "ok   $name"; else echo "FAIL $name"; sed 's/^/     | /' /w/log | tail -n 12; failed=1; fi
}
not() { ! "$@"; }
retry() { local i; for i in $(seq 60); do if "$@"; then return 0; fi; sleep 0.5; done; return 1; }
options=(-F none -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR
    -o ConnectTimeout=5 -o IdentitiesOnly=yes)
login() { local user=$1; shift; ssh "${options[@]}" -i "/w/$user" "$user@127.0.0.1" "$@" </dev/null; }
login_with() { local key=$1 user=$2; shift 2; ssh "${options[@]}" -i "/w/$key" "$user@127.0.0.1" "$@" </dev/null; }
manage() { ssh "${options[@]}" -i /w/manager agm_test@127.0.0.1 "$(printf '%q ' sudo -n /bin/bash -c "$script" bash "$@")"; }
grant() { manage grant "$1" "$2" "$later" "$3" "$3" < "/w/$1.pub"; }
grace() { manage grant "$1" "$2" "$later" "" none < "/w/$1.pub"; }
revoke() { manage revoke "$1" "$2" </dev/null; }
sync() { manage sync "$@" </dev/null; }
says() { local want=$1 got; shift; got=$("$@"); echo "exit $?: $got, wanted: $want"; [ "$got" = "$want" ]; }
devices='for d in "$@"; do e=$( { exec 3<>/dev/$d; } 2>&1 ) && r=open || case $e in *"not permitted"*) r=refused ;; *) r=passed ;; esac; printf "%s " $r; done; grep -o "user-[0-9]*.slice" /proc/self/cgroup || cat /proc/self/cgroup'
sees() { # user expected; GPUs 0 1 2, control, unified memory, modeset, render node of GPU 1, tun, a new pseudo terminal
    local want
    want="$2 user-$(id -u "$1").slice"
    says "$want" login "$1" LC_ALL=C bash /w/devices nvidia22 nvidia20 nvidia21 nvidiactl nvidia-uvm nvidia-modeset dri/renderD129 net/tun null
}
wrote() { retry test -s "$1"; echo "$1: $(cat "$1")"; [ "$(cat "$1")" = "$2" ]; }
no_trace() {
    ! find / -xdev \( -name '*gpu-limit*' -o -name '.afterglow*' -o -name '*.denied' -o -name '*.created' -o -name '*.gpu-state' \) \
        -not -path '/proc/*' -not -path '/w/*' | grep . && [ ! -e $control ] && [ ! -e /dev/afterglow-gpu-limit-test ] &&
        ! grep -x alice /etc/at.deny && [ ! -e /etc/cron.deny ]
}

uuid() { printf 'GPU-%08x-1111-2222-3333-%012x' "0x$1" "0x$1"; } # $1: PCI bus number of a made-up GPU

fake_driver() { # also after a restart; $1: address and number of each GPU, $2: number of nvidia-uvm or nothing
    local entry
    mountpoint -q /proc/driver || mount -t tmpfs tmpfs /proc/driver
    rm -rf /proc/driver/nvidia
    : > /w/smi
    : > /w/uuids
    for entry in $1; do
        local bus=${entry%=*}
        bus=${bus#*:}
        mkdir -p "/proc/driver/nvidia/gpus/${entry%=*}"
        printf 'Model: \t\t Test\nBus Location: \t %s\nDevice Minor: \t %s\nGPU Excluded:\t No\n' "${entry%=*}" "${entry#*=}" \
            > "/proc/driver/nvidia/gpus/${entry%=*}/information"
        [ -e "/dev/nvidia${entry#*=}" ] || mknod -m 666 "/dev/nvidia${entry#*=}" c 195 "${entry#*=}"
        echo "$(wc -l < /w/smi), $(uuid "${bus%%:*}"), [N/A]" >> /w/uuids
        echo "$(wc -l < /w/smi), 0000$(tr a-z A-Z <<< "${entry%=*}")" >> /w/smi
    done
    [ -e /dev/nvidiactl ] || mknod -m 666 /dev/nvidiactl c 195 255
    [ -e /dev/nvidia-modeset ] || mknod -m 666 /dev/nvidia-modeset c 195 254
    mkdir -p /dev/dri /dev/net /dev/nvidia-caps
    [ -e /dev/nvidia-caps/nvidia-cap1 ] || mknod -m 666 /dev/nvidia-caps/nvidia-cap1 c 511 1
    [ -e /dev/dri/renderD129 ] || mknod -m 666 /dev/dri/renderD129 c 226 129
    # As on a real server: a render node that an account outside of its group cannot open anyway.
    [ -e /dev/dri/renderD130 ] || mknod -m 600 /dev/dri/renderD130 c 226 130
    [ -e /dev/net/tun ] || mknod -m 666 /dev/net/tun c 10 200
    while mountpoint -q /proc/devices; do umount /proc/devices; done
    sed '/ nvidia/d;/ drm$/d' /proc/devices | sed '/^Character/a 195 nvidia\n195 nvidiactl\n226 drm\n511 nvidia-caps' > /w/devices.list
    rm -f /dev/nvidia-uvm
    if [ "$2" ]; then
        sed -i "/^Character/a $2 nvidia-uvm" /w/devices.list
        mknod -m 666 /dev/nvidia-uvm c "$2" 0
    fi
    mount --bind /w/devices.list /proc/devices
}
gpus='0000:01:00.0=22 0000:41:00.0=20 0000:81:00.0=21'

if [ "$2" = setup ]; then
    printf '127.0.0.1 %s\n' "$(hostname)" >> /etc/hosts
    printf '%s\n' "$devices" > /w/devices
    chmod 755 /w /w/devices
    cat > /usr/bin/nvidia-smi <<'SMI'
#!/bin/sh
[ ! -e /w/smi-broken ] || exit 9
case $1 in
--query-gpu=index,pci.bus_id) cat /w/smi ;;
--query-gpu=index,uuid,mig.mode.current) cat /w/uuids ;;
*) exit 2 ;;
esac
SMI
    chmod 755 /usr/bin/nvidia-smi
    for key in manager alice bob carol; do ssh-keygen -q -t ed25519 -N '' -C '' -f "/w/$key"; done
    useradd --create-home --shell /bin/bash agm_test
    echo 'agm_test ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/agm
    install -d -m 0700 -o agm_test /home/agm_test/.ssh
    install -m 0600 -o agm_test /w/manager.pub /home/agm_test/.ssh/authorized_keys
    exit 0
fi

if [ "$2" = main ]; then
    fake_driver "$gpus" 510
    # What a hook does to a container: its device is allowed in the kernel, but systemd cannot resolve it any more.
    mknod -m 666 /dev/gone c 195 77
    mknod -m 666 /w/gone c 195 77
    systemd-run --quiet --unit bystander -p DevicePolicy=closed -p 'DeviceAllow=/dev/gone rw' /bin/bash -c \
        'while :; do if message=$( { exec 3<>/w/gone; } 2>&1 ) || [[ $message != *"not permitted"* ]]; then echo "$SECONDS" > /w/alive; else touch /w/lost; fi; sleep 0.2; done'
    rm /dev/gone

    echo "# the check of a manager"
    check "leaves nothing" no_trace
    check "and no slice" bash -c '! find /run/systemd/system.control -type f | grep .'
    touch /w/smi-broken
    check "a driver that does not answer" says "check not_enforced driver -" manage check
    rm /w/smi-broken

    echo "# two bookings at the same time"
    check "grant GPU 1 to alice" says "limit alice $A enforced - -" grant alice "$A" 1
    check "grant GPUs 0 and 2 to bob" says "limit bob $B enforced - -" grant bob "$B" 0,2
    check "alice has only her GPU" sees alice "refused passed refused passed passed refused refused open open"
    check "bob has only his GPUs" sees bob "passed refused passed passed passed refused refused open open"
    check "grace will not replace a live compute grant" not grace alice "$A"
    check "a GPU-less grant can coexist with both allocations" says "limit carol $D enforced - -" grace carol "$D"
    check "grace refuses all GPU devices but allows a PTY and TUN" sees carol "refused refused refused refused refused refused refused open open"
    check "grace can copy data with SFTP" bash -c '
        printf "put /etc/hostname grace-copy\n" | sftp -q -b - -F none -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -i /w/carol carol@127.0.0.1
    '
    check "grace can read the copied file over SSH" login carol 'test -s grace-copy'
    check "a key can be added during grace" says "limit carol $D enforced - -" eval 'cat /w/carol.pub /w/bob.pub | manage grant carol "$D" "$later" "" none'
    check "and it works" login_with bob carol true
    check "the first one still does" login carol true
    check "it opens no GPU" sees carol "refused refused refused refused refused refused refused open open"
    check "a computation grant can follow grace" says "limit carol $D enforced - -" grant carol "$D" 1
    check "the reconnected session has only the assigned device" sees carol "refused passed refused passed passed refused refused open open"
    check "revoke carol" revoke carol "$D"
    echo 'carol ALL=(ALL) NOPASSWD: /usr/bin/true' > /etc/sudoers.d/carol
    check "a known bypass refuses grace" not grace carol "$D"
    check "no key login survives a failed grace grant" not login carol true
    rm /etc/sudoers.d/carol
    check "revoke the failed grace grant" revoke carol "$D"
    check "the variables name the booked GPU by UUID" says "$(uuid 41):$(uuid 41):PCI_BUS_ID" login alice 'echo $CUDA_VISIBLE_DEVICES:$NVIDIA_VISIBLE_DEVICES:$CUDA_DEVICE_ORDER'
    check "and both of them for bob" says "$(uuid 1),$(uuid 81)" login bob 'echo $CUDA_VISIBLE_DEVICES'
    check "the check accepts them" says "$(printf 'limit alice %s enforced - -\nlimit bob %s enforced - -' $A $B)" sync "active:alice:$A:1:1" "active:bob:$B:0,2:0,2"
    # What the earlier release wrote: under the limit CUDA finds no GPU with a host index.
    sed -i "s/$(uuid 41)/1/g" /etc/ssh/sshd_config.d/00-afterglow-resident-alice.conf
    systemctl reload ssh.service
    sleep 0.5
    login alice 'setsid -f sleep 7007 >/dev/null 2>&1'
    check "host indices are seen as stale" bash -c "$(declare -f manage sync); $(declare -p options script); sync active:alice:$A:1:1; [ \$? = 65 ]"
    check "and replaced by a new grant" says "limit alice $A enforced - -" grant alice "$A" 1
    check "with the UUID" says "$(uuid 41)" login alice 'echo $CUDA_VISIBLE_DEVICES'
    check "without an end of anything" pgrep -u alice -f 'sleep 7007'
    check "changing the variables does not help" bash -c "$(declare -f login); $(declare -p options); login alice 'CUDA_VISIBLE_DEVICES=0,1,2 LC_ALL=C bash /w/devices nvidia22 nvidia20 nvidia21' | grep -q '^refused passed refused '"
    check "alice cannot open the capabilities node" says "refused user-$(id -u alice).slice"         login alice LC_ALL=C bash /w/devices nvidia-caps/nvidia-cap1
    check "root is not limited by the booking's capabilities policy" bash -c         'LC_ALL=C bash /w/devices nvidia-caps/nvidia-cap1 | grep -q "^passed "'
    login alice 'setsid -f sleep 7003 >/dev/null 2>&1'
    later_extension=$(date -u -d '+3 hours' +%Y%m%d%H%M%SZ)
    check "extension rechecks the GPU limit" says "limit alice $A enforced - -"         manage extend alice "$A" "$later_extension" 1 < /w/alice.pub
    check "extension does not stop an unchanged booking" pgrep -u alice -f 'sleep 7003'
    check "an extended booking still limits new logins" sees alice "refused passed refused passed passed refused refused open open"
    check "root has every GPU" bash -c 'LC_ALL=C bash /w/devices nvidia22 nvidia20 nvidia21 | grep -q "^passed passed passed "'
    check "the management account too" says "passed passed passed user-$(id -u agm_test).slice" ssh "${options[@]}" -i /w/manager agm_test@127.0.0.1 LC_ALL=C bash /w/devices nvidia22 nvidia20 nvidia21
    check "sync agrees" says "$(printf 'limit alice %s enforced - -\nlimit bob %s enforced - -' $A $B)" sync "active:alice:$A" "active:bob:$B"
    before=$(find $control $state /etc/systemd/system -type f -printf '%p %T@\n' | grep -v 'gpu-state\|lock' | sort)
    check "repeating a grant" says "limit alice $A enforced - -" grant alice "$A" 1
    check "changes no file" test "$before" = "$(find $control $state /etc/systemd/system -type f -printf '%p %T@\n' | grep -v 'gpu-state\|lock' | sort)"

    echo "# everything the account can start"
    want="refused passed user-$(id -u alice).slice"
    cat > /w/run <<'EOF'
LC_ALL=C bash /w/devices nvidia22 nvidia20 > "/tmp/ran-$1.new" && mv -f "/tmp/ran-$1.new" "/tmp/ran-$1"
EOF
    for how in 'nohup bash /w/run nohup >/dev/null 2>&1 &' 'setsid -f bash /w/run setsid' \
        'tmux new-session -d "bash /w/run tmux"' 'script -qc "bash /w/run terminal" /dev/null' \
        'export XDG_RUNTIME_DIR=/run/user/$(id -u); systemd-run --user --quiet bash /w/run service' \
        'export XDG_RUNTIME_DIR=/run/user/$(id -u); systemd-run --user --quiet --scope bash /w/run scope' \
        'export XDG_RUNTIME_DIR=/run/user/$(id -u); systemd-run --user --quiet --on-active=1 bash /w/run timer' \
        'export XDG_RUNTIME_DIR=/run/user/$(id -u); systemd-run --user --quiet -p DevicePolicy=auto -p DeviceAllow="/dev/nvidia22 rw" bash /w/run own-policy'; do
        name=$(sed 's/.*\/w\/run \([a-z-]*\).*/\1/' <<< "$how")
        if login alice "$how" >/dev/null 2>&1 || [[ $name != own-policy ]]; then
            check "$name" wrote "/tmp/ran-$name" "$want"
        else
            check "user manager rejected its own device policy" test ! -e /tmp/ran-own-policy
        fi
    done
    loginctl enable-linger alice
    check "a lingering service without a login" bash -c 'login() { :; }; loginctl terminate-user alice; sleep 1; systemctl start user@$(id -u alice).service && systemctl show -p ControlGroup --value user@$(id -u alice).service | grep -q "^/user.slice/user-$(id -u alice).slice/"'
    printf 'get /dev/nvidia22 /tmp/x\n' > /w/batch
    check "sftp runs in the slice" bash -c "$(declare -p options); sftp ${options[*]@Q} -i /w/alice -b - alice@127.0.0.1 <<< '!pgrep -u alice -f sftp-server | xargs -I{} cat /proc/{}/cgroup > /w/sftp' && grep -q '/user-$(id -u alice).slice/' /w/sftp"
    check "crontab is refused" bash -c "$(declare -f login); $(declare -p options); login alice 'echo \"* * * * * true\" | crontab -' 2>&1 | grep 'not allowed'"
    check "at is refused" bash -c "$(declare -f login); $(declare -p options); login alice 'echo true | at now' 2>&1 | grep 'not have permission'"
    check "batch is refused" bash -c "$(declare -f login); $(declare -p options); login alice 'echo true | batch' 2>&1 | grep 'not have permission'"
    check "others keep cron and at" bash -c 'su agm_test -c "crontab -l; at -l" 2>&1 | grep -v "no crontab" | grep . && exit 1; true'
    check "nothing of the account runs outside" says "limit alice $A enforced - -" bash -c "$(declare -f manage sync login); $(declare -p options script); sync active:alice:$A active:bob:$B | grep alice"

    echo "# ways around the limit"
    setsid -f setpriv --reuid alice --regid alice --init-groups sleep 7001
    check "a program outside of the slice is reported" bash -c "$(declare -f manage sync); $(declare -p options script); sync active:alice:$A active:bob:$B | grep -x 'limit alice $A not_enforced outside -'"
    pkill -u alice -f 'sleep 7001'
    groupadd -f docker
    usermod -aG docker alice
    check "a group is reported" bash -c "$(declare -f manage sync); $(declare -p options script); sync active:alice:$A active:bob:$B | grep -x 'limit alice $A not_enforced bypass docker'"
    check "and not changed" bash -c 'id -nG alice | grep -w docker'
    gpasswd -d alice docker >/dev/null
    python=$(command -v python3 || :)
    if [ "$python" ]; then
        setsid -f python3 -c 'import os, socket, time; s = socket.socket(socket.AF_UNIX); s.bind("/run/docker.sock"); os.chmod("/run/docker.sock", 0o666); time.sleep(600)'
        retry test -S /run/docker.sock
        check "a socket of docker is reported" bash -c "$(declare -f manage sync); $(declare -p options script); sync active:alice:$A active:bob:$B | grep -x 'limit alice $A not_enforced bypass container_socket'"
        pkill -f 'docker.sock'
        rm -f /run/docker.sock
    fi
    check "and forgotten when it is gone" says "limit alice $A enforced - -" bash -c "$(declare -f manage sync); $(declare -p options script); sync active:alice:$A active:bob:$B | grep alice"
    echo 'carol ALL=(ALL) NOPASSWD: /usr/bin/true' > /etc/sudoers.d/carol
    check "a rule of sudo is reported" says "limit carol $D not_enforced bypass sudo" grant carol "$D" 0
    check "also later" says "limit carol $D not_enforced bypass sudo" bash -c "$(declare -f manage sync); $(declare -p options script); sync active:alice:$A active:bob:$B active:carol:$D | grep carol"
    rm /etc/sudoers.d/carol
    check "revoke carol" revoke carol "$D"

    echo "# the end of a booking"
    check "revoke alice" revoke alice "$A"
    check "bob keeps his limit" sees bob "passed refused passed passed passed refused refused open open"
    check "nothing of alice is left" bash -c "! find $control $state -name '*alice.*' -name '*gpu*' | grep . && [ ! -e $control/user-$(id -u alice).slice.d ] && ! grep -x alice /etc/cron.deny /etc/at.deny"
    check "bob is still refused by cron" grep -qx bob /etc/cron.deny
    check "the next booking of alice has another GPU" says "limit alice $C enforced - -" grant alice "$C" 2
    check "and only that" sees alice "refused refused passed passed passed refused refused open open"
    check "revoke alice" revoke alice "$C"
    check "all GPUs in one booking" says "limit alice $A enforced - -" grant alice "$A" 0,1,2
    check "are an explicit list" sees alice "passed passed passed passed passed refused refused open open"
    check "which does not hold what is no GPU of it" bash -c "grep -q 'DeviceAllow=/dev/char/195:22 rw' $control/user-$(id -u alice).slice.d/50-DeviceAllow.conf && ! grep -E '195:254|char-195|char-226|char-nvidia-modeset|char-\*' $control/user-$(id -u alice).slice.d/50-DeviceAllow.conf"
    check "revoke alice" revoke alice "$A"
    check "revoke bob" revoke bob "$B"
    check "the last booking leaves nothing" no_trace

    echo "# upgrading an active booking with no device limit setting"
    check "legacy grant without GPU limit argument" manage grant alice "$A" "$later" 1 < /w/alice.pub
    check "existing cron and at jobs" login alice 'echo "0 0 1 1 * true" | crontab -; echo true | at now + 1 day'
    check "existing linger" loginctl enable-linger alice
    login alice 'setsid -f sleep 7005 >/dev/null 2>&1'
    jobs=$(atq -q a | grep -w alice)
    check "an at job was queued" test -n "$jobs"
    check "sync with the new default" says "limit alice $A not_enforced disabled -" sync "active:alice:$A:off"
    check "existing program keeps running" pgrep -u alice -f 'sleep 7005'
    check "cron unchanged" says "0 0 1 1 * true" crontab -u alice -l
    check "at unchanged" test "$jobs" = "$(atq -q a | grep -w alice)"
    check "linger unchanged" test -f /var/lib/systemd/linger/alice
    check "no GPU policy files or deny entries written" no_trace
    check "legacy GPU access unchanged" sees alice "passed passed passed passed passed passed passed open open"
    check "close the legacy booking" revoke alice "$A"

    echo "# without support"
    touch /w/smi-broken
    check "a driver that does not answer cannot name a part of the GPUs" bash -c "$(declare -f manage grant); $(declare -p options script later); grant alice $A 1; [ \$? = 70 ]"
    check "so that booking stays closed" not login alice true
    check "revoke" revoke alice "$A"
    check "a booking of all of them opens" says "limit alice $A not_enforced driver -" manage grant alice "$A" "$later" "" 1 < /w/alice.pub
    check "the booking works as before" sees alice "passed passed passed passed passed passed passed open open"
    check "with cron" login alice 'echo "0 0 1 1 * true" | crontab -'
    rm /w/smi-broken
    login alice 'setsid -f sleep 7002 >/dev/null 2>&1'
    check "an active booking started before support is reconciled" says "limit alice $A enforced - -" sync "active:alice:$A:1"
    check "earlier processes are gone" not pgrep -u alice -f 'sleep 7002'
    check "legacy account only sees its booked GPU" sees alice "refused passed refused passed passed refused refused open open"
    login alice 'setsid -f sleep 7006 >/dev/null 2>&1'
    check "opt out" says "limit alice $A not_enforced disabled -" sync "active:alice:$A:off"
    check "opt out does not stop a program" pgrep -u alice -f 'sleep 7006'
    check "opt out removes policy files and deny entries" no_trace
    check "cron and at can be used again" login alice 'echo "0 0 1 1 * true" | crontab - && echo true | at now + 1 day'
    check "legacy access restored" sees alice "passed passed passed passed passed passed passed open open"
    check "revoke" revoke alice "$A"
    printf '0, 00000000:81:00.0\n1, 00000000:41:00.0\n' > /w/smi
    check "an unexpected order is not guessed" says "limit alice $A not_enforced mapping -" grant alice "$A" 1
    check "revoke" revoke alice "$A"
    fake_driver "$gpus" 510
    echo alice > /etc/cron.allow
    check "a list of cron users that has the account" says "limit alice $A not_enforced jobs -" grant alice "$A" 1
    login alice 'setsid -f sleep 7004 >/dev/null 2>&1'
    check "the regular check says the same" says "limit alice $A not_enforced jobs -" sync "active:alice:$A:1"
    check "and ends nothing of a booking that it cannot limit" pgrep -u alice -f 'sleep 7004'
    rm /etc/cron.allow
    check "revoke" revoke alice "$A"
    check "leaves nothing" no_trace

    echo "# interruptions"
    full=$script
    for step in map_gpus deny_jobs put set_limit verify_limit install_boot end_processes write_state usermod; do
        script="${full/$'\ncase $action in\n'/$'\n'"$step() { kill -KILL \$\$; }"$'\ncase $action in\n'}"
        check "a grant interrupted at $step" not grant alice "$A" 1
        check "gives no access" not login alice true
        script=$full
        check "is completed" says "limit alice $A enforced - -" grant alice "$A" 1
        check "with its limit" sees alice "refused passed refused passed passed refused refused open open"
        check "and taken back" revoke alice "$A"
        check "without a trace" no_trace
    done
    for step in free_slice allow_jobs remove_boot; do
        grant alice "$A" 1 >/dev/null
        script="${full/$'\ncase $action in\n'/$'\n'"$step() { kill -KILL \$\$; }"$'\ncase $action in\n'}"
        check "an end interrupted at $step" not revoke alice "$A"
        script=$full
        check "is completed" revoke alice "$A"
        check "without a trace" no_trace
    done

    echo "# while a program runs"
    grant alice "$A" 1 >/dev/null
    login alice 'setsid -f bash -c "exec 5<>/dev/null; while :; do LC_ALL=C bash /w/devices nvidia22 nvidia20 > /tmp/loop.new; mv /tmp/loop.new /tmp/loop; sleep 0.2; done" >/dev/null 2>&1'
    # The module of unified memory got another number: found by the regular check, applied without an end of anything.
    fake_driver "$gpus" 509
    check "sync asks for a new grant" bash -c "$(declare -f manage sync); $(declare -p options script); sync active:alice:$A; [ \$? = 65 ]"
    check "which is reapplied" says "limit alice $A enforced - -" grant alice "$A" 1
    check "with unified memory" sees alice "refused passed refused passed passed refused refused open open"
    check "previous process has stopped" not pgrep -u alice -f 'while :'

    check "a program that has nothing to do with it kept its device all the time" bash -c '[ ! -e /w/lost ] && a=$(cat /w/alive) && sleep 1.5 && [ "$(cat /w/alive)" != "$a" ]'
    check "sshd, cron and logind were not restarted" says "0 0 0" bash -c 'echo $(for u in ssh cron systemd-logind; do systemctl show -p NRestarts --value $u; done)'
    systemctl daemon-reload
    sleep 1
    check "control: a daemon-reload takes it away, so the script must never use one" test -e /w/lost
    check "the limit survives a daemon-reload of the administrator" sees alice "refused passed refused passed passed refused refused open open"
    systemctl stop bystander
    loginctl enable-linger alice
    echo "$failed" > /w/failed
fi

if [ "$2" = reboot ]; then
    failed=$(cat /w/failed)
    echo "# after a restart of the guest, before the driver"
    check "the service waits" retry systemctl --quiet is-active afterglow-gpu-limit.service
    check "the limit is there at once" test "$(systemctl show -p DevicePolicy --value "user-$(id -u alice).slice")" = closed
    check "no previous device minor is allowed before the driver" bash -c '
        mknod -m 666 /dev/nvidia20 c 195 20
        systemd-run --quiet --pipe --wait --collect --slice="user-$(id -u alice).slice" --uid=alice --             /bin/bash -c "LC_ALL=C bash /w/devices nvidia20 | grep -q ^refused"
    '
    # The booked GPU has another number now.
    fake_driver '0000:01:00.0=20 0000:41:00.0=22 0000:81:00.0=21' 508
    check "it ends when the driver is there" retry not systemctl --quiet is-active afterglow-gpu-limit.service
    check "alice has the same GPU under its new number" sees alice "passed refused refused passed passed refused refused open open"
    check "sync agrees" says "limit alice $A enforced - -" sync "active:alice:$A"
    check "revoke" revoke alice "$A"
    check "leaves nothing" no_trace
    check "the management of an empty guest" sync
    [ "$failed" = 0 ] && echo ALL-OK
fi
exit "$failed"
