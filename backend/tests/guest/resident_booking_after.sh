#!/bin/bash
# The end of a booking whose SSH stays open, with programs that really hold a device. Root in a disposable container that
# has systemd as PID 1; see test_gpu_booking_after_guest.py. $1 = the account script, $2 = setup, main or reboot.
# There is no NVIDIA driver here: /dev/nvidia22 is the FUSE device under another name and /dev/nvidia20 the loop control
# device, because both can be opened. The stand-in that can be mapped is /dev/zero, and systemd never refuses that one,
# so it sits where the test of the deny policy does not look.
set -uo pipefail
script=$(cat "$1")
failed=0
A=77badba3-a55d-4209-9055-e5ca55605a81
B=77badba3-a55d-4209-9055-e5ca55605a82
C=77badba3-a55d-4209-9055-e5ca55605a83
D=77badba3-a55d-4209-9055-e5ca55605a84
E=77badba3-a55d-4209-9055-e5ca55605a85
later=20990101000000Z
until=$(date -ud '+20 min' +%Y%m%d%H%M%SZ)
state=/var/lib/afterglow-resident-access
cd /w || exit 1

check() { # name, command...
    local name=$1
    shift
    if "$@" >/w/log 2>&1; then echo "ok   $name"; else echo "FAIL $name"; sed 's/^/     | /' /w/log | tail -n 12; failed=1; fi
}
not() { ! "$@"; }
retry() { local i; for i in $(seq 60); do if "$@"; then return 0; fi; sleep 0.25; done; return 1; }
says() { local want=$1 got; shift; got=$("$@"); echo "exit $?: $got, wanted: $want"; [ "$got" = "$want" ]; }
exits() { local want=$1 got=0; shift; "$@" || got=$?; echo "exit $got, wanted $want"; [ "$got" = "$want" ]; }
options=(-F none -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR
    -o ConnectTimeout=5 -o IdentitiesOnly=yes)
login() { local user=$1; shift; ssh "${options[@]}" -i "/w/$user" "$user@127.0.0.1" "$@" </dev/null; }
manage() { ssh "${options[@]}" -i /w/manager agm_test@127.0.0.1 "$(printf '%q ' sudo -n /bin/bash -c "$script" bash "$@")"; }
grant() { manage grant "$1" "$2" "$later" "" off < "/w/$1.pub"; } # a manager may have switched the compute limit off
post() { manage post "$1" "$2" "$until" "$3" < "/w/$1.pub"; }
hold() { login "$1" "setsid -f python3 /w/hold.py $2 $3 >/dev/null 2>&1"; retry test -s "/tmp/held-$1-$2"; }
alive() { local pid; pid=$(cat "/tmp/held-$1-$2") && kill -0 "$pid" && ! grep -q '^State:.[ZX]' "/proc/$pid/status"; }
gone() { not alive "$@"; }
clean() { grep '"clean":true'; }

nodes() {
    mountpoint -q /proc/driver || mount -t tmpfs tmpfs /proc/driver
    local entry
    for entry in 0000:01:00.0=22 0000:41:00.0=20; do
        mkdir -p "/proc/driver/nvidia/gpus/${entry%=*}"
        printf 'Device Minor: \t %s\n' "${entry#*=}" > "/proc/driver/nvidia/gpus/${entry%=*}/information"
    done
    mkdir -p /dev/nvidia-caps-imex-channels
    rm -f /dev/nvidia22 /dev/nvidia20 /dev/nvidia-caps-imex-channels/channel0
    mknod -m 666 /dev/nvidia22 c 10 229
    mknod -m 666 /dev/nvidia20 c 10 237
    mknod -m 666 /dev/nvidia-caps-imex-channels/channel0 c 1 5
}

if [ "$2" = setup ]; then
    printf '127.0.0.1 %s\n' "$(hostname)" >> /etc/hosts
    chmod 755 /w
    install -m 0644 /t/hold.py /w/hold.py
    cat > /usr/bin/nvidia-smi <<'SMI'
#!/bin/sh
[ ! -e /w/smi-broken ] || exit 9
case "$*" in
*compute-apps*) ;;
*) printf '0, 00000000:01:00.0\n1, 00000000:41:00.0\n' ;;
esac
SMI
    chmod 755 /usr/bin/nvidia-smi
    for key in manager alice bob carol; do ssh-keygen -q -t ed25519 -N '' -C '' -f "/w/$key"; done
    useradd --create-home --shell /bin/bash agm_test
    useradd --create-home --shell /bin/bash dave
    echo 'agm_test ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/agm
    install -d -m 0700 -o agm_test /home/agm_test/.ssh
    install -m 0600 -o agm_test /w/manager.pub /home/agm_test/.ssh/authorized_keys
    exit 0
