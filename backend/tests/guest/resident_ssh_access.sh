#!/bin/bash
# Runs the real booking account script against a real sshd, through real SSH logins. Root in a disposable
# container that has systemd as PID 1; see test_gpu_resident_access_guest.py. $1 = the script.
# Every check is reported, so that the script of an earlier release shows what it does not do.
set -uo pipefail
script=$(cat "$1")
failed=0
A=77badba3-a55d-4209-9055-e5ca55605a81
B=77badba3-a55d-4209-9055-e5ca55605a82
C=77badba3-a55d-4209-9055-e5ca55605a83
D=77badba3-a55d-4209-9055-e5ca55605a84
later=20990101000000Z
state=/var/lib/afterglow-resident-access
cd /w || exit 1
echo "127.0.0.1 $(hostname)" >> /etc/hosts

check() { # name, command...
    local name=$1
    shift
    if "$@" >/w/log 2>&1; then echo "ok   $name"; else echo "FAIL $name"; sed 's/^/     | /' /w/log | tail -n 5; failed=1; fi
}
not() { ! "$@"; }
retry() { local i; for i in $(seq 40); do if "$@"; then return 0; fi; sleep 0.25; done; return 1; }
status() { local want=$1 rc=0; shift; "$@" || rc=$?; echo "exit $rc, wanted $want"; [ "$rc" = "$want" ]; }
options=(-F none -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR
    -o ConnectTimeout=5 -o IdentitiesOnly=yes)
login() { local user=$1 key=$2; shift 2; ssh "${options[@]}" -i "/w/$key" "$user@127.0.0.1" "$@" </dev/null; }
manage() { # the way the service calls it: the management account, sudo and one command line
    local user=agm_test
    if [ "${MANAGER-}" ]; then user=$MANAGER; fi
    ssh "${options[@]}" -i /w/manager "$user@127.0.0.1" "$(printf '%q ' sudo -n /bin/bash -c "$script" bash "$@")"
}
grant() { manage grant "$1" "$2" "${4:-$later}" "${5-}" < "/w/$3.pub"; }
revoke() { manage revoke "$1" "$2" "" </dev/null; }
extend() { manage extend "$1" "$2" "$4" < "/w/$3.pub"; }
sync() { manage sync "$@" </dev/null; }
processes() { ps -eo pid=,ruid=,euid=,stat=,args= | awk -v uid="$(id -u "$1")" '($2 == uid || $3 == uid) && $4 !~ /^Z/ { print; n++ } END { exit !n }'; }
others_work() {
    login agm_test manager sudo -n true && login ubuntu admin true && login root admin true && login bob bob true
}

uuid() { printf 'GPU-%08x-1111-2222-3333-%012x' "$1" "$1"; }
for i in 0 1 2 3 4 5 6 7; do echo "$i, $(uuid "$i"), [N/A]"; done > /w/smi
printf '#!/bin/sh\n[ "$1" = --query-gpu=index,uuid,mig.mode.current ] && cat /w/smi\n' > /usr/bin/nvidia-smi
chmod 755 /usr/bin/nvidia-smi

for key in manager admin alice bob extra; do ssh-keygen -q -t ed25519 -N '' -C '' -f "/w/$key"; done
useradd --create-home --shell /bin/bash agm_test
id ubuntu >/dev/null 2>&1 || useradd --create-home --shell /bin/bash ubuntu
echo 'agm_test ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/agm
for user in agm_test:manager ubuntu:admin root:admin; do
    home=$(getent passwd "${user%:*}" | cut -d: -f6)
    install -d -m 0700 -o "${user%:*}" "$home/.ssh"
    install -m 0600 -o "${user%:*}" "/w/${user#*:}.pub" "$home/.ssh/authorized_keys"
done
# As on cloud images, and the settings an administrator may have made for everyone.
printf 'Pass''wordAuthentication yes\nHostbasedAuthentication yes\n' > /etc/ssh/sshd_config.d/50-cloud-init.conf
systemctl restart ssh.service
retry login agm_test manager true || { echo "FAIL: sshd does not run"; exit 1; }

echo "# during the booking"
check "grant alice" grant alice "$A" alice "$later" 0,2
check "grant bob" grant bob "$B" bob "$later" 1
check "the booking key works" login alice alice true
cat alice.pub admin.pub > both.pub
check "a grant with two keys" grant alice "$A" both "$later" 0,2
check "the first key works" login alice alice true
check "the second key works" login alice admin true
check "granting one key again" grant alice "$A" alice "$later" 0,2
check "removes the other" not login alice admin true
names=$(uuid 0),$(uuid 2)
check "GPU selection is set by UUID" status 0 login alice alice "test \"\$CUDA_DEVICE_ORDER:\$CUDA_VISIBLE_DEVICES:\$NVIDIA_VISIBLE_DEVICES\" = PCI_BUS_ID:$names:$names"
login alice alice 'mkdir -p -m 700 ~/.ssh; echo kept > ~/data'
su alice -c 'cat > ~/.ssh/authorized_keys2; cat ~/.ssh/authorized_keys2 >> ~/.ssh/authorized_keys; chmod 600 ~/.ssh/*' < /w/extra.pub
check "the added key is really in both files" su alice -c "grep -qF '$(cut -d' ' -f2 extra.pub)' ~/.ssh/authorized_keys && grep -qF '$(cut -d' ' -f2 extra.pub)' ~/.ssh/authorized_keys2"
check "an added key does not work during the booking" not login alice extra true
check "the account has only key logins" bash -c '
    ssh -F none -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o BatchMode=yes -o PreferredAuthentications=none -v alice@127.0.0.1 true 2>&1 | tr -d "\r" |
        grep "Authentications that can continue" | sort -u | grep -Ex ".*continue: publickey"'
