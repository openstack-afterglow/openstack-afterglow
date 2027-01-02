#!/bin/bash
# Runs the real booking account script against real SSH logins and measures what the kernel lets a booking use. Root in a
# disposable container with systemd as PID 1; see test_gpu_resident_resource_guest.py. $1 = the script, $2 = setup, main
# or reboot. alice has caps; bob has a booking on the same server without them; carol is a person of the server.
set -uo pipefail
script=$(cat "$1")
failed=0
A=77badba3-a55d-4209-9055-e5ca55605a81
B=77badba3-a55d-4209-9055-e5ca55605a82
later=20990101000000Z
state=/var/lib/afterglow-resident-access
control=/run/systemd/system.control
cpus=$(getconf _NPROCESSORS_ONLN)
# One CPU, 1 GiB (the smallest cap) and 500 tasks, on any machine.
wanted=1/$cpus/100/1/500
capped="enforced - - 100 1024 500"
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
manage() { ssh "${options[@]}" -i /w/manager agm_test@127.0.0.1 "$(printf '%q ' sudo -n /bin/bash -c "$script" bash "$@")"; }
grant() { manage grant "$1" "$2" "$later" "" off "$3" < "/w/$1.pub" | grep '^resources'; }
sync() { manage sync "$@" </dev/null | grep '^resources'; }
sync_alice() { sync "active:alice:$A:off:all:$1"; }
revoke() { manage revoke "$1" "$2" "" </dev/null; }
says() { local want=$1 got; shift; got=$("$@"); echo "exit $?: $got, wanted: $want"; [ "$got" = "$want" ]; }
group() { echo "/sys/fs/cgroup/user.slice/user-$(id -u "$1").slice"; }
# Ubuntu 22.04 has no cpu.max in a slice until a slice next to it needs one.
values() { (cd "$(group "$1")" && echo $(cat cpu.max 2>/dev/null || echo max 100000) $(cat memory.max memory.swap.max pids.max)); }
usage() { awk '$1 == "usage_usec" { print $2 }' "$(group "$1")/cpu.stat"; }
no_trace() {
    ! find /etc /run /var/lib \( -name '*afterglow-resources*' -o -name '*.resources' -o -name '*.denied' -o -name '*.created' \) |
        grep . && ! find $control /etc/systemd/system -path '*user-*.slice.d*' 2>/dev/null | grep . && [ ! -e /etc/cron.deny ] &&
        ! grep -x alice /etc/at.deny
}
busy() { # user seconds; CPUs in percent that endless loops on every CPU really got
    local before after
    login "$1" "for i in \$(seq $((cpus + 2))); do timeout $(($2 + 2)) sh -c 'while :; do :; done' & done >/dev/null 2>&1; sleep 0.1" &
    sleep 1
    before=$(usage "$1")
    sleep "$2"
    after=$(usage "$1")
    wait $!
    echo $(((after - before) / ($2 * 10000)))
}
at_most() { local got; got=$("${@:2}"); echo "got $got, at most $1"; (( got > 0 && got <= $1 )); }
at_least() { local got; got=$("${@:2}"); echo "got $got, at least $1"; (( got >= $1 )); }
hold='import sys, time; block = bytearray(int(sys.argv[1]) << 20); print("held", flush=True); time.sleep(float(sys.argv[2]))'
holds() { login "$1" "python3 -c '$hold' $2 0" | grep -q held; }