fi

nodes
if [ "$2" = main ]; then
    echo "# a booking in use"
    check "grant alice" grant alice "$A"
    check "grant bob" grant bob "$B"
    python3 /w/hold.py open /dev/nvidia22 root & # a system daemon such as nvidia-persistenced
    rootful=$!
    check "bob computes on his GPU" hold bob open /dev/nvidia20
    for how in open stubborn thread queued runner; do check "alice holds her GPU ($how)" hold alice $how /dev/nvidia22; done
    check "alice maps a GPU node and closes it ($(uname -r))" hold alice mapped /dev/nvidia-caps-imex-channels/channel0
    check "which is only visible as a mapping" bash -c '
        pid=$(cat /tmp/held-alice-mapped); ! ls -l /proc/$pid/fd | grep channel0 && grep channel0 /proc/$pid/maps'
    cat > /w/subuid.sh <<'SUB'
unshare -U sleep 600 &
pid=$!
for i in $(seq 50); do [ "$(readlink /proc/$pid/ns/user)" != "$(readlink /proc/$$/ns/user)" ] && break; sleep 0.1; done
IFS=: read -r _ first count < <(grep "^$(id -un):" /etc/subuid)
newuidmap $pid 0 "$(id -u)" 1 1 "$first" "$count" && newgidmap $pid 0 "$(id -g)" 1 1 "$(grep "^$(id -un):" /etc/subgid | cut -d: -f2)" "$count"
exec nsenter -t $pid -U -S 0 -G 0 setpriv --reuid=33 --regid=33 --clear-groups python3 /w/hold.py open /dev/nvidia22 alice-subuid
SUB
    chmod 644 /w/subuid.sh
    login alice 'setsid -f bash /w/subuid.sh >/tmp/subuid.log 2>&1'
    check "a program under a subordinate UID holds it too" bash -c "$(declare -f retry); retry test -s /tmp/held-alice-subuid-open || { cat /tmp/subuid.log; exit 1; }"
    check "its UID is not that of alice" bash -c '[ "$(stat -c %u /proc/$(cat /tmp/held-alice-subuid-open))" -ge 100000 ]'
    login alice 'setsid -f sleep 7001 >/dev/null 2>&1'
    check "alice works without a GPU too" hold alice idle none
    (for i in $(seq 300); do echo "line $i"; sleep 0.1; done) |
        ssh "${options[@]}" -i /w/alice alice@127.0.0.1 'cat > copied; echo done >> copied' &
    copy=$!
    sleep 1

    echo "# the booking ends, login goes on"
    began=$(date +%s%N)
    check "nothing of alice holds a GPU afterwards" says "limit alice $A enforced - -" post alice "$A" 0
    echo "     took $(( ($(date +%s%N) - began) / 1000000 )) ms"
    for how in open stubborn thread queued runner mapped; do check "the holder was ended ($how)" gone alice $how; done
    check "the holder under a subordinate UID was ended" gone alice-subuid open
    check "no descendant of the runner is left" not pgrep -f 'hold.py runner'
    check "a program without a GPU goes on" pgrep -u alice -f 'sleep 7001'
    check "also one of Python" alive alice idle
    check "bob goes on" alive bob open
    check "so does the program of root" kill -0 $rootful
    check "nothing stays paused" bash -c '! grep -l "frozen 1" /sys/fs/cgroup/user.slice/*/cgroup.events'
    check "alice can log in" login alice true
    check "and gets no GPU" bash -c "$(declare -f login); $(declare -p options); login alice 'LC_ALL=C; for n in 22 20; do cat /dev/nvidia\$n; done' 2>&1 | grep -c 'not permitted' | grep -x 2"
    check "the booked GPUs are no longer announced" says "::" login alice 'echo $CUDA_VISIBLE_DEVICES:$NVIDIA_VISIBLE_DEVICES:$CUDA_DEVICE_ORDER'
    check "SFTP works" bash -c "sftp -q -b - ${options[*]@Q} -i /w/alice alice@127.0.0.1 <<< 'put /etc/hostname after-copy'"
    check "the transfer that ran meanwhile" wait $copy
    check "is complete" bash -c "$(declare -f login); $(declare -p options); login alice 'cat copied' | wc -l | grep -x 301"
    check "the keys end with the window" grep -c "expiry-time=" /etc/ssh/afterglow-resident-keys/alice
    check "at the later time" grep -qx "$until" $state/alice.expires
    check "repeating it changes nothing" says "limit alice $A enforced - -" post alice "$A" 0
    check "the idle program still runs" alive alice idle
    check "compute access never comes back for this booking" not grant alice "$A"
    check "not by an extension either" exits 65 manage extend alice "$A" "$later" off < /w/alice.pub

    echo "# the next booking of the same GPU"
    check "carol starts while alice is logged in" grant carol "$C"
    check "carol computes on it" hold carol open /dev/nvidia22
    check "alice still cannot" bash -c "$(declare -f login); $(declare -p options); login alice 'LC_ALL=C cat /dev/nvidia22' 2>&1 | grep 'not permitted'"
    check "the regular check agrees" bash -c "$(declare -f manage); $(declare -p options script); manage sync post:alice:$A active:bob:$B:off active:carol:$C:off </dev/null | grep -x 'limit alice $A enforced - -'"
    check "and leaves alice logged in" login alice true

    echo "# the end of the window"
    check "the full cleanup does not ask about the GPU of carol" bash -c "$(declare -f manage clean); $(declare -p options script); manage revoke alice $A '' </dev/null | clean"
    check "nothing of alice runs" not pgrep -u alice
    check "alice cannot log in" not login alice true
    check "carol goes on" alive carol open
    check "bob goes on" alive bob open
    check "no trace is left" bash -c "! ls $state | grep -E 'alice\.(post|ending|gpu|reservation|expires)'"
    check "alice may book again" grant alice "$D"
    check "with GPUs" hold alice open /dev/nvidia20

    echo "# closed when it cannot be verified"
    touch /w/smi-broken
    check "the GPUs cannot be asked about" exits 69 post alice "$D" 1
    rm /w/smi-broken
    check "the account was closed at once" not login alice true
    check "its programs ended" not pgrep -u alice
    check "it is not opened by a retry of the grant" not grant alice "$D"
    check "the cleanup is confirmed" bash -c "$(declare -f manage clean); $(declare -p options script); manage revoke bob $B 1 </dev/null | clean && manage revoke alice $D 1 </dev/null | clean"
    check "grant again" grant alice "$D"
    setsid -f setpriv --reuid dave --regid dave --init-groups python3 /w/hold.py open /dev/nvidia20 dave
    check "another account uses the booked GPU" retry test -s /tmp/held-dave-open
    check "that is not handed on" exits 69 post alice "$D" 1
    check "and dave goes on" alive dave open
    pkill -u dave
    check "clean after dave stopped" bash -c "$(declare -f manage clean); $(declare -p options script); sleep 1; manage revoke alice $D 1 </dev/null | clean"
    check "grant again" grant alice "$D"
    setsid -f setpriv --reuid alice --regid alice --init-groups python3 /w/hold.py open /dev/nvidia20 alice-outside
    check "a program runs outside of the slice" retry test -s /tmp/held-alice-outside-open
    check "which refuses the window" exits 69 post alice "$D" 1
    check "and ends it" gone alice-outside open
    check "revoke" bash -c "$(declare -f manage clean); $(declare -p options script); manage revoke alice $D 1 </dev/null | clean"
    check "grant again" grant alice "$D"
    echo 'alice ALL=(ALL) NOPASSWD: /usr/bin/true' > /etc/sudoers.d/alice
    check "sudo refuses the window" exits 69 post alice "$D" 1
    rm /etc/sudoers.d/alice
    check "revoke" bash -c "$(declare -f manage clean); $(declare -p options script); manage revoke alice $D 1 </dev/null | clean"
    check "carol was never touched" alive carol open

    echo "# a window over a restart"
    check "grant" grant alice "$E"
    check "window" says "limit alice $E enforced - -" post alice "$E" 1
    exit $failed
fi

if [ "$2" = reboot ]; then
    echo "# after the restart"
    check "no GPU before anything is checked" bash -c "$(declare -f login); $(declare -p options); login alice 'LC_ALL=C cat /dev/nvidia22' 2>&1 | grep 'not permitted'"
    check "the check applies the policy again" bash -c "$(declare -f manage retry); $(declare -p options script); manage sync post:alice:$E held:carol:$C </dev/null | grep -x 'limit alice $E enforced - -'"
    check "login works" login alice true
    rm $state/alice.post
    check "an unclear window is closed" bash -c "$(declare -f manage); $(declare -p options script); ! manage sync post:alice:$E held:carol:$C </dev/null | grep enforced"
    check "for logins" not login alice true
    [ "$failed" = 0 ] && echo ALL-OK
    exit $failed
fi