check "the user cannot change the key file" not su alice -c 'echo x >> /etc/ssh/afterglow-resident-keys/alice || mv /etc/ssh/afterglow-resident-keys/alice /tmp/ || touch /etc/ssh/afterglow-resident-keys/x'
check "another booking, management, ubuntu and root work" others_work

# Everything that may outlive the booking, started through a real login.
login alice alice 'nohup sleep 7101 >/dev/null 2>&1 & setsid -f sleep 7102 >/dev/null 2>&1; (sleep 7103 >/dev/null 2>&1 &) ; true'
su alice -c 'printf "#!/bin/bash\ntrap : TERM HUP INT\nwhile :; do sleep 1 & wait; done\n" > ~/stubborn; chmod +x ~/stubborn'
login alice alice 'setsid -f ~/stubborn >/dev/null 2>&1'
login alice alice '(echo "* * * * * sleep 7104"; echo "@reboot sleep 7104") | crontab -'
login alice alice 'echo "sleep 7105" | at now + 1 minute'
login alice alice 'echo "sleep 7106" | at now + 3 days'
loginctl enable-linger alice
login alice alice 'export XDG_RUNTIME_DIR=/run/user/$(id -u); systemd-run --user --unit survivor --property=Restart=always sleep 7107
    mkdir -p ~/.config/systemd/user; printf "[Service]\nExecStart=/bin/sleep 7108\nRestart=always\n[Install]\nWantedBy=default.target\n" > ~/.config/systemd/user/back.service
    systemctl --user daemon-reload; systemctl --user enable --now back.service'
ssh "${options[@]}" -i /w/alice -M -S /w/mux -f -N -L 127.0.0.1:7201:127.0.0.1:22 alice@127.0.0.1
ssh "${options[@]}" -i /w/alice -f -N -R 127.0.0.1:7202:127.0.0.1:22 alice@127.0.0.1
ssh "${options[@]}" -i /w/alice alice@127.0.0.1 'sleep 7109; echo survived > /tmp/session' </dev/null &
login bob bob 'setsid -f sleep 7301 >/dev/null 2>&1; crontab - <<< "0 0 1 1 * true"'
subordinate_sleep() { # account seconds; a sleep under one of the subordinate UIDs of the account
    local user=$1 pid='' as=(setpriv --reuid "$1" --regid "$1" --init-groups --inh-caps=+sys_admin --ambient-caps=+sys_admin)
    if unshare --help | grep -q -- --map-auto; then
        setsid -f "${as[@]}" unshare --user --map-root-user --map-auto setpriv --reuid 33 --regid 33 --clear-groups sleep "$2" >/w/unshare 2>&1
        return
    fi
    # util-linux of Ubuntu 22.04 cannot map subordinate IDs itself: the two helpers do it from outside.
    setsid -f "${as[@]}" unshare --user bash -c 'for i in $(seq 100); do grep -q . /proc/self/gid_map && break; sleep 0.1; done
        exec setpriv --reuid 33 --regid 33 --clear-groups sleep "$1"' subordinate "$2" >/w/unshare 2>&1
    for i in $(seq 40); do pid=$(pgrep -f "subordinate $2\$") && break; sleep 0.1; done
    sleep 0.2
    "${as[@]}" newuidmap "$pid" 0 "$(id -u "$user")" 1 1 "$(awk -F: -v u="$user" '$1 == u { print $2 }' /etc/subuid)" 65536
    "${as[@]}" newgidmap "$pid" 0 "$(id -g "$user")" 1 1 "$(awk -F: -v u="$user" '$1 == u { print $2 }' /etc/subgid)" 65536
}
# Rootless containers use the account's subordinate UIDs. The capability only gets past a kernel that restricts
# unprivileged user namespaces; the namespace belongs to alice all the same.
subordinate_sleep alice 7110
check "a process with a subordinate UID runs" retry bash -c 'ps -o uid=,args= -C sleep | grep 7110 | grep -vw "$(id -u alice)"'
login alice alice 'cp /bin/sleep /tmp/alice-sleep; chmod 4755 /tmp/alice-sleep'
# Volumes that alice and bob work on.
for user in alice bob; do
    install -d "/mnt/afterglow/$user/data"
    mount -t tmpfs -o nosuid,nodev,mode=0700,uid="$(id -u "$user")" tmpfs "/mnt/afterglow/$user/data"
    login "$user" "$user" "cd /mnt/afterglow/$user/data && echo kept > result && setsid -f sleep 7302 >/dev/null 2>&1 3>>result"