if [ "$2" = setup ]; then
    printf '127.0.0.1 %s\n' "$(hostname)" >> /etc/hosts
    chmod 755 /w
    for key in manager alice bob carol; do ssh-keygen -q -t ed25519 -N '' -C '' -f "/w/$key"; done
    for user in agm_test:manager carol:carol; do
        key=${user#*:} user=${user%:*}
        useradd --create-home --shell /bin/bash "$user"
        install -d -m 0700 -o "$user" "/home/$user/.ssh"
        install -m 0600 -o "$user" "/w/$key.pub" "/home/$user/.ssh/authorized_keys"
    done
    echo 'agm_test ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/agm
    exit 0
fi

if [ "$2" = main ]; then
    login carol 'setsid -f sleep 7001 >/dev/null 2>&1'
    carol=$(pgrep -u carol -f 'sleep 7001')
    carol_values=$(values carol)
    check "off by default" says "resources alice $A not_enforced disabled - - - -" grant alice "$A" off
    check "off leaves nothing" no_trace
    check "a booking without the argument gets no answer" says "" grant alice "$A" ""
    login alice 'setsid -f sleep 7002 >/dev/null 2>&1'
    alice=$(pgrep -u alice -f 'sleep 7002')
    free_values=$(values alice)
    check "bob without caps" says "resources bob $B not_enforced disabled - - - -" grant bob "$B" off
    login bob 'setsid -f sleep 7003 >/dev/null 2>&1'
    bob=$(pgrep -u bob -f 'sleep 7003')

    echo "# caps for a booking that is already open"
    check "sync applies them" says "resources alice $A $capped" sync_alice "$wanted"
    check "the kernel has them" says "100000 100000 1073741824 0 500" values alice
    check "a new login has them" says "/user.slice/user-$(id -u alice).slice" login alice 'cut -d: -f3 /proc/self/cgroup | cut -d/ -f1-3'
    check "the program of alice goes on" kill -0 "$alice"
    check "a repeated check says the same" says "resources alice $A $capped" sync_alice "$wanted"
    check "so does a repeated grant" says "resources alice $A $capped" grant alice "$A" "$wanted"
    check "carol keeps her values" says "$carol_values" values carol
    check "bob keeps his values" says "$free_values" values bob

    echo "# what the kernel really allows"
    check "alice gets one CPU" at_most 115 busy alice 4
    if (( cpus > 2 )); then check "bob gets more" at_least 150 busy bob 4; fi
    check "900 MiB fit" holds alice 900
    check "1400 MiB do not" not holds alice 1400
    check "the kernel ended that program" bash -c "[ \"\$(awk '\$1 == \"oom_kill\" { print \$2 }' $(group alice)/memory.events)\" -ge 1 ]"
    check "nothing else of alice" kill -0 "$alice"
    check "bob holds 1400 MiB" holds bob 1400
    check "600 programs do not start" not login alice 'for i in $(seq 600); do sleep 5 & done 2>/dev/null; [ "$(jobs -p | wc -l)" -ge 600 ]'
    retry not pgrep -u alice -f 'sleep 5$'
    check "a user service is inside" bash -c "$(declare -f login); $(declare -p options); login alice 'systemd-run --user --pipe --quiet --wait cat /proc/self/cgroup' | grep -q /user-$(id -u alice).slice/user@"
    check "the caps cannot be raised" not login alice "echo max > $(group alice)/memory.max"
    check "a program cannot leave" not login alice 'echo $$ > /sys/fs/cgroup/cgroup.procs'
    check "nor through systemd" not login alice "systemctl --no-ask-password set-property --runtime user-$(id -u alice).slice MemoryMax=infinity"
    check "cron is refused" bash -c "$(declare -f login); $(declare -p options); login alice 'echo \"* * * * * true\" | crontab -' 2>&1 | grep 'not allowed'"
    check "carol may use cron" login carol 'echo "0 0 1 1 * true" | crontab -'

    echo "# another setting"
    check "is applied in place" says "resources alice $A enforced - - 200 1024 ${free_values##* }" sync_alice "2/$cpus/100/1/0"
    check "with the original number of tasks" says "200000 100000 1073741824 0 ${free_values##* }" values alice
    check "the program of alice goes on" kill -0 "$alice"
    check "off" says "resources alice $A not_enforced disabled - - - -" sync_alice off
    check "gives everything back" says "$free_values" values alice
    check "leaves nothing" no_trace
    check "cron can be used again" login alice 'echo "0 0 1 1 * true" | crontab -'
    check "a job that would run outside is reported" says "resources alice $A not_enforced jobs - 100 1024 500" sync_alice "$wanted"
    rm /var/spool/cron/crontabs/alice
    check "and no longer without it" says "resources alice $A $capped" sync_alice "$wanted"
    sync_alice off

    echo "# a booking that uses more than its share"
    login alice "setsid -f python3 -c '$hold' 1300 600 >/dev/null 2>&1"
    sleep 3
    holder=$(pgrep -u alice -f 'time.sleep')
    check "its memory is not capped now" says "resources alice $A not_enforced memory - 100 - 500" sync_alice "$wanted"
    check "and the program goes on" kill -0 "$holder"
    check "the rest is capped" says "100000 100000 max ${free_values% *}" bash -c "echo \$(cat $(group alice)/cpu.max $(group alice)/memory.max) $free_values | sed 's/ [^ ]*\$//'"
    kill "$holder"
    retry not kill -0 "$holder"
    check "later it is" says "resources alice $A $capped" sync_alice "$wanted"

    echo "# the administrator"
    systemctl set-property "user-$(id -u bob).slice" MemoryMax=1200M
    check "own properties are not replaced" says "resources bob $B not_enforced admin - - - -" sync "active:alice:$A:off:all" "active:bob:$B:off:all:$wanted"
    check "and stay" grep -q 1258291200 "$(group bob)/memory.max"
    rm -r /etc/systemd/system.control
    mkdir -p /etc/systemd/system/user-.slice.d
    printf '[Slice]\nMemoryMax=800M\nCPUQuota=50%%\n' > /etc/systemd/system/user-.slice.d/60-admin.conf
    systemctl daemon-reload
    check "a stricter limit of the administrator wins over the caps" says "50000 100000 838860800 0 500" values alice
    check "a stricter limit stays" says "resources bob $B enforced - - 50 800 500" sync "active:alice:$A:off:all" "active:bob:$B:off:all:$wanted"
    check "as it was" says "50000 100000 838860800 max 500" values bob
    check "off" says "resources bob $B not_enforced disabled - - - -" bash -c "$(declare -f sync manage); $(declare -p options script); sync active:alice:$A:off:all:off active:bob:$B:off:all:off | grep ' bob '"
    check "also afterwards" says "50000 100000 838860800 ${free_values#* * * }" values bob
    check "and it stays for alice, whose caps came first" says "50000 100000 838860800 ${free_values#* * * }" values alice
    rm -r /etc/systemd/system/user-.slice.d
    systemctl daemon-reload
    sync_alice "$wanted"
    systemctl daemon-reload
    check "the caps survive a daemon-reload" says "100000 100000 1073741824 0 500" values alice

    echo "# the end"
    check "revoke" revoke alice "$A"
    check "leaves nothing" no_trace
    check "nothing of alice runs" not pgrep -u alice
    check "bob goes on" kill -0 "$bob"
    check "carol goes on" kill -0 "$carol"
    check "with her values" says "$carol_values" values carol
    check "sshd, cron and logind were not restarted" says "0 0 0" bash -c 'echo $(for u in ssh cron systemd-logind; do systemctl show -p NRestarts --value $u; done)'

    echo "# login before the booking"
    check "has the caps" says "resources alice $A $capped" bash -c "$(declare -f manage); $(declare -p options script); manage grant alice $A $(date -ud '+30 min' +%Y%m%d%H%M%SZ) '' none $wanted < /w/alice.pub | grep '^resources'"
    check "in the kernel" login alice "[ \$(cat $(group alice)/pids.max) = 500 ]"
    check "the booking keeps them" says "resources alice $A $capped" grant alice "$A" "$wanted"
    check "and cron stays refused" grep -qx alice /etc/cron.deny
    check "revoke" revoke alice "$A"
    check "leaves nothing" no_trace

    echo "# interruptions"
    full=$script
    for step in deny_jobs resource_text put verify_resources sudo_way write_keys usermod; do
        script="${full/$'\ncase $action in\nresolve'/$'\n'"$step() { kill -KILL \$\$; }"$'\ncase $action in\nresolve'}"
        check "a grant interrupted at $step" not manage grant alice "$A" "$later" "" off "$wanted" < /w/alice.pub
        script=$full
        check "is completed" says "resources alice $A $capped" grant alice "$A" "$wanted"
        check "and taken back" revoke alice "$A"
        check "without a trace" no_trace
    done
    for step in free_resources resource_text allow_jobs; do
        grant alice "$A" "$wanted" >/dev/null
        script="${full/$'\ncase $action in\nresolve'/$'\n'"$step() { kill -KILL \$\$; }"$'\ncase $action in\nresolve'}"
        check "an end interrupted at $step" not revoke alice "$A"
        script=$full
        check "is completed" revoke alice "$A"
        check "without a trace" no_trace
    done
    login alice true
    check "grant before the restart" says "resources alice $A $capped" grant alice "$A" "$wanted"
    echo "$failed" > /w/failed
fi

if [ "$2" = reboot ]; then
    failed=$(cat /w/failed)
    echo "# after a restart of the guest"
    check "the first login has the caps" says "100000 100000 1073741824 0 500" login alice "echo \$(cd $(group alice); cat cpu.max memory.max memory.swap.max pids.max)"
    check "sync agrees" says "resources alice $A $capped" sync_alice "$wanted"
    check "revoke" revoke alice "$A"
    check "leaves nothing" no_trace
    check "and the next login of the system has no caps" bash -c "systemd-run --quiet --pipe --wait --collect --slice=user-$(id -u alice).slice cat $(group alice)/memory.max | grep -qx max"
    [ "$failed" = 0 ] && echo ALL-OK
fi
exit "$failed"