done
check "a volume in use is not unmounted" bash -c '! umount /mnt/afterglow/alice/data && mountpoint -q /mnt/afterglow/alice/data'
check "a multiplexed session works" ssh -S /w/mux "${options[@]}" alice@127.0.0.1 true
check "a repeated grant ends nothing" grant alice "$A" alice "$later" 0,2
check "the user services run" retry pgrep -u alice -f 'sleep 710[78]'
echo "# waiting for cron and at to start their jobs"
for i in $(seq 100); do pgrep -u alice -f 'sleep 7104' >/dev/null && pgrep -u alice -f 'sleep 7105' >/dev/null && break; sleep 1; done
check "cron and at jobs run" bash -c "pgrep -u alice -f 'sleep 7104' && pgrep -u alice -f 'sleep 7105'"

echo "# withdrawal"
check "out-of-slice booking service starts" systemd-run --quiet --unit=tarsus-alice --description='AgentOS test' --property=User=alice /usr/bin/sleep 7111
check "other user's service starts" systemd-run --quiet --unit=tarsus-bob --description='AgentOS test' --property=User=bob /usr/bin/sleep 7112
check "tmux detached" login alice alice 'tmux new -d -s tarsus sleep 7113'
check "screen detached" login alice alice 'screen -dmS tarsus sleep 7114'
check "nohup detached" login alice alice 'nohup sleep 7115 </dev/null >/dev/null 2>&1 &'
check "out-of-slice booking PID recorded for verification" bash -c 'systemctl show -p MainPID --value tarsus-alice.service > /w/outside-pid; grep -Eq "^[1-9][0-9]*$" /w/outside-pid'

check "a withdrawal for another booking changes nothing" revoke alice "$C"
check "the booking key still works" login alice alice true
check "revoke" revoke alice "$A"
check "booking service process was reported without arguments" python3 -c '
import json, pathlib, stat, sys
root = pathlib.Path(sys.argv[1])
path = root / (sys.argv[2] + ".end.json")
report = json.loads(path.read_text())
assert path.stat().st_uid == 0 and stat.S_IMODE(path.stat().st_mode) == 0o600
assert report["clean"] and {"pid": int(pathlib.Path("/w/outside-pid").read_text()), "name": "sleep"} in report["cleared"]
assert "7111" not in [item["name"] for item in report["found"]]
' "$state" "$A"
check "the other user's system service remains active" systemctl is-active tarsus-bob.service
check "no process of the account is left" not processes alice
check "no process with a subordinate UID is left" not pgrep -f 'sleep 7110'
check "the booking key does not work" not login alice alice true
check "the added key does not work after the booking" not login alice extra true
check "the multiplexed session is gone" not ssh -S /w/mux -O check "${options[@]}" alice@127.0.0.1
check "the forwarded port is closed" not timeout 3 bash -c 'read -r -n 3 x < /dev/tcp/127.0.0.1/7202 && [ "$x" ]'
check "no cron or at job is left" bash -c '[ -z "$(find /var/spool/cron -type f -user alice)" ] && [ ! -e /var/spool/cron/crontabs/alice ]'
check "lingering is off" not test -e /var/lib/systemd/linger/alice
check "files are kept" grep -q kept /home/alice/data
check "files on the volume are kept" grep -q kept /mnt/afterglow/alice/data/result
check "an ordinary unmount works after the withdrawal" umount /mnt/afterglow/alice/data
check "a volume another user works on stays mounted" bash -c '! umount /mnt/afterglow/bob/data && grep -q kept /mnt/afterglow/bob/data/result'
check "home files are kept" grep -q ExecStart /home/alice/.config/systemd/user/back.service
check "another booking, management, ubuntu and root work" others_work
check "the other booking's process and cron job are kept" bash -c "pgrep -u bob -f 'sleep 7301' && crontab -u bob -l"
systemctl restart cron
sleep 65
check "nothing came back after more than a minute" not processes alice
check "revoke again" revoke alice "$A"
check "sync agrees" sync "active:bob:$B"
check "files of sync are only root's" bash -c "[ -z \"\$(find $state /etc/ssh ! -user root)\" ]"

echo "# the next booking of the same account"
check "grant again" grant alice "$C" alice
check "the booking key works again" login alice alice true
check "the added key still does not work" not login alice extra true
check "no process of the earlier booking came back" not pgrep -u alice -f 'sleep 710[1-7]'
check "a late withdrawal of the earlier booking changes nothing" revoke alice "$A"
check "the booking key still works" login alice alice true

echo "# interrupted withdrawals"
for step in usermod rm mv timeout systemctl sleep sshd; do
    grant alice "$C" alice "$later" 0  # Its removal changes the sshd configuration again.
    login alice alice 'setsid -f sleep 7401 >/dev/null 2>&1'
    full=$script
    # The process that runs the script dies when it first calls this command.
    script="$step() { kill -KILL \$\$; }
$full"
    check "interrupted at $step" not revoke alice "$C"
    script=$full
    check "management works" retry login agm_test manager sudo -n true
    check "revoke after an interruption at $step" revoke alice "$C"
    check "no process and no login" not eval 'processes alice || login alice alice true'
    grant alice "$C" alice || echo "FAIL grant after $step"
    check "the booking key works" login alice alice true
done
script=$full

echo "# sshd configuration"
cp /etc/ssh/sshd_config.d/00-afterglow-resident-bob.conf /w/bob.conf 2>/dev/null
echo 'Nonsense yes' > /etc/ssh/sshd_config.d/99-broken.conf
snapshot() { (cd /etc/ssh/sshd_config.d && sha256sum ./*.conf); }
snapshot > /w/before
check "grant reports an invalid configuration" status 66 grant bob "$B" bob "$later" 7
snapshot > /w/after
check "the configuration is unchanged" cmp /w/before /w/after
check "bob still has access" login bob bob true
check "revoke reports it too" status 66 revoke alice "$C"
check "but the account is closed" not eval 'processes alice || login alice alice true'
check "management, ubuntu, root and bob work" others_work
rm /etc/ssh/sshd_config.d/99-broken.conf
check "the withdrawal ends after the repair" revoke alice "$C"
full=$script
script="systemctl() { [[ \$1 != reload ]] && command systemctl \"\$@\"; }
$full"
snapshot > /w/before
check "a failed reload is reported" status 66 grant bob "$B" bob "$later" 7
script=$full
snapshot > /w/after
check "the configuration is restored" cmp /w/before /w/after
check "bob still has access" login bob bob true
check "sync finds the change to reapply" status 65 sync "active:bob:$B"
check "grant after the repair" grant bob "$B" bob "$later" 1
check "sync agrees" sync "active:bob:$B"
printf 'Match User bob\n    AuthorizedKeysFile .ssh/authorized_keys\n' > /etc/ssh/sshd_config.d/00-aaa.conf
check "a Match block that would win is reported" status 64 grant alice "$D" alice
check "and gives no access" not login alice alice true
rm /etc/ssh/sshd_config.d/00-aaa.conf
cp /etc/ssh/sshd_config /w/sshd_config
sed -i '/^Include/d' /etc/ssh/sshd_config
check "a layout without the directory is reported" status 64 sync "active:bob:$B"
check "and refuses a grant" status 64 grant alice "$D" alice
check "without access" not login alice alice true
cp /w/sshd_config /etc/ssh/sshd_config
sed -i '1i Match User nobody\n    X11Forwarding no\nMatch all' /etc/ssh/sshd_config
check "a Match block before the directory is reported" status 64 grant alice "$D" alice
cp /w/sshd_config /etc/ssh/sshd_config
check "an expired key is refused" bash -c "$(declare -f grant manage login); $(declare -p options script later); grant alice $D alice 20200101000000Z && ! login alice alice true"
check "a key that is still valid for a minute works" grant alice "$D" alice "$(date -u -d '+60 seconds' +%Y%m%d%H%M%SZ)"
check "with its login" login alice alice true
ln -sf /usr/share/zoneinfo/Asia/Seoul /etc/localtime
check "the end of a booking does not depend on the time zone" bash -c "$(declare -f grant revoke manage login); $(declare -p options script later)
    grant alice $D alice $(date -u -d '+60 seconds' +%Y%m%d%H%M%SZ) && login alice alice true &&
    revoke alice $D &&
    grant alice $D alice $(date -u -d '-60 seconds' +%Y%m%d%H%M%SZ) && ! login alice alice true"
ln -sf /usr/share/zoneinfo/UTC /etc/localtime
check "revoke" revoke alice "$D"

echo "# an extension while the booking runs"
seconds() { date -u -d "+$1 seconds" +%Y%m%d%H%M%SZ; }
until_old_end() { while [[ $(date -u +%Y%m%d%H%M%SZ) < $old ]]; do sleep 0.5; done; sleep 1.5; }
old=$(seconds 25)
check "a booking with a near end" grant alice "$A" alice "$old" 0
login alice alice 'for i in $(seq 45); do echo $i > ~/ticks; sleep 1; done; echo done > ~/session-finished' &
login alice alice 'setsid -f sleep 7601 >/dev/null 2>&1'
listener=$(systemctl show -p MainPID --value ssh.service)
check "the end moves" extend alice "$A" alice "$(seconds 3600)"
check "and moving it again changes nothing" extend alice "$A" alice "$(seconds 3600)"
moved=$(cat /etc/ssh/afterglow-resident-keys/alice)
check "a late older end does not shorten it" extend alice "$A" alice "$old"
check "a late grant with the old end does not either" grant alice "$A" alice "$old" 0
check "the time in the key file stays" test "$(cat /etc/ssh/afterglow-resident-keys/alice)" = "$moved"
check "another booking cannot extend the account" status 65 extend alice "$D" alice "$later"
check "an account without a booking is not opened" status 65 extend carol "$D" alice "$later"
until_old_end
check "a new login works after the old end" login alice alice "test \"\$CUDA_VISIBLE_DEVICES\" = $(uuid 0)"
check "the program from before still runs" pgrep -u alice -f 'sleep 7601'
check "sshd was not restarted" test "$(systemctl show -p MainPID --value ssh.service)" = "$listener"
check "the open session reaches its own end" retry bash -c 'sleep 1; [ -e /home/alice/session-finished ]'
check "sync leaves the extended booking alone" sync "active:alice:$A" "active:bob:$B"
check "an unknown extended booking keeps access" sync "active:bob:$B"
check "its key works" login alice alice true
old=$(seconds 6)
check "revoke before the control" revoke alice "$A"
check "control: a booking that is not extended" grant alice "$C" alice "$old"
until_old_end
check "has no new login after its end" not login alice alice true
check "an extension that arrives late opens its login again" extend alice "$C" alice "$(seconds 600)"
check "with its key" login alice alice true
check "the end closes an extended booking" revoke alice "$C"
check "for good" status 65 extend alice "$C" alice "$later"
check "without a login" not login alice alice true
check "management, ubuntu, root and bob work" others_work

echo "# accounts that are not ours"
useradd --create-home stranger
check "an existing account is refused" not grant stranger "$D" alice
check "and stays as it was" bash -c '[ -z "$(getent shadow stranger | cut -d: -f8)" ] && [ ! -e /etc/ssh/afterglow-resident-keys/stranger ]'
su stranger -s /bin/bash -c 'setsid -f sleep 7501 >/dev/null 2>&1'
id -u stranger > $state/other.uid
id -u agm_test > $state/agm_test.uid
echo 0 > $state/root.uid
check "sync leaves unrelated accounts alone" sync "active:bob:$B"
check "management, ubuntu, root and bob work" others_work
check "its process runs" pgrep -f 'sleep 7501'
rm -f $state/{other,agm_test,root}.uid

echo "# from the previous release"
old_account() { # user key reservation
    useradd --create-home --shell /bin/bash "$1"
    usermod --lock "$1"
    install -d -m 0700 -o "$1" "/home/$1/.ssh"
    printf 'expiry-time="%s" %s\n' "${later%Z}" "$(cat "/w/$2.pub")" > "/home/$1/.ssh/authorized_keys"
    cp /w/extra.pub "/home/$1/.ssh/authorized_keys2"
    chown "$1" "/home/$1/.ssh/"*
    id -u "$1" > "$state/$1.uid"
    if [ "$3" ]; then echo "$3" > "$state/$1.reservation"; fi
}
old_account carol alice "$D"
old_account past alice ""
: > /home/past/.ssh/authorized_keys
printf 'Match User carol\n    SetEnv CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=3 NVIDIA_VISIBLE_DEVICES=3\n' > /etc/ssh/sshd_config.d/90-afterglow-resident-carol.conf
systemctl reload ssh.service
sleep 0.5
ssh "${options[@]}" -i /w/alice carol@127.0.0.1 'sleep 25; echo done > ~/finished' </dev/null &
ssh "${options[@]}" -i /w/extra -f -N past@127.0.0.1
check "the past account is open before" login past extra true
check "sync asks for the active booking" status 65 sync "active:bob:$B" "active:carol:$D"
check "the past account has no login and no process" not eval 'processes past || login past extra true'
check "the active booking still works in between" login carol alice true
check "grant moves the active booking" grant carol "$D" alice "$later" 3
check "its key works" login carol alice "test \"\$CUDA_VISIBLE_DEVICES\" = $(uuid 3)"
check "its added key does not" not login carol extra true
check "sync agrees" sync "active:bob:$B" "active:carol:$D"
check "its session was not interrupted" bash -c 'for i in $(seq 40); do [ -e /home/carol/finished ] && exit 0; sleep 1; done; exit 1'
config=/etc/ssh/sshd_config.d/00-afterglow-resident-carol.conf
sed -i "s/$(uuid 3)/3/g" $config # what an earlier release wrote
systemctl reload ssh.service
sleep 0.5
check "host indices are stale" status 65 sync "active:bob:$B" "active:carol:$D:off:3"
sed -i 's/^\(3, .*\), \[N\/A\]$/\1, Enabled/' /w/smi
check "a GPU in MIG mode is refused" status 69 grant carol "$D" alice "$later" 3
check "and the open booking stays" login carol alice 'test "$CUDA_VISIBLE_DEVICES" = 3'
sed -i 's/, Enabled$/, Disabled/' /w/smi
check "a new grant replaces the index" grant carol "$D" alice "$later" 3
check "with the UUID" login carol alice "test \"\$CUDA_VISIBLE_DEVICES:\$NVIDIA_VISIBLE_DEVICES\" = $(uuid 3):$(uuid 3)"
check "and the check agrees" sync "active:bob:$B" "active:carol:$D:off:3"
check "a booking waiting for its withdrawal is left to it" sync "active:bob:$B" "held:carol:$D"
check "an unknown booking keeps access until its end" sync "active:bob:$B"
check "its key works" login carol alice true
echo 20200101000000Z > $state/carol.expires
check "and is closed afterwards" sync "active:bob:$B"
check "no process and no login" not eval 'processes carol || login carol alice true'
check "management, ubuntu, root and bob work" others_work

echo "# collision-safe account selection"
resolve() { manage resolve "$1" "$2" "$3" "" agm_test </dev/null; }
selected() { [ "$(resolve "$1" "$2" "$3")" = "account $4" ]; }
identity=$(printf 'keystone-user-1' | sha256sum | cut -d' ' -f1)
identity2=$(printf 'keystone-user-2' | sha256sum | cut -d' ' -f1)
alternate=localowner_${identity:0:8}
alt2=localowner_${identity2:0:8}
useradd --create-home --shell /bin/bash localowner
useradd --create-home --shell /bin/bash "$alt2"
printf 'localowner:fixture-passphrase\n' | chpasswd
install -d -m 0700 -o localowner /home/localowner/.ssh
install -m 0600 -o localowner admin.pub /home/localowner/.ssh/authorized_keys
printf 'foreign home\n' > /home/localowner/data
login localowner admin 'setsid -f sleep 7401 >/dev/null 2>&1'
foreign_snapshot() {
    getent passwd localowner
    getent shadow localowner | sha256sum
    sha256sum /home/localowner/{data,.ssh/authorized_keys}
    stat -c '%u:%g:%a:%i' /home/localowner /home/localowner/{data,.ssh/authorized_keys}
}
foreign_before=$(foreign_snapshot)
check 'preferred and fallback already used: refuse' status 67 resolve localowner "$alt2" "$identity2"
resolve localowner "$alternate" "$identity" > /w/resolve.a & first_resolve=$!
resolve localowner "$alternate" "$identity" > /w/resolve.b & second_resolve=$!
check 'first concurrent resolution' wait "$first_resolve"
check 'second concurrent resolution' wait "$second_resolve"
check 'first resolution returned fallback' grep -Fx "account $alternate" /w/resolve.a
check 'second resolution returned fallback' grep -Fx "account $alternate" /w/resolve.b
check 'only the fallback can receive the booking key' grant "$alternate" "$C" alice "$later"
check 'fallback login works' login "$alternate" alice true
check 'booking key does not work for existing account' not login localowner alice true
check 'foreign login still works' login localowner admin true
login "$alternate" alice 'echo reserved > ~/proof; setsid -f sleep 7402 >/dev/null 2>&1'
check 'repeat resolution keeps account' selected localowner "$alternate" "$identity" "$alternate"
check 'repeat grant does not end processes' grant "$alternate" "$C" alice "$later"
check 'extension affects fallback only' extend "$alternate" "$C" alice 20990102000000Z
check 'fallback process survives extension' pgrep -u "$alternate" -x sleep
check 'wrong name cannot release a live booking or revoke a foreign account' status 75 revoke localowner "$C"
printf '20200101000000Z\n' > "$state/$alternate.expires"
check 'expiry closes fallback through sync' sync "active:bob:$B"
check 'fallback login is closed' not login "$alternate" alice true
check 'fallback processes are gone' not processes "$alternate"
check 'foreign identity, authentication, keys and home are unchanged' test "$foreign_before" = "$(foreign_snapshot)"
check 'foreign process still running' pgrep -u localowner -x sleep
check 'foreign login still works after expiry' login localowner admin true
# The fixture administrator, not the booking helper, renames the foreign account.
kill -TERM "$(pgrep -u localowner -x sleep)"
retry not processes localowner
check 'sync retains the marker until explicit verification' test -f "$state/$alternate.reservation"
check 'explicit verification closes the expired booking' revoke "$alternate" "$C"
check 'fixture administrator frees preferred name' usermod -l localowner_old localowner
check 'resolution keeps old home after preferred name becomes free' selected localowner "$alternate" "$identity" "$alternate"
check 'second booking opens old home' grant "$alternate" "$D" alice
check 'data in original managed home survives' login "$alternate" alice 'grep -Fx reserved ~/proof'
check 'explicit cleanup closes only the resolved account' revoke "$alternate" "$D"
check 'renamed foreign account remains open' login localowner_old admin true

echo "# leftovers, deletion and replacement"
picks() { [ "$(resolve "$1" "$2" "$3")" = "account $4" ]; }
identity3=$(printf 'fixture-user-3' | sha256sum | cut -d' ' -f1)
identity4=$(printf 'fixture-user-4' | sha256sum | cut -d' ' -f1)
install -d -m 0700 /home/oldhome
printf 'kept\n' > /home/oldhome/data
oldhome_before=$(stat -c '%u:%g:%a:%i' /home/oldhome; sha256sum /home/oldhome/data)
check 'a leftover home takes the name' picks oldhome "oldhome_${identity3:0:8}" "$identity3" "oldhome_${identity3:0:8}"
check 'the leftover home is unchanged' test "$oldhome_before" = "$(stat -c '%u:%g:%a:%i' /home/oldhome; sha256sum /home/oldhome/data)"
groupadd onlygroup
check 'a group of the same name takes the name' picks onlygroup "onlygroup_${identity4:0:8}" "$identity4" "onlygroup_${identity4:0:8}"
identity5=$(printf 'fixture-user-5' | sha256sum | cut -d' ' -f1)
check 'a free name is used as is' picks dave "dave_${identity5:0:8}" "$identity5" dave
userdel --remove dave
check 'a deleted booking account comes back' picks dave "dave_${identity5:0:8}" "$identity5" dave
check 'and can be opened again' grant dave "$A" alice
check 'its key works' login dave alice true
check 'and closed' revoke dave "$A"
userdel --remove dave
useradd --create-home --shell /bin/bash --uid 4321 dave
replaced_before=$(getent passwd dave; getent shadow dave | sha256sum)
check 'a replacement of the account is left alone' picks dave "dave_${identity5:0:8}" "$identity5" "dave_${identity5:0:8}"
check 'the replacement is unchanged' test "$replaced_before" = "$(getent passwd dave; getent shadow dave | sha256sum)"
check 'the choice is stable' picks dave "dave_${identity5:0:8}" "$identity5" "dave_${identity5:0:8}"
echo "# keys added while the booking runs"
add_keys() { cat "${@/#//w/}" | manage extend hana "$A" "$later" ""; }
hana_keys=/etc/ssh/afterglow-resident-keys/hana
check "grant hana" grant hana "$A" alice "$later" 0,2
login hana alice 'setsid -f sleep 7501 >/dev/null 2>&1'
hana_config=$(cat /etc/ssh/sshd_config.d/00-afterglow-resident-hana.conf)
check "another key does not work yet" not login hana extra true
check "add a key" add_keys alice.pub extra.pub
check "the new key works" login hana extra true
check "the first key still works" login hana alice true
check "a running program goes on" pgrep -u hana -x sleep
check "the GPU selection stays" test "$hana_config" = "$(cat /etc/ssh/sshd_config.d/00-afterglow-resident-hana.conf)"
check "both keys end with the booking" test "$(grep -c '^expiry-time="[0-9Z]*" ' $hana_keys)" = 2
check "only root can change them" test "$(stat -c '%U:%a' $hana_keys)" = root:644
check "a key for another booking is refused" status 65 manage extend hana "$B" "$later" "" < extra.pub
check "and the account keeps its keys" login hana extra true

echo "# root changes the comment of an account that is in use"
check "set a comment" usermod --comment 'Hana Kim, lab 3' hana
check "the regular check keeps the booking" sync "active:bob:$B" "active:hana:$A"
check "its keys work" login hana extra true
check "a key can still be added" add_keys alice.pub extra.pub bob.pub
check "and works" login hana bob true
check "revoke" revoke hana "$A"
for key in alice extra bob; do check "$key is refused after the booking" not login hana "$key" true; done
check "no program is left" not processes hana
check "without a booking the comment alone decides, as before" status 67 grant hana "$C" alice
for how in replaced kept; do
    user=ivy$how
    check "grant $user" grant "$user" "$D" alice
    uid=$(id -u "$user")
    if [ "$how" = replaced ]; then
        userdel --remove "$user"
        useradd --create-home --uid "$uid" --shell /bin/bash "$user"
    else
        # The home stays, and the new account has a login of its own.
        userdel "$user"
        useradd --uid "$uid" --shell /bin/bash "$user" 2>/dev/null
        printf '%s:fixture-passphrase\n' "$user" | chpasswd
    fi
    check "$user: another account with the same number" sync "active:bob:$B" "active:$user:$D"
    check "$user: does not get the keys" test ! -e "/etc/ssh/afterglow-resident-keys/$user"
    rm -f "$state/$user".*
    userdel --remove "$user"
done

echo "# shared container engines and GPU device holders"
E=77badba3-a55d-4209-9055-e5ca55605a85
state_has() { grep -q "\"$1\"" "$state/$E.end.json"; }
# A rootful engine with a running container that was there before. It only records what it is asked.
printf '#!/bin/sh\necho "$*" >> /w/engine.log\necho 0123456789abcdef\n' > /usr/bin/podman
# Device 1:7 stands in for /dev/nvidia7 (GPU 3); nobody else opens it.
mknod -m 666 /dev/nvidia7 c 1 7
printf '#!/bin/sh\ncase "$1" in\n--query-gpu=index,pci.bus_id) echo "3, 00000000:3B:00.0";;\n--query-gpu=index,uuid,mig.mode.current) echo "3, GPU-00000003-1111-2222-3333-000000000003, [N/A]";;\n--query-gpu=*) echo "Field is not a valid field to query."; exit 2;;\n--query-compute-apps=*) sed "s/$/, 00000000:3B:00.0/" /w/compute;;\nesac\n' > /usr/bin/nvidia-smi
chmod 755 /usr/bin/podman /usr/bin/nvidia-smi
mkdir -p /w/nvidia-gpus/0000:3b:00.0; printf 'Bus Location: \t 0000:3b:00.0\nDevice Minor: \t 7\n' > /w/nvidia-gpus/0000:3b:00.0/information
: > /w/compute
end() { manage revoke erin "$E" "${1-}" </dev/null; }
check "grant erin" grant erin "$E" alice "$later"
check "without engine rights, others' containers do not matter" end
check "and the engine is not asked" not test -e /w/engine.log
echo 'erin ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/erin
check "grant erin again" grant erin "$E" alice "$later"
check "with sudo a running container cannot be attributed" status 75 end
check "it is reported" state_has rootful_container_unattributed
check "the engine was only asked to list" bash -c '! grep -vx -- "--remote=false ps -q --no-trunc" /w/engine.log'
rm /etc/sudoers.d/erin
printf '#!/bin/sh\n' > /usr/bin/podman
check "clean once the right is gone" end

# A system daemon (like nvidia-persistenced) always keeps the device open.
useradd --system tarsus-gpud
setpriv --reuid tarsus-gpud --regid tarsus-gpud --clear-groups setsid -f sleep 7601 3</dev/nvidia7
check "grant erin for GPU 3" grant erin "$E" alice "$later" 3
check "a system daemon holding the device does not block" end 3
su bob -c 'setsid -f sleep 7602 3</dev/nvidia7'
check "grant erin for GPU 3 again" grant erin "$E" alice "$later" 3
check "another login account holding the device does not block" end 3
check "it is reported" state_has booked_gpu_busy
check "the previous booking marker is gone" not test -e "$state/erin.reservation"
check "and the other user is not killed" pgrep -f 'sleep 7602'
E2=42cad51b-c052-401f-912c-db55f271abbf
check "same account can start a new booking while the other user holds the device" grant erin "$E2" alice "$later" 3
check "the new booking can log in" login erin alice true
check "late withdrawal of the prior booking leaves the successor open" end 3
check "the successor can still log in" login erin alice true
pkill -f 'sleep 7602'
pgrep -f 'sleep 7601' > /w/compute
check "a foreign system compute process is also only reported" manage revoke erin "$E2" 3
check "and is not killed" pgrep -f 'sleep 7601'
: > /w/compute
pkill -f 'sleep 7601'
rm /dev/nvidia7 /usr/bin/nvidia-smi
check "a part of the GPUs cannot be named without the driver" status 70 grant erin "$E" alice "$later" 3
check "grant erin without any NVIDIA device" grant erin "$E" alice "$later"
check "a server without the driver is not blocked" end 3

echo "# processes that no longer carry the account's UID"
F=77badba3-a55d-4209-9055-e5ca55605a86
U=77badba3-a55d-4209-9055-e5ca55605a87
check "an administrator can create an unmanaged account" useradd --create-home --shell /bin/bash external
setsid -f setpriv --reuid external --regid external --clear-groups sleep 7704 >/dev/null 2>&1
check "the unmanaged account has a live process" retry pgrep -u external -xf 'sleep 7704'
# Simulate an old interrupted grant that never recorded a UID.
touch "$state/external.creating"
check "revoke does not adopt an unmanaged account" revoke external "$U"
check "grant does not adopt it either" status 67 grant external "$U" alice "$later"
check "the unmanaged account still has no UID marker" not test -e "$state/external.uid"
check "the unmanaged account's process survived" pgrep -u external -xf 'sleep 7704'
check "an unrelated root process starts" systemd-run --quiet --unit=tarsus-unrelated-root /usr/bin/sleep 7705
check "the unrelated root process is live" retry pgrep -u root -xf '/usr/bin/sleep 7705'
check "grant frank" grant frank "$F" alice "$later"
echo 'frank ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/frank
check "a sudo process starts in the booking slice" login frank alice 'sudo setsid -f sleep 7701 >/dev/null 2>&1'
subordinate_sleep frank 7702
# A root process of the account that left its session cgroup: only the login record still ties it to frank.
login frank alice 'sudo setsid -f bash -c "echo \$\$ > /sys/fs/cgroup/system.slice/cron.service/cgroup.procs; exec sleep 7703" >/dev/null 2>&1'
for n in 1 2 3; do
    check "sleep 770$n starts" retry pgrep -xf "sleep 770$n"
    pgrep -xf "sleep 770$n" > "/w/pid$n"
done
check "a root process outside the session blocks" status 75 revoke frank "$F"
check "and is reported, not killed; the others are recorded as ended" python3 -c '
import json, pathlib, sys
report = json.loads(pathlib.Path(sys.argv[1]).read_text())
pid = [int(pathlib.Path(f"/w/pid{n}").read_text()) for n in (1, 2, 3)]
cleared, remaining = ([item["pid"] for item in report[key]] for key in ("cleared", "remaining"))
assert pid[0] in cleared and pid[1] in cleared and remaining == [pid[2]], (pid, report)
assert report["issues"] == ["booking_uid_active"] and not report["clean"], report
' "$state/$F.end.json"
check "it still runs" pgrep -u root -xf 'sleep 7703'
check "the unrelated root process survived" pgrep -u root -xf '/usr/bin/sleep 7705'
check "the unmanaged account is still running" pgrep -u external -xf 'sleep 7704'
check "the sudo and subordinate UID processes are gone" not pgrep -f '^sleep 770[12]'
pkill -f '^sleep 7703'
check "clean once it is gone" revoke frank "$F"
rm /etc/sudoers.d/frank

[ "$failed" = 0 ] && echo ALL-OK
exit "$failed"
